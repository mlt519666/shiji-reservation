"""Coalesce authenticated cloud reservations without weakening database checks.

Each small batch uses one atomic SQL write transaction. Requests keep their own
identity, outcome and ticket; no auth/session result is cached between batches.
"""
import json
import queue
import secrets
import threading
import time
from concurrent.futures import Future

import admin_controls
import customer_auth


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def initialize(db):
    # Remote libSQL does not support CREATE TEMP TABLE over its HTTP protocol.
    # Rows exist only inside the same booking/points transaction and are removed
    # before commit. Batch scoping prevents any cross-request identity mixing.
    db.executescript('''CREATE TABLE IF NOT EXISTS reservation_awards(
      batch TEXT NOT NULL,user TEXT NOT NULL,store TEXT NOT NULL,reference TEXT NOT NULL,
      PRIMARY KEY(batch,user));''')


def execute(db, requests, current, limited, welcome=None):
    """Return (HTTP status, body) in input order. Caller owns database lock."""
    values=','.join('(?,?,?)' for _ in requests)
    parameters=[value for index,(token,sid) in enumerate(requests) for value in (index,customer_auth.digest(token),sid)]
    rows=db.execute(f'''WITH requests(ordinal,token_hash,sid) AS (VALUES {values}),
      requested_sessions AS (SELECT DISTINCT sid FROM requests),
      stock AS MATERIALIZED (
        SELECT s.*,s.capacity-s.held-(SELECT COUNT(*) FROM bookings WHERE session=s.id) AS remaining
        FROM requested_sessions r JOIN sessions s ON s.id=r.sid
      )
      SELECT r.token_hash,r.sid,c.user,c.expires,p.phone,s.id AS found_session,
        s.draft,s.paused,s.starts,s.ends,s.location,b.id,b.code,b.status,b.created,
        s.remaining,
        EXISTS(SELECT 1 FROM blocked WHERE user=c.user) AS blocked_user,
        EXISTS(SELECT 1 FROM identity_blocks WHERE kind='openid'
          AND c.user LIKE 'wx:%' AND value=substr(c.user,4)) AS blocked_openid,
        (SELECT value FROM settings WHERE key='userReserveLimit') AS policy
      FROM requests r LEFT JOIN customer_sessions c ON c.token_hash=r.token_hash
      LEFT JOIN customer_profiles p ON p.user=c.user
      LEFT JOIN stock s ON s.id=r.sid
      LEFT JOIN bookings b ON b.user=c.user AND b.session=r.sid ORDER BY r.ordinal''',parameters).fetchall()
    credits={}
    if welcome and welcome[1]>0:
        references=list({'WELCOME-'+row['user'] for row in rows if row['user'] and row['sid']==welcome[0]})
        if references:
            for credit in db.execute("SELECT * FROM points_ledger WHERE kind='earn' AND reference IN ("+','.join('?' for _ in references)+')',references):
                credits[(credit['store'],credit['reference'])]=credit
    outcomes=[];pending=[];candidates=[]
    for row in rows:
        user=row['user'];sid=row['sid']
        if not user or row['expires']<=current:
            outcomes.append((401,{'error':'请先登录'}));continue
        if row['blocked_user'] or row['blocked_openid'] or (row['phone'] and admin_controls.blocked(db,user)):
            outcomes.append((403,{'error':'该身份已被限制预约'}));continue
        if limited(user,*json.loads(row['policy'] or '[5,10]')):
            outcomes.append((429,{'error':'预约操作过于频繁，请稍后重试'}));continue
        if row['id']:
            outcomes.append((200,dict(id=row['id'],user=user,session=sid,code=row['code'],
                                      status=row['status'],created=row['created'],alreadyReserved=True)));continue
        if row['found_session'] is None:
            outcomes.append((404,{'error':'场次不存在'}));continue
        if row['draft'] or row['paused'] or current<row['starts'] or (row['ends'] and current>=row['ends']):
            outcomes.append((409,{'error':'本场次尚未开放、暂停或已结束'}));continue
        if row['remaining']<=0:
            outcomes.append((409,{'error':'名额已约满'}));continue
        if welcome and sid==welcome[0] and welcome[1]>0:
            old=credits.get((row['location'],'WELCOME-'+user))
            if old and (old['user']!=user or old['amount_cents']!=welcome[1]*100 or old['delta']!=welcome[1]):
                outcomes.append((409,{'error':'该业务单号已登记，记录内容不一致'}));continue
        bid=secrets.token_urlsafe(16);code=secrets.token_hex(12).upper()
        pending.append((len(outcomes),bid,user,sid))
        outcomes.append(None)
        candidates.append(f"({quote(bid)},{quote(user)},{sid},{quote(code)},{current},{quote(row['token_hash'])},{len(outcomes)})")
    if pending:
        # Two set-based writes per batch, regardless of its size. Rank eligible
        # distinct identities inside the transaction against authoritative stock.
        # Avoid hundreds of statements even when a driver pipelines the batch.
        welcome_sql=''
        if welcome and welcome[1]>0 and any(sid==welcome[0] for _,_,_,sid in pending):
            welcome_sid,quantity=welcome
            batch=quote(secrets.token_urlsafe(18))
            welcome_sql=f'''
              INSERT INTO reservation_awards SELECT {batch},b.user,s.location,'WELCOME-'||b.user
                FROM bookings b JOIN sessions s ON s.id=b.session
                WHERE b.session={welcome_sid} AND b.id IN ({','.join(quote(bid) for _,bid,_,_ in pending)})
                AND NOT EXISTS(SELECT 1 FROM points_ledger WHERE store=s.location AND reference='WELCOME-'||b.user AND kind='earn');
              INSERT OR IGNORE INTO members(user,balance) SELECT user,0 FROM reservation_awards WHERE batch={batch};
              INSERT INTO points_ledger(user,store,reference,kind,amount_cents,delta,balance_after,created,actor)
                SELECT a.user,a.store,a.reference,'earn',{quantity*100},{quantity},m.balance+{quantity},{current},'拾集门店'
                FROM reservation_awards a JOIN members m ON m.user=a.user WHERE a.batch={batch};
              UPDATE members SET balance=balance+{quantity} WHERE user IN (SELECT user FROM reservation_awards WHERE batch={batch});
              DELETE FROM reservation_awards WHERE batch={batch};
            '''
        script=f'''BEGIN IMMEDIATE;
          WITH candidates(id,user,session,code,created,token_hash,ordinal) AS
            (VALUES {','.join(candidates)}),
          distinct_users AS (SELECT *,ROW_NUMBER() OVER(PARTITION BY user,session ORDER BY ordinal) AS duplicate_rank FROM candidates),
          eligible AS (SELECT c.*,s.capacity-s.held-(SELECT COUNT(*) FROM bookings WHERE session=s.id) AS available
            FROM distinct_users c JOIN sessions s ON s.id=c.session
            WHERE duplicate_rank=1 AND s.draft=0 AND s.paused=0
              AND s.starts<={current} AND (s.ends=0 OR s.ends>{current})
              AND EXISTS(SELECT 1 FROM customer_sessions WHERE token_hash=c.token_hash AND user=c.user AND expires>{current})
              AND NOT EXISTS(SELECT 1 FROM bookings WHERE user=c.user AND session=c.session)),
          ranked AS (SELECT *,ROW_NUMBER() OVER(PARTITION BY session ORDER BY ordinal) AS stock_rank FROM eligible)
          INSERT INTO bookings(id,user,session,code,created)
            SELECT id,user,session,code,created FROM ranked WHERE stock_rank<=available;
          INSERT INTO stock_logs(session,delta,held_delta,reason,actor,created)
            SELECT session,-1,0,'预约成功',user,{current} FROM bookings
            WHERE id IN ({','.join(quote(bid) for _,bid,_,_ in pending)});
          {welcome_sql}
          COMMIT;'''
        # cursor.executescript sends a single Hrana pipeline, unlike executing
        # every statement as an individual remote round trip.
        db.raw.cursor().executescript(script)
        pairs=' OR '.join('(user=? AND session=?)' for _ in pending)
        found=db.execute('SELECT * FROM bookings WHERE '+pairs,
                         [value for _,_,user,sid in pending for value in (user,sid)]).fetchall()
        bookings={(row['user'],row['session']):dict(row) for row in found}
        for index,bid,user,sid in pending:
            booking=bookings.get((user,sid))
            outcomes[index]=(200,dict(booking,**({'alreadyReserved':True} if booking['id']!=bid else {}))) if booking else (409,{'error':'名额已约满'})
    return outcomes


