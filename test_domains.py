"""Run equivalent customer questions against SQLite and CI PostgreSQL."""
import os
import sqlite3
import unittest

import psycopg
from catalog import discover
from engine import lookup
from offline import inspect_sqlite

DATA = """
CREATE TABLE rooms(id integer primary key, title text, nightly_rate int, rooms_left int);
INSERT INTO rooms VALUES (1,'Garden Suite',2800,3),(2,'Sky Suite',4400,2);
CREATE TABLE dishes(id integer primary key, name text, category text, menu_price int);
INSERT INTO dishes VALUES (1,'Paneer Wrap','Wrap',180),(2,'Tofu Wrap','Wrap',150),(3,'Bean Wrap','Wrap',150);
CREATE TABLE screenings(id integer primary key, title text, ticket_price int, seats_available int);
INSERT INTO screenings VALUES (1,'Orbit',250,7),(2,'Voyage',320,0);
"""


class MoreDomains(unittest.TestCase):
    def check_cases(self, db, cat, marker):
        cases = [
            ('Cheapest suite?', ['Garden Suite','2800'], ['Sky Suite']),
            ('How many suites left?', ['Total available: 5'], []),
            ('How much for 3 nights in Garden Suite?', ['8400'], []),
            ('Show the cheapest wrap', ['Bean Wrap','Tofu Wrap','150'], ['Paneer']),
            ('Wraps under 180', ['Bean Wrap','Tofu Wrap'], ['Paneer']),
            ('Wraps up to 180', ['Paneer Wrap'], []),
            ('How many seats left for Orbit?', ['Total available: 7'], []),
            ('How much for 4 Orbit tickets?', ['1000'], []),
            ('How many seats available for Voyage?', ['Total available: 0'], []),
            ('Show all screenings under 300', ['Orbit'], ['Voyage']),
        ]
        for q, required, forbidden in cases:
            with self.subTest(question=q):
                result = lookup(cat,db,q,marker=marker)
                self.assertFalse(result['handoff'])
                for text in required:
                    self.assertIn(text,result['answer'])
                for text in forbidden:
                    self.assertNotIn(text,result['answer'])

    def test_local(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(DATA)
        self.check_cases(db,inspect_sqlite(db),'?')

    @unittest.skipUnless(os.getenv('TEST_PG'), 'Requires disposable PostgreSQL')
    def test_postgres_domains(self):
        with psycopg.connect(os.environ['TEST_PG']) as db:
            db.execute(DATA)
            self.check_cases(db,discover(db),'%s')
            db.rollback()
    def test_missing_constraints(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(DATA)
        cat = inspect_sqlite(db)
        for q in ('Is the wrap organic?', 'Is Orbit available in Atlantis?',
                  'Warranty for an unspecified product?'):
            self.assertTrue(lookup(cat,db,q,marker='?')['handoff'])
