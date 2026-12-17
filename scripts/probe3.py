import asyncio, json, sys
sys.path.insert(0,'.')
from mas.game import Game
from mas.parse import parse_market, trade_candidates
from mas.log import setup_console
async def main():
    setup_console()
    out={}
    async with Game('AI26-G24-B','probe3','probe3') as g:
        for attempt in range(4):
            r=await g.act('view_market', tool='spacemolt_market')
            if not r.failed: break
            out.setdefault('errs',[]).append(r.text); await asyncio.sleep(5)
        rows=parse_market(r.text)
        out['n']=len(rows)
        both=[x for x in rows if x['sell'] and x['buy']]
        out['both_sides']=len(both)
        out['both_sample']=sorted(both,key=lambda x:(x['sell']-x['buy'])/x['sell'])[:25]
        for cap in (190,400,1000):
            out[f'cands_{cap}']=trade_candidates(rows,10,cap)
        out['raw_head']=r.text[:300]
    json.dump(out,open('logs/probe/probe3.json','w'),indent=1)
    print('ok')
asyncio.run(main())
