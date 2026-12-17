"""Domain logic of the two worker agents (mining, trading).

Design rule: every step is OBSERVATION-DRIVEN. Before acting, the agent re-reads game state
(status, active/completed missions), and after acting it confirms the effect from the game
(credits delta, mission lists). Therefore a handler can be re-run after a crash/timeout without
repeating completed work, and a reported success is always game-confirmed.
"""
import json

from . import db
from .config import (BELT_POI, HOME_POI, MAX_MINE_CYCLES, MAX_MINING_DIFFICULTY, MAX_SPEND_PER_PILOT,
                     MAX_TRADE_COST, MAX_TRADE_UNITS, ALLOWED_TRADING_MISSIONS, MISSION_TITLES)
from .game import Forbidden
from .llm import ask_json
from .log import event
from .parse import (cargo_rows, objective_targets, parse_active, parse_cargo, parse_market, parse_missions,
                    poi_resources, trade_candidates)


class StepFailed(Exception):
    pass


class Ctx:
    def __init__(self, game, pilot, role, task_key, progress):
        self.game, self.pilot, self.role, self.task_key, self._progress = game, pilot, role, task_key, progress

    async def status(self) -> dict:
        r = await self.game.act('get_status')
        from .parse import parse_status
        st = parse_status(r.text)
        if st['credits'] is None:
            raise StepFailed('could not read status: ' + r.text[:150])
        return st

    async def note(self, msg: str):
        from .log import say
        say(self.role, msg)
        try:
            await self._progress(msg)
        except Exception:
            pass


# ----------------------------------------------------------------------------- navigation helpers
async def dock_home(ctx: Ctx) -> dict:
    st = await ctx.status()
    if st['docked_at']:
        return st
    r = await ctx.game.act('travel', id=HOME_POI, timeout=240)
    if r.failed and 'already' not in r.text.lower():
        raise StepFailed('travel home failed: ' + r.text[:150])
    r = await ctx.game.act('dock')
    st = await ctx.status()
    if not st['docked_at']:
        raise StepFailed('could not dock at home station: ' + r.text[:150])
    return st


async def leave_for(ctx: Ctx, poi: str) -> dict:
    st = await ctx.status()
    if st['fuel'] is not None and st['fuel'] < 15:
        raise StepFailed(f"fuel too low to travel ({st['fuel']})")
    if st['docked_at']:
        r = await ctx.game.act('undock')
        if r.failed:
            raise StepFailed('undock failed: ' + r.text[:150])
    r = await ctx.game.act('travel', id=poi, timeout=240)
    if r.failed and 'already' not in r.text.lower():
        raise StepFailed(f'travel to {poi} failed: ' + r.text[:150])
    return await ctx.status()


# ----------------------------------------------------------------------------- missions
async def ensure_accepted(ctx: Ctx, mid: str):
    """Returns True (active), 'completed' (already done) or False (could not accept).
    NOTE: the game's get_active_missions currently fails server-side (-32603) once a mission is active, so the
    accept call itself is the source of truth: 'already have an active instance' means active."""
    done = await ctx.game.act('completed_missions')
    if done.failed:
        raise StepFailed('completed_missions failed: ' + done.text[:120])
    if mid in done.text:
        return 'completed'
    r = await ctx.game.act('accept_mission', id=mid)
    low = r.text.lower()
    if not r.failed:
        return True
    if 'already have an active' in low:
        return True
    if 'complete' in low and 'already' in low:
        return 'completed'
    await ctx.note(f'accept {mid} refused: {r.text[:140]}')
    return False


async def get_active(ctx: Ctx):
    """Active missions with their INSTANCE ids (complete_mission needs those, not the template id)."""
    r = await ctx.game.act('get_active_missions')
    if r.failed:
        return None
    return parse_active(r.text)


def _norm(t: str) -> str:
    return ' '.join((t or '').lower().split())


async def find_instance(ctx: Ctx, title: str):
    act = await get_active(ctx)
    for a in act or []:
        if _norm(a['title']) == _norm(title):
            return a
    return None


async def complete_mission(ctx: Ctx, mid: str, title: str = '') -> dict:
    title = title or MISSION_TITLES.get(mid, mid)
    inst = await find_instance(ctx, title)
    use_id = inst['instance'] if inst else mid
    before = (await ctx.status())['credits']
    r = await ctx.game.act('complete_mission', id=use_id)
    after = (await ctx.status())['credits']
    delta = after - before
    done = (not r.failed) and delta > 0
    if not done and not r.failed:
        done = True                                           # accepted by the game even if reward is items only
    event('mission.result', agent=ctx.role, task_id=ctx.task_key, mission=mid, instance=use_id, completed=done,
          credits_delta=delta, server=r.text[:200])
    return {'completed': done, 'credits_delta': delta, 'server': r.text[:240], 'instance': use_id,
            'objectives_done': bool(inst and inst['done'])}


