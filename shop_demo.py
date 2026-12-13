"""Local-only shop checkout and one result per verified demo payment."""
import base64
import hashlib
import json
from pathlib import Path
import re
import secrets

from points import PointsError
from shop_catalog import NEW_PRODUCTS

PRODUCTS = {
    "bunny": ("云兔毛绒挂件", "柔软短绒，带金属挂环。抽取一种配色。", 3900, ("晴空蓝", "月光白", "雾紫")),
    "star": ("星光亚克力挂件", "透亮亚克力，适合挂在包上。抽取一种配色。", 1900, ("海盐蓝", "晨光紫", "奶油黄")),
    "stickers": ("云朵贴纸包", "云朵和星星主题贴纸。抽取一套图案。", 1200, ("晴天", "星夜", "彩云")),
    "figure": ("云兔桌面摆件", "小巧的桌面公仔。抽取一种配色。", 5900, ("晴空蓝", "月光白", "雾紫")),
}


# The initial four IDs remain valid for existing orders.
ART = {key: key for key in PRODUCTS}
SERIES = (
    ("海盐", ("浪花蓝", "贝壳白", "海风绿")),
    ("莓果", ("草莓粉", "蓝莓紫", "奶霜白")),
    ("极光", ("冰川蓝", "极光绿", "星雾紫")),
    ("月光", ("银月白", "深夜蓝", "暮光紫")),
    ("薄荷", ("薄荷绿", "清水蓝", "雪白")),
    ("晴天", ("晴空蓝", "日光黄", "云朵白")),
    ("暮色", ("暮霞粉", "夜幕紫", "靛蓝")),
    ("奶油", ("奶油黄", "燕麦白", "海盐蓝")),
    ("泡泡", ("泡泡蓝", "透明白", "苏打粉")),
    ("雪花", ("冰晶白", "霜蓝", "雪紫")),
    ("桃汽水", ("蜜桃粉", "柠檬黄", "浅蓝")),
    ("银河", ("星海蓝", "银星白", "极夜紫")),
)
BASE_PRODUCTS = tuple(PRODUCTS.items())
for index, (series, variants) in enumerate(SERIES):
    for art, (title, description, cents, _) in BASE_PRODUCTS[:2 if index == len(SERIES) - 1 else 4]:
        key = f"{art}-{index + 1:02}"
        PRODUCTS[key] = (f"{series}系列 · {title}", description, cents, variants)
        ART[key] = art

for key, title, description, cents in NEW_PRODUCTS:
    PRODUCTS[key] = (title, description, cents, ("图示款", "浅色款", "特别配色款"))
    ART[key] = key

