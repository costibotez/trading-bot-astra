import gzip
import json
import os
import unittest

import test_trials
import trials
from trend import LAST

try:
    import psycopg
except ImportError:
    psycopg = None


@unittest.skipUnless(psycopg, "Install requirements.txt to run the cloud checks")
class CloudTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_trials.TrialsTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_profit_requires_reconciled_ledger(self):
        from cloud_trials import reconciled
        s = self.fixture
        s.append(0)
        s.append(LAST, price=120)
        files = trials.exports(s.db, trials.DEFAULT_POLICY)
        self.assertTrue(reconciled(files))
        files['challenger-ledger.csv'] = b'\n'.join(line for line in files['challenger-ledger.csv'].splitlines()
                                                       if b',challenger,BTC,Exit,' not in line)
        self.assertFalse(reconciled(files))

    @unittest.skipUnless(os.getenv('ASTRA_TEST_DB'), "Opt in to isolated Postgres integration test")
    def test_private_schema_checkpoint_restart_and_qualification(self):
        import cloud_store
        import cloud_trials
        from cloud_model import Collector
        from uuid import uuid4
        with cloud_store.connect() as conn, conn.transaction(force_rollback=True):
            # No shared tables, real data, emails or production job changes.
            schema = 'astra_test_'+uuid4().hex
            conn.execute('CREATE SCHEMA '+schema)
            conn.execute('SET LOCAL search_path TO '+schema)
            conn.execute(cloud_store.SCHEMA)
            conn.execute(cloud_trials.SCHEMA)
            db = cloud_trials.empty_trial(self.fixture.fixture.start)
            image = db.serialize()
            conn.execute("INSERT INTO astra_initial VALUES ('trial-1',%s,%s,-1)",
                         (gzip.compress(image),cloud_store.digest(image)))
            model = Collector('trend',db)
            cloud_trials.persist(conn,1,model,trials.DEFAULT_POLICY,False)
            self.assertIsNone(conn.execute('SELECT trial FROM astra_notification').fetchone())
            for slot,price in ((0,100),(LAST,120)):
                self.fixture.append(slot,price=price)
                event=self.fixture.db.execute('SELECT data FROM samples WHERE slot=?',(slot,)).fetchone()[0]
                db.execute('INSERT INTO samples VALUES (?,?)',(slot,event))
                db.commit()
                model=Collector('trend',db)
                cloud_trials.persist(conn,1,model,trials.DEFAULT_POLICY,True)
                db=cloud_store.restore(conn,'trial-1')
                self.assertEqual(Collector('trend',db).last_slot,slot)
            self.assertEqual(conn.execute('SELECT trial FROM astra_notification').fetchall(),[(1,)])
            files = trials.exports(db,trials.DEFAULT_POLICY)
            cloud_trials.finish(conn,1,files)
            self.assertEqual(conn.execute('SELECT count(*) FROM astra_notification').fetchone(),(1,))
            body = conn.execute("SELECT payload FROM astra_publications WHERE name='trials.json'").fetchone()[0]
            self.assertTrue(json.loads(gzip.decompress(body))['trials'][0]['qualified'])
