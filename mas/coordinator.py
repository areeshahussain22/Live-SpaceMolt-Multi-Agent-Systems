"""Coordinator agent: observe -> scout -> plan (LLM + validation) -> delegate over A2A -> verify -> recover.

    python -m mas.coordinator            # resumes the current run (finished tasks are not repeated)
    python -m mas.coordinator --new      # start a fresh run id

State lives in SQLite (tasks/facts), so killing and restarting the coordinator never repeats work: a task
that is 'done' is loaded from memory, a task that was in flight is re-sent with the SAME task_key and the
worker either replays its stored result or resumes from game state.
"""
import asyncio
import json
import sys
import time
import uuid

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.helpers.proto_helpers import new_text_message
from a2a.types.a2a_pb2 import Role, SendMessageRequest, TaskState

from . import db
from .config import LOGS, MAX_MINING_DIFFICULTY, PILOTS, PORTS
from .llm import ask_json, budget_state
from .log import event, say, setup_console

ROLE = 'coordinator'
MAX_ATTEMPTS = 3
FINAL_OK = {TaskState.TASK_STATE_COMPLETED}
FINAL_BAD = {TaskState.TASK_STATE_FAILED, TaskState.TASK_STATE_CANCELED, TaskState.TASK_STATE_REJECTED}


def _run_id(new: bool) -> str:
    rid = db.fact_get('coordinator', 'run_id')
    if new or not rid:
        rid = time.strftime('r%m%d%H%M%S')
        db.fact_set('coordinator', 'run_id', rid)
    return rid


# ------------------------------------------------------------------------------- A2A client
async def _stream(role: str, key: str, kind: str, params: dict) -> dict:
    url = f'http://127.0.0.1:{PORTS[role]}'
    http = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10))
    try:
        client = await ClientFactory(ClientConfig(streaming=True, httpx_client=http)).create_from_url(url)
        msg = new_text_message(json.dumps({'task_key': key, 'kind': kind, 'params': params}),
                               role=Role.ROLE_USER)
        result, state, last_text = None, None, ''
        async for ev in client.send_message(SendMessageRequest(message=msg)):
            which = ev.WhichOneof('payload') if hasattr(ev, 'WhichOneof') else None
            su = ev.status_update if ev.HasField('status_update') else None
            au = ev.artifact_update if ev.HasField('artifact_update') else None
            tk = ev.task if ev.HasField('task') else None
            if su is not None:
                state = su.status.state
                parts = su.status.message.parts if su.status.HasField('message') else []
                text = ' '.join(p.text for p in parts if p.text)
                if text and text != last_text:
                    last_text = text
                    say(ROLE, f'  <- {role}: {text}')
            if au is not None:
                for p in au.artifact.parts:
                    if p.text:
                        try:
                            result = json.loads(p.text)
                        except ValueError:
                            pass
            if tk is not None:
                state = tk.status.state
                for art in tk.artifacts:
                    for p in art.parts:
                        if p.text and result is None:
                            try:
                                result = json.loads(p.text)
                            except ValueError:
                                pass
                if tk.status.HasField('message') and not result:
                    last_text = ' '.join(p.text for p in tk.status.message.parts if p.text) or last_text
        return {'state': state, 'result': result, 'text': last_text}
    finally:
        await http.aclose()


async def delegate(role: str, key: str, kind: str, params: dict, attempts: int = MAX_ATTEMPTS) -> dict:
    """Send one task, surviving worker outages. Returns the worker's result dict (possibly ok=False)."""
    t = db.task_get(key)
    if t and t['status'] == 'done' and t['result']:
        say(ROLE, f'{key}: already done in memory -> skipped')
        return json.loads(t['result'])
    db.task_upsert(key, kind, role, params)
    last = {'ok': False, 'error': 'not started'}
    for n in range(1, attempts + 1):
        db.task_set(key, 'delegated', bump=True)
        event('delegate', agent=ROLE, task_id=key, to=role, kind=kind, attempt=n)
        say(ROLE, f'delegating {kind} to {role} agent (task {key}, attempt {n})')
        try:
            r = await _stream(role, key, kind, params)
        except Exception as e:                       # worker down / stream broke -> wait and re-send same key
            last = {'ok': False, 'error': f'{type(e).__name__}: {str(e)[:160]}'}
            say(ROLE, f'{role} unreachable or stream broke ({last["error"]}); retrying in 8s with the same key')
            await asyncio.sleep(8)
            continue
        res = r['result'] or {'ok': False, 'error': r['text'] or 'no result'}
        if r['state'] in FINAL_OK and res.get('ok', True):
            db.task_set(key, 'done', result=res)
            return res
        last = res
        db.task_set(key, 'failed', result=res, error=str(res.get('error') or r['text'])[:300])
        if 'REJECTED by safety' in (r['text'] or '') or 'forbidden' in str(res.get('error', '')):
            break                                    # policy rejection is never retried
        if n < attempts:
            await asyncio.sleep(5)
    return last


