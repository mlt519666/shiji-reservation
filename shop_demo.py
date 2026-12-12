"""Local-only shop checkout and one result per verified demo payment."""
import hashlib
import re
import secrets

from points import PointsError

PRODUCTS = {
    "bunny": ("云兔毛绒挂件", "柔软短绒，带金属挂环。抽取一种配色。", 3900, ("晴空蓝", "月光白", "雾紫")),
    "star": ("星光亚克力挂件", "透亮亚克力，适合挂在包上。抽取一种配色。", 1900, ("海盐蓝", "晨光紫", "奶油黄")),
    "stickers": ("云朵贴纸包", "云朵和星星主题贴纸。抽取一套图案。", 1200, ("晴天", "星夜", "彩云")),
    "figure": ("云兔桌面摆件", "小巧的桌面公仔。抽取一种配色。", 5900, ("晴空蓝", "月光白", "雾紫")),
}


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS demo_shop_orders(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_id TEXT NOT NULL,
        product TEXT NOT NULL, title TEXT NOT NULL, cents INTEGER NOT NULL,
        created INTEGER NOT NULL, paid_at INTEGER, variant TEXT,
        UNIQUE(owner,request_id)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS demo_shop_owner ON demo_shop_orders(owner,created DESC)")


def catalog():
    return [dict(id=key, title=title, description=description, cents=cents, variants=variants)
            for key, (title, description, cents, variants) in PRODUCTS.items()]


def owner_for(key):
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
        raise PointsError("请先打开演示商城", 400)
    return hashlib.sha256(key.encode()).hexdigest()


def response(row):
    item = dict(row)
    item.pop("owner")
    item.pop("request_id")
    return item


def orders(db, owner):
    return [response(row) for row in db.execute(
        "SELECT * FROM demo_shop_orders WHERE owner=? ORDER BY created DESC,id LIMIT 50", (owner,))]


def act(db, owner, action, data, now):
    if action == "create":
        product = data.get("product")
        request = data.get("requestId")
        if not isinstance(product, str) or product not in PRODUCTS:
            raise PointsError("商品不存在", 404)
        if not isinstance(request, str) or not re.fullmatch(r"[a-f0-9-]{36}", request):
            raise PointsError("下单请求无效")
        title, _, cents, _ = PRODUCTS[product]
        db.execute("""INSERT INTO demo_shop_orders(id,owner,request_id,product,title,cents,created)
                      VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner,request_id) DO NOTHING""",
                   (secrets.token_hex(16), owner, request, product, title, cents, now))
        row = db.execute("SELECT * FROM demo_shop_orders WHERE owner=? AND request_id=?",
                         (owner, request)).fetchone()
        if row["product"] != product:
            raise PointsError("该下单请求已用于其他商品", 409)
        return response(row)

    order = data.get("order")
    if not isinstance(order, str):
        raise PointsError("订单参数无效")
    row = db.execute("SELECT * FROM demo_shop_orders WHERE id=? AND owner=?", (order, owner)).fetchone()
    if not row:
        raise PointsError("订单不存在", 404)
    if action == "simulate-payment":
        db.execute("UPDATE demo_shop_orders SET paid_at=? WHERE id=? AND paid_at IS NULL", (now, order))
    elif action == "draw":
        if row["paid_at"] is None:
            raise PointsError("订单尚未通过支付校验", 409)
        if row["variant"] is None:
            db.execute("UPDATE demo_shop_orders SET variant=? WHERE id=? AND variant IS NULL",
                       (secrets.choice(PRODUCTS[row["product"]][3]), order))
    return response(db.execute("SELECT * FROM demo_shop_orders WHERE id=?", (order,)).fetchone())
