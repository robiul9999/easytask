#!/usr/bin/env python3
"""FoxiTasks - social task bot (FoxiGrow-style). Points only, no cash value.
Stdlib only. Env: BOT_TOKEN, WEBAPP_URL, BOT_USERNAME, WEBHOOK_SECRET, PORT, ADMIN_ID."""
import hashlib, hmac, json, os, secrets, sqlite3, string, threading, time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qsl

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PORT", "8000"))
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").strip().lstrip("@")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip().rstrip("/")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip()
ADMIN_ID = os.environ.get("ADMIN_ID", "").strip()
WEBHOOK_PATH = "/webhook/" + WEBHOOK_SECRET if WEBHOOK_SECRET else "/webhook"
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "foxi.db"))
REF_BONUS = 1000
MIN_WITHDRAW = 5000  # points; admin pays manually outside the bot

_lock = threading.Lock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, username TEXT DEFAULT '', first_name TEXT DEFAULT '',
    balance INTEGER DEFAULT 0, total_earned INTEGER DEFAULT 0,
    ref_code TEXT UNIQUE, referred_by TEXT DEFAULT '', created_at REAL DEFAULT 0,
    last_checkin TEXT DEFAULT '', checkin_streak INTEGER DEFAULT 0, checkin_total INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, url TEXT NOT NULL,
    reward INTEGER NOT NULL, icon TEXT DEFAULT '✅', active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS claims (
    user_id TEXT NOT NULL, task_id INTEGER NOT NULL, claimed_at REAL DEFAULT 0,
    PRIMARY KEY (user_id, task_id));
CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
    amount INTEGER NOT NULL, wallet TEXT NOT NULL, status TEXT DEFAULT 'pending',
    created_at REAL DEFAULT 0);
