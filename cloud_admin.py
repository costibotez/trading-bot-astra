"""Run from the project folder, with production credentials injected by Vercel CLI."""
import argparse
import gzip
import json
import sqlite3
from pathlib import Path

import challenger
import trials
from cloud_trials import reconciled
from app import simulations
from cloud_store import (STUDIES, LOCK, Collector, connect, digest, restore, publish,
                         combined, SCHEMA)
from live import read_session, utc_now
from trend import HOUR, STEP

ROOT = Path(__file__).resolve().parent
ALL = STUDIES + ('live',)


def snapshot(name):
    path = ROOT / 'data' / (name+'.sqlite3')
    db = sqlite3.connect(':memory:')
    with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as origin:
        origin.backup(db)
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise ValueError('Invalid local database')
    return db


def same_history(db, cloud):
    if db.execute('select * from session').fetchall() != cloud.execute('select * from session').fetchall():
        return False
    latest = db.execute('select max(slot) from samples').fetchone()[0]
    return (db.execute('select * from samples order by slot').fetchall() ==
            cloud.execute('select * from samples where slot<=? order by slot',(latest,)).fetchall())


def seed(conn, activate):
    with conn.transaction():
        conn.execute(SCHEMA)
        conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK+1,))
        if conn.execute('SELECT active FROM astra_config WHERE id=1 FOR UPDATE').fetchone()[0]:
            raise ValueError('Active study cannot be reseeded')
        backup = ROOT / 'backups' / utc_now().strftime('%Y%m%d-%H%M%S')
        backup.mkdir(parents=True,exist_ok=False,mode=0o700)
        # Read the shortest-interval study last to minimize the handover delay.
        for name in ('live', 'stocks', 'gold', 'trend', 'selective'):
            if activate and name=='live':
                if not same_history(snapshot(name), restore(conn,name)):
                    raise ValueError('Archive changed')
                continue
            db = snapshot(name)
            latest = db.execute('select max(slot) from samples').fetchone()[0]
            raw = db.serialize()
            (backup/(name+'.sqlite3')).write_bytes(raw)
            conn.execute("""INSERT INTO astra_initial VALUES (%s,%s,%s,%s)
                ON CONFLICT(study) DO UPDATE SET content=excluded.content,
                digest=excluded.digest, slot=excluded.slot""",
                (name,gzip.compress(raw,compresslevel=3),digest(raw),latest))
            check = restore(conn,name)
            if not same_history(db,check):
                raise ValueError('Database verification failed')
            if name == 'live':
                files = {f.name:f.read_bytes() for f in (ROOT/'exports').iterdir()
                         if f.suffix in ('.csv','.json') and f.name.startswith(
                             ('live-', 'simulation-', 'comparison.', 'matched-', 'selective-baseline.', 'selective-conservative.'))}
                files.update({'live.json':json.dumps(read_session(),default=float,allow_nan=False).encode(),
                              'simulation.json':json.dumps(simulations(),default=float,allow_nan=False).encode()})
            else:
                model = Collector(name,check)
                files = model.exports()
                if name=='trend':
                    first_slot = (max(latest, (utc_now()-model.start)//STEP)//HOUR+1)*HOUR
            publish(conn,files)
            print(name, 'verified through slot',latest,'sha256',digest(raw)[:16],flush=True)
        publish(conn, {'report.json':combined(conn)})
        if activate:
            conn.execute("UPDATE astra_config SET active=true,activated_at=now(),first_slot=%s WHERE id=1",(first_slot,))
            print('First forward review slot',first_slot)


def verify(conn, directory=None):
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        first=conn.execute('SELECT first_slot FROM astra_config').fetchone()[0]
        published={key:gzip.decompress(data) for key,data in conn.execute('SELECT name,payload FROM astra_publications')}
        for name in ALL:
            db=restore(conn,name)
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Integrity check failed')
            if directory:
                (directory/(name+'.sqlite3')).write_bytes(db.serialize())
            count,slot=db.execute('select count(*),max(slot) from samples').fetchone()
            if name in STUDIES:
                files=Collector(name,db).exports()
                if name=='trend' and first is not None:
                    files.update(challenger.exports(db,first))
                for file,data in files.items():
                    actual = published[file]
                    if actual==data:
                        continue
                    if file in ('gold.json','stocks.json'):
                        expected,seen=json.loads(data),json.loads(actual)
                        # The market may have opened/closed since the last checkpoint.
                        expected['market_open']=seen['market_open']
                        if seen['error']=='Awaiting complete price data':
                            expected['error']=seen['error']
                        if expected==seen:
                            continue
                    raise ValueError('Divergence in '+file)
            print(name, 'verified', count,'records, through slot',slot)
        for key, raw in published.items():
            if key=='report.json' and json.loads(raw)!=json.loads(combined(conn)):
                raise ValueError('Summary mismatch')
            if directory and Path(key).name==key:
                (directory/key).write_bytes(raw)


        if 'trials.json' in published:
            for trial in json.loads(published['trials.json'])['trials']:
                name='trial-'+str(trial['number'])
                db=restore(conn,name)
                outputs=trials.exports(db,trial['policy'])
                expected=json.loads(outputs['challenger.json'])
                if (dict(expected,number=trial['number'],qualified=trials.qualifies(expected))!=trial
                        or outputs['challenger-ledger.csv']!=published[name+'-ledger.csv']):
                    raise ValueError('Trial mismatch: '+name)
                if directory:
                    (directory/(name+'.sqlite3')).write_bytes(db.serialize())
                print(name, 'verified',trial['observed'],'observations')
            row=conn.execute('SELECT trial,result,sent_at FROM astra_notification WHERE id=1').fetchone()
            if row:
                number,result,sent=row
                if number==0:
                    outputs=challenger.exports(restore(conn,'trend'),first)
                else:
                    outputs=trials.exports(restore(conn,'trial-'+str(number)),result['policy'])
                if not reconciled(outputs) or result!=json.loads(outputs['challenger.json']):
                    raise ValueError('Unverified notification')
                print('Verified positive trial',number,'net',result['challenger']['pnl'],'sent',sent)
            else:
                print('No verified positive trial')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('seed','activate','verify','status','backup','mark-sent'))
    args=parser.parse_args()
    with connect() as conn:
        if args.action in ('seed','activate'):
            seed(conn,args.action=='activate')
        elif args.action=='mark-sent':
            verify(conn)
            print('Notifications marked sent',conn.execute(
                'UPDATE astra_notification SET sent_at=now() WHERE id=1 AND sent_at IS NULL').rowcount)
        elif args.action=='status':
            print('active, first slot, activated',conn.execute('SELECT active,first_slot,activated_at FROM astra_config').fetchone())
            for row in conn.execute('SELECT name,info,updated_at FROM astra_runtime ORDER BY name'):
                print(*row)
            for row in conn.execute('SELECT study,slot,(select count(*) from astra_observations o where o.study=i.study) as new from astra_initial i order by study'):
                print(*row)
        else:
            folder=None
            if args.action=='backup':
                folder=ROOT/'backups'/('cloud-'+utc_now().strftime('%Y%m%d-%H%M%S'))
                folder.mkdir(parents=True,exist_ok=False,mode=0o700)
                print(folder)
            verify(conn,folder)


if __name__=='__main__':
    main()