# ------------------------------------------------------------------------------- planning
def _candidates(board: list, completed_txt: str, active_txt: str) -> list:
    out = []
    for m in board:
        if m['category'] != 'mining' or m['difficulty'] > MAX_MINING_DIFFICULTY:
            continue
        if m['id'] in (completed_txt or ''):
            continue
        out.append(m)
    return out


async def plan_mining(board_obs: dict, scout: dict, rid: str) -> list:
    from .parse import objective_targets
    cands = _candidates(board_obs.get('missions', []), board_obs.get('completed_missions', ''), '')
    ores = set(scout.get('ores') or [])
    feasible = []
    for m in cands:
        need = {ore for _, ore in objective_targets(m)['mine']}
        if not need:
            continue                                  # only pure "mine N ore" missions
        if ores and not need <= ores:
            continue
        feasible.append(m)
    if not feasible:
        return []
    brief = [{'id': m['id'], 'reward': m['reward_credits'], 'difficulty': m['difficulty'],
              'objectives': m['objectives']} for m in feasible]
    system = ('You are the planner of a SpaceMolt mining agent with a Prospect ship (cargo 110, mining laser). '
              'Pick the mining missions to run in ONE trip, maximising reward per mined unit while keeping total '
              'mined units under about 90. Reply ONLY with JSON {"mission_ids":["..."],"reason":"..."} using ids '
              'from the list.')
    data = await ask_json(ROLE, f'{rid}-plan-mining', system, json.dumps({'missions': brief}), 500)
    ids = [i for i in (data or {}).get('mission_ids', []) if i in {m['id'] for m in feasible}]
    reason = ((data or {}).get('reason') or '')[:200]
    by = 'llm'
    if not ids:                                       # deterministic fallback
        by = 'fallback'
        ranked = sorted(feasible, key=lambda m: -m['reward_credits'] / max(1, sum(n for n, _ in objective_targets(m)['mine'])))
        ids, total = [], 0
        for m in ranked:
            n = sum(n for n, _ in objective_targets(m)['mine'])
            if total + n <= 90:
                ids.append(m['id'])
                total += n
    ids = ids[:5]
    event('plan.mining', agent=ROLE, task_id=rid, mission_ids=ids, by=by, reason=reason)
    say(ROLE, f'mining plan ({by}): {ids}  {reason}')
    return ids


# ------------------------------------------------------------------------------- main flow
async def verify(role: str, rid: str, tag: str, expect: list) -> dict:
    obs = await delegate(role, f'{rid}-verify-{tag}-{role}', 'observe', {}, attempts=2)
    txt = obs.get('completed_missions', '') if obs else ''
    confirmed = [m for m in expect if m in txt]
    return {'credits': (obs.get('status') or {}).get('credits'), 'confirmed': confirmed,
            'missing': [m for m in expect if m not in confirmed], 'raw': txt[:300]}


