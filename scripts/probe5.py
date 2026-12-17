import asyncio, json, sys, re
sys.path.insert(0,'.')
from mas.game import Game
from mas.log import setup_console
async def main():
    setup_console()
    out={}
    async with Game('AI26-G24-B','probe5','probe5') as g:
        r=await g._raw('spacemolt',{'action':'help'},60)
        out['full_help']=r.text
        names=re.findall(r'^## (\w+)',r.text,re.M)
        out['names']=names
        for n in names:
            if re.search(r'jettison|storage|deposit|withdraw|dump|discard|drop|cargo|sell_all|recycle',n):
                rr=await g._raw('spacemolt',{'action':'help','topic':n},60)
                out['help_'+n]=rr.text[:1500]
    json.dump(out,open('logs/probe/probe5.json','w'),indent=1)
    print('ok',len(out['names']))
asyncio.run(main())
