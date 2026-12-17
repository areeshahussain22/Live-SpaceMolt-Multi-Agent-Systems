"""BASELINE: one naive agent, no A2A, no coordinator, no memory, no verification, no idempotency.
It does the same two jobs (mining missions, then market missions) one after the other in a single process.
If something raises, the 'operator' simply starts the whole script again (what a typical single script would do).
Used only for the comparison in docs/REPORT.md (offline simulator)."""
import asyncio
import sys
import time

from .config import BELT_POI, HOME_POI, MISSION_TITLES
from .game import make_game
from .parse import parse_active, parse_cargo, parse_status

MINING = {'first_cargo': ('First Cargo', {'copper_ore': 15}), 'copper_requisition': ('Copper Requisition', {'copper_ore': 25}),
          'iron_supply_run': ('Iron Supply Run', {'iron_ore': 30})}


async def complete(g, title, mid):
    r = await g.act('get_active_missions')
    inst = next((a['instance'] for a in parse_active(r.text) if a['title'] == title), mid)
    return await g.act('complete_mission', id=inst)


async def mine_job(g):
    for mid in MINING:
        await g.act('accept_mission', id=mid)
    await g.act('undock')
    await g.act('travel', id=BELT_POI)
    for _ in range(400):
        await g.act('mine')
        c = await g.act('get_cargo')
        have = parse_cargo(c.text, ['copper_ore', 'iron_ore'])
        st = parse_status((await g.act('get_status')).text)
        if have['copper_ore'] >= 25 and have['iron_ore'] >= 30:
            break
        if (st['cargo_used'] or 0) >= (st['cargo_cap'] or 110) - 2:
            raise RuntimeError('cargo full (baseline cannot free the hold)')
    await g.act('travel', id=HOME_POI)
    await g.act('dock')
    for mid, (title, _) in MINING.items():
        await complete(g, title, mid)


async def trade_job(g):
    for mid in MISSION_TITLES:
        await g.act('accept_mission', id=mid)
    await g.act('buy', id='liquid_nitrogen', quantity=10)       # no step markers: a restart buys AGAIN
    await g.act('sell', id='liquid_nitrogen', quantity=10)
    for mid, title in MISSION_TITLES.items():
        await complete(g, title, mid)


async def run_once():
    import os
    if os.environ.get('BASELINE_SKIP_MINE') != '1':
        async with make_game('AI26-G24-A', 'baseline') as a:
            await mine_job(a)
    async with make_game('AI26-G24-B', 'baseline') as b:
        await trade_job(b)


async def main():
    t0 = time.time()
    attempts = 0
    while attempts < 3:
        attempts += 1
        try:
            await run_once()
            print(f'BASELINE ok after {attempts} attempt(s) in {time.time() - t0:.1f}s')
            return 0
        except Exception as e:
            print(f'BASELINE attempt {attempts} crashed: {type(e).__name__}: {e}; operator restarts the script')
    print('BASELINE gave up')
    return 1

if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
