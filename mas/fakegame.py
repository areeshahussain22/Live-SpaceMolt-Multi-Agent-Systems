"""Offline SpaceMolt simulator used ONLY for local tests (MAS_FAKE=1). Never touches the network.
It reproduces the real text formats that were captured from the live game (status, missions, market)."""
import json
import os

from .config import LOGS, QUERY_ACTIONS, MUTATION_ACTIONS
from .game import Game, Result
from .log import event
from . import db

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TD = os.path.join(_ROOT, 'testdata')


def _load(name):
    with open(os.path.join(_TD, name), encoding='utf-8') as f:
        return json.load(f)


_STATE = _load('state_AI26-G24-A.json')
MISSIONS_TEXT = _STATE['spacemolt.get_missions']['text'][0]
MARKET_TEXT = _STATE['spacemolt_market.view_market']['text'][0]
MARKET = {}
for _ln in MARKET_TEXT.splitlines():
    _p = _ln.split('\t')
    if len(_p) >= 8 and _p[0] != 'category':
        def _n(x):
            x = x.replace('cr', '').replace(',', '').strip()
            return int(x) if x.isdigit() else None
        MARKET[_p[1]] = {'sell': _n(_p[3]), 'buy': _n(_p[4]), 'sq': _n(_p[6]) or 0, 'bq': _n(_p[7]) or 0}

MISSION_DEFS = {   # id -> (reward, item, need)
    'first_cargo': (1000, 'copper_ore', 15), 'copper_requisition': (1800, 'copper_ore', 25),
    'iron_supply_run': (1500, 'iron_ore', 30), 'titanium_extraction_contract': (3500, 'titanium_ore', 20)}
YIELD = 1
TITLES = {'first_cargo': 'First Cargo', 'copper_requisition': 'Copper Requisition', 'iron_supply_run': 'Iron Supply Run',
          'market_participation_buying': 'Market Participation: Buying', 'market_participation_selling': 'Market Participation: Selling'}


def _path(pilot):
    return str(LOGS / f'fake_world_{pilot}.json')


class SimTransient(Exception):
    pass