async def recover_decision(ctx: Ctx, situation: dict) -> str:
    system = ('You are the recovery planner of a SpaceMolt mining agent. A mining round ended without finishing '
              'its missions. Reply ONLY with JSON {"decision":"retry"|"abort","reason":"..."}. Prefer retry when '
              'there is clear progress and few rounds were used; abort when mining is blocked.')
    data = await ask_json(ctx.role, ctx.task_key, system, json.dumps(situation)[:1500], 300)
    d = (data or {}).get('decision')
    if d in ('retry', 'abort'):
        return d
    return 'retry' if situation.get('round', 0) < 2 and situation.get('stop') not in ('deposit_too_sparse',) else 'abort'


# ----------------------------------------------------------------------------- shared tasks
async def observe(ctx: Ctx, params: dict) -> dict:
    st = await ctx.status()
    act = await ctx.game.act('get_active_missions', soft=True)      # may fail server-side; informational only
    player = await ctx.game.act('get_player')
    out = {'ok': True, 'pilot': ctx.pilot, 'status': st, 'active_missions': act.text[:700],
           'player_stats': ((player.data or {}).get('player') or {}).get('stats')}
    done = await ctx.game.act('completed_missions')
    if done.failed:
        raise StepFailed('completed_missions failed: ' + done.text[:120])
    out['completed_missions'] = done.text[:600]
    if st['docked_at']:
        board = await ctx.game.act('get_missions')
        if board.failed:
            raise StepFailed('get_missions failed: ' + board.text[:120])
        out['missions'] = parse_missions(board.text)
    return out


# ----------------------------------------------------------------------------- mining agent
async def scout(ctx: Ctx, params: dict) -> dict:
    st = await leave_for(ctx, BELT_POI)
    poi = await ctx.game.act('get_poi')
    return {'ok': not poi.failed, 'location': BELT_POI, 'poi_text': poi.text[:1800],
            'ores': poi_resources(poi.text), 'status': st}


async def cargo_state(ctx: Ctx, ores: list) -> dict:
    c = await ctx.game.act('get_cargo')
    st = await ctx.status()
    return {'have': parse_cargo(c.text, ores), 'used': st['cargo_used'] or 0, 'cap': st['cargo_cap'] or 110,
            'raw': c.text, 'ok': not c.failed}


async def sell_surplus(ctx: Ctx, keep: dict, raw_cargo: str, max_orders: int = 6) -> int:
    """Free hold space by selling ore that no active mission needs (<=12 units per order, market price)."""
    from .config import MAX_TRADE_UNITS
    sold = 0
    have = {i: n for i, n in cargo_rows(raw_cargo).items() if i not in keep}
    ids = list(have)
    orders = 0
    for iid in ids:
        left = have.get(iid, 0)
        while left > 0 and orders < max_orders:
            q = min(MAX_TRADE_UNITS, left)
            r = await ctx.game.act('sell', id=iid, quantity=q)
            orders += 1
            if r.failed:
                break
            left -= q
            sold += q
    if sold:
        await ctx.note(f'sold {sold} surplus ore units to free the hold')
    return sold


async def jettison_junk(ctx: Ctx, keep: dict, raw_cargo: str) -> int:
    """At the belt (undocked): dump hold contents that no active mission needs (the market has no buyers for them)."""
    dumped = 0
    for iid, n in cargo_rows(raw_cargo).items():
        if iid in keep or n <= 0:
            continue
        r = await ctx.game.act('jettison', id=iid, quantity=n)
        if not r.failed:
            dumped += n
    if dumped:
        await ctx.note(f'jettisoned {dumped} unneeded units to free the hold')
    return dumped


