"""One Vercel daemon, independent observation threads, shared Postgres checkpoints."""
import os
import signal
import threading
from concurrent.futures import ThreadPoolExecutor
import cloud_trials

import equities
import selective_run
import trend_run
from cloud_store import STUDIES, LOCK, Collector, connect, restore, save, status
from live import utc_now

stop = threading.Event()


def probe(name):
    try:
        if name=='trend':
            result=trend_run.snapshot(True,{})
            return {'symbols':sorted(result['books'])}
        if name=='selective':
            quotes=selective_run.sample()
            if not all(q['price_usd'] and q['reference_usd'] for q in quotes):
                raise ValueError('Missing comparison price')
            return {'symbols':[q['token'] for q in quotes]}
        def check(symbol):
            data=equities.chart(symbol,True)
            return data['timestamp'][-1]
        return equities.fetch_all(equities.ALLOCATIONS[name],check)
    except Exception as exc:
        return {'error':type(exc).__name__, 'detail':str(exc)[:100]}


def run_one(name, first_slot):
    while not stop.is_set():
        try:
            with connect() as conn:
                # A session-scoped lease fences workers even across rolling
                # deployments. The publishing connection also owns the lease.
                if not conn.execute('SELECT pg_try_advisory_lock(%s)',(LOCK+10+STUDIES.index(name),)).fetchone()[0]:
                    stop.wait(2)
                    continue
                model=Collector(name,restore(conn,name))
                print(name, 'resumed at', model.last_slot, flush=True)
                save(conn,model,False,first_slot)
                was_open=equities.market_open(utc_now())
                while not stop.is_set():
                    due=model.due()
                    if due is None:
                        print(name, 'finished',model.last_slot,flush=True)
                        if name=='trend':
                            cloud_trials.run(conn,stop,first_slot)
                        return
                    now=utc_now()
                    if name in ('stocks','gold') and was_open!=equities.market_open(now):
                        was_open=not was_open
                        save(conn,model,False,first_slot)
                    if due>now:
                        stop.wait(min(30,(due-now).total_seconds()))
                        if (due-now).total_seconds()>35:
                            conn.execute('SELECT 1')
                        continue
                    changed=model.tick(now)
                    save(conn,model,changed,first_slot)
                    print(name, 'slot',model.last_slot, 'recorded' if changed else 'waiting',
                          'missed',model.report()['missed'],flush=True)
        except Exception as e:
            # Never log database connection strings.
            print(name, type(e).__name__, 'retrying',flush=True)
            stop.wait(3)


def main():
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    while not stop.is_set():
        try:
            with connect() as conn:
                conn.execute(cloud_trials.SCHEMA)
                cloud_trials.update_list(conn)
                active,first_slot=conn.execute('SELECT active,first_slot FROM astra_config WHERE id=1').fetchone()
                if not active:
                    with ThreadPoolExecutor(4) as pool:
                        probes=dict(zip(STUDIES,pool.map(probe,STUDIES)))
                    status(conn,'preflight',checks=probes, deployment=os.environ.get('VERCEL_DEPLOYMENT_ID','cloud'))
                    print('Feed checks',probes,flush=True)
                    while not active and not stop.wait(2):
                        active,first_slot=conn.execute('SELECT active,first_slot FROM astra_config WHERE id=1').fetchone()
            if active:
                with ThreadPoolExecutor(4) as pool:
                    threads=[pool.submit(run_one,n,first_slot) for n in STUDIES]
                    for job in threads:
                        job.result()
                stop.wait()
        except Exception as exc:
            print('Startup',type(exc).__name__,flush=True)
            stop.wait(3)


if __name__=='__main__':
    main()
