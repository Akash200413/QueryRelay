"""Read-only database boundary and relationship graph."""
from collections import deque
from dataclasses import dataclass
import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit, unquote, parse_qs

import psycopg


def connection(url):
    u = urlsplit(url)
    if u.scheme not in ('postgres', 'postgresql') or not u.hostname or not u.username:
        raise ValueError('Invalid URL')
    host = u.hostname
    if not re.fullmatch(r'[a-zA-Z0-9.:-]+', host):
        raise ValueError('Invalid host')
    port = u.port or 5432
    local = os.getenv('ALLOW_LOCAL_DB') == '1'
    addresses = [ipaddress.ip_address(a[4][0]) for a in
                 socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    allowed = [a for a in addresses if (a.is_global and not a.is_multicast)
               or (local and a.is_loopback)]
    if not allowed:
        raise ValueError('Private host')
    addr = min(allowed, key=lambda a: a.version)
    mode = parse_qs(u.query).get('sslmode', ['require'])[0]
    if mode not in ('require', 'verify-ca', 'verify-full') and not addr.is_loopback:
        mode = 'require'
    return psycopg.connect(host=host, hostaddr=str(addr), port=port,
        user=unquote(u.username), password=unquote(u.password or ''),
        dbname=unquote(u.path[1:]), sslmode=mode, connect_timeout=5,
        options='-c default_transaction_read_only=on -c statement_timeout=3500 -c search_path=pg_catalog')


def quote(name):
    return '"' + name.replace('"', '""') + '"'


PRIVATE = re.compile(r'password|secret|token|hash|mobile|phone|email|address|card_number|full_name|birth|ssn|salary|passport|aadhaar|customer_name|patient_name|first_name|last_name', re.I)


@dataclass
class Catalog:
    # Real table paths stay separate from the short names used for matching.
    paths: dict
    columns: dict
    primary: dict
    edges: list

    def join(self, wanted):
        seen = {wanted[0]}
        sql = self.paths[wanted[0]] + ' AS ' + quote(wanted[0])
        for goal in wanted[1:]:
            if goal in seen:
                continue
            queue = deque((node, []) for node in sorted(seen))
            visited = set(seen)
            while queue:
                node, path = queue.popleft()
                if node == goal:
                    break
                for a, b, pairs in self.edges:
                    if b == node:
                        a, b, pairs = b, a, [(y, x) for x, y in pairs]
                    if node == a and b not in visited:
                        visited.add(b)
                        queue.append((b, path + [(a, b, pairs)]))
            else:
                raise ValueError('No join path')
            for a, b, pairs in path:
                on = ' AND '.join(f'{quote(a)}.{quote(x)}={quote(b)}.{quote(y)}'
                                  for x, y in pairs)
                sql += f' JOIN {self.paths[b]} AS {quote(b)} ON {on}'
                seen.add(b)
        return sql

    def infer(self):
        for target, keys in self.primary.items():
            if len(keys) != 1:
                continue
            key = keys[0]
            for t, cols in self.columns.items():
                if t == target or any({a, b} == {t, target} for a,b,_ in self.edges):
                    continue
                ref = target.lower().rstrip('s') + '_id' if key == 'id' else key
                if ref.endswith('_id') and ref in cols and ref not in self.primary.get(t, []):
                    self.edges.append((t, target, [(ref, key)]))


def discover(db):
    cat = Catalog({}, {}, {}, [])
    ids = {}
    for oid, schema, name, col, typ in db.execute("""
        SELECT c.oid,n.nspname,c.relname,a.attname,format_type(a.atttypid,a.atttypmod)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE c.relkind IN ('r','p','v') AND NOT c.relispartition
        AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        AND a.attnum>0 AND NOT a.attisdropped AND has_table_privilege(c.oid,'SELECT')
        ORDER BY c.oid,a.attnum"""):
        if re.search(r'(^|_)(customer|user|patient|employee|account|member|client|credential)s?($|_)', name, re.I):
            continue
        alias = ids.setdefault(oid, name if name not in cat.paths else f'{schema}.{name}')
        cat.paths[alias] = quote(schema) + '.' + quote(name)
        cat.columns.setdefault(alias, {})[col] = typ
    for oid, other, keys, refs in db.execute("""
        SELECT conrelid,confrelid,
          ARRAY(SELECT attname FROM unnest(conkey) k JOIN pg_attribute
                ON attrelid=conrelid AND attnum=k),
          ARRAY(SELECT attname FROM unnest(confkey) k JOIN pg_attribute
                ON attrelid=confrelid AND attnum=k)
        FROM pg_constraint WHERE contype IN ('p','f')"""):
        if oid in ids and not other:
            cat.primary[ids[oid]] = keys
        elif oid in ids and other in ids:
            cat.edges.append((ids[oid], ids[other], list(zip(keys, refs))))
    cat.infer()
    return cat
