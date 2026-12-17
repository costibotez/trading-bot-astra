"""Private Postgres checkpoints for Astra's finite paper studies."""
import gzip
import hashlib
import json
import os
import sqlite3
import psycopg

from cloud_model import Collector
from cloud_report import build

STUDIES = ('trend', 'selective', 'stocks', 'gold')
# Only the active daemon may write. A dedicated unpooled connection holds the
# advisory lock, including across transactions, until shutdown or failover.
LOCK = 631358133
SCHEMA = """
CREATE TABLE IF NOT EXISTS astra_config (
    id int PRIMARY KEY CHECK (id=1), active boolean NOT NULL DEFAULT false,
    first_slot int, activated_at timestamptz
);
INSERT INTO astra_config(id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS astra_initial (
    study text PRIMARY KEY, content bytea NOT NULL, digest text NOT NULL, slot int NOT NULL
);
CREATE TABLE IF NOT EXISTS astra_observations (
    study text REFERENCES astra_initial(study), slot int, sample bytea NOT NULL,
    captured_at timestamptz DEFAULT now(), PRIMARY KEY(study, slot)
);
CREATE TABLE IF NOT EXISTS astra_publications (
    name text PRIMARY KEY, payload bytea NOT NULL, updated_at timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS astra_runtime (
    name text PRIMARY KEY, info jsonb NOT NULL, updated_at timestamptz DEFAULT now()
);
"""


def connect():
    return psycopg.connect(os.environ['DATABASE_URL_UNPOOLED'], connect_timeout=10,
                           autocommit=True, keepalives=1, keepalives_idle=30,
                           keepalives_interval=10, keepalives_count=3)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def publish(conn, files):
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO astra_publications(name,payload) VALUES (%s,%s)
            ON CONFLICT(name) DO UPDATE SET payload=excluded.payload, updated_at=now()
        """, [(name, gzip.compress(data, compresslevel=3, mtime=0)) for name, data in files.items()])


def status(conn, name, **info):
    conn.execute("""
        INSERT INTO astra_runtime(name, info) VALUES (%s, %s::jsonb)
        ON CONFLICT(name) DO UPDATE SET info=excluded.info,updated_at=now()
    """, (name, json.dumps(info)))


def restore(conn, name):
    src, expected = conn.execute("SELECT content,digest FROM astra_initial WHERE study=%s", (name,)).fetchone()
    raw = gzip.decompress(src)
    if digest(raw) != expected:
        raise ValueError('Initial database checksum mismatch')
    db = sqlite3.connect(':memory:')
    db.deserialize(raw)
    rows = conn.execute("SELECT slot,sample FROM astra_observations WHERE study=%s ORDER BY slot", (name,))
    sql = 'INSERT INTO samples VALUES (?,?,?)' if name in ('live','selective') else 'INSERT INTO samples VALUES (?,?)'
    with db:
        for slot, body in rows:
            record = json.loads(gzip.decompress(body))
            if record[0] != slot:
                raise ValueError('Invalid slot')
            db.execute(sql, record)
    return db


def combined(conn):
    reports = {name[:-5]: json.loads(gzip.decompress(data)) for name,data in conn.execute(
        'SELECT name,payload FROM astra_publications WHERE name=ANY(%s)',
        ([s+'.json' for s in STUDIES],))}
    return json.dumps(build(reports), allow_nan=False).encode()


def save(conn, collector, changed, first_slot):
    name = collector.name
    files = collector.exports()
    if name == 'trend' and first_slot is not None:
        import challenger
        files.update(challenger.exports(collector.db, first_slot))
    # Serialize publications so that the summary always reflects committed
    # portfolios, even when two symbols close on the same second.
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK+1,))
        slot = collector.last_slot
        if changed:
            row = collector.db.execute('SELECT * FROM samples WHERE slot=?', (slot,)).fetchone()
            conn.execute('INSERT INTO astra_observations(study,slot,sample) VALUES (%s,%s,%s)',
                         (name,slot,gzip.compress(json.dumps(row).encode())))
        publish(conn, files)
        publish(conn, {'report.json':combined(conn)})
        report = collector.report()
        status(conn, name, slot=slot, through=report['through'], observed=report['observed'],
               missed=report['missed'], error=report['error'], complete=report['complete'],
               due=collector.due().isoformat() if collector.due() else None,
               deployment=os.environ.get('VERCEL_DEPLOYMENT_ID','cloud'))
