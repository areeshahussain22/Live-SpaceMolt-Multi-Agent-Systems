"""READ-ONLY probe #2: game help text, active missions, ore markets. No mutations.
Run:  python -m scripts.probe2   -> logs/probe/probe2_<pilot>.json"""
import asyncio, json
import keyring
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from scripts.probe import URL, VAULT, call, dump

PILOT = 'AI26-G24-A'
CALLS = [
    ('spacemolt', {'action': 'get_active_missions'}),
    ('spacemolt', {'action': 'completed_missions'}),
    ('spacemolt', {'action': 'get_queue'}),
    ('spacemolt', {'action': 'get_skills'}),
    ('spacemolt', {'action': 'get_notifications'}),
    ('spacemolt', {'action': 'get_guide', 'id': 'miner'}),
    ('spacemolt', {'action': 'get_guide', 'id': 'trader'}),
    ('spacemolt', {'action': 'inspect', 'id': 'commerce_fields'}),
    ('spacemolt', {'action': 'find_route', 'id': 'commerce_fields'}),
    ('spacemolt', {'action': 'help', 'topic': 'mine'}),
    ('spacemolt', {'action': 'help', 'topic': 'accept_mission'}),
    ('spacemolt', {'action': 'help', 'topic': 'complete_mission'}),
    ('spacemolt', {'action': 'help', 'topic': 'travel'}),
    ('spacemolt', {'action': 'help', 'topic': 'dock'}),
    ('spacemolt', {'action': 'help', 'topic': 'undock'}),
    ('spacemolt', {'action': 'help', 'topic': 'sell'}),
    ('spacemolt', {'action': 'help', 'topic': 'buy'}),
    ('spacemolt_market', {'action': 'view_market', 'category': 'ore'}),
    ('spacemolt_market', {'action': 'view_market', 'item_id': 'iron_ore'}),
    ('spacemolt_market', {'action': 'view_market', 'item_id': 'copper_ore'}),
    ('spacemolt_market', {'action': 'analyze_market'}),
]

async def main():
    password = keyring.get_password(VAULT, PILOT)
    out = {}
    async with streamable_http_client(URL) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            r = await call(s, 'spacemolt_auth', {'action': 'login', 'username': PILOT, 'password': password})
            password = ''
            print('login ->', r.get('is_error') if 'exception' not in r else r['exception'])
            for tool, args in CALLS:
                key = tool + '.' + args['action'] + ('.' + (args.get('id') or args.get('topic') or args.get('item_id') or args.get('category') or '') )
                out[key] = await call(s, tool, args)
                print('done', key)
    dump('probe2_' + PILOT, out)
    print('Probe2 finished.')

if __name__ == '__main__':
    asyncio.run(main())