class ReservationBatch:
    def __init__(self, connect, limited, invalidate):
        self.connect=connect;self.limited=limited;self.invalidate=invalidate
        self.queue=queue.Queue(maxsize=2048)
        threading.Thread(target=self.run,daemon=True,name='cloud-reservations').start()

    def submit(self,token,sid):
        future=Future()
        try:self.queue.put_nowait((token,sid,future,time.monotonic()))
        except queue.Full:return 503,{'error':'预约请求较多，请稍后重试'},''
        return future.result(timeout=25)

    def run(self):
        while True:
            batch=[self.queue.get()]
            deadline=time.monotonic()+.015
            while len(batch)<128:
                try:batch.append(self.queue.get(timeout=max(0,deadline-time.monotonic())))
                except queue.Empty:break
            try:
                lock_started=time.monotonic()
                with self.connect() as db:
                    db_started=time.monotonic()
                    outcomes=execute(db,[(token,sid) for token,sid,_,_ in batch],int(time.time()*1000),self.limited)
                completed=time.monotonic()
                self.invalidate()
            except Exception:
                outcomes=[(503,{'error':'系统繁忙，请重试'}) for _ in batch]
                completed=time.monotonic();db_started=completed
            for (_,_,future,enqueued),outcome in zip(batch,outcomes):
                timing=f'batch;desc="{len(batch)}";dur={(completed-enqueued)*1000:.1f}, db;dur={(completed-db_started)*1000:.1f}, lock;dur={(db_started-lock_started)*1000:.1f}'
                future.set_result((*outcome,timing))