# Feature different product types on the opening page. Retain old IDs for existing orders.
FEATURED = ("bunny", "moon-charm", "seal-figure", "cloud-tote")
CATALOG_KEYS = tuple(key for key, _ in BASE_PRODUCTS) + FEATURED[1:] + tuple(
    key for key, *_ in NEW_PRODUCTS if key not in FEATURED
)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS demo_shop_orders(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_id TEXT NOT NULL,
        product TEXT NOT NULL, title TEXT NOT NULL, cents INTEGER NOT NULL,
        created INTEGER NOT NULL, paid_at INTEGER, variant TEXT,
        UNIQUE(owner,request_id)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS demo_shop_owner ON demo_shop_orders(owner,created DESC)")
    if not any(row[1] == "shipping" for row in db.execute("PRAGMA table_info(demo_shop_orders)")):
        db.execute("ALTER TABLE demo_shop_orders ADD COLUMN shipping TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS demo_shop_draw_feed(
        order_id TEXT PRIMARY KEY, product TEXT NOT NULL, alias TEXT NOT NULL,
        drawn_at INTEGER NOT NULL, variant_index INTEGER NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS demo_shop_draw_recent ON demo_shop_draw_feed(product,drawn_at DESC)")
    db.execute("""CREATE TABLE IF NOT EXISTS demo_shop_batch_items(
        order_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, position INTEGER NOT NULL,
        UNIQUE(batch_id,position)
    )""")


def product_detail(key):
    if key not in PRODUCTS:
        raise PointsError("商品不存在", 404)
    title, description, cents, variants = PRODUCTS[key]
    artwork = f"/shop-art/{ART[key]}"
    return dict(id=key, title=title, description=description, cents=cents,
                variants=[
                    dict(name=variants[0], image=artwork + ".webp"),
                    dict(name="月光白" if key == "bunny" else variants[1], image=artwork + "-light.webp"),
                    dict(name="隐藏款", silhouette=artwork + "-outline.webp"),
                ], image=artwork + ".webp", featured=key in FEATURED)


def catalog(page=None):
    keys = CATALOG_KEYS
    if page is None:
        return [product_detail(key) for key in keys]
    size = 8
    start = (max(1, page) - 1) * size
    return dict(items=[product_detail(key) for key in keys[start:start + size]],
                total=len(keys), page=max(1, page), size=size)


def owner_for(key):
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
        raise PointsError("请先打开门店商品", 400)
    return hashlib.sha256(key.encode()).hexdigest()


def response(row):
    item = dict(row)
    item.pop("owner")
    item.pop("request_id")
    if item.get("shipping"):
        item["shipping"] = json.loads(item["shipping"])
    else:
        item.pop("shipping", None)
    if item.get("batch_id") is None:
        item.pop("batch_id", None)
    result = item["variant"]
    if result is not None:
        item["variant_index"] = PRODUCTS[item["product"]][3].index(result)
        item["variant_name"] = "隐藏款" if item["variant_index"] == 2 else result
    return item


def orders(db, owner):
    return [response(row) for row in db.execute(
        """SELECT o.*,b.batch_id FROM demo_shop_orders o LEFT JOIN demo_shop_batch_items b ON b.order_id=o.id
           WHERE o.owner=? ORDER BY o.created DESC,o.id LIMIT 50""", (owner,))]


def batch_orders(db, owner, batch):
    if not isinstance(batch, str) or not re.fullmatch(r"[a-f0-9]{64}", batch):
        raise PointsError("结算批次不存在", 404)
    items = [response(row) for row in db.execute(
        """SELECT o.*,b.batch_id FROM demo_shop_batch_items b JOIN demo_shop_orders o ON o.id=b.order_id
           WHERE b.batch_id=? AND o.owner=? ORDER BY b.position""", (batch,owner))]
    if not items:
        raise PointsError("结算批次不存在", 404)
    return items


def draw_feed(db, product):
    if product not in PRODUCTS:
        raise PointsError("商品不存在", 404)
    variants = product_detail(product)["variants"]
    return [dict(alias=row["alias"], time=row["drawn_at"],
                 name=variants[row["variant_index"]]["name"], hidden=row["variant_index"] == 2)
            for row in db.execute("""SELECT alias,drawn_at,variant_index FROM demo_shop_draw_feed
                WHERE product=? ORDER BY drawn_at DESC,order_id DESC LIMIT 8""", (product,))]


def reveal(db, owner, order):
    row = db.execute("SELECT product,variant FROM demo_shop_orders WHERE id=? AND owner=? AND paid_at IS NOT NULL",
                     (order, owner)).fetchone()
    if not row or row["variant"] != PRODUCTS[row["product"]][3][2]:
        raise PointsError("没有可查看的隐藏款", 404)
    artwork = Path(__file__).with_name("shop_reveals") / f'{ART[row["product"]]}.webp'
    return {"name": "金辉隐藏款", "image": "data:image/webp;base64," + base64.b64encode(artwork.read_bytes()).decode("ascii")}


def shipping_address(value):
    if not isinstance(value, dict):
        raise PointsError("请先填写收货地址")
    result = {}
    for field, label, maximum in (
        ("name", "收件人", 40), ("phone", "联系电话", 24),
        ("region", "所在地区", 80), ("street", "详细地址", 180),
    ):
        text = value.get(field)
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= maximum or re.search(r"[\x00-\x1f\x7f]", text):
            raise PointsError(f"请填写有效的{label}")
        result[field] = text.strip()
    if not re.fullmatch(r"\+?[0-9][0-9 -]{5,22}[0-9]", result["phone"]) or not 7 <= sum(c.isdigit() for c in result["phone"]) <= 15:
        raise PointsError("请填写有效的联系电话")
    return result


def batch_checkout(db, owner, items, now, shipping=None):
    if not isinstance(items, list) or not 1 <= len(items) <= len(CATALOG_KEYS):
        raise PointsError("请选择要结算的商品")
    seen = set()
    paid = []
    for entry in items:
        if not isinstance(entry, dict):
            raise PointsError("商品参数无效")
        product = entry.get("product")
        if not isinstance(product, str) or product not in CATALOG_KEYS or product in seen:
            raise PointsError("购物车商品无效或重复")
        seen.add(product)
        order = act(db, owner, "create", entry, now)
        if type(entry.get("cents")) is not int or entry["cents"] != order["cents"]:
            raise PointsError("商品价格已更新，请重新核对", 409)
        paid.append(act(db, owner, "simulate-payment", {"order": order["id"], "shipping": shipping}, now))
    batch = hashlib.sha256("".join(sorted(order["id"] for order in paid)).encode("ascii")).hexdigest()
    for position, order in enumerate(paid):
        db.execute("""INSERT INTO demo_shop_batch_items VALUES(?,?,?)
                      ON CONFLICT(order_id) DO NOTHING""", (order["id"],batch,position))
        actual = db.execute("SELECT batch_id FROM demo_shop_batch_items WHERE order_id=?", (order["id"],)).fetchone()
        if actual["batch_id"] != batch:
            raise PointsError("商品已结算，请在我的订单查看", 409)
    return batch_orders(db, owner, batch)


def act(db, owner, action, data, now):
    if action == "checkout":
        return batch_checkout(db, owner, data.get("items"), now, data.get("shipping"))
    if action == "draw-batch":
        batch = data.get("batch")
        items = batch_orders(db, owner, batch)
        order = data.get("order")
        if order is not None:
            items = [item for item in items if item["id"] == order]
            if not items:
                raise PointsError("该订单不在此结算批次中", 404)
        for item in items:
            if item["variant"] is None:
                act(db, owner, "draw", {"order":item["id"],"share":data.get("share") is True}, now)
        return batch_orders(db, owner, batch)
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
        if row["paid_at"] is None:
            shipping = shipping_address(data.get("shipping"))
            db.execute("UPDATE demo_shop_orders SET paid_at=?, shipping=? WHERE id=? AND paid_at IS NULL",
                       (now, json.dumps(shipping, ensure_ascii=False), order))
    elif action == "draw":
        if row["paid_at"] is None:
            raise PointsError("订单尚未通过支付校验", 409)
        if row["variant"] is None:
            variants = PRODUCTS[row["product"]][3]
            result = secrets.choice(variants)
            db.execute("UPDATE demo_shop_orders SET variant=? WHERE id=? AND variant IS NULL",
                       (result, order))
            if data.get("share") is True:
                db.execute("INSERT INTO demo_shop_draw_feed VALUES(?,?,?,?,?)",
                           (order, row["product"], "玩家 " + secrets.token_hex(3).upper(), now, variants.index(result)))
    return response(db.execute("SELECT * FROM demo_shop_orders WHERE id=?", (order,)).fetchone())
