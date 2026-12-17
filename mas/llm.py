"""Budget-aware LLM access (Groq). Every call is reserved/recorded in the shared ledger
(scripts.budget): 300 requests, 250k tokens, 2 requests per rolling minute for the whole group.

ask_json() returns a parsed dict or None. Callers must ALWAYS have a deterministic fallback and must
validate the model's answer against a whitelist - the LLM advises, code enforces.
"""
import asyncio
import json
import os
import time

import keyring

from scripts.budget import CAP_REQUESTS, CAP_TOKENS, MAX_PER_60_SECONDS, complete, connection, reserve, usage
from .config import MODEL, VAULT
from .log import event, say


def _api_key():
    if os.environ.get('MAS_NO_LLM') == '1':
        return None
    if os.environ.get('GROQ_API_KEY'):
        return os.environ['GROQ_API_KEY']
    try:
        return keyring.get_password(VAULT, 'GROQ_API_KEY')
    except Exception:
        return None


def extract_json(text: str):
    if not text:
        return None
    a, b = text.find('{'), text.rfind('}')
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except ValueError:
        return None


def budget_state() -> dict:
    db = connection()
    try:
        return usage(db)
    finally:
        db.close()


def _reserve_blocking(agent):
    """Wait out the 2-per-minute window; give up when the hard caps are reached."""
    for _ in range(8):
        st = budget_state()
        if st['requests'] >= CAP_REQUESTS or st['tokens'] >= CAP_TOKENS:
            return None
        if st['requests_last_60s'] >= MAX_PER_60_SECONDS:
            time.sleep(15)
            continue
        try:
            return reserve(MODEL)
        except RuntimeError:
            time.sleep(10)
    return None


def _ask_sync(agent, task_id, system, user, max_tokens):
    key = _api_key()
    if not key:
        event('llm.skipped', agent=agent, task_id=task_id, reason='no GROQ key available')
        return None
    rid = _reserve_blocking(agent)
    if rid is None:
        event('llm.skipped', agent=agent, task_id=task_id, reason='budget cap / rate window', budget=budget_state())
        return None
    try:
        from groq import Groq
        resp = Groq(api_key=key).chat.completions.create(
            model=MODEL, reasoning_effort='low', temperature=0.2, max_completion_tokens=max_tokens,
            messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': user}])
        u = resp.usage
        complete(rid, getattr(u, 'prompt_tokens', 0), getattr(u, 'completion_tokens', 0))
        text = resp.choices[0].message.content or ''
        data = extract_json(text)
        event('llm.decision', agent=agent, task_id=task_id, model=MODEL, tokens_in=getattr(u, 'prompt_tokens', 0),
              tokens_out=getattr(u, 'completion_tokens', 0), prompt_excerpt=user[:400], response=text[:900],
              parsed=data is not None)
        return data
    except Exception as e:
        complete(rid, 0, 0, ok=False)
        event('llm.error', agent=agent, task_id=task_id, error=f'{type(e).__name__}: {str(e)[:200]}')
        say(agent, f'LLM error {type(e).__name__}: {str(e)[:120]} -> deterministic fallback')
        return None


async def ask_json(agent: str, task_id, system: str, user: str, max_tokens: int = 900):
    return await asyncio.to_thread(_ask_sync, agent, task_id, system, user, max_tokens)
