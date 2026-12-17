# LLM usage summary

Provider: Groq, model `openai/gpt-oss-20b`. Key kept in Windows Credential Manager, never in files.

* Requests: **6** (cap 300), input tokens 1435, output tokens 758, total **2193** (cap 250,000)
* Rate limit enforced in code: 2 requests per 60 s (`scripts/budget.py`)
* Status of calls: ok

| # | UTC time | input | output | status |
|---|---|---|---|---|
| 1 | 2026-11-20 07:23:44 | 254 | 184 | ok |
| 2 | 2026-11-20 07:26:33 | 200 | 59 | ok |
| 3 | 2026-11-20 07:28:00 | 254 | 187 | ok |
| 4 | 2026-11-20 07:30:10 | 284 | 123 | ok |
| 5 | 2026-11-20 08:15:49 | 159 | 51 | ok |
| 6 | 2026-11-20 08:16:00 | 284 | 154 | ok |

## What the LLM decided (advisory only; code validates every answer and has a deterministic fallback)

* 2026-11-20T07:23:45 `coordinator` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"missions\": [{\"id\": \"iron_supply_run\", \"reward\": 1500, \"difficulty\": 1, \"objectives\": [\"Mine 30 units of Iron Ore\"]}, {\"id\": \"copper_requisition\", \"reward\": 1800, \"difficulty\": 1, \"objectives\": [\"Mine 25 units of Copper Ore\"]}, {\"id\": \"first_cargo\", \"reward\": 1
* 2026-11-20T07:26:34 `coordinator` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"mining_missing\": [\"copper_requisition\", \"first_cargo\", \"iron_supply_run\"], \"trading_missing\": [\"market_participation_buying\", \"market_participation_selling\"], \"round\": 1, \"mining_error\": \"StepFailed: travel to commerce_fields failed: MCPError: Server returned an error resp
* 2026-11-20T07:28:01 `coordinator` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"missions\": [{\"id\": \"iron_supply_run\", \"reward\": 1500, \"difficulty\": 1, \"objectives\": [\"Mine 30 units of Iron Ore\"]}, {\"id\": \"copper_requisition\", \"reward\": 1800, \"difficulty\": 1, \"objectives\": [\"Mine 25 units of Copper Ore\"]}, {\"id\": \"first_cargo\", \"reward\": 1
* 2026-11-20T07:30:11 `trading` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"quantity\": 10, \"candidates\": [{\"item_id\": \"liquid_nitrogen\", \"name\": \"Liquid Nitrogen\", \"buy_price\": 10, \"sell_price\": 3, \"est_cost\": 100, \"est_loss\": 70, \"supply\": 13184, \"demand\": 3820}, {\"item_id\": \"nitrogen_ice\", \"name\": \"Nitrogen Ice\", \"buy_price\": 12, 
* 2026-11-20T08:15:50 `coordinator` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"mining_missing\": [], \"trading_missing\": [\"market_participation_buying\", \"market_participation_selling\"], \"round\": 1, \"mining_error\": null, \"trading_error\": null}", "response": "{\"decision\":\"retry\",\"reason\":\"Trading tasks missing but no errors; retry to complete missing t
* 2026-11-20T08:16:01 `trading` - {"model": "openai/gpt-oss-20b", "tokens_in": "[REDACTED]", "tokens_out": "[REDACTED]", "prompt_excerpt": "{\"quantity\": 10, \"candidates\": [{\"item_id\": \"liquid_nitrogen\", \"name\": \"Liquid Nitrogen\", \"buy_price\": 10, \"sell_price\": 3, \"est_cost\": 100, \"est_loss\": 70, \"supply\": 13174, \"demand\": 3572}, {\"item_id\": \"nitrogen_ice\", \"name\": \"Nitrogen Ice\", \"buy_price\": 12, 

Everything with side effects (game actions, spending caps, allowed tools) is enforced by code, not by the model.
