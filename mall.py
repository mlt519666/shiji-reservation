"""Local points rewards, with atomic inventory, ledger and fulfillment."""
import secrets
import points


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS rewards(
      id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,kind TEXT NOT NULL,
      cost INTEGER NOT NULL CHECK(cost>0),stock INTEGER NOT NULL CHECK(stock>=0),
      store TEXT NOT NULL,description TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS redemptions(
      code TEXT PRIMARY KEY,user TEXT NOT NULL,reward INTEGER NOT NULL,title TEXT NOT NULL,
      kind TEXT NOT NULL,cost INTEGER NOT NULL,store TEXT NOT NULL,description TEXT NOT NULL,
      request_id TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created INTEGER NOT NULL,
      fulfilled_at INTEGER,fulfilled_by TEXT,UNIQUE(user,request_id));
    CREATE INDEX IF NOT EXISTS redemption_user_created ON redemptions(user,created DESC);
    ''')


def user_for(db, code):
    row=db.execute('SELECT user FROM bookings WHERE code=?',(code,)).fetchone()
    if not row: raise points.PointsError('请先完成预约后进入会员服务',404)
    return row['user']


def listing(db, code='', staff=False, page=1):
    user=None if staff else user_for(db,code)
    rewards=[dict(r) for r in db.execute('SELECT * FROM rewards '+('' if staff else 'WHERE active=1 ')+'ORDER BY id DESC')]
    where='' if staff else ' WHERE user=?'
    args=() if staff else (user,)
    total=db.execute('SELECT count(*) FROM redemptions'+where,args).fetchone()[0]
    page=min(max(1,page),max(1,(total+9)//10))
    orders=[dict(r) for r in db.execute('SELECT * FROM redemptions'+where+' ORDER BY created DESC,code LIMIT 10 OFFSET ?',args+((page-1)*10,))]
    result={'rewards':rewards,'orders':orders,'page':page,'total':total,'size':10}
    if not staff:
        account=db.execute('SELECT balance FROM members WHERE user=?',(user,)).fetchone()
        result['balance']=account['balance'] if account else 0
    return result


def save(db,data):
    title=str(data.get('title','')).strip();store=str(data.get('store','')).strip()
    description=str(data.get('description','')).strip();kind=data.get('kind')
    cost=data.get('cost');stock=data.get('stock');rid=data.get('id',0)
    if type(rid) is not int or not 0<=rid<=9223372036854775807:
        raise points.PointsError('兑换项目编号无效')
    if not title or len(title)>100 or not store or len(store)>100 or len(description)>1000 or kind not in ('gift','voucher'):
        raise points.PointsError('请填写名称、门店、兑换说明及礼品/现金券类型')
    if type(cost) is not int or not 1<=cost<=1000000000 or type(stock) is not int or not 0<=stock<=100000:
        raise points.PointsError('积分须为正整数，库存须为0至100000的整数')
    values=(title,kind,cost,stock,store,description,int(bool(data.get('active'))))
    before=db.execute('SELECT * FROM rewards WHERE id=?',(rid,)).fetchone() if rid else None
    if rid:
        if not db.execute('UPDATE rewards SET title=?,kind=?,cost=?,stock=?,store=?,description=?,active=? WHERE id=?',values+(rid,)).rowcount:
            raise points.PointsError('兑换项目不存在',404)
    else: rid=db.execute('INSERT INTO rewards(title,kind,cost,stock,store,description,active) VALUES(?,?,?,?,?,?,?)',values).lastrowid
    return {'ok':True,'id':rid,'before':dict(before) if before else None,'after':dict(db.execute('SELECT * FROM rewards WHERE id=?',(rid,)).fetchone())}


def redeem(db,data,created):
    user=user_for(db,data.get('code',''));request=str(data.get('requestId',''))
    if not 8<=len(request)<=100: raise points.PointsError('兑换请求编号无效')
    rid=data.get('reward')
    if type(rid) is not int or not 1<=rid<=9223372036854775807:
        raise points.PointsError('兑换项目编号无效')
    old=db.execute('SELECT * FROM redemptions WHERE user=? AND request_id=?',(user,request)).fetchone()
    if old:
        if old['reward']!=rid: raise points.PointsError('请求编号已用于其他兑换项目',409)
        return {'ok':True,'replayed':True,'order':dict(old)}
    reward=db.execute('SELECT * FROM rewards WHERE id=? AND active=1',(rid,)).fetchone()
    if not reward: raise points.PointsError('兑换项目已下架',409)
    if "expectedCost" in data and (type(data["expectedCost"]) is not int or data["expectedCost"] != reward["cost"]):
        raise points.PointsError('所需积分已调整，请刷新小铺后重新确认',409)
    if not reward['stock']: raise points.PointsError('兑换库存不足',409)
    code='R'+secrets.token_hex(12).upper()
    points.record(db,user,{'user':user,'store':reward['store'],'reference':'MALL-'+code,'kind':'spend','points':reward['cost'],'amount':'0'},created,internal=True)
    db.execute('UPDATE rewards SET stock=stock-1 WHERE id=?',(rid,))
    db.execute('INSERT INTO redemptions(code,user,reward,title,kind,cost,store,description,request_id,created) VALUES(?,?,?,?,?,?,?,?,?,?)',
        (code,user,rid,reward['title'],reward['kind'],reward['cost'],reward['store'],reward['description'],request,created))
    return {'ok':True,'replayed':False,'order':dict(db.execute('SELECT * FROM redemptions WHERE code=?',(code,)).fetchone())}


def cancel(db,data,created):
    user=user_for(db,data.get('code',''))
    row=db.execute('SELECT * FROM redemptions WHERE code=? AND user=?',(data.get('order',''),user)).fetchone()
    if not row: raise points.PointsError('兑换订单不存在',404)
    if row['status']=='fulfilled': raise points.PointsError('已领取的兑换订单不能取消',409)
    if row['status']=='cancelled': return {'ok':True,'replayed':True}
    db.execute('UPDATE redemptions SET status=\'cancelled\' WHERE code=?',(row['code'],))
    db.execute('UPDATE rewards SET stock=stock+1 WHERE id=?',(row['reward'],))
    db.execute('UPDATE members SET balance=balance+? WHERE user=?',(row['cost'],user))
    balance=db.execute('SELECT balance FROM members WHERE user=?',(user,)).fetchone()[0]
    db.execute('INSERT INTO points_ledger(user,store,reference,kind,amount_cents,delta,balance_after,created,actor) VALUES(?,?,?,?,?,?,?,?,?)',
        (user,row['store'],'MALL-'+row['code'],'refund',0,row['cost'],balance,created,user))
    return {'ok':True,'replayed':False,'balance':balance}


def fulfill(db,data,actor,created):
    row=db.execute('SELECT * FROM redemptions WHERE code=?',(data.get('order',''),)).fetchone()
    if not row: raise points.PointsError('兑换凭证不存在',404)
    if data.get('store')!=row['store']: raise points.PointsError('兑换门店不匹配',409)
    if row['status']=='cancelled': raise points.PointsError('该兑换订单已取消',409)
    changed=row['status']!='fulfilled'
    if changed: db.execute("UPDATE redemptions SET status='fulfilled',fulfilled_at=?,fulfilled_by=? WHERE code=?",(created,actor,row['code']))
    return {'ok':True,'changed':changed,'message':'兑换领取成功' if changed else '此兑换凭证已领取','order':dict(db.execute('SELECT * FROM redemptions WHERE code=?',(row['code'],)).fetchone())}


def validate_backup(db):
    names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not ({'rewards','redemptions'} & names): return
    if not {'rewards','redemptions'}.issubset(names): raise points.PointsError('备份兑换表不完整')
    if db.execute("SELECT 1 FROM redemptions o LEFT JOIN rewards r ON r.id=o.reward WHERE r.id IS NULL OR o.cost<=0 OR o.status NOT IN ('pending','fulfilled','cancelled') LIMIT 1").fetchone():
        raise points.PointsError('备份兑换订单无效')
    for row in db.execute('SELECT * FROM redemptions'):
        entries={r['kind']:r['delta'] for r in db.execute('SELECT kind,delta FROM points_ledger WHERE user=? AND store=? AND reference=?',(row['user'],row['store'],'MALL-'+row['code']))}
        if entries.get('spend')!=-row['cost'] or (entries.get('refund')!=row['cost'] if row['status']=='cancelled' else 'refund' in entries):
            raise points.PointsError('备份兑换订单与积分账本不一致')
