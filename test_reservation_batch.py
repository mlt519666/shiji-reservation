import unittest
import importlib.util
import customer_auth
import cloud_database
import reservation_batch
import points


@unittest.skipUnless(importlib.util.find_spec('libsql'),'Install libsql==0.1.11 for cloud-driver regression')
class CloudReservations(unittest.TestCase):
    def setUp(self):
        import libsql
        self.db=cloud_database.Connection(libsql.connect(':memory:'))
        customer_auth.initialize(self.db)
        points.initialize(self.db)
        reservation_batch.initialize(self.db)
        self.db.executescript('''
          CREATE TABLE sessions(id INTEGER PRIMARY KEY,capacity INTEGER,held INTEGER DEFAULT 0,location TEXT DEFAULT '门店',
            starts INTEGER,ends INTEGER DEFAULT 0,draft INTEGER DEFAULT 0,paused INTEGER DEFAULT 0);
          CREATE TABLE bookings(id TEXT PRIMARY KEY,user TEXT,session INTEGER,code TEXT UNIQUE,
            status TEXT DEFAULT 'reserved',created INTEGER,UNIQUE(user,session));
          CREATE TABLE stock_logs(session INTEGER,delta INTEGER,held_delta INTEGER,reason TEXT,actor TEXT,created INTEGER);
          CREATE TABLE blocked(user TEXT PRIMARY KEY,reason TEXT);
          CREATE TABLE identity_blocks(kind TEXT,value TEXT);
          CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
          INSERT INTO sessions(id,capacity,starts) VALUES(1,100,1000);
        ''')
        self.requests=[]
        for i in range(500):
            token='token-'+str(i)
            self.db.execute('INSERT INTO customer_sessions VALUES(?,?,?)',
                            (customer_auth.digest(token),'acct:'+str(i),100000))
            self.requests.append((token,1))
        self.db.commit()

    def tearDown(self):self.db.close()

    def run_batch(self,requests=None,current=2000,limited=lambda *_:False):
        return reservation_batch.execute(self.db,requests or self.requests,current,limited)

    def test_500_competitors_and_replay(self):
        result=self.run_batch()
        self.assertEqual([status for status,_ in result].count(200),100)
        self.assertEqual([status for status,_ in result].count(409),400)
        self.assertEqual(len({body['code'] for status,body in result if status==200}),100)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM bookings').fetchone()[0],100)
        self.assertEqual(self.db.execute('SELECT SUM(delta) FROM stock_logs').fetchone()[0],-100)
        replay=self.run_batch(self.requests[:10])
        self.assertEqual([body['code'] for _,body in replay],[body['code'] for _,body in result[:10]])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM stock_logs').fetchone()[0],100)

    def test_auth_blocks_schedule_and_held_capacity(self):
        self.assertEqual(self.run_batch([('invalid',1)])[0][0],401)
        self.assertEqual(self.run_batch(self.requests[:1],100001)[0][0],401)
        self.assertEqual(self.run_batch(self.requests[:1],999)[0][0],409)
        self.assertEqual(self.run_batch([('token-0',999)])[0][0],404)
        self.assertEqual(self.run_batch(self.requests[:1],limited=lambda *_:True)[0][0],429)
        self.db.execute("INSERT INTO blocked VALUES('acct:0','blocked')");self.db.commit()
        self.assertEqual(self.run_batch(self.requests[:1])[0][0],403)
        self.db.execute('UPDATE sessions SET held=99');self.db.commit()
        result=self.run_batch(self.requests[1:])
        self.assertEqual([status for status,_ in result].count(200),1)

    def test_same_identity_in_one_batch(self):
        result=self.run_batch([self.requests[0]]*20)
        self.assertTrue(all(status==200 for status,_ in result))
        self.assertEqual(len({body['code'] for _,body in result}),1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM stock_logs').fetchone()[0],1)

    def test_welcome_credit_is_atomic_and_idempotent(self):
        result=reservation_batch.execute(self.db,self.requests,2000,lambda *_:False,(1,120))
        self.assertEqual(sum(status==200 for status,_ in result),100)
        self.assertEqual(self.db.execute('SELECT COUNT(*),SUM(balance) FROM members').fetchone()[1],12000)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM points_ledger').fetchone()[0],100)
        reservation_batch.execute(self.db,self.requests[:10],3000,lambda *_:False,(1,120))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM points_ledger').fetchone()[0],100)
        points.validate_backup(self.db)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM reservation_awards').fetchone()[0],0)

    def test_welcome_failure_rolls_back_booking_and_credit(self):
        self.db.executescript("CREATE TRIGGER reject_credit BEFORE INSERT ON points_ledger BEGIN SELECT RAISE(ABORT,'credit rejected'); END;")
        self.db.commit()
        with self.assertRaises(Exception):
            with self.db:reservation_batch.execute(self.db,self.requests[:2],2000,lambda *_:False,(1,120))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM bookings').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM members').fetchone()[0],0)

    def test_failed_pipeline_rolls_back_entire_batch(self):
        self.db.executescript("""CREATE TRIGGER reject_second BEFORE INSERT ON bookings
          WHEN NEW.user='acct:1' BEGIN SELECT RAISE(ABORT,'write rejected'); END;""")
        self.db.commit()
        with self.assertRaises(Exception):
            with self.db:self.run_batch(self.requests[:2])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM bookings').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM stock_logs').fetchone()[0],0)

    def test_cloud_waiting_slots_ignore_legacy_local_limit(self):
        import server
        from unittest.mock import patch
        with patch.dict('os.environ',{'TURSO_DATABASE_URL':'configured','APP_WORKERS':'2','APP_CLOUD_WORKERS':'128'}):
            http=server.WorkerServer(('127.0.0.1',0),server.Handler)
            try:self.assertEqual(http.workers._max_workers,128)
            finally:http.server_close()


if __name__=='__main__':unittest.main()
