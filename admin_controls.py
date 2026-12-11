"""Administrative controls shared by HTTP endpoints and tests."""
import json,re
import points


def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS identity_blocks(kind TEXT NOT NULL,value TEXT NOT NULL,
      reason TEXT NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL,PRIMARY KEY(kind,value));''')


def normalize(kind,value):
    value=str(value).strip()
    if kind=='openid':
        value=value.removeprefix('wx:')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',value):raise points.PointsError('OpenID格式无效')
    elif kind=='phone':
        value=re.sub(r'[\s-]','',value)
        if re.fullmatch(r'(?:\+?86)?1\d{10}',value):value=value[-11:]
        elif not re.fullmatch(r'\+[1-9]\d{6,14}',value):raise points.PointsError('手机号格式无效')
    elif kind!='user' or not 1<=len(value)<=80:raise points.PointsError('限制身份类型或内容无效')
    return value


def block(db,actor,data,current):
    kind=data.get('kind','user');value=normalize(kind,data.get('user',''))
    reason=str(data.get('reason','')).strip()[:300]
    if kind=='user':
        if data.get('remove'):db.execute('DELETE FROM blocked WHERE user=?',(value,))
        else:db.execute('INSERT OR REPLACE INTO blocked VALUES(?,?)',(value,reason))
    elif data.get('remove'):db.execute('DELETE FROM identity_blocks WHERE kind=? AND value=?',(kind,value))
    else:db.execute('INSERT OR REPLACE INTO identity_blocks VALUES(?,?,?,?,?)',(kind,value,reason,current,actor['name']))
    return {'ok':True,'kind':kind,'value':value}


def blocked(db,user):
    if db.execute('SELECT 1 FROM blocked WHERE user=?',(user,)).fetchone():return True
    profile=db.execute('SELECT openid,phone FROM customer_profiles WHERE user=?',(user,)).fetchone()
    candidates=[('openid',user[3:])] if user.startswith('wx:') else []
    if profile and profile['phone']:candidates.append(('phone',normalize('phone',profile['phone'])))
    return any(db.execute('SELECT 1 FROM identity_blocks WHERE kind=? AND value=?',pair).fetchone() for pair in candidates)


def user_limit(db):
    row=db.execute("SELECT value FROM settings WHERE key='userReserveLimit'").fetchone()
    return json.loads(row[0]) if row else [5,10]


def save_user_limit(db,data):
    value=data.get('limit')
    if not isinstance(value,list) or len(value)!=2 or any(type(x) is not int for x in value) or not 1<=value[0]<=1000 or not 1<=value[1]<=3600:
        raise points.PointsError('用户限流须为[次数,窗口秒数]，次数1–1000，窗口1–3600')
    db.execute("INSERT OR REPLACE INTO settings VALUES('userReserveLimit',?)",(json.dumps(value),))
    return {'limit':value}


def staff_update(db,data):
    original=str(data.get('name','')).strip();name=str(data.get('newName',original)).strip();role=data.get('role')
    if not name or len(name)>80 or role not in ('operator','verifier','readonly') or type(data.get('enabled')) is not bool:
        raise points.PointsError('请填写有效姓名、角色及启用状态')
    old=db.execute('SELECT * FROM staff WHERE name=?',(original,)).fetchall()
    if len(old)!=1:raise points.PointsError('姓名不存在或对应多条记录，请使用唯一工作人员姓名',409)
    if db.execute('SELECT 1 FROM staff WHERE name=? AND token_hash<>?',(name,old[0]['token_hash'])).fetchone():
        raise points.PointsError('该姓名已被使用',409)
    db.execute('UPDATE staff SET name=?,role=?,enabled=? WHERE token_hash=?',(name,role,int(data['enabled']),old[0]['token_hash']))
    return {'ok':True,'before':dict(name=old[0]['name'],role=old[0]['role'],enabled=old[0]['enabled']),
        'after':dict(name=name,role=role,enabled=data['enabled'])}


def session_action(db,data,current,actor):
    sid=int(data.get('session',1));action=data.get('action');reason=str(data.get('reason','')).strip()
    if action not in ('publish','start','end','pause','resume') or not 1<=len(reason)<=300:
        raise points.PointsError('请选择状态操作并填写原因（1–300字）')
    row=db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()
    if not row:raise points.PointsError('场次不存在',404)
    before=dict(row)
    if action=='publish':db.execute('UPDATE sessions SET draft=0 WHERE id=?',(sid,))
    elif action=='start':db.execute('UPDATE sessions SET draft=0,paused=0,starts=?,ends=0 WHERE id=?',(current,sid))
    elif action=='end':db.execute('UPDATE sessions SET starts=min(starts,?),ends=? WHERE id=?',(current-1,current,sid))
    else:db.execute('UPDATE sessions SET paused=? WHERE id=?',(int(action=='pause'),sid))
    db.execute('INSERT INTO stock_logs(session,delta,held_delta,reason,actor,created) VALUES(?,0,0,?,?,?)',(sid,'状态操作 '+action+'：'+reason,actor,current))
    return {'ok':True,'session':sid,'before':before,'after':dict(db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone())}
