"""Two public scoring routes. Use one async worker per deployment."""
import asyncio
import secrets
from collections import OrderedDict
from contextlib import closing

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from catalog import connection, discover
from engine import HAND, lookup

sources = OrderedDict()
sessions = OrderedDict()


def register(url):
    with closing(connection(url)) as db:
        schema = discover(db)
        if not schema.columns:
            raise ValueError('No accessible tables')
        return url, schema


def answer(source, message, history):
    url, schema = source
    with closing(connection(url)) as db:
        return lookup(schema, db, message, history)


async def payload(request, fields):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>16384:
            raise ValueError()
    import json
    data = json.loads(raw)
    if not all(isinstance(data.get(k), str) and data[k].strip() for k in fields):
        raise ValueError()
    return [data[k] for k in fields]


async def connect(request):
    try:
        url, = await payload(request, ['db_url'])
        source = await asyncio.wait_for(asyncio.to_thread(register, url), 54)
        key = secrets.token_urlsafe(24)
        sources[key] = source
        if len(sources)>128:
            sources.popitem(last=False)
        return JSONResponse({'source_id':key})
    except Exception:
        return JSONResponse({'error':'Database connection failed'}, status_code=400)


async def chat(request):
    try:
        sid, session, message = await payload(request, ['source_id','session_id','message'])
        if sid not in sources or len(message)>2000 or len(session)>256:
            return JSONResponse(HAND)
        key = sid,session
        lock, history = sessions.setdefault(key,(asyncio.Lock(),[]))
        sessions.move_to_end(key)
        if len(sessions)>2048:
            sessions.popitem(last=False)
        async with asyncio.timeout(26):
            async with lock:
                result = await asyncio.to_thread(answer,sources[sid],message,tuple(history))
                if not result['handoff']:
                    history.append(message)
                    del history[:-3]
                return JSONResponse(result)
    except Exception:
        return JSONResponse(HAND)


async def health(request):
    return JSONResponse({'ok':True})


app = Starlette(routes=[Route('/connect',connect,methods=['POST']),
                        Route('/chat',chat,methods=['POST']), Route('/',health)])
