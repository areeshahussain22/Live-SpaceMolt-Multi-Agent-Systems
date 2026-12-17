# SpaceMolt Multi-Agent System - Group 24 (FAST-NUCES Islamabad, Agentic AI)

Coordinator + mining agent + trading agent. Gameplay goes through authenticated **MCP v2**; the agents coordinate over
**A2A**. Pilots: **AI26-G24-A** (mining) and **AI26-G24-B** (trading), both Nebula.

* Public profile A: https://spacemolt.com/player/AI26-G24-A
* Public profile B: https://spacemolt.com/player/AI26-G24-B
* Architecture diagram: `ARCHITECTURE.png` / `ARCHITECTURE.svg`. Report: `REPORT.md`. Extra design notes: `README_MAS.md`.
* **Disclosure:** the code was written with the help of an AI coding assistant (Claude). We are responsible for being
  able to explain and defend all of it.

## 1. Install (Windows, Python 3.11)
```
py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## 2. Configuration and safe key setup
No secret is stored in any file of this ZIP. Pilot passwords and the Groq key live in **Windows Credential Manager**
(service name `spacemolt-course-test`), written through `keyring`.
```
:: pilots (once each; the helper stores the generated password in Credential Manager, never prints it)
python examples\pilot_setup.py register --username AI26-G24-A --empire nebula
python examples\pilot_setup.py register --username AI26-G24-B --empire nebula
:: Groq key (typed into the current shell only, then stored; never written to a file)
set GROQ_API_KEY=<your key>
python -m scripts.store_groq_key
set GROQ_API_KEY=
```
Configuration (non-secret) is in `mas\config.py`: model `openai/gpt-oss-20b`, MCP URL, pilot names, ports 9999/9998,
home base, and the **hard safety limits** (action allow-list, <=12 units per order, <=800 credits spent per pilot,
mining difficulty <=3, only the two market-participation trade missions). `.env.example` shows the same values.

## 3. Run (exact commands)
Double-click in File Explorer, or run from the activated venv:

| goal | double-click | command line equivalent |
|---|---|---|
| offline rehearsal, no game, no LLM | `run_fake.cmd` | set `MAS_FAKE=1`, `MAS_NO_LLM=1`, `MAS_LOGS=logs_fake`, then the three commands below |
| live run | `run_all.cmd` | `python -m scripts.runtime start` then the three commands below, then `python -m scripts.runtime stop` |
| stop agents (safe any time) | `stop_workers.cmd` | - |
| single-agent baseline (offline) | `run_baseline.cmd` | `python -m mas.baseline` with the `MAS_FAKE` variables |
| print both pilots' stats | `run_stats.cmd` | `python scripts\stats.py` |

The three agent commands (three terminals, venv active):
```
python -m mas.worker mining
python -m mas.worker trading
python -m mas.coordinator            :: resumes the current run;  --new starts a fresh run
```
Killing and restarting any process is safe: finished tasks are replayed from SQLite with zero game actions and
interrupted tasks resume from the observed game state (see `REPORT.md`, sections 3-4 and 7).

## 4. Where things are
```
mas\coordinator.py   planning, A2A client, delegation, verification, recovery
mas\worker.py        A2A server (one process per role), idempotent task execution
mas\roles.py         mining and trading logic (observation-driven, step markers)
mas\game.py          MCP client, allow-list guard, pacing, session rebuild, audit logging
mas\llm.py           Groq calls with budget ledger, JSON extraction, fallbacks
mas\db.py            SQLite memory (tasks, executions, actions, facts)
mas\parse.py         parsers for game text (status, missions, market, cargo, active missions)
mas\fakegame.py      offline simulator used only for tests;  mas\baseline.py single-agent baseline
scripts\             starter helpers (budget, runtime ledger, evidence, platform_score) + our read-only probes
logs\sanitized\      sanitized live event log, LLM usage summary, run report, runtime ledger summary
```

## 5. Results of the live run (20 Nov 2026)
Both pilots completed their missions: miner 250 -> 4,590 credits, trader 250 -> 2,110 credits (details and the
comparison with a single-agent baseline in `REPORT.md`). The public profile counters are fed by the platform's bulk
data, which can lag the live game; the live numbers can be shown with `run_stats.cmd`.
