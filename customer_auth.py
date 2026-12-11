"""Opaque, hashed customer sessions and ownership checks."""
import hashlib, os, re, secrets
import points, wechat

PRIVACY_VERSION='2026-12-11-v2'
SESSION_MS=7*24*60*60*1000


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS customer_profiles(user TEXT PRIMARY KEY,openid TEXT UNIQUE NOT NULL,
      nickname TEXT NOT NULL,phone TEXT NOT NULL DEFAULT '',privacy_version TEXT NOT NULL,consented_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS customer_sessions(token_hash TEXT PRIMARY KEY,user TEXT NOT NULL,expires INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS customer_expiry ON customer_sessions(expires);
    ''')


def required():
    return os.environ.get('APP_ENV')=='production'


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def identity(db, header, current):
    token=header[7:] if header.startswith('Bearer ') else ''
    row=db.execute('SELECT user FROM customer_sessions WHERE token_hash=? AND expires>?',(digest(token),current)).fetchone() if token else None
    return row['user'] if row else None


def issue(db, result, nickname, current):
    openid=result.get('openid','')
    if not isinstance(openid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',openid):
        raise wechat.WeChatError('微信接口未返回有效身份')
    user='wx:'+openid
    nickname=str(nickname or '拾集会员').strip()[:40] or '拾集会员'
    db.execute('INSERT INTO customer_profiles(user,openid,nickname,privacy_version,consented_at) VALUES(?,?,?,?,?) ON CONFLICT(user) DO UPDATE SET privacy_version=excluded.privacy_version,consented_at=excluded.consented_at',
               (user,openid,nickname,PRIVACY_VERSION,current))
    db.execute('DELETE FROM customer_sessions WHERE expires<=?',(current,))
    # Bound devices per member; signing out invalidates the current token only.
    db.execute('DELETE FROM customer_sessions WHERE token_hash IN (SELECT token_hash FROM customer_sessions WHERE user=? ORDER BY expires DESC LIMIT -1 OFFSET 4)',(user,))
    token=secrets.token_urlsafe(32)
    lifetime=min(SESSION_MS,24*60*60*1000) if os.environ.get('WECHAT_RISK_ENABLED')=='1' else SESSION_MS
    db.execute('INSERT INTO customer_sessions VALUES(?,?,?)',(digest(token),user,current+lifetime))
    return {'token':token,'expires':current+lifetime,'user':user,'nickname':db.execute('SELECT nickname FROM customer_profiles WHERE user=?',(user,)).fetchone()[0]}


def require_user(db,header,current):
    user=identity(db,header,current)
    if not user:raise points.PointsError('请先微信登录',401)
    return user


def booking_owner(db,code,header,current):
    row=db.execute('SELECT user FROM bookings WHERE code=?',(code,)).fetchone()
    if not row:raise points.PointsError('预约凭证不存在',404)
    if row['user'].startswith('wx:') or required():
        if require_user(db,header,current)!=row['user']:
            raise points.PointsError('无权访问其他会员的凭证',403)
    return row['user']
