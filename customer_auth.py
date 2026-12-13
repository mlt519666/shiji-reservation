"""Opaque, hashed customer sessions and ownership checks."""
import hashlib, os, re, secrets
import points, wechat
import hmac

PRIVACY_VERSION='2026-12-13-v3'
SESSION_MS=7*24*60*60*1000


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS customer_profiles(user TEXT PRIMARY KEY,openid TEXT UNIQUE NOT NULL,
      nickname TEXT NOT NULL,phone TEXT NOT NULL DEFAULT '',privacy_version TEXT NOT NULL,consented_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS customer_sessions(token_hash TEXT PRIMARY KEY,user TEXT NOT NULL,expires INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS customer_expiry ON customer_sessions(expires);
    CREATE TABLE IF NOT EXISTS customer_passwords(username TEXT PRIMARY KEY,user TEXT UNIQUE NOT NULL,salt TEXT NOT NULL,password_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS staff_passwords(username TEXT PRIMARY KEY,owner TEXT UNIQUE NOT NULL,salt TEXT NOT NULL,password_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS staff_password_sessions(token_hash TEXT PRIMARY KEY,owner TEXT NOT NULL,expires INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS staff_password_expiry ON staff_password_sessions(expires);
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
    return issue_session(db,user,current)


def issue_session(db,user,current):
    db.execute('DELETE FROM customer_sessions WHERE expires<=?',(current,))
    # Bound devices per member; signing out invalidates the current token only.
    db.execute('DELETE FROM customer_sessions WHERE token_hash IN (SELECT token_hash FROM customer_sessions WHERE user=? ORDER BY expires DESC LIMIT -1 OFFSET 4)',(user,))
    token=secrets.token_urlsafe(32)
    lifetime=min(SESSION_MS,24*60*60*1000) if os.environ.get('WECHAT_RISK_ENABLED')=='1' else SESSION_MS
    db.execute('INSERT INTO customer_sessions VALUES(?,?,?)',(digest(token),user,current+lifetime))
    return {'token':token,'expires':current+lifetime,'user':user,'nickname':db.execute('SELECT nickname FROM customer_profiles WHERE user=?',(user,)).fetchone()[0]}


def require_user(db,header,current):
    user=identity(db,header,current)
    if not user:raise points.PointsError('请先登录',401)
    return user


def booking_owner(db,code,header,current,strict=False):
    row=db.execute('SELECT user FROM bookings WHERE code=?',(code,)).fetchone()
    if not row:raise points.PointsError('预约凭证不存在',404)
    if strict or row['user'].startswith(('wx:','acct:')) or required():
        if require_user(db,header,current)!=row['user']:
            raise points.PointsError('无权访问其他会员的凭证',403)
    return row['user']


def password_credentials(data):
    username,password=data.get('username'),data.get('password')
    if not isinstance(username,str) or not re.fullmatch(r'[\w.-]{2,32}',username.strip()):
        raise points.PointsError('用户名须为 2 至 32 个字符，可包含文字、数字、下划线、点和连字符')
    if not isinstance(password,str) or not 6<=len(password)<=128:
        raise points.PointsError('密码须为 6 至 128 个字符')
    return username.strip().casefold(),password


def password_hash(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()


def password_matches(password,row):
    salt=row['salt'] if row else '00'*16
    candidate=password_hash(password,salt)
    return row is not None and hmac.compare_digest(candidate,row['password_hash'])


def customer_password(db,data,current,register):
    username,password=password_credentials(data)
    if register:
        if data.get('privacyAccepted') is not True or data.get('privacyVersion')!=PRIVACY_VERSION:
            raise points.PointsError('请先阅读并同意隐私与会员说明')
        if db.execute('SELECT 1 FROM customer_passwords WHERE username=?',(username,)).fetchone():
            raise points.PointsError('用户名已注册，请直接登录',409)
        user='acct:'+secrets.token_hex(16)
        salt=secrets.token_hex(16)
        db.execute('INSERT INTO customer_passwords VALUES(?,?,?,?)',(username,user,salt,password_hash(password,salt)))
        db.execute('INSERT INTO customer_profiles(user,openid,nickname,privacy_version,consented_at) VALUES(?,?,?,?,?)',
                   (user,user,username,PRIVACY_VERSION,current))
    else:
        row=db.execute('SELECT * FROM customer_passwords WHERE username=?',(username,)).fetchone()
        if not password_matches(password,row):
            raise points.PointsError('用户名或密码不正确',401)
        user=row['user']
    return issue_session(db,user,current)


def staff_password(db,data,current,register,owner_for):
    username,password=password_credentials(data)
    if register:
        invite=data.get('invite')
        owner=digest(invite) if isinstance(invite,str) and invite else ''
        if not owner_for(owner):
            raise points.PointsError('工作人员邀请码无效或已停用',403)
        if db.execute('SELECT 1 FROM staff_passwords WHERE username=? OR owner=?',(username,owner)).fetchone():
            raise points.PointsError('用户名或邀请码已绑定，请直接登录',409)
        salt=secrets.token_hex(16)
        db.execute('INSERT INTO staff_passwords VALUES(?,?,?,?)',(username,owner,salt,password_hash(password,salt)))
    else:
        row=db.execute('SELECT * FROM staff_passwords WHERE username=?',(username,)).fetchone()
        if not password_matches(password,row):
            raise points.PointsError('用户名或密码不正确',401)
        owner=row['owner']
    actor=owner_for(owner)
    if not actor:
        raise points.PointsError('工作人员账号已停用',403)
    db.execute('DELETE FROM staff_password_sessions WHERE expires<=?',(current,))
    token=secrets.token_urlsafe(32)
    db.execute('INSERT INTO staff_password_sessions VALUES(?,?,?)',(digest(token),owner,current+8*60*60*1000))
    return {'token':token,'actor':actor}
