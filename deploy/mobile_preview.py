"""Isolated customer-only HTTPS tunnel origin for mobile acceptance testing."""

import gzip
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler
import os
from pathlib import Path
import re
import secrets
import socket
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("SHIJI_PREVIEW_DATA_DIR", ROOT / ".preview" / "mobile")).resolve()
DATA.mkdir(parents=True, exist_ok=True)
os.chdir(ROOT)
os.environ.update(
    APP_DB=str(DATA / "experience.sqlite"),
    BACKUP_DIR=str(DATA / "backups"),
    EXPORT_DIR=str(DATA / "exports"),
    UPLOAD_DIR=str(DATA / "uploads"),
    ADMIN_TOKEN=os.environ.get("SHIJI_PREVIEW_SIGNING_KEY") or secrets.token_urlsafe(32),
    APP_ENV="staging",
)
for key in tuple(os.environ):
    if key.startswith(("WECHAT_", "SMS_", "ALERT_WEBHOOK_")):
        del os.environ[key]
sys.path.insert(0, str(ROOT))

import mall
import points
import server
from shop_catalog import NEW_PRODUCTS

STORE = "拾集 · 云兔门店"
DESCRIPTION = "兑换后到店领取。"
OLD_STORE = "拾集 · 手机体验店"
OLD_DESCRIPTION = "体验礼品，仅供手机试用。"
IMAGES = {title: f"/shop-art/{asset}.webp" for asset, title, _, _ in NEW_PRODUCTS[:25]}
GET_APIS = {
    "/api/sessions", "/api/status", "/api/client-config", "/api/privacy", "/api/ticket",
    "/api/member", "/api/mall", "/api/mall-ticket", "/api/reminders", "/api/auth/me", "/api/my-bookings",
    "/api/demo-shop/catalog", "/api/demo-shop/orders", "/api/demo-shop/feed",
    "/api/demo-shop/reveal", "/api/demo-shop/batch",
}
POST_APIS = {
    "/api/reserve", "/api/mall/redeem", "/api/mall/cancel", "/api/reminders",
    "/api/account/register", "/api/account/login", "/api/auth/logout", "/api/auth/profile",
    "/api/reminders/read", "/api/demo-shop/create", "/api/demo-shop/simulate-payment",
    "/api/demo-shop/draw", "/api/demo-shop/checkout", "/api/demo-shop/draw-batch",
}
PAGES = {
    "/", "/index.html", "/entry.js", "/shop.html", "/shop-entry.js",
    "/customer.css", "/app.js", "/member.js", "/mall.js", "/reminders.js", "/storefront.js",
}
ART = re.compile(r"/(?:ui-art|shop-art)/[a-z0-9-]+\.webp|/fonts/[a-z0-9-]+\.woff2?")
CUSTOMER_SCRIPTS = ("app.js", "member.js", "mall.js", "reminders.js", "storefront.js")
SCRIPT_TAGS = re.compile(
    r'<script src="/(' + "|".join(re.escape(name) for name in CUSTOMER_SCRIPTS)
    + r')\?v=([a-zA-Z0-9-]+)"></script>'
)


def seed():
    server.initialize()
    with server.connect() as db:
        db.execute(
            "UPDATE sessions SET title=?,location=?,starts=0,capacity=10000,notes=? WHERE id=1",
            ("拾集云兔快闪", STORE, "完成预约后可领取 120 积分。到店时请出示入场凭证。"),
        )
        empty = not db.execute("SELECT 1 FROM rewards").fetchone()
        db.execute("CREATE TABLE IF NOT EXISTS preview_migrations (name TEXT PRIMARY KEY)")
        raise_prices = db.execute(
            "INSERT OR IGNORE INTO preview_migrations VALUES ('reward-tiers-v2')"
        ).rowcount
        for index, (_, title, _, _) in enumerate(reversed(NEW_PRODUCTS[:25])):
            cost = 25 + index % 6 * 15
            if empty:
                mall.save(db, {
                    "title": title, "kind": "gift", "stock": 9999, "cost": cost,
                    "store": STORE, "description": DESCRIPTION, "active": True,
                })
            elif raise_prices:
                db.execute("""UPDATE rewards SET cost=?
                    WHERE title=? AND kind='gift' AND store=? AND description=? AND cost=?""",
                    (cost, title, OLD_STORE, OLD_DESCRIPTION, 5 + index % 6 * 5))
        db.execute("UPDATE rewards SET store=?,description=? WHERE store=? AND description=?",
                   (STORE, DESCRIPTION, OLD_STORE, OLD_DESCRIPTION))


