"""Read-only: print both pilots' live get_player stats and the unofficial 25-mark preview."""
import asyncio, json, sys, re
sys.path.insert(0, '.')
from mas.game import Game
from mas.log import setup_console
from scripts.platform_score import calculate

ALIASES = {'mined': 'ore', 'ore_mined': 'ore', 'explored': 'systems', 'systems_explored': 'systems',
           'distance_traveled': 'distance'}

def parse_stats(text):
    m = re.search(r'Stats:\s*(.+)', text)
    line = m.group(1) if m else ''
    out = {}
    for k, v in re.findall(r'([A-Za-z_]+):\s*([\d,]+)', line):
        k = ALIASES.get(k.lower(), k.lower())
        out[k] = int(v.replace(',', ''))
    return line, out

async def one(p):
    async with Game(p, 'stats', 'stats') as g:
        r = await g.act('get_player')
        line, st = parse_stats(r.text)
        return r.text.splitlines()[0], line or r.text[:300], st

async def main():
    setup_console()
    tot = {}
    for p in ('AI26-G24-A', 'AI26-G24-B'):
        head, line, st = await one(p)
        print(f'{p}: {head} || {line}')
        for k, v in st.items():
            tot[k] = tot.get(k, 0) + v
    print('SUM', tot)
    raw = {k: tot.get(k, 0) for k in ('earned', 'spent', 'ore', 'trades', 'exchange_sales', 'distance', 'systems')}
    print(raw)
    print(json.dumps(calculate(raw), indent=1))

if __name__ == '__main__':
    asyncio.run(main())
