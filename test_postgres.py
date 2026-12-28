"""Integration test against a dedicated disposable database."""
import os
from time import monotonic
from concurrent.futures import ThreadPoolExecutor
from catalog import connection
import unittest
import psycopg
from starlette.testclient import TestClient
from api import app


@unittest.skipUnless(os.getenv('TEST_PG'), 'Requires disposable PostgreSQL')
class PostgresTest(unittest.TestCase):
    def test_database(self):
        url = os.environ['TEST_PG']
        with psycopg.connect(url) as db:
            db.execute("""
                CREATE TABLE bookings(id integer PRIMARY KEY, status text);
                CREATE TABLE shows(id integer PRIMARY KEY, title text);
                CREATE TABLE passes(id integer PRIMARY KEY, show_id int REFERENCES shows, size text);
                CREATE TABLE booking_lines(id integer PRIMARY KEY, booking_id int REFERENCES bookings,
                    pass_id int REFERENCES passes, unit_price numeric);
                INSERT INTO bookings VALUES(749,'confirmed');
                INSERT INTO shows VALUES(91,'Moonlight');
                INSERT INTO passes VALUES(73,91,'Balcony');
                INSERT INTO booking_lines VALUES(11,749,73,1450);
            """)
        with connection(url) as conn:
            self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()[0],'on')
        with TestClient(app) as c:
            def register(i):
                start = monotonic()
                response = c.post('/connect',json={'db_url':url})
                self.assertLess(monotonic()-start,60)
                self.assertEqual(response.status_code,200)
                self.assertEqual(set(response.json()),{'source_id'})
                return response.json()['source_id']
            with ThreadPoolExecutor(3) as pool:
                ids = list(pool.map(register,range(3)))
            self.assertEqual(len(set(ids)),3)
            def run(i):
                start = monotonic()
                response = c.post('/chat',json=dict(source_id=ids[i%3],session_id=str(i%12),
                                                      message='Where is my booking 749?'))
                elapsed = monotonic()-start
                self.assertLess(elapsed,30)
                self.assertEqual(response.status_code,200)
                self.assertIn('confirmed',response.json()['answer'])
                self.assertIs(response.json()['handoff'],False)
                return elapsed
            with ThreadPoolExecutor(12) as pool:
                times = list(pool.map(run,range(200)))
            print('Postgres 200 requests, maximum seconds',max(times))
            source = c.post('/connect',json={'db_url':url}).json()['source_id']
            def ask(message, session='alpha'):
                response = c.post('/chat',json=dict(source_id=source,session_id=session,message=message))
                self.assertEqual(response.status_code,200)
                return response.json()
            self.assertIn('confirmed',ask('Where is my booking 749?')['answer'])
            self.assertEqual(ask('What items are in it?'),{'answer':'Moonlight (Balcony) at 1,450','handoff':False})
            self.assertTrue(ask('What items are in it?', 'beta')['handoff'])
