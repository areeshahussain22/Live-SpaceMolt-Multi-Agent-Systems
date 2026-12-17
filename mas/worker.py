"""A2A worker server. One process per role:  python -m mas.worker mining|trading

* Message in : JSON text {"task_key": str, "kind": str, "params": {...}}
* Stream out : WORKING status updates (human-readable progress), then one JSON artifact (the result),
               then COMPLETED / FAILED.
* Idempotency: results are stored per task_key in SQLite. Re-sending a finished task_key replays the stored
               result and performs NO game actions. Re-sending an unfinished/failed key re-runs the handler,
               which is observation-driven and skips work already confirmed by the game.
"""
import asyncio
import json
import sys

import uvicorn
from a2a.helpers.proto_helpers import new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from starlette.applications import Starlette

from . import db
from .config import PILOTS, PORTS
from .game import Forbidden, make_game
from .log import event, say, setup_console
from .roles import Ctx, HANDLERS

TASK_TIMEOUT = 45 * 60
ROLE_BLURB = {
    'mining': 'Mines ore on pilot A and completes mining missions at the Grand Exchange.',
    'trading': 'Buys and sells on the Grand Exchange market on pilot B to complete participation missions.'}


def _txt(obj) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)


class WorkerExecutor(AgentExecutor):
    def __init__(self, role: str):
        self.role = role
        self.pilot = PILOTS[role]
        self.running = set()
        n = db.exec_mark_interrupted(role)
        say(role, 'worker up; any task left "running" by a previous process was marked interrupted')

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        if not context.current_task:                                 # A2A 1.x: a Task must be enqueued first
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
        up = TaskUpdater(event_queue, context.task_id, context.context_id)
        try:
            req = json.loads(context.get_user_input())
            key, kind, params = req['task_key'], req['kind'], req.get('params') or {}
        except Exception as e:
            await up.failed(up.new_agent_message([new_text_part(f'bad request (need JSON task_key/kind/params): {e}')]))
            return

        handler = HANDLERS[self.role].get(kind)
        if handler is None:
            await up.failed(up.new_agent_message([new_text_part(f'unknown kind {kind!r} for {self.role}')]))
            return

        prev = db.exec_get(key)
        if prev and prev['status'] == 'done':                       # idempotent replay: no game actions
            result = json.loads(prev['result'])
            event('task.replayed', agent=self.role, task_id=key)
            say(self.role, f'{key}: already done -> replaying stored result (no game actions)')
            await up.start_work(up.new_agent_message([new_text_part('replaying stored result')]))
            await self._publish(up, result, replay=True)
            await up.complete(up.new_agent_message([new_text_part('done (replayed)')]))
            return
        if key in self.running:
            await up.failed(up.new_agent_message([new_text_part(f'{key} is already running')]))
            return

        self.running.add(key)
        db.exec_start(key, self.role)
        event('task.start', agent=self.role, task_id=key, kind=kind, resumed=bool(prev))
        say(self.role, f'{key}: start {kind}' + (f' (re-run after {prev["status"]})' if prev else ''))
        await up.start_work(up.new_agent_message([new_text_part(f'started {kind}')]))

        async def progress(msg):
            db.exec_progress(key, msg)
            await up.update_status(_WORKING, up.new_agent_message([new_text_part(msg)]))

        try:
            async with make_game(self.pilot, self.role, key) as game:
                ctx = Ctx(game, self.pilot, self.role, key, progress)
                result = await asyncio.wait_for(handler(ctx, params), TASK_TIMEOUT)
            result['task_key'] = key
            db.exec_finish(key, 'done' if result.get('ok') else 'incomplete', result)
            event('task.finish', agent=self.role, task_id=key, ok=bool(result.get('ok')))
            await self._publish(up, result)
            if result.get('ok'):
                await up.complete(up.new_agent_message([new_text_part('completed')]))
            else:
                await up.failed(up.new_agent_message([new_text_part('finished but not all objectives were met')]))
        except Forbidden as e:
            db.exec_finish(key, 'failed', {'ok': False, 'error': f'forbidden: {e}'})
            event('task.forbidden', agent=self.role, task_id=key, error=str(e))
            await up.failed(up.new_agent_message([new_text_part(f'REJECTED by safety policy: {e}')]))
        except asyncio.CancelledError:
            db.exec_finish(key, 'interrupted', {'ok': False, 'error': 'cancelled'})
            raise
        except Exception as e:
            err = f'{type(e).__name__}: {str(e)[:300]}'
            db.exec_finish(key, 'failed', {'ok': False, 'error': err})
            event('task.error', agent=self.role, task_id=key, error=err)
            say(self.role, f'{key}: FAILED {err}')
            await up.failed(up.new_agent_message([new_text_part(err)]))
        finally:
            self.running.discard(key)

    async def _publish(self, up: TaskUpdater, result: dict, replay: bool = False):
        await up.add_artifact([new_text_part(_txt(result), media_type='application/json')], name='result',
                              last_chunk=True)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        up = TaskUpdater(event_queue, context.task_id, context.context_id)
        await up.cancel()


from a2a.types.a2a_pb2 import TaskState  # noqa: E402
_WORKING = TaskState.TASK_STATE_WORKING


def build_app(role: str):
    port = PORTS[role]
    card = AgentCard(
        name=f'spacemolt-{role}-agent', description=ROLE_BLURB[role], version='1.0.0',
        supported_interfaces=[AgentInterface(url=f'http://127.0.0.1:{port}/', protocol_binding='JSONRPC',
                                             protocol_version='1.0')],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=['text/plain'], default_output_modes=['application/json'],
        skills=[AgentSkill(id=k, name=k, description=f'{role} task {k}', tags=[role])
                for k in HANDLERS[role]])
    handler = DefaultRequestHandler(agent_executor=WorkerExecutor(role), task_store=InMemoryTaskStore(),
                                    agent_card=card)
    routes = create_agent_card_routes(card) + create_jsonrpc_routes(handler, '/')
    return Starlette(routes=routes)


def main():
    setup_console()
    role = sys.argv[1] if len(sys.argv) > 1 else ''
    if role not in PILOTS:
        sys.exit(f'usage: python -m mas.worker {"|".join(PILOTS)}')
    say(role, f'serving A2A on http://127.0.0.1:{PORTS[role]}/  (pilot {PILOTS[role]})')
    uvicorn.run(build_app(role), host='127.0.0.1', port=PORTS[role], log_level='warning')


if __name__ == '__main__':
    main()
