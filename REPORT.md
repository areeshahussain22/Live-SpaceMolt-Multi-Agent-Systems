# Autonomous Enterprise Championship - Group 24 report

> AI assistance (Claude) was used to write the code; both members can explain it.

## 1. Result of the first live run (20 Nov 2026, ~1 h 20 min wall clock, 6 LLM requests / 2,193 tokens)
| pilot | role | credits | public stats |
|---|---|---|---|
| AI26-G24-A | mining | 250 -> 4,590 | earned 4,340, mined 119, distance 29 AU |
| AI26-G24-B | trading | 250 -> 2,110 | earned 2,060, spent 200, trades 4 |

Unofficial score preview (`scripts/platform_score.py`, sum of both pilots): earned 8/8, ore 4/4, sale 4/4,
systems 3/3, spending 3/3, travel 3/3 = **25/25** (TA makes the final call at the live demo).
Missions completed: First Cargo, Copper Requisition, Iron Supply Run (miner); Market Participation Buying/Selling (trader).

## 2. Architecture
Coordinator + mining worker + trading worker, each its own process, talking A2A (JSON-RPC over HTTP, SSE streaming
for progress, a JSON artifact for the result). Workers own the MCP sessions and credentials. See README_MAS.md.

## 3. Techniques used (and where)
| technique | where |
|---|---|
| Orchestration / delegation over A2A | `mas/coordinator.py`, `mas/worker.py` |
| LLM planning with validation + deterministic fallback | `plan_mining` (coordinator), item choice + recovery (roles) |
| Idempotency keys, replay of finished tasks | `worker.py` (`task_key`), `db.py` (`executions`) |
| Observation-driven resume, step markers | `roles.py` (`bought` / `sold` facts, game re-read before each step) |
| Guardrails enforced in code | `config.py` + `game.py` allow-list, quantity/spend/difficulty caps |
| Verification by independent observation | `coordinator.verify` |
| Fault handling | session rebuild on `-32603`, tick pacing, retries, recovery rounds |
| Budget control | `llm.py` + `scripts/budget.py` (300 req / 250k tokens / 2 per minute) |
| Audit trail | `logs/events.jsonl`, SQLite `actions`, scrubbed by `scripts/evidence.py` |

## 4. Problems met in the real game and how they were solved (good defense material)
1. **Bare `-32603` errors.** The server answers some calls (often right after a mutation, or at session start) with a
   generic error. Fix: pacing of mutations (~10 s tick), rebuild the MCP session and retry, retry on session open.
2. **Mission ids.** `accept_mission` uses the template id, but `complete_mission` needs the *instance id* from
   `get_active_missions`. Found by a read-only probe after `mission_not_found`.
3. **Mining reality.** 1 unit per cycle, random deposit, junk ore (trade crystal) fills the 110-unit hold and nobody buys
   it. Fix: track progress from `get_active_missions`, `jettison` only unneeded cargo at the belt (a narrow, whitelisted
   action).
4. **Restart safety bug found by testing.** A recovery round for an already-completed trading task re-bought and re-sold
   10 units (cost 70 credits). Fixed: handlers now do nothing when their missions are already completed.
5. Windows details: `set VAR=1 && cmd` leaves a trailing space (`PYTHONUTF8` rejected); fixed by setting it before `start`.

## 5. Limitations / honest notes
* The baseline comparison (section 7) is run in the offline simulator, not on the live game, because the live missions are one-time and both pilots have already completed them.
* The first start accidentally used the offline simulator because earlier fake workers still held the ports. No real
  game action came from it; its logs were moved to `logs/_fake_run_quarantine/` and are not evidence.
* The mining worker re-planned once with the LLM after a restart (plan is now stored, so restarts reuse it).
* `get_active_missions` also failed with -32603 a few times before the session-rebuild fix.

## 6. Questions to prepare for the defense
* Why is the coordinator not allowed to call the game? (credential isolation, one trust boundary per pilot)
* What happens if the worker dies between `buy` and `sell`? (step markers + cargo inference + replay; fault-injection test)
* What does the LLM decide and what does code enforce? (advisory vs. hard limits)
* Why `task_key` and what is replayed? (idempotency; stored result, zero game actions)
* How do you know a mission is really complete? (game reply + credit delta + fresh observation)

## 7. Single-agent baseline vs the multi-agent system (offline simulator, same conditions)
Baseline = `mas/baseline.py`: one process, no coordinator, no A2A, no memory, no verification, no step markers; if it
crashes the "operator" just restarts the script (max 3 tries). Same simulator, same game rules (1 ore per cycle,
110-unit hold that fills with junk ore, tick pacing), no LLM in either run.

| scenario | single agent | multi-agent (this project) |
|---|---|---|
| A. normal run; hold fills with ore the missions do not need (what happened live) | **fails**: "cargo full" 3 times, never reaches trading. 0 of 5 missions, 0 credits earned | all 5 missions, miner 250 -> 4,550, trader 250 -> 2,180 |
| B. crash between `buy` and `sell` | restart **buys again**: 20 units bought, 10 stranded, trader ends at 2,080 | restart resumes: 1 buy, 1 sell, trader ends at 2,180 |
| C. restart after success | repeats the work (no memory) | replays stored results, 0 game actions |

What the numbers show: the gains come from (1) the specialised worker that can free the hold (jettison) and keep
going, (2) idempotent task keys and step markers, (3) independent verification. The multi-agent version is not faster
here (mining dominates the time); its advantage is robustness and safe recovery, not speed. Limits of this evidence:
simulated, one run per scenario, and the baseline was written by us, so a stronger single-agent design (adding the same
jettison + markers) would close most of the gap; the point is where that logic lives (worker roles + durable memory).

Reproduce: double-click `run_baseline.cmd` (results in `logs_fake_baseline\result.txt`) and `run_fake.cmd`.
