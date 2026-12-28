"""Import the supplied workbook into an empty development database."""
import datetime as dt
import os
from pathlib import Path
import sys
import zipfile
import xml.etree.ElementTree as ET


def sheets(path):
    with zipfile.ZipFile(path) as book:
        def xml(item):
            return ET.fromstring(book.read('xl/' + item + '.xml'))
        strings = [''.join(x.itertext()) for x in xml('sharedStrings')]
        for i, sheet in enumerate(xml('workbook').find('{*}sheets'), 1):
            name = sheet.get('name')
            if name.lower() == 'readme':
                continue
            rows = []
            for row in xml(f'worksheets/sheet{i}').find('{*}sheetData'):
                values = {}
                for cell in row:
                    column = ''.join(x for x in cell.get('r') if x.isalpha())
                    value = cell.findtext('{*}v')
                    if value is None:
                        continue
                    if cell.get('t') == 's':
                        value = strings[int(value)]
                    elif cell.get('t') == 'b':
                        value = bool(int(value))
                    elif cell.get('s') == '1':
                        value = (dt.date(1899, 12, 30) + dt.timedelta(days=float(value))).isoformat()
                    else:
                        value = int(value)
                    values[column] = value
                if not rows:
                    keys = list(values)
                rows.append(tuple(values.get(k) for k in keys))
            yield name, rows[0], rows[1:]


def load(db, folder, marker):
    for statement in (folder / 'practice_schema.sql').read_text().split(';'):
        if statement.strip():
            db.execute(statement)
    for table, headers, rows in sheets(folder / 'grihasta_practice_data.xlsx'):
        if not all(n.isidentifier() for n in (table, *headers)):
            raise ValueError('Invalid header')
        with_cursor = db.cursor()
        with_cursor.executemany(f'INSERT INTO "{table}" ({",".join(headers)}) VALUES ({",".join([marker]*len(headers))})', rows)
        with_cursor.close()
        print(table, len(rows))


if __name__ == '__main__':
    import psycopg
    with psycopg.connect(os.environ['PRACTICE_URL']) as conn:
        load(conn, Path(sys.argv[1]), '%s')
