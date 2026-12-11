"""Durable, deduplicated operating alerts and an optional generic HTTPS webhook."""
import hashlib,json,os,threading
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler


DELIVERY_LOCK=threading.RLock()

def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS alert_events(id INTEGER PRIMARY KEY,fingerprint TEXT NOT NULL,
      message TEXT NOT NULL,status TEXT NOT NULL,created INTEGER NOT NULL,last_seen INTEGER NOT NULL,
      resolved_at INTEGER,error TEXT NOT NULL DEFAULT '');
      CREATE UNIQUE INDEX IF NOT EXISTS active_alert ON alert_events(fingerprint) WHERE resolved_at IS NULL;''')
    db.execute("UPDATE alert_events SET status='unknown',error='告警发送中断，请核对接收端记录' WHERE status='sending'")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def send(message):
    endpoint=os.environ.get('ALERT_WEBHOOK_URL','')
    url=urlsplit(endpoint)
    if url.scheme!='https' or not url.hostname or url.username or url.password:
        raise ValueError('告警接收地址须为HTTPS且不能包含用户名密码')
    headers={'Content-Type':'application/json'}
    if os.environ.get('ALERT_WEBHOOK_TOKEN'):headers['Authorization']='Bearer '+os.environ['ALERT_WEBHOOK_TOKEN']
    request=Request(endpoint,data=json.dumps({'source':'shiji','text':message},ensure_ascii=False).encode(),headers=headers)
    with build_opener(NoRedirect()).open(request,timeout=5) as response:
        if not 200<=response.status<300:raise ValueError('告警接收端未确认成功')


def tick(connect,messages,current):
    with DELIVERY_LOCK:return _tick(connect,messages,current)

def _tick(connect,messages,current):
    messages=set(messages)
    with connect() as db:
        for row in db.execute('SELECT id,message FROM alert_events WHERE resolved_at IS NULL').fetchall():
            if row['message'] not in messages:db.execute('UPDATE alert_events SET resolved_at=? WHERE id=?',(current,row['id']))
        for message in messages:
            fingerprint=hashlib.sha256(message.encode()).hexdigest()
            db.execute("INSERT INTO alert_events(fingerprint,message,status,created,last_seen) VALUES(?,?,'blocked',?,?) ON CONFLICT(fingerprint) WHERE resolved_at IS NULL DO UPDATE SET last_seen=excluded.last_seen",(fingerprint,message,current,current))
        pending=db.execute("SELECT id,message FROM alert_events WHERE status='blocked' AND resolved_at IS NULL ORDER BY id LIMIT 5").fetchall() if os.environ.get('ALERT_WEBHOOK_ENABLED')=='1' and os.environ.get('ALERT_WEBHOOK_URL') else []
    for row in pending:
        with connect() as db:
            if not db.execute("UPDATE alert_events SET status='sending' WHERE id=? AND status='blocked' AND resolved_at IS NULL",(row['id'],)).rowcount:continue
        try:send(row['message']);status,error='sent',''
        except Exception:status,error='unknown','告警提交结果不确定，请核对接收端；不自动重发'
        with connect() as db:db.execute('UPDATE alert_events SET status=?,error=? WHERE id=?',(status,error,row['id']))
