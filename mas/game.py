"""Authenticated SpaceMolt MCP v2 client for ONE pilot.

* Only allow-listed actions can be sent (config.QUERY_ACTIONS / MUTATION_ACTIONS); everything else
  raises Forbidden locally, before any network call.
* Every call is audit-logged (JSONL event + SQLite `actions`) with sanitized arguments.
* Never fabricates success: failures are returned/raised exactly as the server reports them.
* One instance = one MCP session; create it per task (`async with make_game(...)`).
"""
import asyncio
import os
import re
import time
from dataclasses import dataclass

import keyring

from . import db
from .config import MCP_URL, VAULT, QUERY_ACTIONS, MUTATION_ACTIONS, MAX_TRADE_UNITS
from .log import event, say


class Forbidden(Exception):
    pass


class GameError(Exception):
    pass


@dataclass
class Result:
    text: str = ''
    data: dict = None
    is_error: bool = False

    @property
    def failed(self) -> bool:
        if self.is_error:
            return True
        return bool(re.match(r"\s*(error|failed|cannot|can't|unable to|invalid|not allowed)\b", self.text or '', re.I))


TRANSIENT = re.compile(r'MCPError|Server returned an error|ConnectError|ReadError|RemoteProtocol|ClosedResource|BrokenResource|Timeout', re.I)

# Tool summaries use `id`; the per-action help uses these names. We try `id` first, then the alias.
ALIASES = {'accept_mission': 'mission_id', 'complete_mission': 'mission_id',
           'travel': 'target_poi', 'buy': 'item_id', 'sell': 'item_id'}


def _convert(res) -> Result:
    data = None
    for attr in ('structured_content', 'structuredContent'):
        v = getattr(res, attr, None)
        if v is not None:
            data = v
            break
    texts = [getattr(c, 'text', None) for c in (getattr(res, 'content', None) or [])]
    text = '\n'.join(t for t in texts if t)
    is_err = getattr(res, 'is_error', getattr(res, 'isError', False))
    return Result(text=text, data=data if isinstance(data, dict) else None, is_error=bool(is_err))


