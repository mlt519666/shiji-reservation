"""Durable reservation reminders. Offline inbox works without a platform account."""
import json, os, re, threading
from datetime import datetime,timezone,timedelta
import points, wechat, sms

DELIVERY_LOCK=threading.RLock()

DEFAULT={'enabled':True,'leadMinutes':5,'templateId':'','scene':'trial',
         'fields':{'thing1':'title','time2':'starts','thing3':'location'}}


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS reminder_jobs(id INTEGER PRIMARY KEY,session INTEGER NOT NULL,user TEXT NOT NULL,
      channel TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'scheduled',created INTEGER NOT NULL,
      sent_at INTEGER,read_at INTEGER,attempts INTEGER NOT NULL DEFAULT 0,error TEXT NOT NULL DEFAULT '',
      UNIQUE(session,user,channel));
    CREATE INDEX IF NOT EXISTS reminders_state ON reminder_jobs(status,session);
    ''')
    # A crash after the platform accepted a request cannot safely be auto-retried.
    db.execute("UPDATE reminder_jobs SET status='unknown',error='发送中断，结果不确定，请核对平台记录；不自动重发' WHERE status='sending'")


def config(db):
    row=db.execute("SELECT value FROM settings WHERE key='reminders'").fetchone()
    return dict(DEFAULT,**json.loads(row[0])) if row else dict(DEFAULT)


def save_config(db,data):
    result={key:data.get(key,DEFAULT[key]) for key in DEFAULT}
    if type(result['enabled']) is not bool or type(result['leadMinutes']) is not int or not 0<=result['leadMinutes']<=1440:
        raise points.PointsError('提醒提前时间须为0–1440分钟')
    if not isinstance(result['templateId'],str) or len(result['templateId'])>200 or result['scene'] not in ('trial','developer','formal'):
        raise points.PointsError('模板或发布环境无效')
    fields=result['fields']
    if not isinstance(fields,dict) or not 1<=len(fields)<=5 or any(not re.fullmatch(r'(?:thing|time|date|number|character_string)\d+',str(k)) or v not in ('title','location','starts','session') for k,v in fields.items()):
        raise points.PointsError('模板字段须映射到title、location、starts或session')
    db.execute("INSERT OR REPLACE INTO settings VALUES('reminders',?)",(json.dumps(result),))
    return result


def subscribe(db,user,sid,channel,enabled,current,accepted=False):
    if channel not in ('inbox','wechat','sms') or type(enabled) is not bool:
        raise points.PointsError('提醒渠道无效')
    scene=db.execute('SELECT * FROM sessions WHERE id=? AND draft=0',(sid,)).fetchone()
    if not scene:raise points.PointsError('场次不存在',404)
    if enabled and scene['starts']<=current:raise points.PointsError('本场已开放，无需开抢提醒',409)
    if channel in ('wechat','sms') and (not user.startswith('wx:') or (enabled and accepted is not True)):
        raise points.PointsError('请先微信登录并授权一次性订阅',403)
    if channel=='sms' and enabled:
        profile=db.execute('SELECT phone FROM customer_profiles WHERE user=?',(user,)).fetchone()
        if not profile or not profile['phone']:raise points.PointsError('请先授权绑定手机号',400)
    old=db.execute('SELECT * FROM reminder_jobs WHERE session=? AND user=? AND channel=?',(sid,user,channel)).fetchone()
    if old and old['status'] in ('sent','sending','unknown'):
        if old['status']=='sent':return dict(old)
        raise points.PointsError('此提醒正在发送或结果待核对，不可重复创建',409)
    status='scheduled' if enabled else 'cancelled'
    db.execute('''INSERT INTO reminder_jobs(session,user,channel,status,created) VALUES(?,?,?,?,?)
      ON CONFLICT(session,user,channel) DO UPDATE SET status=excluded.status,error='' ''',(sid,user,channel,status,current))
    return dict(db.execute('SELECT * FROM reminder_jobs WHERE session=? AND user=? AND channel=?',(sid,user,channel)).fetchone())


def listing(db,user=None,page=1):
    where='WHERE r.user=?' if user else ''
    args=(user,) if user else ()
    total=db.execute('SELECT count(*) FROM reminder_jobs r '+where,args).fetchone()[0]
    page=min(max(1,page),max(1,(total+19)//20))
    rows=[dict(row) for row in db.execute('''SELECT r.*,s.title,s.location,s.starts FROM reminder_jobs r
      JOIN sessions s ON s.id=r.session '''+where+' ORDER BY r.id DESC LIMIT 20 OFFSET ?',args+((page-1)*20,))]
    return {'items':rows,'page':page,'size':20,'total':total}


def payload(cfg,scene):
    values={'title':scene['title'],'location':scene['location'],'session':str(scene['id']),
      'starts':datetime.fromtimestamp(scene['starts']/1000,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')}
    return {key:{'value':str(values[source])[:20] if key.startswith('thing') else str(values[source])} for key,source in cfg['fields'].items()}


def tick(connect,current):
    with DELIVERY_LOCK:
        return _tick(connect,current)


def _tick(connect,current):
    with connect() as db:
        cfg=config(db)
        if not cfg['enabled']:return
        jobs=db.execute('''SELECT r.id FROM reminder_jobs r JOIN sessions s ON s.id=r.session
          WHERE r.status IN ('scheduled','blocked') AND s.draft=0 AND s.paused=0
          AND s.starts-?<=? ORDER BY r.id LIMIT 30''',(cfg['leadMinutes']*60000,current)).fetchall()
    for job in jobs:
        with connect() as db:
            row=db.execute('''SELECT r.*,s.title,s.location,s.starts,s.draft,s.paused FROM reminder_jobs r JOIN sessions s ON s.id=r.session WHERE r.id=?''',(job['id'],)).fetchone()
            cfg=config(db)
            if not row or row['status'] not in ('scheduled','blocked') or not cfg['enabled'] or row['draft'] or row['paused'] or row['starts']-cfg['leadMinutes']*60000>current:continue
            if row['starts']<current:
                db.execute("UPDATE reminder_jobs SET status='expired',error='已错过提醒窗口，不补发过期提醒' WHERE id=?",(row['id'],));continue
            if row['channel']=='inbox':
                db.execute("UPDATE reminder_jobs SET status='sent',sent_at=?,error='' WHERE id=?",(current,row['id']));continue
            available=(os.environ.get('SMS_SEND_ENABLED')=='1' and sms.configured()) if row['channel']=='sms' else (os.environ.get('WECHAT_SEND_ENABLED')=='1' and wechat.configured() and cfg['templateId'])
            if not available:
                db.execute("UPDATE reminder_jobs SET status='blocked',error='发送未启用或模板/账号未配置' WHERE id=?",(row['id'],));continue
            profile=db.execute('SELECT openid,phone FROM customer_profiles WHERE user=?',(row['user'],)).fetchone()
            if not profile:
                db.execute("UPDATE reminder_jobs SET status='failed',error='微信身份记录不存在' WHERE id=?",(row['id'],));continue
            scene=dict(id=row['session'],title=row['title'],location=row['location'],starts=row['starts'])
            data=payload(cfg,scene)
            sources=os.environ.get('SMS_TEMPLATE_FIELDS','title,starts').split(',')
            if row['channel']=='sms' and (len(sources)>10 or any(value not in ('title','location','starts','session') for value in sources)):
                db.execute("UPDATE reminder_jobs SET status='failed',error='短信模板字段配置无效' WHERE id=?",(row['id'],));continue
            sms_values={'title':scene['title'],'location':scene['location'],'session':str(scene['id']),'starts':datetime.fromtimestamp(scene['starts']/1000,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')}
            db.execute("UPDATE reminder_jobs SET status='sending',attempts=attempts+1,error='' WHERE id=?",(row['id'],))
        try:
            if row['channel']=='sms':sms.send(profile['phone'],[sms_values[field] for field in sources],row['id'])
            else:wechat.send_subscription(profile['openid'],cfg['templateId'],data,cfg['scene'])
            status,error='sent',''
        except wechat.WeChatError as failure:
            status,error=('failed' if failure.status==400 else 'unknown'),str(failure)
        except Exception:
            status,error='unknown','发送结果不确定，请核对平台记录；不自动重发'
        with connect() as db:
            db.execute('UPDATE reminder_jobs SET status=?,error=?,sent_at=? WHERE id=? AND status=\'sending\'',
                (status,error,current if status=='sent' else None,row['id']))