async def mine_loop(ctx: Ctx, mids: list, targets: dict, titles: dict) -> dict:
    cycles, errors, sparse = 0, 0, 0
    ores = list(targets)
    stop, last_note = 'max_cycles', ''
    while cycles < MAX_MINE_CYCLES:
        r = await ctx.game.act('mine', timeout=90)
        cycles += 1
        if r.failed:
            low = r.text.lower()
            errors += 1
            if 'sparse' in low:
                sparse += 1                      # each cycle is a random deposit draw: just try again
                if sparse >= 12:
                    stop = 'deposit_too_sparse'
                    break
                errors -= 1
                continue
            if 'full' in low and 'cargo' in low:
                cs = await cargo_state(ctx, ores)
                if await jettison_junk(ctx, targets, cs['raw']):
                    errors -= 1
                    continue
                stop = 'cargo_full'
                break
            if errors >= 5:
                stop = 'errors: ' + r.text[:100]
                break
            continue
        errors = 0
        if cycles == 1 or cycles % 3 == 0:
            cs = await cargo_state(ctx, ores)
            act = await get_active(ctx)
            prog = ''
            mission_done = None
            if act is not None:
                mine_act = [a for a in act if any(_norm(a['title']) == _norm(titles[m]) for m in mids)]
                if mine_act:
                    prog = ' | missions: ' + ', '.join(
                        f"{a['title'][:18]} {'/'.join(f'{o[0]}/{o[1]}' for o in a['objs'])}" for a in mine_act)
                    mission_done = all(a['done'] for a in mine_act) and len(mine_act) == len(mids)
            msg = f"mine cycle {cycles}: cargo {cs['used']}/{cs['cap']}; " + ', '.join(
                f"{o} {cs['have'].get(o, 0)}" for o in ores) + prog
            if msg != last_note:
                await ctx.note(msg)
                last_note = msg
            if mission_done:
                stop = 'objectives_done'
                break
            if mission_done is None and cs['ok'] and all(cs['have'].get(o, 0) >= n for o, n in targets.items()):
                stop = 'objectives_done'
                break
            if cs['used'] >= cs['cap'] - 8:
                if not await jettison_junk(ctx, targets, cs['raw']):
                    stop = 'cargo_full'
                    break
            if cs['ok'] and not any(cs['have'].values()) and cs['used'] >= int(sum(targets.values()) * 1.6):
                stop = 'cargo_unparsed'          # cargo format not understood: go and let the game judge
                break
    return {'stop': stop, 'cycles': cycles}


async def mine_missions(ctx: Ctx, params: dict) -> dict:
    mids = list(params.get('mission_ids', []))
    board = {m['id']: m for m in params.get('missions', [])}
    if not mids or len(mids) > 5:
        raise Forbidden('mission_ids must contain 1..5 ids')
    for mid in mids:
        m = board.get(mid)
        if not m or m.get('category') != 'mining' or m.get('difficulty', 9) > MAX_MINING_DIFFICULTY:
            raise Forbidden(f'mission {mid} is not an allowed mining mission')
    start = (await ctx.status())['credits']
    out = {mid: {'accepted': None, 'completed': False} for mid in mids}

    await dock_home(ctx)
    pending = []
    for mid in mids:
        s = await ensure_accepted(ctx, mid)
        out[mid]['accepted'] = s
        if s is True:
            pending.append(mid)
        elif s == 'completed':
            out[mid]['completed'] = True
            out[mid]['already_completed'] = True
    await ctx.note(f'accepted {pending}; already completed {[m for m in mids if out[m].get("already_completed")]}')

    rounds = 0
    last_stop = None
    while pending and rounds < 3:
        targets = {}
        for mid in pending:
            for n, ore in objective_targets(board[mid])['mine']:
                targets[ore] = max(targets.get(ore, 0), n)
        cs0 = await cargo_state(ctx, list(targets))
        targets_left = {o: n for o, n in targets.items()}       # cargo already counts toward the objective
        await leave_for(ctx, BELT_POI)
        loop = await mine_loop(ctx, pending, targets_left, {m: board[m]['title'] for m in pending})
        last_stop = loop['stop']
        await ctx.note(f"round {rounds + 1}: mining stopped ({loop['stop']}) after {loop['cycles']} cycles")
        await dock_home(ctx)
        cs1 = await cargo_state(ctx, list(targets))
        for mid in list(pending):
            res = await complete_mission(ctx, mid, board[mid]['title'])
            out[mid].update(res)
            if res['completed']:
                pending.remove(mid)
        rounds += 1
        if pending:
            decision = await recover_decision(ctx, {'pending': pending, 'stop': loop['stop'], 'round': rounds,
                                                    'cycles_last_round': loop['cycles']})
            await ctx.note(f'recovery decision: {decision}')
            if decision == 'abort':
                break

    end = await ctx.status()
    ok = all(v['completed'] for v in out.values())
    return {'ok': ok, 'missions': out, 'credits_start': start, 'credits_end': end['credits'],
            'credits_gained': end['credits'] - start, 'cargo_used': end['cargo_used'], 'last_stop': last_stop,
            'rounds': rounds}


