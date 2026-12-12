"""Local-only shop checkout and one result per verified demo payment."""
import hashlib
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
    result = item["variant"]
    if result is not None:
        item["variant_index"] = PRODUCTS[item["product"]][3].index(result)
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
