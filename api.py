"""Two public scoring routes. Use one async worker per deployment."""
import asyncio
import secrets
from threading import Lock
import os
from pathlib import Path
from starlette.responses import FileResponse
from collections import OrderedDict
from contextlib import closing

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from catalog import connection, discover
from engine import HAND, lookup

CONNECT_LIMIT = 54
CHAT_LIMIT = 26
sources = OrderedDict()
sessions = OrderedDict()


def register(url):
    with closing(connection(url)) as db:
        schema = discover(db)
        if not schema.columns:
            raise ValueError('No accessible tables')
        return url, schema


def answer(source, message, history):
    if source is practice_source:
        db, schema = source
        with practice_lock:
            return lookup(schema,db,message,history,'?',currency='Rs')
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
        source = await asyncio.wait_for(asyncio.to_thread(register, url), CONNECT_LIMIT)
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
        async with asyncio.timeout(CHAT_LIMIT):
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


practice_lock = Lock()
practice_source = None
if os.getenv('LOCAL_WORKBOOK') == '1':
    from offline import inspect_sqlite, load, sqlite3
    db = sqlite3.connect(':memory:', check_same_thread=False)
    load(db, Path(__file__).resolve().parent.parent/'private', '?')
    db.execute('PRAGMA query_only=ON')
    practice_source = (db, inspect_sqlite(db))
    sources['practice'] = practice_source


async def home(request):
    return FileResponse(Path(__file__).with_name('index.html'), headers={
        'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
        'Content-Security-Policy':"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})


async def mode(request):
    return JSONResponse({'practice':practice_source is not None})


app = Starlette(routes=[Route('/connect',connect,methods=['POST']),
                        Route('/chat',chat,methods=['POST']), Route('/',home), Route('/health',health), Route('/mode',mode)])