# ----------------------------------------------------------------------------- trading agent
async def market_missions(ctx: Ctx, params: dict) -> dict:
    mids = list(params.get('mission_ids', []))
    if not mids or any(m not in ALLOWED_TRADING_MISSIONS for m in mids):
        raise Forbidden(f'only {ALLOWED_TRADING_MISSIONS} are allowed, got {mids}')
    key = ctx.task_key
    buy_id, sell_id = 'market_participation_buying', 'market_participation_selling'
    qty = min(MAX_TRADE_UNITS, int(params.get('quantity', 10)))
    st = await dock_home(ctx)
    start = st['credits']
    out = {m: {'accepted': None, 'completed': False} for m in mids}
    for m in mids:
        s = await ensure_accepted(ctx, m)
        out[m]['accepted'] = s
        if s == 'completed':
            out[m]['completed'] = True
            out[m]['already_completed'] = True

    if all(v['completed'] for v in out.values()):            # nothing left to do: never trade for nothing
        end = await ctx.status()
        return {'ok': True, 'missions': out, 'note': 'all missions already completed', 'credits_start': start,
                'credits_end': end['credits'], 'credits_gained': end['credits'] - start}

    # ---- market assessment: deterministic shortlist, LLM chooses, code validates --------
    item = db.fact_get(key, 'item')
    if not item:
        r = await ctx.game.act('view_market', tool='spacemolt_market')
        rows = parse_market(r.text)
        if r.failed or not rows:
            raise StepFailed('view_market unavailable: ' + r.text[:120])
        cap = min(MAX_TRADE_COST, st['credits'] - 60, MAX_SPEND_PER_PILOT - db.spent_total(ctx.pilot))
        cands = trade_candidates(rows, qty, cap)
        if not cands:
            raise StepFailed(f'no safe round-trip item found (cap {cap}cr, qty {qty})')
        pick = cands[0]
        system = ('You are the market analyst of a SpaceMolt trading agent. We must buy and then re-sell '
                  f'{qty} units of ONE item on the station exchange to satisfy two participation missions; '
                  'minimising the round-trip loss and avoiding thin markets is the goal. Choose exactly one '
                  'item_id from the candidates. Reply ONLY with JSON {"item_id":"...","reason":"..."}.')
        data = await ask_json(ctx.role, key, system, json.dumps({'quantity': qty, 'candidates': cands}), 500)
        chosen = (data or {}).get('item_id')
        match = [c for c in cands if c['item_id'] == chosen]
        if match:
            pick = match[0]
        item = {'item_id': pick['item_id'], 'est_cost': pick['est_cost'], 'est_loss': pick['est_loss'],
                'by': 'llm' if match else 'fallback', 'reason': ((data or {}).get('reason') or '')[:200]}
        db.fact_set(key, 'item', item)
        event('trade.item_chosen', agent=ctx.role, task_id=key, **item)
    await ctx.note(f"item {item['item_id']} (est cost {item['est_cost']}cr, est loss {item['est_loss']}cr, by {item['by']})")

    # ---- buy -------------------------------------------------------------------------
    bought = db.fact_get(key, 'bought')
    st = await ctx.status()
    if not bought:
        if (st['cargo_used'] or 0) >= qty:                   # crashed after buying, before the marker
            bought = {'inferred': True}
            db.fact_set(key, 'bought', bought)
        else:
            if db.spent_total(ctx.pilot) + item['est_cost'] > MAX_SPEND_PER_PILOT:
                raise StepFailed('spend cap reached')
            before = st['credits']
            r = await ctx.game.act('buy', id=item['item_id'], quantity=qty)
            st2 = await ctx.status()
            if r.failed or st2['credits'] >= before:
                raise StepFailed('buy not confirmed by game: ' + r.text[:160])
            spent = before - st2['credits']
            db.fact_add(ctx.pilot, 'spent_credits', spent)
            bought = {'spent': spent}
            db.fact_set(key, 'bought', bought)
    if buy_id in out and not out[buy_id]['completed']:
        out[buy_id].update(await complete_mission(ctx, buy_id))

    # ---- sell ------------------------------------------------------------------------
    sold = db.fact_get(key, 'sold')
    if not sold:
        st = await ctx.status()
        before = st['credits']
        r = await ctx.game.act('sell', id=item['item_id'], quantity=qty)
        st2 = await ctx.status()
        if r.failed or st2['credits'] <= before:
            raise StepFailed('sell not confirmed by game: ' + r.text[:160])
        sold = {'revenue': st2['credits'] - before}
        db.fact_set(key, 'sold', sold)
    if sell_id in out and not out[sell_id]['completed']:
        out[sell_id].update(await complete_mission(ctx, sell_id))

    end = await ctx.status()
    ok = all(v['completed'] for v in out.values())
    return {'ok': ok, 'missions': out, 'item': item, 'bought': bought, 'sold': sold,
            'credits_start': start, 'credits_end': end['credits'], 'credits_gained': end['credits'] - start}


HANDLERS = {
    'mining': {'observe': observe, 'scout': scout, 'mine_missions': mine_missions},
    'trading': {'observe': observe, 'market_missions': market_missions},
}
