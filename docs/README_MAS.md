# SpaceMolt Multi-Agent System (Group 24)

Three cooperating agents play SpaceMolt through **MCP v2** and talk to each other over **A2A**.

```
                +--------------------------------------+
                |   COORDINATOR (python -m mas.coordinator)
                |   observe -> scout -> plan (Groq LLM + validation)
                |   -> delegate -> verify -> recover
                +------------------+-------------------+
              A2A (JSON-RPC + SSE streaming, task_key = idempotency key)
          +-----------------------+------------------------+
          v                                                v
 MINING AGENT  :9999                               TRADING AGENT :9998
 pilot AI26-G24-A                                  pilot AI26-G24-B
 observe | scout | mine_missions                   observe | market_missions
          \                                                /
           +----------- MCP v2 (one session per task) ----+
                              SpaceMolt game
 shared memory: SQLite (tasks, executions, actions, facts)   audit: logs/events.jsonl
```

## Start / stop (Windows, double-click in File Explorer)
| file | purpose |
|---|---|
| `run_fake.cmd` | offline rehearsal against a simulator (no game, no LLM budget) |
| `run_all.cmd` | live run: starts both workers + coordinator, logs the assessed-session start/stop |
| `stop_workers.cmd` | kills the agent processes (safe to run any time; the run resumes from SQLite) |

Command-line equivalent (inside the activated venv):
```
python -m mas.worker mining
python -m mas.worker trading
python -m mas.coordinator          # resumes the current run   (--new = fresh run id)
```

## Why it is built this way (design decisions to defend)
* **Coordinator never touches the game.** Only workers hold pilot credentials (Windows Credential Manager).
* **LLM advises, code enforces.** Groq (`openai/gpt-oss-20b`, low reasoning effort) picks missions / the trade item /
  recovery decisions; every answer is validated against a whitelist built from live game data, and each
  decision has a deterministic fallback. Budget is capped by `scripts/budget.py` (300 req, 250k tokens, 2/min).
* **Hard safety limits live in `mas/config.py` and are enforced in `mas/game.py`**: action allow-list, max 12 units per
  order, max 800 credits spent per pilot, difficulty <= 3 missions only, only the two market-participation trade missions.
* **Idempotent, restartable.** Every delegated task has a `task_key`. A finished key replays its stored result with no
  game actions; an unfinished key is re-run by an *observation-driven* handler that first re-reads the game state.
  Step markers (`bought`, `sold`) in SQLite prevent double buys/sells after a crash (tested by fault injection).
* **Verify, don't trust.** After workers report success the coordinator makes a fresh observation of each pilot.
* **Honest to the game.** Success is only reported when the game confirms it (credit delta, `complete_mission` reply).

## Game facts discovered while building (useful in the defense)
* `complete_mission` needs the per-mission **instance id** shown by `get_active_missions`, not the template name.
* The MCP session can start answering `-32603` after some mutations; rebuilding the session (re-login) fixes it.
* One mutation per ~10 s tick; mining yields ~1 unit/cycle from random deposits (4 ores + trade crystal).

## Tests
`run_fake.cmd` runs the whole pipeline offline. Fault injection (`MAS_FAKE_FAIL_ON=mine|sell`) proves recovery and
that no purchase is repeated; re-running the coordinator replays finished work without game actions.
