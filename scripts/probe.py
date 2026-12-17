"""READ-ONLY probe: dump SpaceMolt MCP tool schemas and snapshot both pilots' state.
No game mutations are called. Output goes to logs/probe/*.json (secrets scrubbed).
Run from the project root:  python -m scripts.probe
"""
import asyncio, json, sys
from pathlib import Path
import keyring
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from scripts.evidence import scrub

URL = 'https://game.spacemolt.com/mcp/v2'
VAULT = 'spacemolt-course-test'
PILOTS = ['AI26-G24-A', 'AI26-G24-B']
OUT = Path('logs/probe'); OUT.mkdir(parents=True, exist_ok=True)
READ_CALLS = [('spacemolt', {'action': a}) for a in (
    'get_status', 'get_player', 'get_location', 'get_ship', 'get_cargo',
    'get_system', 'get_poi', 'get_nearby', 'get_missions', 'get_state', 'get_base')]
READ_CALLS += [('spacemolt_market', {'action': 'view_market'})]


def dump(name, obj):
    (OUT / f'{name}.json').write_text(json.dumps(scrub(obj), indent=2, default=str, ensure_ascii=False), encoding='utf-8')


def to_obj(res):
    d = {}
    for attr in ('structured_content', 'structuredContent'):
        v = getattr(res, attr, None)
        if v is not None:
            d['structured'] = v
            break
    d['text'] = [getattr(c, 'text', None) for c in (getattr(res, 'content', None) or []) if getattr(c, 'text', None) is not None]
    d['is_error'] = getattr(res, 'is_error', getattr(res, 'isError', None))
    return d


async def call(session, tool, args, timeout=90):
    try:
        res = await asyncio.wait_for(session.call_tool(tool, args), timeout)
        return to_obj(res)
    except Exception as e:  # record, never fake success
        return {'exception': f'{type(e).__name__}: {str(e)[:300]}'}


async def probe_pilot(username, dump_tools):
    password = keyring.get_password(VAULT, username)
    if not password:
        print(f'[SKIP] no stored password for {username}')
        return
    out = {}
    async with streamable_http_client(URL) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            if dump_tools:
                items = await s.list_tools()
                tools = [{'name': t.name, 'description': t.description,
                          'input_schema': getattr(t, 'input_schema', None) or getattr(t, 'inputSchema', None)}
                         for t in items.tools]
                dump('tools', tools)
                print(f'[PASS] {len(tools)} MCP tools saved to logs/probe/tools.json:', ', '.join(t['name'] for t in tools))
            r = await call(s, 'spacemolt_auth', {'action': 'login', 'username': username, 'password': password})
            password = ''
            out['login_is_error'] = r.get('is_error') if 'exception' not in r else r['exception']
            print(f'[{username}] login ->', out['login_is_error'])
            for tool, args in READ_CALLS:
                out[f"{tool}.{args['action']}"] = await call(s, tool, args)
                print(f"[{username}] {tool}.{args['action']} done")
    dump(f'state_{username}', out)


async def main():
    for i, p in enumerate(PILOTS):
        await probe_pilot(p, dump_tools=(i == 0))
    print('Probe finished. Read logs/probe/*.json')

if __name__ == '__main__':
    asyncio.run(main())