""")

for _col, _def in [("last_checkin", "TEXT DEFAULT ''"),
                   ("checkin_streak", "INTEGER DEFAULT 0"),
                   ("checkin_total", "INTEGER DEFAULT 0")]:
    try:
        _conn.execute(f"ALTER TABLE users ADD COLUMN {_col} {_def}")
    except sqlite3.OperationalError:
        pass
_conn.commit()

if _conn.execute("SELECT COUNT(*) AS c FROM tasks").fetchone()["c"] == 0:
    _conn.executemany("INSERT INTO tasks (title,url,reward,icon) VALUES (?,?,?,?)", [
        ("Follow @hassanrobiul999 on X", "https://x.com/hassanrobiul999", 500, "𝕏"),
        ("Join @hassanrobiul999 on Telegram", "https://t.me/hassanrobiul999", 500, "✈️"),
        ("Subscribe on YouTube", "https://youtube.com", 400, "▶️"),
        ("Follow on Instagram", "https://instagram.com", 400, "📸"),
        ("Visit Just Cloud AI", "https://free-ai-students-site.vercel.app", 200, "☁️"),
    ])
_conn.commit()

def _ref_code():
    a = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(a) for _ in range(8))

def get_or_create_user(uid, username="", first_name="", ref=""):
    row = _conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if row:
        return row
    code = _ref_code()
    while _conn.execute("SELECT 1 FROM users WHERE ref_code=?", (code,)).fetchone():
        code = _ref_code()
    referred_by = ""
    if ref:
        r = _conn.execute("SELECT id FROM users WHERE ref_code=?", (ref,)).fetchone()
        if r and r["id"] != uid:
            referred_by = r["id"]
            _conn.execute("UPDATE users SET balance=balance+?, total_earned=total_earned+? WHERE id=?",
                          (REF_BONUS, REF_BONUS, referred_by))
    _conn.execute("INSERT INTO users (id,username,first_name,balance,total_earned,ref_code,referred_by,created_at)"
                  " VALUES (?,?,?,?,?,?,?,?)",
                  (uid, username, first_name, REF_BONUS if referred_by else 0,
                   REF_BONUS if referred_by else 0, code, referred_by, time.time()))
    _conn.commit()
    return _conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

def validate_init_data(init_data):
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received = pairs.pop("hash", "")
        if not received:
            return None
        check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return pairs if hmac.compare_digest(calc, received) else None
    except Exception:
        return None

def authenticate(handler, query):
    init_data = handler.headers.get("X-Telegram-Init-Data", "")
    if BOT_TOKEN:
        if not init_data:
            return None
        pairs = validate_init_data(init_data)
        if pairs is None:
            return None
        try:
            tg = json.loads(pairs.get("user", "{}"))
        except json.JSONDecodeError:
            return None
        if not tg.get("id"):
            return None
        ref = pairs.get("start_param", "")
        return str(tg["id"]), tg.get("username", ""), tg.get("first_name", ""), ref[4:] if ref.startswith("ref_") else ""
    dev = (handler.headers.get("X-Dev-User", "") or query.get("dev_user", [""])[0] or "dev1").strip()[:64]
    return f"dev:{dev}", dev, dev, ""

def bot_api(method, params):
    if not BOT_TOKEN:
        return
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:
        print("bot api error:", e, flush=True)

def handle_update(update, webapp_url):
    msg = update.get("message") or {}
    chat = (msg.get("chat") or {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat:
        return
    if text.startswith("/start"):
        bot_api("sendMessage", {
            "chat_id": chat,
            "text": "🦊 Welcome to FoxiTasks!\n\nComplete simple social tasks — follow, join, subscribe — and earn points for every task. Invite friends and climb the leaderboard!\n\nTap below to start 👇\n\nPoints are for fun and rewards from the admin; they have no guaranteed cash value.",
            "reply_markup": {"inline_keyboard": [[
                {"text": "🎯 Open Tasks", "web_app": {"url": webapp_url + "/"}}]]}})
    elif text.startswith("/help"):
        bot_api("sendMessage", {"chat_id": chat, "text":
            "How it works:\n1) Open Tasks\n2) Tap Start on a task and complete it\n3) Come back and tap Claim\n4) Invite friends — you both get bonus points\n5) Request withdrawal from the Wallet tab when you reach the minimum."})

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def _file(self, path, ctype):
        try:
            data = open(path, "rb").read()
        except OSError:
            return self._json({"error": "not found"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}
    def _user(self, query=None):
        auth = authenticate(self, query or {})
        if auth is None:
            self._json({"error": "unauthorized"}, 401)
            return None
        with _lock:
            return get_or_create_user(*auth)
    def _state(self, user):
        invited = _conn.execute("SELECT COUNT(*) AS c FROM users WHERE referred_by=?",
                                (user["id"],)).fetchone()["c"]
        return {"balance": user["balance"], "total_earned": user["total_earned"],
                "ref_code": user["ref_code"], "invited": invited,
                "ref_bonus": REF_BONUS, "min_withdraw": MIN_WITHDRAW,
                "name": user["first_name"] or user["username"] or "Player",
                "checkin_streak": user["checkin_streak"],
                "checkin_total": user["checkin_total"],
                "checked_today": user["last_checkin"] == time.strftime("%Y-%m-%d", time.gmtime()),
                "bot_username": BOT_USERNAME}
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {k: [v] for k, v in dict(parse_qsl(parsed.query)).items()}
        if path in ("/", "/index.html"):
            return self._file(os.path.join(BASE_DIR, "index.html"), "text/html; charset=utf-8")
        if path == "/healthz":
            return self._json({"ok": True})
        if path == "/api/state":
            user = self._user(query)
            if user:
                rows = _conn.execute(
                    "SELECT t.id,t.title,t.url,t.reward,t.icon,c.claimed_at FROM tasks t "
                    "LEFT JOIN claims c ON c.task_id=t.id AND c.user_id=? "
                    "WHERE t.active=1 ORDER BY t.reward DESC", (user["id"],)).fetchall()
                payload = self._state(user)
                payload["tasks"] = [{"id": r["id"], "title": r["title"], "url": r["url"],
                                     "reward": r["reward"], "icon": r["icon"],
                                     "claimed": r["claimed_at"] is not None} for r in rows]
                return self._json(payload)
            return
        if path == "/api/leaderboard":
            user = self._user(query)
            if user:
                rows = _conn.execute("SELECT first_name,username,total_earned FROM users "
                                     "ORDER BY total_earned DESC LIMIT 20").fetchall()
                return self._json({"leaderboard": [
                    {"rank": i+1, "name": r["first_name"] or r["username"] or "Player",
                     "total_earned": r["total_earned"]} for i, r in enumerate(rows)]})
            return
        return self._json({"error": "not found"}, 404)
    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        body = self._body()
        if path == WEBHOOK_PATH:
            if WEBHOOK_SECRET and not hmac.compare_digest(
                    self.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), WEBHOOK_SECRET):
                return self._json({"ok": False}, 403)
            handle_update(body if isinstance(body, dict) else {},
                          WEBAPP_URL or f"https://{self.headers.get('Host','')}")
            return self._json({"ok": True})
        user = self._user()
        if user is None:
            return
        if path == "/api/claim":
            tid = body.get("task_id")
            if not isinstance(tid, int):
                return self._json({"error": "invalid task"}, 400)
            with _lock:
                task = _conn.execute("SELECT * FROM tasks WHERE id=? AND active=1", (tid,)).fetchone()
                if not task:
                    return self._json({"error": "task not found"}, 404)
                if _conn.execute("SELECT 1 FROM claims WHERE user_id=? AND task_id=?",
                                 (user["id"], tid)).fetchone():
                    return self._json({"error": "already claimed"}, 400)
                _conn.execute("INSERT INTO claims VALUES (?,?,?)", (user["id"], tid, time.time()))
                _conn.execute("UPDATE users SET balance=balance+?, total_earned=total_earned+? WHERE id=?",
                              (task["reward"], task["reward"], user["id"]))
                _conn.commit()
                user = _conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            payload = self._state(user); payload["reward"] = task["reward"]
            return self._json(payload)
        if path == "/api/checkin":
            today = time.strftime("%Y-%m-%d", time.gmtime())
            yesterday = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
            with _lock:
                if user["last_checkin"] == today:
                    return self._json({"error": "already checked in today"}, 400)
                streak = user["checkin_streak"] + 1 if user["last_checkin"] == yesterday else 1
                reward = 50 * min(streak, 7)
                _conn.execute("UPDATE users SET balance=balance+?, total_earned=total_earned+?,"
                              " last_checkin=?, checkin_streak=?, checkin_total=checkin_total+1 WHERE id=?",
                              (reward, reward, today, streak, user["id"]))
                _conn.commit()
                user = _conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            payload = self._state(user); payload["reward"] = reward
            return self._json(payload)
        if path == "/api/withdraw":
            amount, wallet = body.get("amount"), str(body.get("wallet", "")).strip()[:128]
            if not isinstance(amount, int) or amount < MIN_WITHDRAW or not wallet:
                return self._json({"error": f"minimum {MIN_WITHDRAW} points and a wallet address required"}, 400)
            with _lock:
                if amount > user["balance"]:
                    return self._json({"error": "not enough points"}, 400)
                _conn.execute("UPDATE users SET balance=balance-? WHERE id=?", (amount, user["id"]))
                _conn.execute("INSERT INTO withdrawals (user_id,amount,wallet,created_at) VALUES (?,?,?,?)",
                              (user["id"], amount, wallet, time.time()))
                _conn.commit()
                user = _conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            if ADMIN_ID:
                bot_api("sendMessage", {"chat_id": ADMIN_ID,
                    "text": f"💸 Withdrawal request\nUser: {user['id']} @{user['username']}\nAmount: {amount} points\nWallet: {wallet}"})
            payload = self._state(user); payload["requested"] = amount
            return self._json(payload)
        if path == "/api/admin/task":
            if not ADMIN_ID or user["id"] != ADMIN_ID:
                return self._json({"error": "admin only"}, 403)
            title, url = str(body.get("title",""))[:120], str(body.get("url",""))[:300]
            reward, icon = body.get("reward"), str(body.get("icon","✅"))[:4]
            if not title or not url.startswith("https://") or not isinstance(reward, int) or reward <= 0:
                return self._json({"error": "title, https url and reward required"}, 400)
            with _lock:
                _conn.execute("INSERT INTO tasks (title,url,reward,icon) VALUES (?,?,?,?)",
                              (title, url, reward, icon))
                _conn.commit()
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)


def _register_webhook():
    """On startup, point Telegram at this server and set the menu button."""
    if not BOT_TOKEN or not WEBAPP_URL:
        return
    import threading, urllib.request, urllib.parse
    def run():
        try:
            url = WEBAPP_URL.rstrip("/") + "/webhook"
            data = urllib.parse.urlencode({"url": url}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook",
                                   data=data, timeout=20).read()
            import json as _json
            payload = _json.dumps({"menu_button": {"type": "web_app",
                "text": "🎯 Open Tasks", "web_app": {"url": WEBAPP_URL}}}).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{BOT_TOKEN}/setChatMenuButton",
                data=payload, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=20).read()
            print("webhook registered:", url)
        except Exception as e:
            print("webhook registration failed:", e)
    threading.Thread(target=run, daemon=True).start()

if __name__ == "__main__":
    print(f"FoxiTasks on port {PORT} — {'Telegram auth ON' if BOT_TOKEN else 'DEV MODE'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
