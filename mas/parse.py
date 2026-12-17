"""Tolerant parsers for SpaceMolt MCP text responses (no third-party imports).

Formats of get_status / get_missions / view_market were verified against live responses.
Formats we have not seen yet (mine / accept / complete / non-empty cargo / active missions)
are parsed defensively and always logged raw so they can be corrected.
"""
import re


def to_int(s):
    if s is None:
        return None
    m = re.search(r'-?[\d,]+', str(s))
    if not m:
        return None
    try:
        return int(m.group(0).replace(',', ''))
    except ValueError:
        return None


def item_id_from_name(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', name.strip().lower()).strip('_')


# ---------------------------------------------------------------- status
def parse_status(text: str) -> dict:
    out = {'credits': None, 'docked_at': None, 'fuel': None, 'fuel_max': None,
           'cargo_used': None, 'cargo_cap': None, 'hull': None, 'system': None}
    if not text:
        return out
    m = re.search(r'^(\S+)\s+\[(\w+)\]\s+\|\s+([\d,]+)cr\s+\|\s+(.+)$', text, re.M)
    if m:
        out['name'] = m.group(1)
        out['credits'] = int(m.group(3).replace(',', ''))
        out['system'] = m.group(4).strip()
    m = re.search(r'Fuel:\s*(\d+)\s*/\s*(\d+)', text)
    if m:
        out['fuel'], out['fuel_max'] = int(m.group(1)), int(m.group(2))
    m = re.search(r'Cargo:\s*(\d+)\s*/\s*(\d+)', text)
    if m:
        out['cargo_used'], out['cargo_cap'] = int(m.group(1)), int(m.group(2))
    m = re.search(r'Hull:\s*(\d+)\s*/\s*(\d+)', text)
    if m:
        out['hull'] = int(m.group(1))
    m = re.search(r'Docked at:\s*([A-Za-z0-9_\-]+)', text)
    if m:
        out['docked_at'] = m.group(1)
    m = re.search(r'(?:POI|At|Location|Position)\s*:\s*([a-z0-9_]+)', text)
    if m and not out['docked_at']:
        out['poi'] = m.group(1)
    return out


# --------------------------------------------------------------- missions
_HEAD = re.compile(r'^--- (.+?) \[([^\]]+)\] \((\w+), difficulty (\d+)\) ---', re.M)


def parse_missions(text: str) -> list:
    """Parse the 'Missions at <station>' board into dicts."""
    if not text:
        return []
    heads = list(_HEAD.finditer(text))
    out = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[h.end():end]
        rew = re.search(r'^Rewards:\s*(.*)$', block, re.M)
        reward_text = rew.group(1).strip() if rew else ''
        credits = re.match(r'\s*([\d,]+)cr', reward_text)
        objectives = re.findall(r'^\s+- (.*)$', block, re.M)
        out.append({
            'id': h.group(2), 'title': h.group(1), 'category': h.group(3), 'difficulty': int(h.group(4)),
            'reward_credits': int(credits.group(1).replace(',', '')) if credits else 0,
            'reward_text': reward_text[:160],
            'objectives': [o.strip() for o in objectives if not o.lower().startswith('cargo uses')],
        })
    return out


def objective_targets(mission: dict) -> dict:
    """Extract numeric targets: {'mine': [(n, ore_id)], 'buy': n, 'sell': n}."""
    res = {'mine': [], 'buy': None, 'sell': None}
    for o in mission.get('objectives', []):
        m = re.match(r'Mine (\d+) units? of (.+)$', o, re.I)
        if m:
            res['mine'].append((int(m.group(1)), item_id_from_name(m.group(2))))
            continue
        m = re.match(r'Buy (\d+) units?', o, re.I)
        if m:
            res['buy'] = int(m.group(1))
            continue
        m = re.match(r'Sell (\d+) units?', o, re.I)
        if m:
            res['sell'] = int(m.group(1))
    return res


def parse_active_missions(text: str) -> list:
    """Best-effort: find mission ids in brackets and (cur/need) progress pairs per block."""
    if not text or 'No active missions' in text:
        return []
    lines = text.splitlines()
    blocks, cur = [], None
    for ln in lines:
        m = re.search(r'\[([a-z0-9_~]+)\]', ln)
        if m and (ln.startswith('---') or ln.startswith('*') or ln.startswith('#') or cur is None
                  or re.match(r'^\S', ln)):
            cur = {'id': m.group(1), 'lines': [ln]}
            blocks.append(cur)
        elif cur is not None:
            cur['lines'].append(ln)
    out = []
    for b in blocks:
        blob = '\n'.join(b['lines'])
        pairs = [(int(a), int(c)) for a, c in re.findall(r'(\d+)\s*/\s*(\d+)', blob)]
        ready = bool(re.search(r'ready to (?:turn in|complete)|objectives? (?:complete|met)|completed', blob, re.I))
        out.append({'id': b['id'], 'pairs': pairs,
                    'done': ready or (bool(pairs) and all(a >= c for a, c in pairs)), 'raw': blob[:400]})
    return out


# ---------------------------------------------------------------- market
def parse_market(text: str) -> list:
    rows = []
    for line in (text or '').splitlines():
        p = line.split('\t')
        if len(p) >= 8 and p[0] != 'category':
            rows.append({'category': p[0], 'id': p[1], 'name': p[2],
                         'sell': to_int(p[3]) if p[3].strip() else None,
                         'buy': to_int(p[4]) if p[4].strip() else None,
                         'sell_qty': to_int(p[6]) or 0, 'buy_qty': to_int(p[7]) or 0})
    return rows


def trade_candidates(rows: list, qty: int, max_cost: int, limit: int = 6) -> list:
    """Items we can buy `qty` of and immediately sell `qty` of again, ranked by round-trip loss."""
    out = []
    for r in rows:
        if r['sell'] and r['buy'] and r['sell_qty'] >= qty and r['buy_qty'] >= qty:
            cost = r['sell'] * qty
            if cost <= max_cost:
                out.append({'item_id': r['id'], 'name': r['name'], 'buy_price': r['sell'], 'sell_price': r['buy'],
                            'est_cost': cost, 'est_loss': (r['sell'] - r['buy']) * qty,
                            'supply': r['sell_qty'], 'demand': r['buy_qty']})
    out.sort(key=lambda c: (c['est_loss'], c['est_cost']))
    return out[:limit]


def poi_resources(text: str) -> list:
    """Ore item ids mentioned in a get_poi response (e.g. 'iron_ore', 'Copper Ore')."""
    found = []
    for m in re.finditer(r'\b([a-z]+_(?:ore|ice|gas))\b', text or ''):
        if m.group(1) not in found:
            found.append(m.group(1))
    for m in re.finditer(r'\b([A-Z][a-z]+(?: [A-Z][a-z]+)? (?:Ore|Ice|Gas))\b', text or ''):
        iid = item_id_from_name(m.group(1))
        if iid not in found:
            found.append(iid)
    return found


def parse_cargo(text: str, wanted: list) -> dict:
    """Quantity per wanted ore id from a get_cargo response (format not seen with items yet: tolerant).
    A line that mentions the item id (or its display name) -> first integer on that line that is not part of the id."""
    out = {w: 0 for w in wanted}
    rows = cargo_rows(text)
    if rows:
        return {w: rows.get(w, 0) for w in wanted}
    for line in (text or '').splitlines():
        low = line.lower()
        for w in wanted:
            name = w.replace('_', ' ')
            if w in low or name in low:
                cleaned = low.replace(w, ' ').replace(name, ' ')
                m = re.search(r'(?<![\w.])(\d[\d,]*)(?![\w.])', cleaned)
                if m:
                    out[w] = max(out[w], int(m.group(1).replace(',', '')))
    return out


def cargo_items(text: str) -> list:
    """All '<something>_ore'-style ids in a cargo response (for selling non-needed ore)."""
    return list(dict.fromkeys(re.findall(r'\b([a-z]+_(?:ore|ice|gas))\b', (text or '').lower())))


_ACT_HEAD = re.compile(r'^--- (.+?) \[([^\]]+)\] \((\w+), difficulty (\d+)\) ---', re.M)


def parse_active(text: str) -> list:
    """get_active_missions (format seen live): '--- Title [instance_id] (category, difficulty N) ---' then
    'Progress: NN%' and objective lines '  - Buy 10 units ...: 10/10 [DONE]'. complete_mission needs instance_id."""
    out = []
    heads = list(_ACT_HEAD.finditer(text or ''))
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end]
        pct = re.search(r'Progress:\s*(\d+)%', body)
        objs = []
        for ln in body.splitlines():
            if ln.strip().startswith('- '):
                mm = re.search(r':\s*(\d+)\s*/\s*(\d+)(\s*\[DONE\])?\s*$', ln)
                if mm:
                    objs.append((int(mm.group(1)), int(mm.group(2)), bool(mm.group(3)) or int(mm.group(1)) >= int(mm.group(2)),
                                 ln.strip()[2:60]))
        pct_v = int(pct.group(1)) if pct else None
        out.append({'instance': m.group(2), 'title': m.group(1).strip(), 'category': m.group(3),
                    'pct': pct_v, 'objs': objs,
                    'done': (pct_v == 100) or (bool(objs) and all(o[2] for o in objs))})
    return out


def cargo_rows(text: str) -> dict:
    """get_cargo rows seen live: 'item<TAB>qty<TAB>size' with display names ('Copper Ore\t1\t1')."""
    out = {}
    for line in (text or '').splitlines():
        p = line.split('\t')
        if len(p) >= 2 and p[1].strip().isdigit() and p[0].strip().lower() not in ('item', 'item_id'):
            iid = item_id_from_name(p[0])
            out[iid] = out.get(iid, 0) + int(p[1])
    return out
