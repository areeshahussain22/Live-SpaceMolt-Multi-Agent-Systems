# Public pilot profiles (assignment section 7, item 6)

* Pilot A (mining): https://spacemolt.com/player/AI26-G24-A
* Pilot B (trading): https://spacemolt.com/player/AI26-G24-B

## Live stats read from the game API (`logs/sanitized/stats_live.txt`, 20 Nov 2026)
* A: 4,590 cr, earned 4,340, mined 119 ore, trades 1, distance 29 AU
* B: 2,110 cr, earned 2,060, spent 200, trades 4
* Unofficial preview (`scripts/platform_score.py`, sum of both pilots): 25/25

## Exchange-sale evidence
* Pilot B bought 10 liquid_nitrogen (100 cr) and sold them on the exchange (30 cr) - see `mission.result` and
  `mcp.call` events for `sell` in `logs/sanitized/events.sanitized.jsonl`, and `trading_result` in `run_report.json`.
  The mission "Market Participation: Selling" was completed (+1,000 cr).

## Caveat
The public profile pages are fed by a nightly bulk rebuild and can lag the live game, so counters may show lower
numbers for several hours after play. If that happens at the demo, `run_stats.cmd` prints the live API numbers.
