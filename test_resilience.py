import time
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from starlette.testclient import TestClient
import api
from engine import HAND
from catalog import connection


class Resilience(unittest.TestCase):
    def test_private_host_and_bad_inputs(self):
        with self.assertRaises(ValueError):
            connection('postgresql://user@10.0.0.3/test')
        with TestClient(api.app) as c:
            for payload in [b'bad json',b'{}',b'a'*17000]:
                self.assertEqual(c.post('/chat',content=payload).json(),HAND)
            self.assertEqual(c.post('/connect',json={'db_url':'bad'}).status_code,400)

    def test_errors_and_timeouts(self):
        def slow(*args):
            time.sleep(.15)
            return {'answer':'late','handoff':False}
        with TestClient(api.app) as c, patch.dict(api.sources,{'fake':'fake'}):
            with patch.object(api,'register',slow),patch.object(api,'CONNECT_LIMIT',.015):
                self.assertEqual(c.post('/connect',json={'db_url':'test'}).status_code,400)
            for effect in [slow, RuntimeError('secret')]:
                with patch.object(api,'answer',side_effect=effect),patch.object(api,'CHAT_LIMIT',.015):
                    r=c.post('/chat',json=dict(source_id='fake',session_id='timeout',message='test'))
                    self.assertEqual(r.status_code,200)
                    self.assertEqual(r.json(),HAND)

    def test_parallel_sources_and_sessions(self):
        def respond(src,msg,history):
            return dict(answer=src+' '+' '.join([*history,msg]),handoff=False)
        with TestClient(api.app) as c, patch.object(api,'register',lambda url:url),patch.object(api,'answer',respond):
            def conversation(i):
                src=str(i)
                sid=c.post('/connect',json={'db_url':src}).json()['source_id']
                for turn in ('first','next'):
                    r=c.post('/chat',json=dict(source_id=sid,session_id='same',message=turn))
                    self.assertEqual(r.json()['answer'],src+(' first' if turn=='first' else ' first next'))
                return sid
            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(len(set(pool.map(conversation,range(16)))),16)