async def main(new: bool = False):
    setup_console()
    rid = _run_id(new)
    say(ROLE, f'=== run {rid} === budget: {budget_state()}')
    report = {'run': rid, 'started': time.strftime('%Y-%m-%d %H:%M:%S')}

    # 1. observe both pilots (parallel)
    obs_m, obs_t = await asyncio.gather(delegate('mining', f'{rid}-observe-mining', 'observe', {}),
                                        delegate('trading', f'{rid}-observe-trading', 'observe', {}))
    if not obs_m.get('ok') or not obs_t.get('ok'):
        say(ROLE, f'cannot observe pilots: {obs_m.get("error")} / {obs_t.get("error")}')
        return 2
    report['start'] = {'mining': obs_m['status']['credits'], 'trading': obs_t['status']['credits']}
    say(ROLE, f"pilots: miner {obs_m['status']['credits']}cr, trader {obs_t['status']['credits']}cr")

    # 2. scout the belt, plan (LLM with validation), delegate both jobs in parallel
    scout = await delegate('mining', f'{rid}-scout', 'scout', {})
    say(ROLE, f"belt ores: {scout.get('ores')}")
    mining_ids = db.fact_get('coordinator', f'{rid}-mining-plan')       # reuse the stored plan after a restart
    if mining_ids is None:
        mining_ids = await plan_mining(obs_m, scout, rid)
        db.fact_set('coordinator', f'{rid}-mining-plan', mining_ids)
    else:
        say(ROLE, f'reusing stored mining plan {mining_ids}')
    done_txt = obs_t.get('completed_missions', '')
    trading_ids = [m for m in ('market_participation_buying', 'market_participation_selling')
                   if m not in done_txt]
    report['plan'] = {'mining': mining_ids, 'trading': trading_ids}

    jobs = []
    if mining_ids:
        jobs.append(delegate('mining', f'{rid}-mine', 'mine_missions',
                             {'mission_ids': mining_ids, 'missions': obs_m['missions']}))
    else:
        jobs.append(asyncio.sleep(0, result={'ok': True, 'skipped': 'nothing to mine'}))
    if trading_ids:
        jobs.append(delegate('trading', f'{rid}-trade', 'market_missions',
                             {'mission_ids': trading_ids, 'quantity': 10}))
    else:
        jobs.append(asyncio.sleep(0, result={'ok': True, 'skipped': 'nothing to trade'}))
    res_m, res_t = await asyncio.gather(*jobs)
    report['mining_result'], report['trading_result'] = res_m, res_t

    # 3. verify independently: fresh observation from the game, not the worker's word
    vm = await verify('mining', rid, 'a', mining_ids)
    vt = await verify('trading', rid, 'a', trading_ids)
    report['verified'] = {'mining': vm, 'trading': vt}
    say(ROLE, f"verified: miner {vm['credits']}cr, missing {vm['missing']}; trader {vt['credits']}cr, missing {vt['missing']}")

    # 4. recovery rounds for anything still missing (bounded)
    for rnd in (1, 2):
        if not vm['missing'] and not vt['missing']:
            break
        system = ('You are the coordinator of a 2-agent SpaceMolt team. Some missions are not confirmed complete. '
                  'Reply ONLY with JSON {"decision":"retry"|"give_up","reason":"..."}.')
        d = await ask_json(ROLE, f'{rid}-recover-{rnd}', system, json.dumps(
            {'mining_missing': vm['missing'], 'trading_missing': vt['missing'], 'round': rnd,
             'mining_error': res_m.get('error'), 'trading_error': res_t.get('error')})[:1200], 300)
        decision = (d or {}).get('decision') or 'retry'
        say(ROLE, f'recovery round {rnd}: {decision} {((d or {}).get("reason") or "")[:120]}')
        if decision != 'retry':
            break
        if vm['missing']:
            await delegate('mining', f'{rid}-mine-r{rnd}', 'mine_missions',
                           {'mission_ids': vm['missing'], 'missions': obs_m['missions']})
            vm = await verify('mining', rid, f'r{rnd}', mining_ids)
        if vt['missing']:
            await delegate('trading', f'{rid}-trade-r{rnd}', 'market_missions',
                           {'mission_ids': vt['missing'], 'quantity': 10})
            vt = await verify('trading', rid, f'r{rnd}', trading_ids)
        report['verified'] = {'mining': vm, 'trading': vt}

    report['finished'] = time.strftime('%Y-%m-%d %H:%M:%S')
    report['all_confirmed'] = not vm['missing'] and not vt['missing']
    report['budget'] = budget_state()
    LOGS.mkdir(exist_ok=True)
    (LOGS / f'run_report_{rid}.json').write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    say(ROLE, f"=== done: all_confirmed={report['all_confirmed']} credits miner {vm['credits']} trader {vt['credits']} ===")
    return 0 if report['all_confirmed'] else 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main('--new' in sys.argv)))
