import json, sqlite3, secrets, time, os, csv, io
import subprocess
import queue
import cloud_database
import reservation_batch
import points
import mall
import shop_demo
from shop_catalog import NEW_PRODUCTS
import audit_exports
import admin_controls
import customer_auth
import reminders
import wechat
import sms
import alerts
import shutil
from http.server import ThreadingHTTPServer
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import hashlib, hmac, base64
from concurrent.futures import ThreadPoolExecutor
import threading
from collections import deque
import math
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / ".vendor"))
import qrcode
import qrcode.image.pure
from contextlib import contextmanager, closing
DB = os.environ.get("APP_DB", "reservations.db")
ADMIN = os.environ.get("ADMIN_TOKEN", secrets.token_urlsafe(24))
GATEWAY_KEY = secrets.token_urlsafe(32)
DATA_LOCK = threading.RLock()
RATE_LOCK = threading.Lock()
RATE_BUCKETS = {}
RATE_LAST_SWEEP = 0
RATE_DEFAULTS = {'read': (30000, 10), 'reserve': (2000, 10), 'ticket': (300, 10), 'admin': (100, 10)}
RATE_LIMITS = dict(RATE_DEFAULTS)
BACKUP_DIR = Path(os.environ.get('BACKUP_DIR', 'backups'))
EXPORT_DIR = Path(os.environ.get('EXPORT_DIR', 'exports'))
UPLOAD_DIR = Path(os.environ.get('UPLOAD_DIR', 'public/uploads'))
WELCOME_SESSION = int(os.environ.get('APP_WELCOME_SESSION', '0'))
WELCOME_POINTS = int(os.environ.get('APP_WELCOME_POINTS', '0'))
REWARD_ART = {title: f'/shop-art/{asset}.webp' for asset, title, _, _ in NEW_PRODUCTS}
EXPORT_WORKERS = ThreadPoolExecutor(max_workers=1)

STATUS_CACHE = {}
SHARED_DB = None
SHARED_PATH = None
RESERVATION_BATCH = None
RESERVATION_BATCH_LOCK = threading.Lock()

@contextmanager
def connect():
    global SHARED_DB, SHARED_PATH
    with DATA_LOCK:
        if os.environ.get('TURSO_DATABASE_URL'):
            with closing(cloud_database.connect(DB)) as remote:
                with remote:
                    yield remote
            return
        if SHARED_DB is None or SHARED_PATH != DB:
            if SHARED_DB is not None: SHARED_DB.close()
            SHARED_DB=cloud_database.connect(DB,timeout=20,check_same_thread=False)
            SHARED_DB.row_factory=sqlite3.Row
            SHARED_PATH=DB
        with SHARED_DB:
            yield SHARED_DB

def close_database():
    global SHARED_DB
    with DATA_LOCK:
        if SHARED_DB is not None: SHARED_DB.close()
        SHARED_DB=None

@contextmanager
def database():
    db = cloud_database.connect(DB, timeout=20)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()
def now(): return int(time.time()*1000)

def sign_ticket(code):
    payload = code + "." + str(int(time.time()) + 30)
    return payload + "." + hmac.new(ADMIN.encode(), payload.encode(), hashlib.sha256).hexdigest()

def read_ticket(token):
    try:
        code, expiry, signature = token.split(".")
        expected = hmac.new(ADMIN.encode(), (code+"."+expiry).encode(), hashlib.sha256).hexdigest()
        if int(expiry) <= int(time.time()) or not hmac.compare_digest(signature, expected):
            raise ValueError("expired")
        return code
    except (ValueError, AttributeError):
        raise ValueError("二维码无效或已过期，请刷新")

