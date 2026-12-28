"""Offline exercise of the query engine, without a PostgreSQL server."""
from pathlib import Path
import json
import sqlite3
import sys
from catalog import Catalog, quote
from engine import lookup
from practice import load


def inspect_sqlite(db):
    cat = Catalog({}, {}, {}, [])
    for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if t == 'customers':
            continue
        cat.paths[t] = quote(t)
        info = db.execute('PRAGMA table_info('+quote(t)+')').fetchall()
        cat.columns[t] = {r[1]:r[2] for r in info}
        cat.primary[t] = [r[1] for r in info if r[5]]
    for t in cat.columns:
        for _,_,other,key,ref,*_ in db.execute('PRAGMA foreign_key_list('+quote(t)+')'):
            if other in cat.columns:
                cat.edges.append((t,other,[(key,ref or cat.primary[other][0])]))
    cat.infer()
    return cat


if __name__ == '__main__':
    root = Path(sys.argv[1])
    db = sqlite3.connect(':memory:')
    load(db, root, '?')
    cat = inspect_sqlite(db)
    history = {}
    for item in json.loads((root/'practice_examples.json').read_text()):
        turns = history.setdefault(item['session_id'], [])
        message = item['message']
        result = lookup(cat,db,message,turns,'?',currency='Rs')
        print(item['no'],result['answer'].replace('\n',' / ')[:210])
        turns.append(message)
