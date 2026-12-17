"""Console + file logging and structured JSONL events (secrets scrubbed by scripts.evidence)."""
import sys
import time
from .config import LOGS
from scripts.evidence import record


def setup_console():
    """Windows consoles are not UTF-8 by default; game text contains non-ASCII names."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


def say(role: str, msg: str):
    line = f"{time.strftime('%H:%M:%S')} [{role}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with (LOGS / f'{role}.log').open('a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def event(name: str, *, agent: str, task_id=None, **data):
    return record(name, agent=agent, task_id=task_id, data=data, path=str(LOGS / 'events.jsonl'))
