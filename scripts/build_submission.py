"""Build the section-7 submission ZIP: python3 scripts/build_submission.py   (run from the project root)."""
import json, re, sqlite3, sys, zipfile, shutil
from pathlib import Path
from datetime import datetime, timezone
sys.path.insert(0, '.')
from scripts.evidence import scrub

ROOT = Path('.').resolve()
OUT = ROOT / 'logs' / 'sanitized'
OUT.mkdir(parents=True, exist_ok=True)
TOP = 'SpaceMolt_G24_submission'

# 1) sanitized event log (live only)
n = 0
with open(ROOT/'logs'/'events.jsonl', encoding='utf-8') as f, open(OUT/'events.sanitized.jsonl', 'w', encoding='utf-8') as o:
    for line in f:
        try: j = json.loads(line)
        except Exception: continue
        o.write(json.dumps(scrub(j), ensure_ascii=False)+'\n'); n += 1

# 2) run report + stats (scrubbed copies)
rep = json.load(open(ROOT/'logs'/'run_report_r1120122218.json', encoding='utf-8'))
json.dump(scrub(rep), open(OUT/'run_report.json', 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
shutil.copy(ROOT/'logs'/'stats_console.txt', OUT/'stats_live.txt')

# 3) LLM usage summary
con = sqlite3.connect(ROOT/'logs'/'budget.sqlite3')
rows = con.execute('select id,t,model,input_tokens,output_tokens,status from usage order by id').fetchall()
tin = sum(r[3] for r in rows); tout = sum(r[4] for r in rows)
dec = []
for line in open(OUT/'events.sanitized.jsonl', encoding='utf-8'):
    j = json.loads(line)
    if j['event'] == 'llm.decision': dec.append(j)
md = ['# LLM usage summary', '',
      'Provider: Groq, model `openai/gpt-oss-20b`. Key kept in Windows Credential Manager, never in files.', '',
      f'* Requests: **{len(rows)}** (cap 300), input tokens {tin}, output tokens {tout}, total **{tin+tout}** (cap 250,000)',
      '* Rate limit enforced in code: 2 requests per 60 s (`scripts/budget.py`)',
      f'* Status of calls: {", ".join(sorted(set(r[5] for r in rows)))}', '',
      '| # | UTC time | input | output | status |', '|---|---|---|---|---|']
for r in rows:
    md.append(f'| {r[0]} | {datetime.fromtimestamp(r[1], timezone.utc):%Y-%m-%d %H:%M:%S} | {r[3]} | {r[4]} | {r[5]} |')
md += ['', '## What the LLM decided (advisory only; code validates every answer and has a deterministic fallback)', '']
for d in dec:
    md.append(f"* {d['time_utc'][:19]} `{d['agent']}` - {json.dumps(d['data'], ensure_ascii=False)[:400]}")
md += ['', 'Everything with side effects (game actions, spending caps, allowed tools) is enforced by code, not by the model.']
(OUT/'llm_usage_summary.md').write_text('\n'.join(md)+'\n', encoding='utf-8')

# 4) runtime summary
con = sqlite3.connect(ROOT/'logs'/'runtime.sqlite3')
ss = con.execute('select id,started,ended from sessions order by id').fetchall()
tot = sum((e-s) for _, s, e in ss if e)/60
rt = ['# Runtime ledger summary', '', f'Assessed runtime used: {tot:.1f} minutes of the 480-minute cap, in {len(ss)} sessions.', '',
      '| session | start UTC | minutes |', '|---|---|---|']
for i, s, e in ss:
    rt.append(f'| {i} | {datetime.fromtimestamp(s, timezone.utc):%Y-%m-%d %H:%M:%S} | {((e or s)-s)/60:.1f} |')
(OUT/'runtime_summary.md').write_text('\n'.join(rt)+'\n', encoding='utf-8')

# 5) pilot urls + evidence (section 7 item 6)
(ROOT/'PILOT_URLS.md').write_text("""# Public pilot profiles (assignment section 7, item 6)

* Pilot A (mining): https://spacemolt.com/player/AI26-G24-A
* Pilot B (trading): https://spacemolt.com/player/AI26-G24-B

## Live stats read from the game API (`logs/sanitized/stats_live.txt`, 20 Nov 2026)
* A: 4,590 cr, earned 4,340, mined 119 ore, trades 1, distance 29 AU
* B: 2,110 cr, earned 2,060, spent 200, trades 4
* Unofficial preview (`scripts/platform_score.py`, sum of both pilots): 25/25

## Exchange-sale evidence
* Pilot B bought 10 liquid_nitrogen (100 cr) and sold them on the exchange (30 cr) - see `mission.result` and
  `mcp.call` events for `sell` in `logs/sanitized/events.sanitized.jsonl`, and `trading_result` in `run_report.json`.
  The mission "Market Participation: Selling" was completed (+1,000 cr).

## Caveat
The public profile pages are fed by a nightly bulk rebuild and can lag the live game, so counters may show lower
numbers for several hours after play. If that happens at the demo, `run_stats.cmd` prints the live API numbers.
""", encoding='utf-8')

# 6) report for submission (title fixed)
rp = (ROOT/'docs'/'REPORT.md').read_text(encoding='utf-8')
rp = rp.replace('# Autonomous Enterprise Championship - Group 24 report (draft for your own editing)',
                '# Autonomous Enterprise Championship - Group 24 report')
rp = re.sub(r'> You must be able.*?requires\.\n', '> AI assistance (Claude) was used to write the code; both members can explain it.\n', rp, flags=re.S)
(ROOT/'docs'/'REPORT_submission.md').write_text(rp, encoding='utf-8')

# 7) zip
EXC_DIRS = {'.venv', '__pycache__', 'logs_fake', 'logs_fake_baseline', 'logs_fake_baseline_b', '_fake_run_quarantine', '_old_stats', 'probe'}
EXC_EXT = {'.sqlite3', '.sqlite3-wal', '.sqlite3-shm', '.pyc'}
INC_TOP = {'README.md', 'README_START_HERE.md', 'START_WINDOWS.cmd', 'requirements.txt', '.env.example', 'ARCHITECTURE.png',
           'ARCHITECTURE.svg', 'PILOT_URLS.md'}
files = []
for p in sorted(ROOT.rglob('*')):
    if not p.is_file(): continue
    rel = p.relative_to(ROOT)
    if set(rel.parts) & EXC_DIRS or p.suffix in EXC_EXT: continue
    if rel.parts[0] == 'logs' and rel.parts[1] != 'sanitized': continue
    if rel.parts[0] in ('submission',): continue
    if len(rel.parts) == 1 and not (rel.name in INC_TOP or p.suffix == '.cmd'): continue
    if rel.name == 'REPORT.md' and rel.parts[0] == 'docs': continue
    if rel.suffix in ('.zip',): continue
    files.append(rel)
z = ROOT/'SpaceMolt_G24_submission.zip'
if z.exists(): z.unlink()
with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
    for rel in files:
        arc = f'{TOP}/{rel.as_posix()}'
        if rel.as_posix() == 'docs/REPORT_submission.md': arc = f'{TOP}/REPORT.md'
        zf.write(ROOT/rel, arc)
print('events', n, 'files', len(files), 'zip', z.stat().st_size)
for rel in files: print(' ', rel)