class Game:
    def __init__(self, pilot: str, role: str, task_key: str = None):
        self.pilot, self.role, self.task_key = pilot, role, task_key
        self._transport = self._session_cm = self.session = None
        self.calls = 0
        self._last_mut = 0.0

    # ---- connection ------------------------------------------------------
    async def __aenter__(self):
        last = None
        for i in range(5):                      # the server sometimes answers initialize/login with -32603: retry
            try:
                await self._open()
                return self
            except Exception as e:
                last = e
                event('mcp.open_retry', agent=self.role, task_id=self.task_key, pilot=self.pilot,
                      attempt=i + 1, error=f'{type(e).__name__}: {str(e)[:120]}')
                await asyncio.sleep(4 + 4 * i)
        raise last

    async def _open(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        self._transport = streamable_http_client(MCP_URL)
        try:
            read, write = await self._transport.__aenter__()
            self._session_cm = ClientSession(read, write)
            self.session = await self._session_cm.__aenter__()
            await self.session.initialize()
            await self._login()
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    async def _reconnect(self):
        await self.__aexit__(None, None, None)
        for i in range(3):
            try:
                await self._open()
                event('mcp.reconnect', agent=self.role, task_id=self.task_key, pilot=self.pilot, ok=True)
                return True
            except Exception as e:
                event('mcp.reconnect', agent=self.role, task_id=self.task_key, pilot=self.pilot, ok=False,
                      error=f'{type(e).__name__}: {str(e)[:120]}')
                await asyncio.sleep(6)
        return False

    async def __aexit__(self, *exc):
        for cm in (self._session_cm, self._transport):
            if cm is not None:
                try:
                    await cm.__aexit__(None, None, None)
                except BaseException:
                    pass
        self._session_cm = self._transport = self.session = None

    async def _login(self):
        pw = keyring.get_password(VAULT, self.pilot)
        if not pw:
            raise GameError(f'no stored password for {self.pilot} in Windows Credential Manager')
        res = await self._raw('spacemolt_auth', {'action': 'login', 'username': self.pilot, 'password': pw}, 60)
        pw = ''
        if res.failed:
            raise GameError('login failed: ' + res.text[:150])
        event('mcp.login', agent=self.role, task_id=self.task_key, pilot=self.pilot, ok=True)

    async def _raw(self, tool, args, timeout) -> Result:
        try:
            res = await asyncio.wait_for(self.session.call_tool(tool, args), timeout)
            return _convert(res)
        except asyncio.TimeoutError:
            return Result(text=f'client timeout after {timeout}s', is_error=True)
        except Exception as e:  # transport errors etc. are reported, never hidden
            detail = ''
            err = getattr(e, 'error', None)
            if err is not None:
                detail = f' [code={getattr(err, "code", "?")} data={str(getattr(err, "data", ""))[:160]}]'
            return Result(text=f'{type(e).__name__}: {str(e)[:200]}{detail}', is_error=True)

    # ---- guarded action ---------------------------------------------------
    def _check_allowed(self, tool, action, params):
        if action in MUTATION_ACTIONS.get(tool, ()) or action in QUERY_ACTIONS.get(tool, ()):
            if action in ('buy', 'sell'):
                q = params.get('quantity', 0)
                if not isinstance(q, int) or q < 1 or q > MAX_TRADE_UNITS:
                    raise Forbidden(f'{action} quantity {q!r} outside 1..{MAX_TRADE_UNITS}')
            return
        raise Forbidden(f'action {tool}.{action} is not on the allow-list')

    async def act(self, action: str, tool: str = 'spacemolt', timeout: int = 90, soft: bool = False,
                  **params) -> Result:
        self._check_allowed(tool, action, params)
        mutation = action in MUTATION_ACTIONS.get(tool, ())
        args = {'action': action, **params}
        if mutation:                                   # game allows 1 mutation per ~10 s tick: pace ourselves
            wait = self._last_mut + 10.6 - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
        if mutation:
            self._last_mut = time.monotonic()
        res = await self._raw(tool, args, timeout)
        # The server answers rate limiting / hiccups with a bare "MCPError: Server returned an error response".
        # Wait out a tick and retry (twice), then rebuild the session once. Orders (buy/sell) are never blind-retried.
        if action not in ('buy', 'sell') and not soft:
            # After some mutations the MCP session starts answering every call with -32603 until it is rebuilt,
            # so the FIRST remedy is a fresh session (re-login), then increasingly patient retries.
            for i, d in enumerate((2, 11, 12, 15)):
                if not (res.failed and TRANSIENT.search(res.text)):
                    break
                event('mcp.retry', agent=self.role, task_id=self.task_key, pilot=self.pilot, action=action,
                      attempt=i + 1, error=res.text[:160])
                await asyncio.sleep(d)
                await self._reconnect()
                res = await self._raw(tool, args, timeout)
        self.calls += 1
        # server may expect the named parameter instead of the generic `id`
        if res.failed and action in ALIASES and 'id' in params \
                and re.search(r'required|missing|param|argument|unexpected|unknown', res.text, re.I):
            alt = dict(args)
            alt[ALIASES[action]] = alt.pop('id')
            res = await self._raw(tool, alt, timeout)
        # one-action-per-tick rate limit: wait out the tick and retry (max 3x)
        for _ in range(3):
            if res.failed and re.search(r'rate.?limit|per tick|too fast|try again|wait', res.text, re.I) and mutation:
                await asyncio.sleep(11)
                res = await self._raw(tool, args, timeout)
            else:
                break
        # expired session: re-login once, then retry
        if res.failed and re.search(r'not logged in|session.*(expired|invalid|not found)|login required', res.text, re.I):
            await self._login()
            res = await self._raw(tool, args, timeout)
        limit = 700 if mutation else 220
        event('mcp.call', agent=self.role, task_id=self.task_key, pilot=self.pilot, tool=tool, action=action,
              args={k: v for k, v in params.items()}, ok=not res.failed, server=res.text[:limit],
              mutation=mutation)
        try:
            db.action_log(self.pilot, self.task_key, tool, action, params, not res.failed, res.text)
        except Exception:
            pass
        return res


def make_game(pilot: str, role: str, task_key: str = None):
    """Factory: MAS_FAKE=1 uses the offline simulator (for local tests only)."""
    if os.environ.get('MAS_FAKE') == '1':
        from .fakegame import FakeGame
        return FakeGame(pilot, role, task_key)
    return Game(pilot, role, task_key)
