"""Interactive workbook demo. Never use this adapter for the public scorer."""
from pathlib import Path
import sqlite3
import sys
from offline import inspect_sqlite
from practice import load
from engine import lookup


def main():
    root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent.parent/'private'
    db = sqlite3.connect(':memory:')
    load(db, root, '?')
    cat = inspect_sqlite(db)
    history = []
    print('\nQueryRelay  |  Local practice chat\nTry "Show me your cheapest sofa" or "Bento chair kitna stock hai Saket mein?"')
    print('Type /reset for a new conversation or /quit to leave.')
    while True:
        try:
            q = input('\nYou > ').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q == '/quit':
            break
        if q == '/reset':
            history.clear()
            continue
        if not q:
            continue
        try:
            result = lookup(cat,db,q,history,'?',currency='Rs')
        except (ValueError, TypeError, sqlite3.Error):
            print('I could not verify that. A team member will help you.')
            continue
        print('\n'+result['answer'])
        if not result['handoff']:
            history = [*history[-2:],q]


if __name__=='__main__':
    main()
