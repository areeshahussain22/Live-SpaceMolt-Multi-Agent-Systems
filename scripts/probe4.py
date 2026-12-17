import asyncio, json, sys
sys.path.insert(0,'.')
from mas.game import Game
from mas.log import setup_console
async def main():
    setup_console()
    out={}
    async with Game('AI26-G24-B','probe4','probe4') as g:
        async def raw(tool,args,label):
            r=await g._raw(tool,args,60)
            out[label]={'text':r.text[:2500],'is_error':r.is_error,'data':r.data}
        await raw('spacemolt',{'action':'get_active_missions'},'get_active_missions')
        await raw('spacemolt',{'action':'help','topic':'get_active_missions'},'help_gam_topic')
        await raw('spacemolt',{'action':'help','command':'get_active_missions'},'help_gam_command')
        await raw('spacemolt',{'action':'help','action_name':'get_active_missions'},'help_gam_an')
        await raw('spacemolt',{'action':'get_state'},'get_state')
        await raw('spacemolt',{'action':'get_notifications'},'get_notifications')
        await raw('spacemolt',{'action':'get_player'},'get_player')
        await raw('spacemolt',{'action':'get_missions'},'get_missions_here')
    json.dump(out,open('logs/probe/probe4.json','w'),indent=1,default=str)
    print('ok')
asyncio.run(main())
