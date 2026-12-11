"""Integer loyalty-point ledger for locally recorded store transactions."""
from decimal import Decimal, InvalidOperation

RULES = [
    '积分累计：按实际消费金额累计，每满1元获得1积分。单笔消费积分向下取整，不足1元的部分不计入。',
    '到账时间：消费记录确认成功后，积分实时计入账户，可在积分记录中查看。',
    '积分使用：可用于购买现金券、兑换礼品等，具体项目及所需积分以积分商城公示为准。',
]

class PointsError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS members(user TEXT PRIMARY KEY,balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0));
    CREATE TABLE IF NOT EXISTS points_ledger(
        id INTEGER PRIMARY KEY AUTOINCREMENT,user TEXT NOT NULL,store TEXT NOT NULL,
        reference TEXT NOT NULL,kind TEXT NOT NULL,amount_cents INTEGER NOT NULL,
        delta INTEGER NOT NULL,balance_after INTEGER NOT NULL,created INTEGER NOT NULL,
        actor TEXT NOT NULL,UNIQUE(store,reference,kind));
    CREATE INDEX IF NOT EXISTS points_user_id ON points_ledger(user,id);
    """)


def member(db, code, page):
    booking = db.execute('SELECT user FROM bookings WHERE code=?',(code,)).fetchone()
    if not booking:
        raise PointsError('请先完成预约后查看会员信息',404)
    user = booking['user']
    account = db.execute('SELECT balance FROM members WHERE user=?',(user,)).fetchone()
    total = db.execute('SELECT count(*) FROM points_ledger WHERE user=?',(user,)).fetchone()[0]
    page = min(max(1,page), max(1,(total+9)//10))
    records = [dict(row) for row in db.execute('SELECT * FROM points_ledger WHERE user=? ORDER BY id DESC LIMIT 10 OFFSET ?',(user,(page-1)*10))]
    return {'user':user,'balance':account['balance'] if account else 0,'records':records,'page':page,'total':total,'size':10,'rules':RULES}


def record(db, actor, data, created, internal=False):
    user = str(data.get('user','')).strip()
    store = str(data.get('store','')).strip()
    reference = str(data.get('reference','')).strip()
    kind = data.get('kind')
    if reference.startswith('MALL-') and not internal:
        raise PointsError('MALL-为系统兑换单据保留前缀')
    if not user or len(user)>80 or not store or len(store)>100 or not reference or len(reference)>100 or kind not in ('earn','spend'):
        raise PointsError('请填写用户、门店、业务单号和记录类型')
    try:
        amount = Decimal(str(data.get('amount','')))
        if not amount.is_finite() or amount<0 or amount>1000000:
            raise PointsError('金额须为0至100万元之间的有效数值')
        cents = int(amount*100)
        if amount*100 != cents:
            raise PointsError('金额最多保留两位小数')
    except (InvalidOperation,ValueError,OverflowError) as error:
        if isinstance(error,PointsError): raise
        raise PointsError('金额格式不正确') from error
    if kind=='earn':
        delta = cents//100
    else:
        quantity = data.get('points')
        if type(quantity) is not int or not 1<=quantity<=1000000000:
            raise PointsError('请填写大于0的整数抵扣积分')
        delta = -quantity
    old = db.execute('SELECT * FROM points_ledger WHERE store=? AND reference=? AND kind=?',(store,reference,kind)).fetchone()
    if old:
        if old['user']!=user or old['amount_cents']!=cents or old['delta']!=delta:
            raise PointsError('该业务单号已登记，记录内容不一致',409)
        balance = db.execute('SELECT balance FROM members WHERE user=?',(user,)).fetchone()[0]
        return {'ok':True,'replayed':True,'entry':dict(old),'balance':balance}
    db.execute('INSERT OR IGNORE INTO members(user,balance) VALUES(?,0)',(user,))
    changed = db.execute('UPDATE members SET balance=balance+? WHERE user=? AND balance+?>=0',(delta,user,delta)).rowcount
    if not changed:
        raise PointsError('剩余积分不足',409)
    balance = db.execute('SELECT balance FROM members WHERE user=?',(user,)).fetchone()[0]
    cursor = db.execute('INSERT INTO points_ledger(user,store,reference,kind,amount_cents,delta,balance_after,created,actor) VALUES(?,?,?,?,?,?,?,?,?)',(user,store,reference,kind,cents,delta,balance,created,actor))
    entry = dict(db.execute('SELECT * FROM points_ledger WHERE id=?',(cursor.lastrowid,)).fetchone())
    return {'ok':True,'replayed':False,'entry':entry,'balance':balance}


def validate_backup(db):
    tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'members' not in tables and 'points_ledger' not in tables:
        return
    if not {'members','points_ledger'}.issubset(tables):
        raise PointsError('备份积分表不完整')
    mismatch=db.execute('SELECT 1 FROM members m WHERE m.balance<0 OR m.balance<>COALESCE((SELECT sum(delta) FROM points_ledger p WHERE p.user=m.user),0) LIMIT 1').fetchone()
    orphan=db.execute('SELECT 1 FROM points_ledger p LEFT JOIN members m ON m.user=p.user WHERE m.user IS NULL LIMIT 1').fetchone()
    invalid_history=db.execute('''SELECT 1 FROM (
        SELECT balance_after,SUM(delta) OVER(PARTITION BY user ORDER BY id ROWS UNBOUNDED PRECEDING) running_balance
        FROM points_ledger) WHERE balance_after<>running_balance OR running_balance<0 LIMIT 1''').fetchone()
    if mismatch or orphan or invalid_history:
        raise PointsError('备份积分余额与账本不一致')