class PreviewHandler(server.Handler):
    strict_customer_accounts = True

    def end_headers(self):
        if getattr(self, "new_device", None):
            self.send_header(
                "Set-Cookie",
                f"shiji-preview={self.new_device}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=31536000",
            )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        if ART.fullmatch(urlsplit(self.path).path):
            self.send_header("Cache-Control", "public, max-age=300")
            return SimpleHTTPRequestHandler.end_headers(self)
        super().end_headers()

    def device(self):
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            item = cookies.get("shiji-preview")
            if item and re.fullmatch(r"[0-9a-f]{48}", item.value):
                return item.value
        except CookieError:
            pass
        if not getattr(self, "new_device", None):
            self.new_device = secrets.token_hex(24)
        return self.new_device

    def send_preview_asset(self, path, head_only=False):
        public = ROOT / "public"
        if path in ("/", "/index.html"):
            payload = (public / "index.html").read_bytes()
            content_type = "text/html; charset=utf-8"
        elif path == "/shop.html":
            html = (public / "shop.html").read_text(encoding="utf-8")
            scripts = list(SCRIPT_TAGS.finditer(html))
            if tuple(script[1] for script in scripts) == CUSTOMER_SCRIPTS:
                version = "-".join(dict.fromkeys(script[2] for script in scripts))
                tag = f'<script defer src="/preview.js?v={version}"></script>'
                # Replace only the contiguous customer script block. Preserve other scripts.
                start, end = scripts[0].start(), scripts[-1].end()
                if not SCRIPT_TAGS.sub("", html[start:end]).strip():
                    html = html[:start] + tag + html[end:]
            payload = html.encode("utf-8")
            content_type = "text/html; charset=utf-8"
        elif path == "/preview.js":
            payload = b"\n;\n".join((public / name).read_bytes() for name in CUSTOMER_SCRIPTS)
            content_type = "text/javascript; charset=utf-8"
        else:
            payload = (public / "customer.css").read_bytes()
            content_type = "text/css; charset=utf-8"
        accepts_gzip = any(
            value.strip() == "gzip" for value in self.headers.get("Accept-Encoding", "").split(",")
        )
        if accepts_gzip:
            payload = gzip.compress(payload, compresslevel=5)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(payload)))
        if accepts_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if not head_only:
            self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html", "/shop.html"):
            self.device()
        if path in ("/", "/index.html", "/shop.html", "/preview.js", "/customer.css"):
            return self.send_preview_asset(path)
        if path in PAGES or path in GET_APIS or ART.fullmatch(path):
            return super().do_GET()
        self.send_error(404)

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html", "/shop.html", "/preview.js", "/customer.css"):
            return self.send_preview_asset(path, head_only=True)
        if path in PAGES or ART.fullmatch(path):
            return super().do_HEAD()
        self.send_error(404)

    def do_POST(self):
        if self.path in POST_APIS:
            return super().do_POST()
        self.send_error(404)

    def reply(self, data, status=200):
        path = urlsplit(self.path).path
        if status == 200 and path == "/api/client-config":
            data["staffWeb"] = False
        if status == 200 and path == "/api/reserve" and "code" in data:
            user = data["user"]
            with server.connect() as db:
                points.record(db, "拾集门店", {
                    "user": user, "store": STORE, "reference": "WELCOME-" + user,
                    "kind": "earn", "amount": "120",
                }, server.now())
        if status == 200 and path == "/api/mall":
            for reward in data["rewards"]:
                reward["image"] = IMAGES.get(reward["title"])
        return super().reply(data, status)


if __name__ == "__main__":
    bind = os.environ.get("SHIJI_PREVIEW_BIND", "127.0.0.1")
    port = int(os.environ.get("PORT", "8098"))
    seed()
    class PreviewServer(server.WorkerServer):
        address_family = socket.AF_INET6 if ":" in bind else socket.AF_INET

    with PreviewServer((bind, port), PreviewHandler, max_workers=12) as http:
        print(f"Mobile preview ready on {bind}:{port}", flush=True)
        http.serve_forever()