def initialize():
    STATUS_CACHE.clear()
    with connect() as db:
        if not os.environ.get('TURSO_DATABASE_URL'):
            db.execute('PRAGMA journal_mode=WAL')
        db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,title TEXT,location TEXT,starts INTEGER,capacity INTEGER,paused INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS bookings(id TEXT PRIMARY KEY,user TEXT,session INTEGER,code TEXT UNIQUE,status TEXT DEFAULT 'reserved',created INTEGER,UNIQUE(user,session));
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,action TEXT,detail TEXT,created INTEGER);
        """)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS staff(token_hash TEXT PRIMARY KEY,name TEXT,role TEXT,enabled INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS blocked(user TEXT PRIMARY KEY,reason TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        CREATE INDEX IF NOT EXISTS booking_session_created ON bookings(session,created,id);
        """)
        RATE_LIMITS.clear()
        RATE_LIMITS.update(RATE_DEFAULTS)
        points.initialize(db)
        mall.initialize(db)
        shop_demo.initialize(db)
        customer_auth.initialize(db)
        reservation_batch.initialize(db)
        admin_controls.initialize(db)
        reminders.initialize(db)
        alerts.initialize(db)
        saved=db.execute("SELECT value FROM settings WHERE key='limits'").fetchone()
        if saved: RATE_LIMITS.update({k:tuple(v) for k,v in json.loads(saved[0]).items()})
        columns = {r['name'] for r in db.execute('PRAGMA table_info(sessions)')}
        for column, definition in [('ends', 'INTEGER DEFAULT 0'), ('notes', "TEXT DEFAULT ''"), ('draft', 'INTEGER DEFAULT 0'), ('held', 'INTEGER DEFAULT 0'), ('banner', "TEXT DEFAULT ''"), ('visit_start', 'INTEGER DEFAULT 0'), ('visit_end', 'INTEGER DEFAULT 0')]:
            if column not in columns:
                db.execute('ALTER TABLE sessions ADD COLUMN '+column+' '+definition)
        booking_columns={r['name'] for r in db.execute('PRAGMA table_info(bookings)')}
        for column, definition in [('verified_at','INTEGER'),('verified_by','TEXT')]:
            if column not in booking_columns:
                db.execute('ALTER TABLE bookings ADD COLUMN '+column+' '+definition)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS export_jobs(id TEXT PRIMARY KEY,owner TEXT,session INTEGER,search TEXT,status_filter TEXT,state TEXT,error TEXT,created INTEGER);
        CREATE TABLE IF NOT EXISTS stock_logs(id INTEGER PRIMARY KEY,session INTEGER,delta INTEGER,held_delta INTEGER,reason TEXT,actor TEXT,created INTEGER);
        CREATE INDEX IF NOT EXISTS log_action_created ON logs(action,created);
        """)
        export_columns={row['name'] for row in db.execute('PRAGMA table_info(export_jobs)')}
        for column,definition in [('kind',"TEXT NOT NULL DEFAULT 'bookings'"),('from_time','INTEGER NOT NULL DEFAULT 0'),('until_time','INTEGER NOT NULL DEFAULT 9223372036854775807')]:
            if column not in export_columns:db.execute('ALTER TABLE export_jobs ADD COLUMN '+column+' '+definition)
        log_columns={r['name'] for r in db.execute('PRAGMA table_info(logs)')}
        if 'archived' not in log_columns:
            db.execute('ALTER TABLE logs ADD COLUMN archived INTEGER DEFAULT 0')
        db.executescript("""
        CREATE INDEX IF NOT EXISTS logs_archive_created ON logs(archived,created);
        CREATE TABLE IF NOT EXISTS verification_ops(id TEXT PRIMARY KEY,owner TEXT,booking TEXT,response TEXT,created INTEGER);
        CREATE TABLE IF NOT EXISTS cloud_files(category TEXT NOT NULL,name TEXT NOT NULL,data BLOB NOT NULL,PRIMARY KEY(category,name));
        """)
        if not db.execute("SELECT 1 FROM sessions").fetchone():
            db.execute("INSERT INTO sessions(id,title,location,starts,capacity,paused) VALUES(1,?,?,?,?,0)", ('冬日收藏家快闪', '上海 · 静安体验店', int(time.time()*1000)+60000, 100))
def validate_backup(path):
    if not path.is_file(): raise ValueError('备份不存在')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory=sqlite3.Row
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('备份损坏')
        points.validate_backup(db)
        mall.validate_backup(db)
        required={'sessions','bookings','staff','blocked','logs'}
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required.issubset(tables): raise ValueError('备份结构不匹配')
        expected={
            'sessions':{'id','title','location','starts','capacity','paused'},
            'bookings':{'id','user','session','code','status','created'},
            'staff':{'token_hash','name','role','enabled'},
            'blocked':{'user','reason'},
            'logs':{'id','action','detail','created'},
        }
        for table,columns in expected.items():
            actual={r[1].lower() for r in db.execute('PRAGMA table_info('+table+')')}
            if not columns.issubset(actual): raise ValueError('备份字段不匹配')
        if 'settings' in tables:
            for key,value in db.execute('SELECT key,value FROM settings'):
                if key in ('limits','backupPolicy') and not isinstance(json.loads(value),dict): raise ValueError('备份配置无效')
        if db.execute('SELECT 1 FROM bookings b LEFT JOIN sessions s ON s.id=b.session WHERE s.id IS NULL LIMIT 1').fetchone(): raise ValueError('孤立预约')
        if db.execute('SELECT 1 FROM sessions s WHERE capacity<(SELECT count(*) FROM bookings b WHERE b.session=s.id) LIMIT 1').fetchone(): raise ValueError('库存不一致')

def copy_asset(source, target):
    target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_name(target.name+'.pending')
    try:
        shutil.copy2(source,temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def create_backup(prefix='backup'):
    BACKUP_DIR.mkdir(parents=True,exist_ok=True)
    name=prefix+'-'+str(now())+'-'+secrets.token_hex(3)+'.sqlite'
    path=(BACKUP_DIR/name).resolve()
    temporary=path.with_name(path.name+'.pending')
    try:
        with database() as source:
            with closing(sqlite3.connect(temporary)) as target:
                source.backup(target)
                target.execute('PRAGMA journal_mode=DELETE')
        validate_backup(temporary)
        with closing(sqlite3.connect(temporary)) as snapshot:
            banners=[r[0] for r in snapshot.execute("SELECT banner FROM sessions WHERE banner<>''")]
        for banner in banners:
            source=UPLOAD_DIR/Path(banner).name
            target=BACKUP_DIR/'media'/source.name
            if not target.exists(): copy_asset(source,target)
        temporary.replace(path)
        with connect() as db:
            cloud_database.save_file(db,'backups',path)
        return name
    except Exception as error:
        print('Backup failed: '+type(error).__name__+' '+str(error)[:500],file=sys.stderr,flush=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)



BOOKING_WHERE="session=? AND (instr(lower(user),lower(?))>0 OR instr(lower(code),lower(?))>0 OR lower(id)=lower(?) OR EXISTS(SELECT 1 FROM customer_profiles p WHERE p.user=bookings.user AND (instr(lower(p.nickname),lower(?))>0 OR instr(p.phone,?)>0 OR instr(lower(p.openid),lower(?))>0))) AND (?='' OR status=?)"
PROFILE_FIELDS=",COALESCE((SELECT nickname FROM customer_profiles p WHERE p.user=bookings.user),'') nickname,COALESCE((SELECT phone FROM customer_profiles p WHERE p.user=bookings.user),'') phone,COALESCE((SELECT openid FROM customer_profiles p WHERE p.user=bookings.user),'') openid"
def booking_params(sid,search,status):return (sid,search,search,search,search,search,search,status,status)

def generate_export(job_id):
    EXPORT_DIR.mkdir(parents=True,exist_ok=True)
    snapshot=(EXPORT_DIR/(job_id+'.sqlite')).resolve()
    output=(EXPORT_DIR/(job_id+'.csv')).resolve()
    try:
        with DATA_LOCK:
            with connect() as db:
                job=db.execute('SELECT * FROM export_jobs WHERE id=?',(job_id,)).fetchone()
                if not job: return
                job=dict(job)
            with database() as source:
                with closing(sqlite3.connect(snapshot)) as target: source.backup(target)
        with closing(sqlite3.connect(snapshot)) as db:
            if job['kind']=='bookings':
                header=['会员标识','预约凭证','状态','预约时间','核销时间','核销人','昵称','手机号','OpenID','预约编号']
                cursor=db.execute("SELECT user,code,status,created,verified_at,verified_by"+PROFILE_FIELDS+",id FROM bookings WHERE "+BOOKING_WHERE+" ORDER BY created DESC,id DESC",booking_params(job['session'],job['search'],job['status_filter']))
            else:header,cursor=audit_exports.rows(db,job)
            with output.open('w',encoding='utf-8-sig',newline='') as file:
                writer=csv.writer(file)
                writer.writerow(header)
                for row in cursor:
                    cells=[str(v) if v is not None else '' for v in row]
                    writer.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in cells])
        with connect() as db:
            cloud_database.save_file(db,'exports',output)
            db.execute("UPDATE export_jobs SET state='done' WHERE id=?",(job_id,))
    except Exception as error:
        with connect() as db: db.execute("UPDATE export_jobs SET state='failed',error=? WHERE id=?",(str(error),job_id))
    finally:
        if snapshot.exists(): snapshot.unlink()

def resume_exports():
    with connect() as db: ids=[r[0] for r in db.execute("SELECT id FROM export_jobs WHERE state='pending'")]
    for job_id in ids: EXPORT_WORKERS.submit(generate_export,job_id)

BACKUP_DEFAULT = {'enabled': True, 'intervalMinutes': 360, 'keep': 28}
BACKUP_STATE = {'lastSuccess': None, 'lastError': None}
STARTED_AT = now()

def backup_policy():
    with connect() as db:
        row=db.execute("SELECT value FROM settings WHERE key='backupPolicy'").fetchone()
        return json.loads(row[0]) if row else dict(BACKUP_DEFAULT)

def scheduled_backup():
    with DATA_LOCK:
        policy=backup_policy()
        if not policy['enabled']: return
        snapshots=sorted(BACKUP_DIR.glob('auto-*.sqlite'), key=lambda p:p.stat().st_mtime, reverse=True)
        if snapshots and time.time()-snapshots[0].stat().st_mtime<policy['intervalMinutes']*60:
            BACKUP_STATE['lastSuccess']=int(snapshots[0].stat().st_mtime*1000)
            return
        try:
            name=create_backup('auto')
            with database() as db:
                db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('scheduled-backup',json.dumps({'name':name}),now()))
            snapshots=sorted(BACKUP_DIR.glob('auto-*.sqlite'),key=lambda p:p.stat().st_mtime,reverse=True)
            for snapshot in snapshots[policy['keep']:]:
                with connect() as db:db.execute("DELETE FROM cloud_files WHERE category='backups' AND name=?",(snapshot.name,))
                snapshot.unlink()
            BACKUP_STATE.update(lastSuccess=now(),lastError=None)
        except (OSError,sqlite3.Error,ValueError) as error:
            BACKUP_STATE['lastError']=str(error)

def backup_loop(stop):
    while not stop.is_set():
        try: scheduled_backup()
        except Exception as error: BACKUP_STATE['lastError']=str(error)
        stop.wait(30)

REMINDER_STATE={'lastRun':None,'lastError':None}

def operating_alerts(db):
    messages=[]
    if shutil.disk_usage(Path(DB).resolve().parent).free<200*1024*1024:messages.append('可用磁盘低于200MB')
    if BACKUP_STATE['lastError']:messages.append('定时备份失败，请检查存储')
    if REMINDER_STATE['lastError']:messages.append('提醒调度异常')
    if db.execute("SELECT 1 FROM export_jobs WHERE state='failed' LIMIT 1").fetchone():messages.append('存在失败的导出任务')
    if db.execute("SELECT 1 FROM reminder_jobs WHERE status IN ('failed','unknown') LIMIT 1").fetchone():messages.append('存在失败或结果待核对的提醒')
    return messages


def reminder_loop(stop):
    while not stop.is_set():
        try:
            reminders.tick(connect,now())
            REMINDER_STATE.update(lastRun=now(),lastError=None)
            with connect() as db:messages=operating_alerts(db)
            alerts.tick(connect,messages,now())
        except Exception:
            REMINDER_STATE['lastError']='提醒调度异常，请检查数据库和配置'
        stop.wait(10)


def rate_retry(path, identity):
    global RATE_LAST_SWEEP
    if not path.startswith('/api/'):
        return 0
    group = 'reserve' if path == '/api/reserve' else 'ticket' if path == '/api/ticket' else 'read' if path in ('/api/status', '/api/sessions') else 'admin'
    with RATE_LOCK:
        current = time.monotonic()
        if current-RATE_LAST_SWEEP>=60 or ((group,identity) not in RATE_BUCKETS and len(RATE_BUCKETS)>=100000):
            for key in list(RATE_BUCKETS):
                if not RATE_BUCKETS[key] or current - RATE_BUCKETS[key][-1] > 3600:
                    del RATE_BUCKETS[key]
            RATE_LAST_SWEEP=current
        if (group,identity) not in RATE_BUCKETS and len(RATE_BUCKETS)>=100000:return 1
        bucket = RATE_BUCKETS.setdefault((group, identity), deque())
        maximum, window = RATE_LIMITS[group]
        while bucket and current - bucket[0] >= window:
            bucket.popleft()
        if len(bucket) >= maximum:
            return max(1, math.ceil(window - current + bucket[0]))
        bucket.append(current)
    return 0


def public_status(session_id):
    key = (DB, session_id)
    cached = STATUS_CACHE.get(key)
    if cached and time.monotonic() - cached[0] <= .1:
        return cached[1]
    # WAL readers use a consistent committed snapshot without waiting for the
    # application write lock or a slow client's response socket.
    with database() as db:
        row = db.execute("SELECT s.*,s.capacity-s.held-(SELECT count(*) FROM bookings b WHERE b.session=s.id) remaining FROM sessions s WHERE s.id=? AND s.draft=0", (session_id,)).fetchone()
        item = dict(row) if row else None
        STATUS_CACHE[key] = (time.monotonic(), item)
    return item


class WorkerServer(ThreadingHTTPServer):
    request_queue_size = 2048
    daemon_threads = True

    def __init__(self, *args, max_workers=None, **kwargs):
        # Cloud reservation handlers mostly wait for the shared SQL batch. Match
        # ingress concurrency so batches are not starved behind 32 waiting slots.
        configured_workers=os.environ.get('APP_CLOUD_WORKERS','128') if os.environ.get('TURSO_DATABASE_URL') else os.environ.get('APP_WORKERS','32')
        self.workers = ThreadPoolExecutor(max_workers=max_workers or int(configured_workers))
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        self.workers.submit(self.process_request_thread, request, address)

    def server_close(self):
        super().server_close()
        self.workers.shutdown(wait=True)
        close_database()


class AppServer:
    """Node handles high-frequency HTTP reads; Python keeps business transactions."""
    def __init__(self, address, handler):
        base_path=Path(__file__).resolve().parent
        native_binary=base_path/'tools'/'edge-proxy'/'edge-proxy.exe'
        caddy_binary=base_path/'tools'/'caddy'/'caddy.exe'
        edge_mode=os.environ.get('APP_EDGE','go' if os.name=='nt' and native_binary.is_file() else 'caddy' if os.name=='nt' and caddy_binary.is_file() else 'node')
        if edge_mode not in ('node','caddy','go'):raise ValueError('APP_EDGE must be node, caddy or go')
        edge_binary=native_binary if edge_mode=='go' else caddy_binary
        if edge_mode!='node' and not edge_binary.is_file():raise RuntimeError('缺少本地连接入口，请运行python build_edge.py或使用APP_EDGE=node')
        self.backend = WorkerServer(('127.0.0.1', 0), handler)
        self.backend_thread = threading.Thread(target=self.backend.serve_forever, daemon=True)
        self.backend_thread.start()
        self.status_backend = WorkerServer(('127.0.0.1', 0), handler, max_workers=2)
        self.status_thread = threading.Thread(target=self.status_backend.serve_forever, daemon=True)
        self.status_thread.start()
        self.stopped = threading.Event()
        env = dict(os.environ, BACKEND_PORT=str(self.backend.server_port),
                   FRONTEND_PORT=str(address[1]), STATUS_PORT=str(self.status_backend.server_port), GATEWAY_KEY=GATEWAY_KEY)
        if edge_mode!='node':
            env['EDGE_BINARY']=str(edge_binary)
            env['EDGE_KIND']=edge_mode
        else: env.pop('EDGE_BINARY',None)
        try:
            self.gateway = subprocess.Popen(
                ['node', str(Path(__file__).with_name('gateway.js'))], env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            startup=queue.Queue(maxsize=1)
            threading.Thread(target=lambda:startup.put(self.gateway.stdout.readline().strip()),daemon=True).start()
            try:line=startup.get(timeout=15)
            except queue.Empty:
                self.gateway.terminate();self.gateway.wait(timeout=5)
                raise RuntimeError('HTTP入口启动超过15秒，请检查端口占用与APP_EDGE配置')
            if not line:
                self.gateway.wait(timeout=5)
                raise RuntimeError('HTTP gateway startup failed: '+self.gateway.stderr.read())
            self.server_port = int(line)
            self.server_address = (address[0], self.server_port)
        except Exception:
            self.backend.shutdown()
            self.backend_thread.join()
            self.backend.server_close()
            self.status_backend.shutdown()
            self.status_thread.join()
            self.status_backend.server_close()
            raise

    def serve_forever(self):
        while not self.stopped.wait(.5):
            if self.gateway.poll() is not None:
                raise RuntimeError('HTTP入口意外退出，请检查服务日志')

    def shutdown(self):
        self.stopped.set()

    def server_close(self):
        if self.gateway.poll() is None:
            self.gateway.stdin.close()
            try:self.gateway.wait(timeout=10)
            except subprocess.TimeoutExpired:self.gateway.terminate();self.gateway.wait(timeout=10)
        self.gateway.stdin.close()
        self.gateway.stdout.close()
        self.gateway.stderr.close()
        self.backend.shutdown()
        self.backend_thread.join()
        self.backend.server_close()
        self.status_backend.shutdown()
        self.status_thread.join()
        self.status_backend.server_close()


class Handler(SimpleHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    # Avoid lazy Windows registry access in mimetypes on restricted desktops.
    ASSET_TYPES={'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8',
      '.js':'text/javascript; charset=utf-8','.json':'application/json; charset=utf-8',
      '.svg':'image/svg+xml','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
      '.webp':'image/webp','.ico':'image/x-icon','.woff2':'font/woff2','.woff':'font/woff',
      '.txt':'text/plain; charset=utf-8'}
    def guess_type(self,path):
        return self.ASSET_TYPES.get(Path(path).suffix.lower(),'application/octet-stream')

    def __init__(self,*args,**kwargs): super().__init__(*args,directory='public',**kwargs)
    def translate_path(self,path):
        asset=urlsplit(path).path
        if asset.startswith('/uploads/') and Path(asset).name==asset[len('/uploads/'):]:
            return str(UPLOAD_DIR/Path(asset).name)
        return super().translate_path(path)

    def source_ip(self):
        if secrets.compare_digest(self.headers.get('X-Gateway-Key',''),GATEWAY_KEY):
            return self.headers.get('X-Client-IP',self.client_address[0])
        return self.client_address[0]

    def end_headers(self):
        if not self.path.startswith('/api/'):
            self.send_header('Cache-Control','no-store')
        super().end_headers()

    def log_message(self,format,*args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def reply(self, data, status=200, headers=None):
        payload=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        if self.close_connection:self.send_header('Connection','close')
        self.send_header('X-Read-Limit',str(RATE_LIMITS['read'][0]))
        self.send_header('X-Read-Window',str(RATE_LIMITS['read'][1]))
        for key,value in (headers or {}).items():self.send_header(key,value)
        if status==429: self.send_header('Retry-After',str(data.get('retryAfter',1)))
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(payload)
    def limit(self):
        path = urlsplit(self.path).path
        if path in ('/api/status','/api/sessions') and not self.headers.get('Authorization') and secrets.compare_digest(self.headers.get('X-Gateway-Key',''),GATEWAY_KEY):
            return True
        retry = rate_retry(path, self.source_ip())
        if retry:
            self.reply({'error':'操作过于频繁，请稍后重试','retryAfter':retry},429)
            return False
        return True

    def actor(self, db):
        header = self.headers.get('Authorization', '')
        token = header[7:] if header.startswith('Bearer ') else ''
        if not token:return None
        digest=customer_auth.digest(token)
        session=db.execute('SELECT owner FROM staff_password_sessions WHERE token_hash=? AND expires>?',(digest,now())).fetchone()
        if not session and os.environ.get('STAFF_PASSWORD_ONLY')=='1':return None
        return self.staff_owner(db,session['owner'] if session else digest)

    def staff_owner(self, db, owner):
        if owner and secrets.compare_digest(owner,customer_auth.digest(ADMIN)):
            return {'name':'超级管理员','role':'super'}
        row = db.execute('SELECT name,role FROM staff WHERE token_hash=? AND enabled=1',
                         (owner,)).fetchone()
        return dict(row) if row else None

    strict_customer_accounts=False

    def shop_owner(self, db):
        header=self.headers.get('Authorization','')
        if header or self.strict_customer_accounts:
            return customer_auth.digest('shop:'+customer_auth.require_user(db,header,now()))
        return shop_demo.owner_for(self.headers.get('X-Demo-Shop-Key'))

    def user_limited(self,db,user):
        maximum,window=admin_controls.user_limit(db)
        return self.user_limited_policy(user,maximum,window)

    @staticmethod
    def user_limited_policy(user,maximum,window):
        with RATE_LOCK:
            current=time.monotonic();key=('reserve-user',hashlib.sha256(user.encode()).hexdigest())
            if key not in RATE_BUCKETS and len(RATE_BUCKETS)>=100000:return True
            bucket=RATE_BUCKETS.setdefault(key,deque())
            while bucket and current-bucket[0]>=window:bucket.popleft()
            if len(bucket)>=maximum:return True
            bucket.append(current)
            return False

    def customer_or_demo(self, db, demo):
        user=customer_auth.identity(db,self.headers.get('Authorization',''),now())
        if user:return user
        if customer_auth.required() or self.strict_customer_accounts:return customer_auth.require_user(db,self.headers.get('Authorization',''),now())
        user=str(demo).strip()
        if not 1<=len(user)<=80 or user.startswith(('wx:','acct:')):raise points.PointsError('请先登录',401)
        return user

    def allowed(self, actor, roles):
        return actor and actor['role'] in roles

    def do_GET(self):
        if not self.limit(): return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if not url.path.startswith('/api/'):
            return super().do_GET()
        try:
            if url.path=='/api/status' and not self.headers.get('Authorization'):
                sid=int(query.get('session',['1'])[0])
                item=public_status(sid)
                return self.reply(dict(item,serverTime=now()) if item else {'error':'场次不存在'},200 if item else 404)
            if url.path=='/api/client-config':
                with connect() as db:template=reminders.config(db)['templateId']
                return self.reply({'authMode':'wechat' if customer_auth.required() or wechat.configured() else 'demo',
                    'build':os.environ.get('RENDER_GIT_COMMIT','local'),
                    'staffWeb':True,'wechatConfigured':wechat.configured(),'privacyVersion':customer_auth.PRIVACY_VERSION,'reminderTemplateId':template,'smsConfigured':sms.configured(),'riskEnabled':os.environ.get('WECHAT_RISK_ENABLED')=='1'})
            if url.path in ('/api/demo-shop/catalog','/api/demo-shop/orders','/api/demo-shop/feed','/api/demo-shop/reveal','/api/demo-shop/batch'):
                if customer_auth.required() or wechat.configured():
                    return self.reply({'error':'门店商品暂未开放'},404)
                if url.path.endswith('/catalog'):
                    product=query.get('product',[None])[0]
                    page=query.get('page',[None])[0]
                    if product is not None:
                        return self.reply(shop_demo.product_detail(product))
                    return self.reply(shop_demo.catalog(int(page) if page is not None else None))
                if url.path.endswith('/feed'):
                    with connect() as db:
                        return self.reply(shop_demo.draw_feed(db,query.get('product',[''])[0]))
                with connect() as db:
                    owner=self.shop_owner(db)
                    if url.path.endswith('/reveal'):
                        return self.reply(shop_demo.reveal(db,owner,query.get('order',[''])[0]))
                    if url.path.endswith('/batch'):
                        return self.reply(shop_demo.batch_orders(db,owner,query.get('id',[''])[0]))
                    return self.reply(shop_demo.orders(db,owner))
            if url.path=='/api/privacy':
                return self.reply({'version':customer_auth.PRIVACY_VERSION,'operator':os.environ.get('PRIVACY_OPERATOR','经营主体待配置'),
                    'contact':os.environ.get('PRIVACY_CONTACT','客服联系方式待配置'),
                    'purposes':['账号或微信身份用于登录、每场限约一次及预约找回。密码以加盐散列保存。使用微信登录并启用平台校验时，将身份与访问 IP 提交平台','手机号仅在主动授权后用于门店预约联系；仅在另行选择后发送本场短信提醒','订单、收货信息、预约、核销与积分记录用于履约、对账和售后','订阅提醒仅在主动授权后发送，可在提醒页面取消'],
                    'rights':'如需更正、导出或注销个人信息，请联系经营方；处理前需核验身份并核对未履行预约与积分权益。'})
            with connect() as db:
                actor = self.actor(db)
                customer=customer_auth.identity(db,self.headers.get('Authorization',''),now())
                if url.path in ('/api/auth/me','/api/my-bookings'):
                    customer=customer_auth.require_user(db,self.headers.get('Authorization',''),now())
                    if url.path=='/api/auth/me':
                        row=db.execute('SELECT user,nickname,phone,privacy_version FROM customer_profiles WHERE user=?',(customer,)).fetchone()
                        return self.reply(dict(row))
                    page=max(1,int(query.get('page',['1'])[0]));size=20
                    total=db.execute('SELECT count(*) FROM bookings WHERE user=?',(customer,)).fetchone()[0]
                    page=min(page,max(1,math.ceil(total/size)))
                    items=[dict(r) for r in db.execute('SELECT b.*,s.title,s.location,s.starts FROM bookings b JOIN sessions s ON s.id=b.session WHERE b.user=? ORDER BY b.created DESC LIMIT ? OFFSET ?',(customer,size,(page-1)*size))]
                    return self.reply({'items':items,'total':total,'page':page,'size':size})
                if url.path in ('/api/reminders','/api/reminder-config','/api/reminders-admin'):
                    if url.path in ('/api/reminder-config','/api/reminders-admin'):
                        if not actor or actor['role'] not in ('super','operator','readonly'):return self.reply({'error':'权限不足'},403)
                        if url.path=='/api/reminder-config':return self.reply(dict(reminders.config(db),wechatConfigured=wechat.configured(),sendEnabled=os.environ.get('WECHAT_SEND_ENABLED')=='1',smsConfigured=sms.configured(),smsSendEnabled=os.environ.get('SMS_SEND_ENABLED')=='1',riskEnabled=os.environ.get('WECHAT_RISK_ENABLED')=='1'))
                        return self.reply(reminders.listing(db,page=int(query.get('page',['1'])[0])))
                    user=self.customer_or_demo(db,query.get('user',[''])[0])
                    return self.reply(reminders.listing(db,user,int(query.get('page',['1'])[0])))
                if url.path in ('/api/member','/api/mall','/api/mall-ticket','/api/ticket'):
                    customer_auth.booking_owner(db,query.get('code',[''])[0],self.headers.get('Authorization',''),now(),self.strict_customer_accounts)
                if url.path in ('/api/status','/api/sessions'):
                    rows = db.execute("SELECT s.*, s.capacity-s.held-(SELECT count(*) FROM bookings b WHERE b.session=s.id) remaining FROM sessions s ORDER BY starts,id").fetchall()
                    items = [dict(r, serverTime=now()) for r in rows if not r['draft'] or actor]
                    if url.path=='/api/sessions': return self.reply(items)
                    sid = int(query.get('session',['1'])[0])
                    item = next((r for r in items if r['id']==sid),None)
                    return self.reply(item if item else {'error':'场次不存在'},200 if item else 404)
                if url.path=='/api/member':
                    result=points.member(db,query.get('code',[''])[0],int(query.get('page',['1'])[0]))
                    profile=db.execute('SELECT nickname FROM customer_profiles WHERE user=?',(result['user'],)).fetchone()
                    if profile:result['nickname']=profile['nickname']
                    return self.reply(result)
                if url.path=='/api/mall':
                    result=mall.listing(db,query.get('code',[''])[0],page=int(query.get('page',['1'])[0]))
                    for reward in result['rewards']:
                        if reward['kind']=='gift' and reward['title'] in REWARD_ART:
                            reward['image']=REWARD_ART[reward['title']]
                    return self.reply(result)
                if url.path=='/api/mall-ticket':
                    user=mall.user_for(db,query.get('code',[''])[0])
                    order=query.get('order',[''])[0]
                    row=db.execute('SELECT status FROM redemptions WHERE code=? AND user=?',(order,user)).fetchone()
                    if not row: return self.reply({'error':'兑换凭证不存在'},404)
                    token=sign_ticket(order)
                    image=qrcode.make(token,image_factory=qrcode.image.pure.PyPNGImage)
                    buffer=io.BytesIO();image.save(buffer)
                    return self.reply({'token':token,'status':row['status'],'image':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()})
                if url.path=='/api/ticket':
                    code = query.get('code',[''])[0]
                    row = db.execute('SELECT status FROM bookings WHERE code=?',(code,)).fetchone()
                    if not row: return self.reply({'error':'凭证不存在'},404)
                    token = sign_ticket(code)
                    image = qrcode.make(token, image_factory=qrcode.image.pure.PyPNGImage)
                    buffer = io.BytesIO(); image.save(buffer)
                    return self.reply({'token':token,'status':row['status'],'expiresIn':30,
                        'image':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()})
                if not actor: return self.reply({'error':'工作人员凭证无效'},403)
                if url.path=='/api/staff/me':
                    return self.reply({'actor':actor})
                if url.path=='/api/customer-admin':
                    if actor['role'] not in ('super','operator','readonly'):return self.reply({'error':'权限不足'},403)
                    search=query.get('search',[''])[0][:100];page=max(1,int(query.get('page',['1'])[0]));size=20
                    where='instr(lower(user),lower(?))>0 OR instr(lower(nickname),lower(?))>0 OR instr(phone,?)>0'
                    args=(search,search,search)
                    total=db.execute('SELECT count(*) FROM customer_profiles WHERE '+where,args).fetchone()[0]
                    page=min(page,max(1,math.ceil(total/size)))
                    items=[dict(row) for row in db.execute('SELECT p.user,p.nickname,p.phone,p.openid,p.consented_at,COALESCE((SELECT balance FROM members m WHERE m.user=p.user),0) balance FROM customer_profiles p WHERE '+where+' ORDER BY consented_at DESC,user LIMIT ? OFFSET ?',args+(size,(page-1)*size))]
                    return self.reply({'items':items,'total':total,'page':page,'size':size})
                if url.path=='/api/mall-admin':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    return self.reply(mall.listing(db,staff=True,page=int(query.get('page',['1'])[0])))
                if url.path=='/api/export-jobs':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    owner=hashlib.sha256(self.headers.get('Authorization','').encode()).hexdigest()
                    return self.reply([dict(r) for r in db.execute('SELECT * FROM export_jobs WHERE owner=? ORDER BY created DESC LIMIT 30',(owner,))])
                if url.path=='/api/export-download':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    owner=hashlib.sha256(self.headers.get('Authorization','').encode()).hexdigest()
                    job=db.execute("SELECT id FROM export_jobs WHERE id=? AND owner=? AND state='done'",(query.get('id',[''])[0],owner)).fetchone()
                    file=(EXPORT_DIR/(job['id']+'.csv')) if job else None
                    if not file or not file.is_file(): return self.reply({'error':'导出尚未就绪'},404)
                    # The immutable file is sent after releasing the database lock.
                    download=file
                else: download=None
                if download:
                    pass
                elif url.path=='/api/logs':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    page=max(1,int(query.get('page',['1'])[0])); size=20
                    search=query.get('search',[''])[0][:100]
                    action=query.get('action',[''])[0]
                    since=int(query.get('since',['0'])[0] or 0)
                    until=int(query.get('until',[str(now())])[0] or now())
                    params=(search,search,action,action,since,until)
                    archive=query.get('archived',['active'])[0]
                    if archive not in ('active','archived','all'): raise ValueError()
                    params=params+(archive,archive)
                    where="(instr(action,?)>0 OR instr(detail,?)>0) AND (?='' OR action=?) AND created BETWEEN ? AND ? AND (?='all' OR archived=CASE WHEN ?='archived' THEN 1 ELSE 0 END)"
                    total=db.execute('SELECT count(*) FROM logs WHERE '+where,params).fetchone()[0]
                    items=[dict(r) for r in db.execute('SELECT * FROM logs WHERE '+where+' ORDER BY id DESC LIMIT ? OFFSET ?',params+(size,(page-1)*size))]
                    return self.reply({'items':items,'total':total,'page':page,'size':size})
                if url.path=='/api/stock-logs':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    sid=int(query.get('session',['1'])[0])
                    return self.reply([dict(r) for r in db.execute('SELECT * FROM stock_logs WHERE session=? ORDER BY id DESC LIMIT 100',(sid,))])
                if url.path=='/api/blocked':
                    if actor['role'] not in ('super','operator'): return self.reply({'error':'权限不足'},403)
                    return self.reply([dict(r,kind='user') for r in db.execute('SELECT * FROM blocked ORDER BY user LIMIT 200')]+[dict(user=r['value'],reason=r['reason'],kind=r['kind']) for r in db.execute('SELECT * FROM identity_blocks ORDER BY kind,value LIMIT 200')])
                if url.path=='/api/alert-events':
                    if actor['role']!='super':return self.reply({'error':'仅超级管理员可查看系统告警'},403)
                    page=max(1,int(query.get('page',['1'])[0]));total=db.execute('SELECT count(*) FROM alert_events').fetchone()[0]
                    page=min(page,max(1,math.ceil(total/20)))
                    return self.reply({'items':[dict(row) for row in db.execute('SELECT * FROM alert_events ORDER BY id DESC LIMIT 20 OFFSET ?',((page-1)*20,))],'page':page,'size':20,'total':total,'webhookEnabled':os.environ.get('ALERT_WEBHOOK_ENABLED')=='1','webhookConfigured':bool(os.environ.get('ALERT_WEBHOOK_URL'))})
                if url.path=='/api/health':
                    if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                    free=shutil.disk_usage(Path(DB).resolve().parent).free
                    failed=db.execute("SELECT count(*) FROM export_jobs WHERE state='failed'").fetchone()[0]
                    alerts=[]
                    if free<200*1024*1024: alerts.append('可用磁盘低于200MB')
                    if BACKUP_STATE['lastError']: alerts.append('自动备份失败：'+BACKUP_STATE['lastError'])
                    if failed: alerts.append(str(failed)+'个导出任务失败')
                    if REMINDER_STATE['lastError']:alerts.append(REMINDER_STATE['lastError'])
                    uncertain=db.execute("SELECT count(*) FROM reminder_jobs WHERE status IN ('failed','unknown')").fetchone()[0]
                    if uncertain:alerts.append(str(uncertain)+'个提醒失败或结果待核对')
                    return self.reply({'serverTime':now(),'uptimeSeconds':int((now()-STARTED_AT)/1000),'database':'ok','databaseBytes':Path(DB).stat().st_size if Path(DB).is_file() else None,'diskFreeBytes':free,'sessions':db.execute('SELECT count(*) FROM sessions').fetchone()[0],'bookings':db.execute('SELECT count(*) FROM bookings').fetchone()[0],'backup':BACKUP_STATE,'reminderWorker':REMINDER_STATE,'rateBuckets':len(RATE_BUCKETS),'alerts':alerts})
                if url.path=='/api/backup-policy':
                    if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                    return self.reply({'policy':backup_policy(),'state':BACKUP_STATE})
                if url.path=='/api/user-limit':
                    if actor['role']!='super':return self.reply({'error':'权限不足'},403)
                    return self.reply({'limit':admin_controls.user_limit(db)})
                if url.path=='/api/limits':
                    if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                    return self.reply(RATE_LIMITS)
                if url.path=='/api/backups':
                    if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                    return self.reply([{'name':p.name,'size':p.stat().st_size,'created':int(p.stat().st_mtime*1000)} for p in sorted(BACKUP_DIR.glob('*.sqlite'),reverse=True)])
                if url.path=='/api/export':
                    if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                    sid = int(query.get('session',['1'])[0])
                    search = query.get('search',[''])[0][:100]
                    status = query.get('status',[''])[0]
                    if status not in ('','reserved','verified'): raise ValueError()
                    cursor = db.execute("SELECT user,code,status,created"+PROFILE_FIELDS+",id FROM bookings WHERE "+BOOKING_WHERE+" ORDER BY created DESC,id DESC",booking_params(sid,search,status))
                    self.send_response(200); self.send_header('Content-Type','text/csv; charset=utf-8'); self.send_header('Content-Disposition','attachment; filename="reservations.csv"'); self.send_header('Cache-Control','no-store'); self.send_header('Connection','close'); self.end_headers()
                    self.close_connection=True
                    self.wfile.write(b'\xef\xbb\xbf')
                    for values in [('会员标识','预约凭证','状态','预约时间','昵称','手机号','OpenID','预约编号')]:
                        output=io.StringIO(); csv.writer(output).writerow(values); self.wfile.write(output.getvalue().encode())
                    for row in cursor:
                        values = [str(v) for v in row]
                        values = ["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in values]
                        output=io.StringIO(); csv.writer(output).writerow(values); self.wfile.write(output.getvalue().encode())
                    return
                if url.path=='/api/admin':
                    bookings = []
                    if actor['role'] in ('super','operator','readonly'):
                        sid = int(query.get('session',['1'])[0])
                        page = max(1,int(query.get('page',['1'])[0]))
                        size = min(100,max(1,int(query.get('size',['20'])[0])))
                        search = query.get('search',[''])[0][:100]
                        status = query.get('status',[''])[0]
                        if status not in ('','reserved','verified'): raise ValueError()
                        where = BOOKING_WHERE
                        params = booking_params(sid,search,status)
                        total = db.execute('SELECT count(*) FROM bookings WHERE '+where,params).fetchone()[0]
                        page = min(page,max(1,math.ceil(total/size)))
                        bookings = [dict(r) for r in db.execute('SELECT bookings.*'+PROFILE_FIELDS+' FROM bookings WHERE '+where+' ORDER BY created DESC,id DESC LIMIT ? OFFSET ?',params+(size,(page-1)*size))]
                    logs = [dict(r) for r in db.execute('SELECT * FROM logs WHERE archived=0 ORDER BY id DESC LIMIT 100')] if actor['role'] in ('super','operator','readonly') else []
                    staff = [dict(r) for r in db.execute('SELECT name,role,enabled FROM staff')] if actor['role']=='super' else []
                    return self.reply({'actor':actor,'bookings':bookings,'logs':logs,'staff':staff,'page':locals().get('page',1),'size':locals().get('size',20),'total':locals().get('total',0)})
            if download:
                self.send_response(200); self.send_header('Content-Type','text/csv; charset=utf-8'); self.send_header('Content-Disposition','attachment; filename="reservations.csv"'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(download.stat().st_size)); self.end_headers()
                with download.open('rb') as file:
                    while chunk:=file.read(65536): self.wfile.write(chunk)
                return
            return self.reply({'error':'接口不存在'},404)
        except wechat.WeChatError as error: return self.reply({'error':str(error)},error.status)
        except points.PointsError as error: return self.reply({'error':str(error)},error.status)
        except (ValueError,TypeError,OverflowError): return self.reply({'error':'参数不正确'},400)
        except sqlite3.Error: return self.reply({'error':'系统繁忙，请重试'},503)
        except OSError: return self.reply({'error':'存储暂时不可用，请重试'},503)

    def do_POST(self):
        # Do not recycle a socket whose request body was rejected before reading.
        self.close_connection=True
        if not self.limit(): return
        try:
            length = int(self.headers.get('Content-Length',0))
            if length<0: raise ValueError()
            internal=self.path=='/internal/reservations'
            if internal and not secrets.compare_digest(self.headers.get('X-Reservation-Batch-Key',''),hmac.new(GATEWAY_KEY.encode(),b'reservation-batch',hashlib.sha256).hexdigest()):return self.reply({'error':'接口不存在'},404)
            maximum=256*1024 if internal else 3*1024*1024 if self.path=='/api/banner' else 10000
            if length>maximum: return self.reply({'error':'请求过大'},413)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data,dict): raise ValueError()
            self.close_connection=self.request_version!='HTTP/1.1' or self.headers.get('Connection','').lower()=='close'
            if internal:
                if not os.environ.get('TURSO_DATABASE_URL'):return self.reply({'error':'接口不存在'},404)
                requests=data.get('requests')
                if not isinstance(requests,list) or not 1<=len(requests)<=500:raise ValueError()
                results=[None]*len(requests);accepted=[];indices=[]
                for index,item in enumerate(requests):
                    if not isinstance(item,dict) or type(item.get('sid')) is not int or not isinstance(item.get('token'),str) or not 1<=len(item['token'])<=256 or not isinstance(item.get('ip'),str) or len(item['ip'])>64:raise ValueError()
                    retry=rate_retry('/api/reserve',item['ip'])
                    if retry:results[index]=(429,{'error':'操作过于频繁，请稍后重试','retryAfter':retry})
                    elif customer_auth.required() and not wechat.configured():results[index]=(503,{'error':'正式微信账号尚未配置'})
                    else:accepted.append((item['token'],item['sid']));indices.append(index)
                if accepted:
                    with connect() as db:
                        outcomes=reservation_batch.execute(db,accepted,now(),self.user_limited_policy,(WELCOME_SESSION,WELCOME_POINTS) if WELCOME_POINTS>0 else None)
                    for index,outcome in zip(indices,outcomes):results[index]=outcome
                    STATUS_CACHE.clear()
                return self.reply({'results':results})
            if self.path=='/api/reserve' and os.environ.get('TURSO_DATABASE_URL'):
                sid=int(data.get('session',1))
                # Welcome-point credit still uses the existing combined booking
                # and points transaction; never split those two writes.
                if not (WELCOME_POINTS>0 and sid==WELCOME_SESSION):
                    if customer_auth.required() and not wechat.configured():return self.reply({'error':'正式微信账号尚未配置'},503)
                    header=self.headers.get('Authorization','')
                    if not header.startswith('Bearer '):return self.reply({'error':'请先登录'},401)
                    global RESERVATION_BATCH
                    with RESERVATION_BATCH_LOCK:
                        if RESERVATION_BATCH is None:
                            RESERVATION_BATCH=reservation_batch.ReservationBatch(connect,self.user_limited_policy,STATUS_CACHE.clear)
                    status,result,timing=RESERVATION_BATCH.submit(header[7:],sid)
                    return self.reply(result,status,{'Server-Timing':timing})
            if self.path in ('/api/demo-shop/create','/api/demo-shop/simulate-payment','/api/demo-shop/draw','/api/demo-shop/checkout','/api/demo-shop/draw-batch'):
                if customer_auth.required() or wechat.configured():
                    return self.reply({'error':'门店商品暂未开放'},404)
                with connect() as db:
                    owner=self.shop_owner(db)
                    db.execute('BEGIN IMMEDIATE')
                    result=shop_demo.act(db,owner,self.path.rsplit('/',1)[-1],data,now())
                return self.reply(result)
            if self.path in ('/api/account/register','/api/account/login','/api/staff/register','/api/staff/login'):
                register=self.path.endswith('/register')
                with connect() as db:
                    if register:db.execute('BEGIN IMMEDIATE')
                    if self.path.startswith('/api/account/'):
                        result=customer_auth.customer_password(db,data,now(),register)
                    else:
                        result=customer_auth.staff_password(db,data,now(),register,lambda owner:self.staff_owner(db,owner))
                return self.reply(result)
            if self.path=='/api/staff/logout':
                header=self.headers.get('Authorization','')
                if header.startswith('Bearer '):
                    with connect() as db:
                        db.execute('DELETE FROM staff_password_sessions WHERE token_hash=?',(customer_auth.digest(header[7:]),))
                return self.reply({'ok':True})
            if self.path=='/api/auth/login':
                if data.get('privacyAccepted') is not True or data.get('privacyVersion')!=customer_auth.PRIVACY_VERSION:
                    return self.reply({'error':'请先阅读并同意当前隐私说明'},400)
                result=wechat.login(data.get('code'))
                if os.environ.get('WECHAT_RISK_ENABLED')=='1':
                    rank=wechat.risk_rank(result.get('openid',''),self.source_ip())
                    maximum=int(os.environ.get('WECHAT_MAX_RISK_RANK','2'))
                    if not 0<=maximum<=4:raise wechat.WeChatError('风险等级阈值配置无效')
                    if rank>maximum:return self.reply({'error':'此账号暂未通过安全校验，请联系门店'},403)
                with connect() as db:
                    response=customer_auth.issue(db,result,data.get('nickname'),now())
                    db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('customer-login',json.dumps({'user':response['user']}),now()))
                return self.reply(response)
            if self.path=='/api/auth/phone':
                with connect() as db:user=customer_auth.require_user(db,self.headers.get('Authorization',''),now())
                phone=wechat.phone(data.get('code'))
                with connect() as db:
                    if customer_auth.require_user(db,self.headers.get('Authorization',''),now())!=user:raise points.PointsError('登录已变更',401)
                    db.execute('UPDATE customer_profiles SET phone=? WHERE user=?',(phone,user))
                    db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('customer-phone',json.dumps({'user':user,'action':'authorized-phone-updated'}),now()))
                return self.reply({'ok':True,'phone':phone})
            if self.path in ('/api/auth/logout','/api/auth/profile','/api/reminders','/api/reminders/read','/api/reminder-config'):
                with connect() as db:
                    if self.path=='/api/reminder-config':
                        actor=self.actor(db)
                        if not actor or actor['role']!='super':return self.reply({'error':'仅超级管理员可以配置提醒模板'},403)
                        result=reminders.save_config(db,data)
                        db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('reminder-config',json.dumps({'actor':actor['name'],'config':result}),now()))
                        return self.reply(result)
                    if self.path.startswith('/api/auth/'):
                        user=customer_auth.require_user(db,self.headers.get('Authorization',''),now())
                        if self.path.endswith('/logout'):
                            db.execute('DELETE FROM customer_sessions WHERE token_hash=?',(customer_auth.digest(self.headers.get('Authorization','')[7:]),))
                        else:
                            nickname=str(data.get('nickname','')).strip()
                            if not 1<=len(nickname)<=40:raise ValueError()
                            db.execute('UPDATE customer_profiles SET nickname=? WHERE user=?',(nickname,user))
                        return self.reply({'ok':True})
                    user=self.customer_or_demo(db,data.get('user',''))
                    if self.path=='/api/reminders/read':
                        if not db.execute("UPDATE reminder_jobs SET read_at=? WHERE id=? AND user=? AND status='sent' AND channel='inbox'",(now(),int(data.get('id',0)),user)).rowcount:raise points.PointsError('站内提醒不存在',404)
                        return self.reply({'ok':True})
                    return self.reply(reminders.subscribe(db,user,int(data.get('session',1)),data.get('channel','inbox'),data.get('enabled',True),now(),data.get('accepted',False)))
            if self.path in ('/api/backup','/api/restore'):

                with reminders.DELIVERY_LOCK, alerts.DELIVERY_LOCK, DATA_LOCK:
                    with database() as db:
                        actor=self.actor(db)
                        if not actor or actor['role']!='super': return self.reply({'error':'仅超级管理员可以备份恢复'},403)
                    if self.path=='/api/backup':
                        name=create_backup()
                        with database() as db:
                            db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('/api/backup',json.dumps({'actor':actor['name'],'name':name}),now()))
                        return self.reply({'ok':True,'name':name})
                    name=str(data.get('name',''))
                    if Path(name).name!=name or not name.endswith('.sqlite') or data.get('confirm')!='确认恢复': raise ValueError()
                    source=(BACKUP_DIR/name).resolve()
                    validate_backup(source)
                    with closing(sqlite3.connect(source)) as media_snapshot:
                        columns={r[1] for r in media_snapshot.execute('PRAGMA table_info(sessions)')}
                        banners=[r[0] for r in media_snapshot.execute("SELECT banner FROM sessions WHERE banner<>''")] if 'banner' in columns else []
                    for banner in banners:
                        target=UPLOAD_DIR/Path(banner).name
                        if not target.exists():
                            media=BACKUP_DIR/'media'/target.name
                            if not media.is_file(): return self.reply({'error':'备份缺少海报文件，请补齐media目录'},400)
                    safety=create_backup('before-restore')
                    for banner in banners:
                        target=UPLOAD_DIR/Path(banner).name
                        if not target.exists():
                            UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
                            copy_asset(BACKUP_DIR/'media'/target.name,target)
                    close_database()
                    with closing(sqlite3.connect(source)) as snapshot:
                        with database() as target:
                            cloud_database.restore(snapshot,target)
                            saved=target.execute("SELECT value FROM settings WHERE key='limits'").fetchone() if target.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone() else None
                            if saved: RATE_LIMITS.update({k:tuple(v) for k,v in json.loads(saved[0]).items()})
                            target.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',('/api/restore',json.dumps({'actor':actor['name'],'source':name,'safety':safety}),now()))
                    initialize()
                    with connect() as restored:
                        restored.execute('DELETE FROM customer_sessions')
                        restored.execute('DELETE FROM staff_password_sessions')
                        restored.execute("UPDATE alert_events SET status='unknown',error='数据已恢复，请核对接收端；不自动补发' WHERE status IN ('blocked','sending')")
                        restored.execute("UPDATE reminder_jobs SET status='unknown',error='数据已恢复，请核对平台发送记录；不自动补发' WHERE channel IN ('wechat','sms') AND status IN ('scheduled','blocked','sending','failed')")
                        restored.execute("UPDATE export_jobs SET state='pending',error=NULL")
                    resume_exports()
                    STATUS_CACHE.clear()
                    return self.reply({'ok':True,'safety':safety})
            with connect() as db:
                db.execute('BEGIN IMMEDIATE')
                # Reservations authenticate the customer below. Looking up a staff
                # session here adds remote reads for every competing customer.
                actor = None if self.path=='/api/reserve' else self.actor(db)
                sid = int(data.get('session',1))
                if self.path in ('/api/mall/redeem','/api/mall/cancel'):
                    customer_auth.booking_owner(db,data.get('code',''),self.headers.get('Authorization',''),now(),self.strict_customer_accounts)
                    result=(mall.redeem if self.path.endswith('/redeem') else mall.cancel)(db,data,now())
                    db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',(self.path,json.dumps({'actor':mall.user_for(db,data.get('code','')),'order':result.get('order',{}).get('code',data.get('order')),'replayed':result.get('replayed',False)},ensure_ascii=False),now()))
                elif self.path=='/api/reserve':
                    if customer_auth.required() and not wechat.configured():return self.reply({'error':'正式微信账号尚未配置'},503)
                    user=self.customer_or_demo(db,data.get('user',''))
                    if not 1<=len(user)<=80: return self.reply({'error':'请填写体验身份'},400)
                    if admin_controls.blocked(db,user): return self.reply({'error':'该身份已被限制预约'},403)
                    if self.user_limited(db,user):return self.reply({'error':'预约操作过于频繁，请稍后重试'},429)
                    old = db.execute('SELECT * FROM bookings WHERE user=? AND session=?',(user,sid)).fetchone()
                    if old: return self.reply(dict(old,alreadyReserved=True))
                    session = db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()
                    if not session: return self.reply({'error':'场次不存在'},404)
                    if session['draft'] or session['paused'] or now()<session['starts'] or (session['ends'] and now()>=session['ends']):
                        return self.reply({'error':'本场次尚未开放、暂停或已结束'},409)
                    count = db.execute('SELECT count(*) FROM bookings WHERE session=?',(sid,)).fetchone()[0]
                    if count>=session['capacity']-session['held']: return self.reply({'error':'名额已约满'},409)
                    bid = secrets.token_urlsafe(16); code = secrets.token_hex(12).upper()
                    db.execute('INSERT INTO bookings(id,user,session,code,created) VALUES(?,?,?,?,?)',(bid,user,sid,code,now()))
                    if WELCOME_POINTS>0 and sid==WELCOME_SESSION:
                        points.record(db,'拾集门店',{
                            'user':user,'store':session['location'],'reference':'WELCOME-'+user,
                            'kind':'earn','amount':WELCOME_POINTS,
                        },now())
                    result = dict(db.execute('SELECT * FROM bookings WHERE id=?',(bid,)).fetchone())
                    db.execute('INSERT INTO stock_logs(session,delta,held_delta,reason,actor,created) VALUES(?,?,?,?,?,?)',(sid,-1,0,'预约成功',user,now()))
                else:
                    if not actor: return self.reply({'error':'工作人员凭证无效'},403)
                    if self.path=='/api/session/action':
                        if not self.allowed(actor,('super','operator')):return self.reply({'error':'权限不足'},403)
                        result=admin_controls.session_action(db,data,now(),actor['name']);old=result['before']
                    elif self.path in ('/api/session','/api/session/create'):
                        if not self.allowed(actor,('super','operator')): return self.reply({'error':'此角色无法管理场次'},403)
                        starts = int(data['starts']); capacity = int(data['capacity']); ends = int(data.get('ends',0))
                        count = db.execute('SELECT count(*) FROM bookings WHERE session=?',(sid,)).fetchone()[0] if self.path=='/api/session' else 0
                        title = str(data.get('title','快闪活动')).strip(); location = str(data.get('location','')).strip()
                        if not title or len(title)>100 or capacity<count or not 0<=capacity<=100000 or starts<0 or (ends and ends<=starts):
                            return self.reply({'error':'请检查名称、名额和起止时间'},400)
                        old=db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone() if self.path=='/api/session' else None
                        held=int(data.get('held',old['held'] if old else 0))
                        if held<0 or capacity-count-held<0: return self.reply({'error':'锁定名额不能超过剩余名额'},400)
                        reason=(str(data.get('reason','')).strip() or '场次配置')[:300]
                        visit_start=int(data.get('visit_start',old['visit_start'] if old else 0))
                        visit_end=int(data.get('visit_end',old['visit_end'] if old else 0))
                        if visit_start<0 or visit_end<0 or (visit_end and (not visit_start or visit_end<=visit_start)): raise ValueError()
                        banner=str(data.get('banner',old['banner'] if old else ''))
                        if banner and not (banner.startswith('/uploads/') and Path(banner).name==banner[len('/uploads/'):]): raise ValueError()
                        if banner and not (UPLOAD_DIR/Path(banner).name).is_file(): return self.reply({'error':'请先上传有效海报'},400)
                        values = (title,location,starts,capacity,int(bool(data.get('paused'))),ends,str(data.get('notes',''))[:2000],int(bool(data.get('draft'))))
                        if self.path.endswith('/create'):
                            sid = db.execute('INSERT INTO sessions(title,location,starts,capacity,paused,ends,notes,draft) VALUES(?,?,?,?,?,?,?,?)',values).lastrowid
                        else:
                            if not db.execute('UPDATE sessions SET title=?,location=?,starts=?,capacity=?,paused=?,ends=?,notes=?,draft=? WHERE id=?',values+(sid,)).rowcount:
                                return self.reply({'error':'场次不存在'},404)
                        db.execute('UPDATE sessions SET held=?,banner=?,visit_start=?,visit_end=? WHERE id=?',(held,banner,visit_start,visit_end,sid))
                        db.execute('INSERT INTO stock_logs(session,delta,held_delta,reason,actor,created) VALUES(?,?,?,?,?,?)',(sid,capacity-(old['capacity'] if old else 0),held-(old['held'] if old else 0),reason,actor['name'],now()))
                        result = {'ok':True,'session':sid}
                    elif self.path in ('/api/verify','/api/undo'):
                        roles = ('super','operator','verifier') if self.path=='/api/verify' else ('super',)
                        if not self.allowed(actor,roles): return self.reply({'error':'此角色没有操作权限'},403)
                        if self.path=='/api/undo' and not 1<=len(str(data.get('reason','')).strip())<=300:return self.reply({'error':'撤销核销必须填写原因（1–300字）'},400)
                        operation=str(data.get('operationId',''))
                        owner=hashlib.sha256(self.headers.get('Authorization','').encode()).hexdigest()
                        if operation:
                            if self.path!='/api/verify' or not data.get('code'): raise ValueError()
                            if len(operation)>100: raise ValueError()
                            previous=db.execute('SELECT * FROM verification_ops WHERE id=?',(operation,)).fetchone()
                            if previous:
                                if previous['owner']!=owner: return self.reply({'error':'同步记录属于其他工作人员'},403)
                                if previous['booking']!=str(data.get('code','')).strip().upper()+':'+str(sid)+':'+self.path: return self.reply({'error':'同步编号已用于其他凭证'},409)
                                result=json.loads(previous['response'])
                                result.update(changed=False,replayed=True,message='该同步记录已处理，请以后台当前状态为准')
                                return self.reply(result)
                        code = read_ticket(data['token']) if data.get('token') else str(data.get('code','')).strip().upper()
                        row = db.execute('SELECT * FROM bookings WHERE code=? AND session=?',(code,sid)).fetchone()
                        if not row: return self.reply({'error':'本场次无此凭证，请检查所选场次'},404)
                        target = 'verified' if self.path=='/api/verify' else 'reserved'
                        changed = row['status']!=target
                        if changed and target=='verified':
                            window=db.execute('SELECT visit_start,visit_end FROM sessions WHERE id=?',(sid,)).fetchone()
                            if window and ((window['visit_start'] and now()<window['visit_start']) or (window['visit_end'] and now()>window['visit_end'])):
                                return self.reply({'error':'当前不在本场次核销时间内'},409)
                        if changed:
                            db.execute('UPDATE bookings SET status=?,verified_at=?,verified_by=? WHERE code=?',(target,now() if target=='verified' else None,actor['name'] if target=='verified' else None,code))
                        result = {'ok':True,'status':target,'changed':changed,'verifiedAt':row['verified_at'] if not changed else now(),'verifiedBy':row['verified_by'] if not changed else actor['name'],'message':('核销成功' if changed else '此凭证已核销') if target=='verified' else ('已撤销核销' if changed else '此凭证尚未核销')}
                        if operation:
                            db.execute('INSERT INTO verification_ops VALUES(?,?,?,?,?)',(operation,owner,code+':'+str(sid)+':'+self.path,json.dumps(result,ensure_ascii=False),now()))
                    elif self.path=='/api/mall/reward':
                        if not self.allowed(actor,('super','operator')): return self.reply({'error':'权限不足'},403)
                        result=mall.save(db,data)
                    elif self.path=='/api/mall/fulfill':
                        if not self.allowed(actor,('super','operator','verifier')): return self.reply({'error':'权限不足'},403)
                        if data.get('token'): data['order']=read_ticket(data['token'])
                        result=mall.fulfill(db,data,actor['name'],now())
                    elif self.path=='/api/points':
                        if actor['role'] not in ('super','operator'): return self.reply({'error':'此角色无法登记积分'},403)
                        result=points.record(db,actor['name'],data,now())
                    elif self.path=='/api/banner':
                        if actor['role'] not in ('super','operator'): return self.reply({'error':'权限不足'},403)
                        raw=base64.b64decode(str(data.get('data','')),validate=True)
                        if not raw or len(raw)>2*1024*1024: return self.reply({'error':'图片不能超过2MB'},400)
                        extension='.png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else '.jpg' if raw.startswith(b'\xff\xd8\xff') else '.webp' if raw.startswith(b'RIFF') and raw[8:12]==b'WEBP' else None
                        if extension is None: return self.reply({'error':'请选择PNG、JPEG或WebP图片'},400)
                        directory=UPLOAD_DIR
                        directory.mkdir(parents=True,exist_ok=True)
                        filename=secrets.token_hex(16)+extension
                        (directory/filename).write_bytes(raw)
                        cloud_database.save_file(db,'uploads',directory/filename)
                        result={'ok':True,'path':'/uploads/'+filename}
                    elif self.path=='/api/logs/archive':
                        if actor['role']!='super': return self.reply({'error':'仅超级管理员可以归档'},403)
                        cutoff=int(data['before'])
                        if not 0<cutoff<now(): raise ValueError()
                        count=db.execute('UPDATE logs SET archived=1 WHERE created<? AND archived=0',(cutoff,)).rowcount
                        result={'ok':True,'archived':count}
                    elif self.path=='/api/export-jobs':
                        if actor['role'] not in ('super','operator','readonly'): return self.reply({'error':'权限不足'},403)
                        owner=hashlib.sha256(self.headers.get('Authorization','').encode()).hexdigest()
                        if db.execute("SELECT count(*) FROM export_jobs WHERE owner=? AND state='pending'",(owner,)).fetchone()[0]>=3: return self.reply({'error':'请等待当前导出完成'},409)
                        search=str(data.get('search',''))[:100]; status=str(data.get('status',''))
                        if status not in ('','reserved','verified'): raise ValueError()
                        kind=str(data.get('kind','bookings'))
                        since=int(data.get('since',0));until=int(data.get('until',now()))
                        if kind not in audit_exports.KINDS or not 0<=since<=until<=9223372036854775807:raise ValueError()
                        job_id=secrets.token_hex(16)
                        db.execute('INSERT INTO export_jobs(id,owner,session,search,status_filter,state,error,created,kind,from_time,until_time) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(job_id,owner,sid,search,status,'pending',None,now(),kind,since,until))
                        result={'ok':True,'id':job_id}
                    elif self.path=='/api/backup-policy':
                        if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                        policy={'enabled':bool(data.get('enabled')), 'intervalMinutes':int(data['intervalMinutes']), 'keep':int(data['keep'])}
                        if not 1<=policy['intervalMinutes']<=10080 or not 1<=policy['keep']<=365: raise ValueError()
                        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('backupPolicy',json.dumps(policy)))
                        result={'ok':True}
                    elif self.path=='/api/limits':
                        if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                        limits=data.get('limits',{})
                        if set(limits)!=set(RATE_LIMITS): raise ValueError()
                        for limit in limits.values():
                            if not isinstance(limit,list) or len(limit)!=2 or any(type(v)!=int for v in limit) or not 1<=limit[0]<=100000 or not 1<=limit[1]<=3600: raise ValueError()
                        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('limits',json.dumps(limits)))
                        RATE_LIMITS.update({k:tuple(v) for k,v in limits.items()})
                        result={'ok':True}
                    elif self.path=='/api/staff':
                        if actor['role']!='super': return self.reply({'error':'仅超级管理员可以管理账号'},403)
                        name = str(data['name']).strip(); role = data['role']
                        if not name or len(name)>80 or role not in ('operator','verifier','readonly'): raise ValueError()
                        if db.execute('SELECT 1 FROM staff WHERE name=?',(name,)).fetchone(): return self.reply({'error':'该姓名已存在，请编辑原账号或重置凭证'},409)
                        token = secrets.token_urlsafe(32)
                        db.execute('INSERT INTO staff(token_hash,name,role) VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),name,role))
                        result = {'ok':True,'token':token}
                    elif self.path=='/api/staff/disable':
                        if actor['role']!='super': return self.reply({'error':'权限不足'},403)
                        db.execute('UPDATE staff SET enabled=0 WHERE name=?',(str(data['name']),)); result={'ok':True}
                    elif self.path=='/api/staff/rotate':
                        if actor['role']!='super':return self.reply({'error':'仅超级管理员可以重置工作人员凭证'},403)
                        name=str(data.get('name','')).strip();reason=str(data.get('reason','')).strip()
                        if not name or not 1<=len(reason)<=300:raise points.PointsError('请填写唯一工作人员姓名及重置原因（1–300字）')
                        matches=db.execute('SELECT * FROM staff WHERE name=?',(name,)).fetchall()
                        if len(matches)!=1:raise points.PointsError('姓名不存在或对应多条记录，请先使用唯一姓名',409)
                        if not matches[0]['enabled']:raise points.PointsError('请先启用该工作人员，再重置凭证',409)
                        token=secrets.token_urlsafe(32)
                        old_owner=matches[0]['token_hash']
                        new_owner=customer_auth.digest(token)
                        db.execute('UPDATE staff SET token_hash=? WHERE token_hash=?',(new_owner,old_owner))
                        db.execute('UPDATE staff_passwords SET owner=? WHERE owner=?',(new_owner,old_owner))
                        db.execute('DELETE FROM staff_password_sessions WHERE owner=?',(old_owner,))
                        result={'ok':True,'token':token}
                    elif self.path=='/api/staff/update':
                        if actor['role']!='super':return self.reply({'error':'仅超级管理员可以管理账号'},403)
                        result=admin_controls.staff_update(db,data)
                    elif self.path=='/api/user-limit':
                        if actor['role']!='super':return self.reply({'error':'仅超级管理员可以配置用户限流'},403)
                        result=admin_controls.save_user_limit(db,data)
                    elif self.path=='/api/block':
                        if not self.allowed(actor,('super','operator')): return self.reply({'error':'权限不足'},403)
                        result=admin_controls.block(db,actor,data,now())
                    else: return self.reply({'error':'接口不存在'},404)
                    detail = {'actor':actor['name'],'role':actor['role'],'session':sid,'data':{k:v for k,v in data.items() if k not in ('token','data')}}
                    if self.path in ('/api/session','/api/session/create','/api/session/action'):
                        detail.update(before=dict(old) if old else None,after=dict(db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()))
                    if self.path=='/api/staff/update':detail.update(before=result['before'],after=result['after'])
                    if self.path=='/api/banner': detail['path']=result['path']
                    if self.path=='/api/mall/reward': detail.update(before=result['before'],after=result['after'])
                    if self.path in ('/api/verify','/api/undo'):
                        detail.update(booking=row['id'],changed=changed,device=str(data.get('device',self.source_ip()))[:160])
                    db.execute('INSERT INTO logs(action,detail,created) VALUES(?,?,?)',(self.path,json.dumps(detail,ensure_ascii=False),now()))
                db.commit()
                STATUS_CACHE.clear()
                if self.path=='/api/export-jobs': EXPORT_WORKERS.submit(generate_export,result['id'])
                return self.reply(result)
        except wechat.WeChatError as error: return self.reply({'error':str(error)},error.status)
        except points.PointsError as error: return self.reply({'error':str(error)},error.status)
        except (ValueError,KeyError,TypeError,OverflowError): return self.reply({'error':'参数无效或二维码已过期，请检查后重试'},400)
        except sqlite3.Error: return self.reply({'error':'系统繁忙，请重试'},503)
        except OSError: return self.reply({'error':'存储暂时不可用，请重试'},503)
if __name__=='__main__':
    # Interactive previews use Node unless an ingress is explicitly requested.
    # Merely having an old Go binary on disk must not change preview behavior.
    os.environ.setdefault('APP_EDGE','node')
    Handler.strict_customer_accounts=True
    initialize()
    with connect() as db:
        cloud_database.hydrate_files(db,{'uploads':UPLOAD_DIR,'backups':BACKUP_DIR,'exports':EXPORT_DIR})
    resume_exports()
    http=AppServer(('127.0.0.1',int(os.environ.get('APP_PORT','8000'))),Handler)
    stop=threading.Event()
    try:
        from urllib.request import build_opener,ProxyHandler
        origin=f'http://127.0.0.1:{http.server_port}'
        with build_opener(ProxyHandler({})).open(origin+'/',timeout=5) as response:
            if response.status!=200:raise RuntimeError('预览首页自检失败')
        print('统一登录 '+origin+'/',flush=True)
        print('HTTP入口 '+os.environ['APP_EDGE']+' · 首页自检通过',flush=True)
        if not os.environ.get('ADMIN_TOKEN'):
            print('本次管理员邀请码 '+ADMIN,flush=True)
        threading.Thread(target=backup_loop,args=(stop,),daemon=True).start()
        threading.Thread(target=reminder_loop,args=(stop,),daemon=True).start()
        http.serve_forever()
    finally:
        stop.set()
        http.shutdown()
        http.server_close()