class FakeGame(Game):
    def __init__(self, pilot, role, task_key=None):
        super().__init__(pilot, role, task_key)
        try:
            with open(_path(pilot), encoding='utf-8') as f:
                self.w = json.load(f)
        except FileNotFoundError:
            self.w = {'credits': 250, 'loc': 'grand_exchange', 'docked': True, 'fuel': 130, 'cargo': {},
                      'active': {}, 'done': [], 'mined_total': 0}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    def _save(self):
        LOGS.mkdir(exist_ok=True)
        with open(_path(self.pilot), 'w', encoding='utf-8') as f:
            json.dump(self.w, f)

    def _used(self):
        return sum(self.w['cargo'].values())

    def _status(self):
        w = self.w
        dock = 'Docked at: grand_exchange_station\n' if w['docked'] else f"Position: {w['loc']}\n"
        return (f"{self.pilot} [nebula] | {w['credits']}cr | Haven\nShip: Prospect (prospect) | Hull: 95/95\n"
                f"Fuel: {w['fuel']}/130 | Cargo: {self._used()}/110 | CPU: 4/13\n{dock}Security: Maximum")

    def _active_text(self):
        if not self.w['active']:
            return 'Fixer network: debt 0cr\nNo active missions.'
        out = ['Active missions:']
        for mid, a in self.w['active'].items():
            have = min(a['need'], self.w['cargo'].get(a['item'], 0))
            out.append(f"--- {mid} [{mid}] ---\n  - Mine {a['need']} units of {a['item']} ({have}/{a['need']})"
                       + ('\n  Ready to turn in' if have >= a['need'] else ''))
        return '\n'.join(out)

    def _sim(self, tool, action, p):
        w = self.w
        if action == 'get_status':
            return self._status()
        if action == 'get_player':
            return 'Player status'
        if action == 'get_missions':
            return MISSIONS_TEXT if w['docked'] else 'Error: not docked'
        if action == 'get_active_missions':
            if not w['active']:
                return 'Fixer network: debt 0cr\nNo active missions.'
            out = [f"Active missions ({len(w['active'])}/5):"]
            for mid, a in w['active'].items():
                title = TITLES.get(mid, mid)
                if mid in MISSION_DEFS:
                    have = min(a['need'], w.get('mined_' + a['item'], 0) - a.get('base', 0))
                else:
                    key = 'bought_units' if mid.endswith('buying') else 'sold_units'
                    have = min(10, w.get(key, 0))
                pct = int(100 * have / a['need'])
                obj = f"Mine {a['need']} units of {a['item']}" if mid in MISSION_DEFS else f"{'Buy' if mid.endswith('buying') else 'Sell'} 10 units of any item on the exchange"
                out.append(f"--- {title} [inst{abs(hash(mid)) % 10**8:08x}] ({'mining' if mid in MISSION_DEFS else 'trading'}, difficulty 1) ---\n"
                           f"desc\nProgress: {pct}%\nObjectives:\n  - {obj}: {have}/{a['need']}{' [DONE]' if have >= a['need'] else ''}\nRewards: x")
            return '\n'.join(out)
        if action == 'get_cargo':
            if not w['cargo'] or not self._used():
                return 'Cargo is empty. Capacity: 0/0, 0 available.'
            rows = '\n'.join(f'{k.replace("_", " ").title()}\t{v}\t1' for k, v in w['cargo'].items() if v)
            return f'Cargo: {self._used()}/110 used, 0 available.\nitem\tqty\tsize\n{rows}\n\nCredits: 250cr'
        if action == 'completed_missions':
            return 'Completed: ' + ', '.join(w['done']) if w['done'] else 'No completed missions.'
        if action == 'get_poi':
            return ('POI: Commerce Fields (commerce_fields) | Type: asteroid_belt\nResources: copper_ore, iron_ore '
                    '(rich)' if w['loc'] == 'commerce_fields' else f"POI: {w['loc']}")
        if action == 'view_market':
            return MARKET_TEXT
        if action == 'undock':
            if not w['docked']:
                return 'Error: not docked'
            w['docked'] = False
            return 'Undocked.'
        if action == 'dock':
            if w['loc'] != 'grand_exchange':
                return 'Error: no dockable base here'
            w['docked'] = True
            return 'Docked at Grand Exchange Station.'
        if action == 'travel':
            tgt = p.get('id') or p.get('target_poi')
            if w['docked']:
                return 'Error: you are docked'
            if tgt == w['loc']:
                return 'Error: already at destination'
            w['loc'], w['fuel'] = tgt, w['fuel'] - 1
            return f'Arrived at {tgt}.'
        if action == 'mine':
            if w['docked'] or w['loc'] != 'commerce_fields':
                return 'Error: nothing to mine here'
            if self._used() + YIELD > 110:
                return 'Error: cargo full'
            which = ['copper_ore', 'iron_ore', 'nickel_ore', 'silicon_ore'][(w['mined_total'] // YIELD) % 4]
            w['cargo'][which] = w['cargo'].get(which, 0) + YIELD
            w['mined_' + which] = w.get('mined_' + which, 0) + YIELD
            w['mined_total'] += YIELD
            return f'Mined {YIELD} {which}.'
        if action == 'accept_mission':
            mid = p.get('id') or p.get('mission_id')
            if mid not in MISSION_DEFS and mid not in ('market_participation_buying', 'market_participation_selling'):
                return 'Error: mission not found'
            if mid in w['active']:
                return 'Error: mission_not_available: mission_not_available: You already have an active instance of this mission.'
            if mid in w['done']:
                return 'Error: mission_not_available: already completed'
            item, need = (MISSION_DEFS[mid][1:] if mid in MISSION_DEFS else ('trade', 10))
            w['active'][mid] = {'item': item, 'need': need, 'base': w.get('mined_' + item, 0) if mid in MISSION_DEFS else 0}
            return f'Accepted mission {mid}.'
        if action == 'complete_mission':
            ident = p.get('id') or p.get('mission_id')
            mid = next((m for m in w['active'] if f'inst{abs(hash(m)) % 10**8:08x}' == ident), None)
            a = w['active'].get(mid)
            if not a:
                return 'Error: mission_not_found: mission_not_found: Mission not found.'
            if mid in MISSION_DEFS:
                if w.get('mined_' + a['item'], 0) - a['base'] < a['need']:
                    return 'Error: objectives not complete'
                reward = MISSION_DEFS[mid][0]
            else:
                key = 'bought_units' if mid.endswith('buying') else 'sold_units'
                if w.get(key, 0) < 10:
                    return 'Error: objectives not complete'
                reward = 1000
            w['credits'] += reward
            w['done'].append(mid)
            del w['active'][mid]
            return f'Mission complete! Reward: {reward}cr'
        if action == 'jettison':
            iid, q = p.get('id') or p.get('item_id'), p['quantity']
            if w['docked']:
                return 'Error: must be undocked'
            if w['cargo'].get(iid, 0) < q:
                return 'Error: not enough in cargo'
            w['cargo'][iid] -= q
            return f'Jettisoned {q} {iid}.'
        if action in ('buy', 'sell'):
            iid, q = p.get('id') or p.get('item_id'), p['quantity']
            m = MARKET.get(iid)
            if not w['docked'] or not m:
                return 'Error: cannot trade here'
            if action == 'buy':
                if not m['sell'] or m['sq'] < q:
                    return 'Error: insufficient supply'
                if w['credits'] < m['sell'] * q:
                    return 'Error: insufficient credits'
                w['credits'] -= m['sell'] * q
                w['cargo'][iid] = w['cargo'].get(iid, 0) + q
                w['bought_units'] = w.get('bought_units', 0) + q
                return f"Bought {q} {iid} for {m['sell'] * q}cr"
            if w['cargo'].get(iid, 0) < q:
                return 'Error: not enough in cargo'
            if not m['buy']:
                return 'Error: no buyers'
            w['credits'] += m['buy'] * q
            w['cargo'][iid] -= q
            w['sold_units'] = w.get('sold_units', 0) + q
            return f"Sold {q} {iid} for {m['buy'] * q}cr"
        return 'ok'

    async def act(self, action, tool='spacemolt', timeout=90, soft=False, **params):
        self._check_allowed(tool, action, params)
        if os.environ.get('MAS_FAKE_FAIL_ON') == action and not os.path.exists(str(LOGS / 'fake_failed.flag')):
            (LOGS / 'fake_failed.flag').write_text('x')
            raise RuntimeError('injected crash')
        if os.environ.get('MAS_FAKE_DELAY') and action in MUTATION_ACTIONS.get(tool, ()):
            import asyncio
            await asyncio.sleep(float(os.environ['MAS_FAKE_DELAY']))
        try:
            text, err = self._sim(tool, action, params), False
        except SimTransient as e:
            text, err = str(e), True
        self._save()
        self.calls += 1
        res = Result(text=text, is_error=err)
        mutation = action in MUTATION_ACTIONS.get(tool, ())
        event('mcp.call', agent=self.role, task_id=self.task_key, pilot=self.pilot, tool=tool, action=action,
              args=params, ok=not res.failed, server=text[:200], mutation=mutation, fake=True)
        try:
            db.action_log(self.pilot, self.task_key, tool, action, params, not res.failed, text)
        except Exception:
            pass
        return res
