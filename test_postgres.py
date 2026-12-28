"""Integration test against a dedicated disposable database."""
import os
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
        with TestClient(app) as c:
            source = c.post('/connect',json={'db_url':url}).json()['source_id']
            def ask(message, session='alpha'):
                response = c.post('/chat',json=dict(source_id=source,session_id=session,message=message))
                self.assertEqual(response.status_code,200)
                return response.json()
            self.assertIn('confirmed',ask('Where is my booking 749?')['answer'])
            self.assertEqual(ask('What items are in it?'),{'answer':'Moonlight (Balcony) at 1,450','handoff':False})
            self.assertTrue(ask('What items are in it?', 'beta')['handoff'])
