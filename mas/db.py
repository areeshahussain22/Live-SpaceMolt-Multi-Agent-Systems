"""Durable memory (SQLite, WAL) shared by coordinator and workers.

tasks       - coordinator's ledger of delegated work (survives coordinator restarts)
executions  - each worker's ledger per task_key (survives worker restarts; gives idempotency)
actions     - every game action attempted (audit trail + duplicate-sale protection)
facts       - small key/value memory (plans, step markers, last observations)
"""
import json
import sqlite3
import time
from .config import DB_PATH, LOGS

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(task_key TEXT PRIMARY KEY, kind TEXT, assignee TEXT, payload TEXT,
  status TEXT, attempts INTEGER DEFAULT 0, created REAL, updated REAL, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS executions(task_key TEXT PRIMARY KEY, role TEXT, status TEXT, started REAL,
  updated REAL, progress TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL, pilot TEXT, task_key TEXT,
  tool TEXT, action TEXT, args TEXT, ok INTEGER, excerpt TEXT);
CREATE TABLE IF NOT EXISTS facts(scope TEXT, k TEXT, v TEXT, t REAL, PRIMARY KEY(scope, k));
"""


def conn(path: str = DB_PATH) -> sqlite3.Connection:
    LOGS.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA journal_mode=WAL')
    except sqlite3.DatabaseError:
        pass
    db.executescript(SCHEMA)
    return db


def _run(sql, args=(), fetch=None):
    db = conn()
    try:
        cur = db.execute(sql, args)
        db.commit()
        if fetch == 'one':
            r = cur.fetchone()
            return dict(r) if r else None
        if fetch == 'all':
            return [dict(r) for r in cur.fetchall()]
        return cur.lastrowid
    finally:
        db.close()


# ---- coordinator tasks ---------------------------------------------------
def task_upsert(task_key, kind, assignee, payload):
    now = time.time()
    _run("INSERT OR IGNORE INTO tasks(task_key,kind,assignee,payload,status,attempts,created,updated) "
         "VALUES(?,?,?,?,?,0,?,?)", (task_key, kind, assignee, json.dumps(payload), 'planned', now, now))


def task_get(task_key):
    return _run("SELECT * FROM tasks WHERE task_key=?", (task_key,), 'one')


def task_set(task_key, status, result=None, error=None, bump=False):
    _run("UPDATE tasks SET status=?, updated=?, result=COALESCE(?,result), error=?, attempts=attempts+? "
         "WHERE task_key=?", (status, time.time(), json.dumps(result) if result is not None else None,
                              error, 1 if bump else 0, task_key))


def tasks_open():
    return _run("SELECT * FROM tasks WHERE status NOT IN ('done','skipped') ORDER BY created", (), 'all')


# ---- worker executions -----------------------------------------------------
def exec_get(task_key):
    return _run("SELECT * FROM executions WHERE task_key=?", (task_key,), 'one')


def exec_start(task_key, role):
    now = time.time()
    _run("INSERT OR REPLACE INTO executions(task_key,role,status,started,updated) VALUES(?,?,?,?,?)",
         (task_key, role, 'running', now, now))


def exec_progress(task_key, text):
    _run("UPDATE executions SET progress=?, updated=? WHERE task_key=?", (text[:500], time.time(), task_key))


def exec_finish(task_key, status, result):
    _run("UPDATE executions SET status=?, result=?, updated=? WHERE task_key=?",
         (status, json.dumps(result, default=str), time.time(), task_key))


def exec_mark_interrupted(role):
    """On worker start-up: anything still 'running' died with the previous process."""
    _run("UPDATE executions SET status='interrupted', updated=? WHERE role=? AND status='running'",
         (time.time(), role))


# ---- audit + facts --------------------------------------------------------
def action_log(pilot, task_key, tool, action, args, ok, excerpt):
    return _run("INSERT INTO actions(t,pilot,task_key,tool,action,args,ok,excerpt) VALUES(?,?,?,?,?,?,?,?)",
                (time.time(), pilot, task_key, tool, action, json.dumps(args, default=str), 1 if ok else 0,
                 (excerpt or '')[:300]))


def spent_total(pilot):
    """Credits we committed to buy orders (sum recorded by roles via fact_add)."""
    r = fact_get(pilot, 'spent_credits')
    return int(r) if r else 0


def fact_set(scope, k, v):
    _run("INSERT OR REPLACE INTO facts(scope,k,v,t) VALUES(?,?,?,?)", (scope, k, json.dumps(v, default=str), time.time()))


def fact_get(scope, k, default=None):
    r = _run("SELECT v FROM facts WHERE scope=? AND k=?", (scope, k), 'one')
    return json.loads(r['v']) if r else default


def fact_add(scope, k, delta):
    cur = fact_get(scope, k, 0) or 0
    fact_set(scope, k, cur + delta)
    return cur + delta
