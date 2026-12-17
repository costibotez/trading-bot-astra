"""Complete the first challenger, then run isolated, fixed-rule forward weeks."""
import csv
import gzip
import io
import json
import sqlite3
from datetime import timedelta
from decimal import Decimal

import challenger
import trials
from cloud_model import Collector
from cloud_store import digest, publish, restore, status
from live import iso, utc_now
from engine import cents

SCHEMA = """
CREATE TABLE IF NOT EXISTS astra_trials (
    number int PRIMARY KEY, policy jsonb NOT NULL, summary jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS astra_notification (
    id int PRIMARY KEY CHECK(id=1), trial int NOT NULL,
    result jsonb NOT NULL, verified_at timestamptz DEFAULT now(), sent_at timestamptz
);
"""


def reconciled(files):
    """Verify paired closed fills independently of the summary's cash total."""
    summary = json.loads(files['challenger.json'])
    if not trials.qualifies(summary):
        return False
    opened = {}
    pnl = Decimal(0)
    count = 0
    for row in csv.DictReader(io.StringIO(files['challenger-ledger.csv'].decode())):
        if row['account']!='challenger' or row['action'] not in ('Entry','Exit'):
            continue
        symbol=row['symbol']
        price,units,fee = (Decimal(row[k]) for k in ('price','units','fee'))
        amount=price*units
        if price<=0 or units<=0 or fee<0:
            return False
        if row['action']=='Entry':
            if symbol in opened:
                return False
            opened[symbol]=(units,amount+fee)
        else:
            if symbol not in opened:
                return False
            original,basis=opened.pop(symbol)
            profit=amount-fee-basis
            if original!=units or abs(profit-Decimal(row['pnl']))>Decimal('0.000001'):
                return False
            pnl+=profit
            count+=1
    a=summary['challenger']
    return not opened and count==a['trades'] and cents(pnl)==Decimal(str(a['pnl']))


def empty_trial(start):
    db=sqlite3.connect(':memory:')
    with db:
        db.execute('CREATE TABLE session (start TEXT NOT NULL)')
        db.execute('CREATE TABLE samples (slot INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        db.execute('INSERT INTO session VALUES (?)',(iso(start),))
    return db


def update_list(conn):
    summaries=[row[0] for row in conn.execute('SELECT summary FROM astra_trials ORDER BY number')]
    publish(conn, {'trials.json':json.dumps({'trials':summaries},allow_nan=False).encode()})


def finish(conn, number, files):
    result=json.loads(files['challenger.json'])
    if not trials.qualifies(result):
        return False
    if not reconciled(files):
        raise ValueError('Challenger fills do not reconcile')
    conn.execute('''INSERT INTO astra_notification(id,trial,result) VALUES(1,%s,%s::jsonb)
        ON CONFLICT(id) DO NOTHING''',(number,json.dumps(result)))
    status(conn,'trials',verified=number, state='finished')
    return True


def persist(conn,number,model,policy,changed):
    files=trials.exports(model.db,policy)
    summary=json.loads(files['challenger.json'])
    name=f'trial-{number}'
    with conn.transaction():
        if changed:
            slot=model.last_slot
            row=model.db.execute('SELECT * FROM samples WHERE slot=?',(slot,)).fetchone()
            conn.execute('INSERT INTO astra_observations(study,slot,sample) VALUES (%s,%s,%s)',
                         (name,slot,gzip.compress(json.dumps(row).encode())))
        summary.update(number=number,qualified=trials.qualifies(summary))
        conn.execute('''INSERT INTO astra_trials VALUES (%s,%s::jsonb,%s::jsonb)
            ON CONFLICT(number) DO UPDATE SET summary=excluded.summary''',
            (number,json.dumps(policy),json.dumps(summary)))
        publish(conn,{name+'-ledger.csv':files['challenger-ledger.csv']})
        update_list(conn)
        status(conn,'trials',number=number,slot=model.last_slot,through=summary['through'])
        if summary['complete']:
            finish(conn,number,files)


def run(conn,stop,first_slot):
    """Called only after the Kraken study ends and while holding its worker lease."""
    if conn.execute('SELECT 1 FROM astra_notification').fetchone():
        return
    while not stop.is_set():
        last=conn.execute('SELECT number,policy,summary FROM astra_trials ORDER BY number DESC LIMIT 1').fetchone()
        if last is None:
            files=challenger.exports(restore(conn,'trend'),first_slot)
            previous=json.loads(files['challenger.json'])
            if not previous['complete']:
                raise ValueError('First challenger ongoing')
            if finish(conn,0,files):
                return
            number=1
        else:
            number,policy,previous=last
            if previous['qualified']:
                return
            if previous['complete']:
                number+=1
        name=f'trial-{number}'
        if previous['complete']:
            policy=trials.next_policy(previous)
            db=empty_trial(utc_now()+timedelta(seconds=10))
            raw=db.serialize()
            with conn.transaction():
                conn.execute('INSERT INTO astra_initial VALUES(%s,%s,%s,-1)',(name,gzip.compress(raw),digest(raw)))
                model=Collector('trend',db)
                persist(conn,number,model,policy,False)
        else:
            model=Collector('trend',restore(conn,name))
        while not stop.is_set() and model.due() is not None:
            delay=(model.due()-utc_now()).total_seconds()
            if delay>0:
                stop.wait(min(delay,30))
                if delay>35:
                    conn.execute('SELECT 1')
                continue
            if model.tick(utc_now()):
                persist(conn,number,model,policy,True)
