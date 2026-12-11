#!/usr/bin/env python3
"""Công cụ tính toán.

Ghi số dư cuối buổi của từng người chơi, tính âm/dương, chốt buổi, tổng hợp theo tuần.

Chỉ dùng thư viện chuẩn (http.server + sqlite3 + urllib): image không cần pip install,
không có dependency nào phải theo dõi bản vá.

Đếm chip từ ảnh (POST /api/chips/scan) gửi ảnh tới Gemini API, cần biến môi trường
GEMINI_API_KEY (gói miễn phí); GEMINI_MODEL đổi model (danh sách cách nhau dấu phẩy, thử lần lượt).

Ai có link là ghi được số của buổi đang chơi. Các thao tác sửa (đổi tên, đổi giá VIP,
mở lại, xoá buổi, sửa người chơi) cần token: POST /api/auth/pin với mã PIN đúng thì nhận
token (hết hạn sau TOKEN_TTL), gửi lại qua header "Authorization: Bearer <token>".
Server chỉ lưu bản băm PBKDF2 của PIN và bản băm SHA-256 của token.

Chạy:
    CALC_DB=./data/calculator.db python server.py
Backup nhất quán (dùng SQLite backup API, an toàn khi app đang ghi), xuất ra stdout:
    python server.py backup > calculator.db
Đặt/đổi mã PIN (đọc từ stdin để PIN không nằm trong lịch sử shell hay danh sách tiến trình):
    printf '%s' "$PIN" | python server.py set-pin
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import re
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

DB_PATH = os.environ.get("CALC_DB", "/data/calculator.db")
STATIC_DIR = Path(os.environ.get("CALC_STATIC", Path(__file__).with_name("static"))).resolve()
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))

DEFAULT_UNIT = 200
MAX_BODY = 256 * 1024
MAX_VIP = 999
MAX_MONEY = 10**12
MAX_ENTRIES = 60
NAME_MAX = 40
PIN_ITER = 200_000
PIN_MAX_FAIL = 5          # sai quá số lần này thì khoá IP đó
PIN_LOCK_SECONDS = 300
TOKEN_TTL = 12 * 3600     # giây

# Đếm chip từ ảnh: gửi ảnh tới Gemini API (gói miễn phí của Google, lấy key ở
# https://aistudio.google.com/apikey). Không đặt GEMINI_API_KEY thì nút chụp ảnh báo chưa bật.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# Thử lần lượt: gói miễn phí hay báo 503 "quá tải" hoặc 429 hết lượt theo từng model.
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODEL", "gemini-flash-latest,gemini-flash-lite-latest,gemini-3.6-flash").split(",") if m.strip()]
GEMINI_TIMEOUT = 40       # giây, mỗi model
GEMINI_RETRY_CODES = {404, 429, 500, 503, 504}  # 404: model đã bị Google bỏ
MAX_PHOTO_BODY = 4 * 1024 * 1024
SCAN_PER_MINUTE = 10      # mỗi IP, để người lạ có link không đốt hết hạn mức miễn phí
# Bộ chip đang dùng: Tournament Poker (1996V), clay lõi thép, mặt chip in số mệnh giá.
# "color" hiện trong app, "hex" là màu chấm tròn, "look" là mô tả tiếng Anh gửi cho AI.
CHIPS = [
    {"value": 1,   "color": "trắng",           "hex": "#f2f2ee",
     "look": "white body, light-blue edge stripes"},
    {"value": 5,   "color": "hồng",            "hex": "#e0338f",
     "look": "hot pink / magenta body, white edge stripes"},
    {"value": 10,  "color": "xanh dương nhạt", "hex": "#3b9be0",
     "look": "light blue / sky blue body, white edge stripes"},
    {"value": 20,  "color": "xanh lá",         "hex": "#2f9a3e",
     "look": "green body, white edge stripes"},
    {"value": 50,  "color": "cam",             "hex": "#ee7d1f",
     "look": "orange body, black edge stripes"},
    {"value": 100, "color": "đen",             "hex": "#1d1d1f",
     "look": "black body, red-orange edge stripes"},
]

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json",
}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    # style 'unsafe-inline' vì giao diện gán màu avatar qua thuộc tính style.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    name_key   TEXT NOT NULL UNIQUE,      -- casefold, để "Phú" và "phú" là một người
    created_at TEXT NOT NULL,
    hidden     INTEGER NOT NULL DEFAULT 0 -- ẩn khỏi gợi ý, giữ nguyên lịch sử
);
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    unit       INTEGER NOT NULL,          -- giá 1 VIP của riêng buổi này
    created_at TEXT NOT NULL,
    closed_at  TEXT,
    reopened   INTEGER NOT NULL DEFAULT 0 -- 1 = đã từng chốt rồi mở lại: nhập số/chốt cần token
);
CREATE TABLE IF NOT EXISTS entries (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    player_id  INTEGER NOT NULL REFERENCES players(id),
    pos        INTEGER NOT NULL,
    vip        INTEGER NOT NULL,
    balance    INTEGER,                   -- NULL = chưa nhập
    adjust     INTEGER NOT NULL DEFAULT 0, -- phần lệch chia khi ép chốt; net = dư cuối − VIP − adjust
    PRIMARY KEY (session_id, player_id)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_player ON entries(player_id);
CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,          -- sha256 của token; token gốc chỉ client giữ
    created_at TEXT NOT NULL,
    expires_at INTEGER NOT NULL           -- unix time
);
"""


# ---------------------------------------------------------------- helpers

class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_name(value, what: str = "Tên") -> str:
    if not isinstance(value, str):
        raise ApiError(400, f"{what} không hợp lệ")
    name = " ".join(unicodedata.normalize("NFC", value).split())
    if not name:
        raise ApiError(400, f"{what} không được để trống")
    if len(name) > NAME_MAX:
        raise ApiError(400, f"{what} dài quá {NAME_MAX} ký tự")
    return name


def name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def as_int(value, lo: int, hi: int, what: str, allow_none: bool = False):
    if value is None and allow_none:
        return None
    # bool là con của int trong Python: true không được hiểu thành 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(400, f"{what} phải là số nguyên")
    if not lo <= value <= hi:
        raise ApiError(400, f"{what} phải trong khoảng {lo}–{hi}")
    return value


# ---------------------------------------------------------------- database

def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    return con


def init_db() -> None:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = connect()
    try:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        cols = {r["name"] for r in con.execute("PRAGMA table_info(entries)")}
        if "adjust" not in cols:
            con.execute("ALTER TABLE entries ADD COLUMN adjust INTEGER NOT NULL DEFAULT 0")
        cols = {r["name"] for r in con.execute("PRAGMA table_info(sessions)")}
        if "reopened" not in cols:
            con.execute("ALTER TABLE sessions ADD COLUMN reopened INTEGER NOT NULL DEFAULT 0")
        con.execute("PRAGMA user_version = 3")
    finally:
        con.close()


class write_tx:
    """BEGIN IMMEDIATE: giữ khoá ghi ngay từ đầu, hai request ghi đồng thời không đè nhau."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, exc_type, *_):
        self.con.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def get_unit(con) -> int:
    row = con.execute("SELECT value FROM settings WHERE key = 'unit'").fetchone()
    try:
        return int(row["value"]) if row else DEFAULT_UNIT
    except ValueError:
        return DEFAULT_UNIT


def load_state(con) -> dict:
    players = [
        {"id": r["id"], "name": r["name"], "hidden": bool(r["hidden"]), "created_at": r["created_at"]}
        for r in con.execute("SELECT * FROM players ORDER BY name_key")
    ]
    sessions = []
    by_id = {}
    for r in con.execute("SELECT * FROM sessions ORDER BY created_at DESC, id DESC"):
        s = {
            "id": r["id"], "name": r["name"], "unit": r["unit"],
            "created_at": r["created_at"], "closed_at": r["closed_at"], "reopened": bool(r["reopened"]),
            "entries": [],
        }
        sessions.append(s)
        by_id[s["id"]] = s
    for r in con.execute("SELECT * FROM entries ORDER BY session_id, pos"):
        s = by_id.get(r["session_id"])
        if s is not None:
            s["entries"].append({
                "player_id": r["player_id"], "vip": r["vip"], "balance": r["balance"], "adjust": r["adjust"],
            })
    return {
        "settings": {"unit": get_unit(con), "chips": CHIPS, "chip_scan": bool(GEMINI_API_KEY)},
        "players": players, "sessions": sessions,
    }


def get_session(con, sid: int):
    row = con.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
    if row is None:
        raise ApiError(404, "Không tìm thấy buổi này")
    return row


def require_open(row) -> None:
    if row["closed_at"]:
        raise ApiError(409, "Buổi đã chốt. Mở lại buổi trước khi sửa.", code="closed")


# ---------------------------------------------------------------- mã PIN + token

_pin_fail: dict[str, tuple[int, float]] = {}  # ip -> (số lần sai, khoá tới thời điểm)
_pin_mutex = threading.Lock()


def valid_pin_format(pin) -> bool:
    return isinstance(pin, str) and pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12


def hash_pin(pin: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PIN_ITER)


def store_pin(con, pin: str) -> None:
    if not valid_pin_format(pin):
        raise ValueError("Mã PIN phải gồm 4–12 chữ số")
    salt = os.urandom(16)
    value = f"{salt.hex()}${hash_pin(pin, salt).hex()}"
    with write_tx(con):
        con.execute(
            "INSERT INTO settings(key, value) VALUES('pin', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (value,),
        )
        con.execute("DELETE FROM auth_tokens")  # đổi PIN là thu hồi mọi phiên cũ


def check_pin(con, pin, ip: str) -> None:
    """Không đúng thì raise ApiError(403, code="pin"); sai liên tục thì khoá IP một lúc."""
    now = time.monotonic()
    with _pin_mutex:
        fails, until = _pin_fail.get(ip, (0, 0.0))
        if until > now:
            raise ApiError(429, f"Nhập sai quá nhiều, thử lại sau {int(until - now) // 60 + 1} phút",
                           code="pin_locked")
    row = con.execute("SELECT value FROM settings WHERE key = 'pin'").fetchone()
    if row is None:
        raise ApiError(503, "Máy chủ chưa đặt mã PIN", code="pin")
    if not pin:
        raise ApiError(403, "Chưa nhập mã PIN", code="pin")
    salt_hex, _, want_hex = row["value"].partition("$")
    ok = valid_pin_format(pin) and hmac.compare_digest(hash_pin(pin, bytes.fromhex(salt_hex)).hex(), want_hex)
    with _pin_mutex:
        if ok:
            _pin_fail.pop(ip, None)
            return
        fails, _ = _pin_fail.get(ip, (0, 0.0))
        fails += 1
        _pin_fail[ip] = (0, now + PIN_LOCK_SECONDS) if fails >= PIN_MAX_FAIL else (fails, 0.0)
    raise ApiError(403, "Mã PIN không đúng", code="pin")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(con) -> dict:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with write_tx(con):
        con.execute("DELETE FROM auth_tokens WHERE expires_at <= ?", (now,))
        con.execute(
            "INSERT INTO auth_tokens(token_hash, created_at, expires_at) VALUES(?, ?, ?)",
            (token_hash(token), now_iso(), now + TOKEN_TTL),
        )
    return {"token": token, "expires_in": TOKEN_TTL}


def bearer(header) -> str:
    scheme, _, token = (header or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def require_token(con, header) -> str:
    """Token hợp lệ thì trả về bản băm của nó; không thì raise 401 code="auth"."""
    token = bearer(header)
    if not token or len(token) > 200:
        raise ApiError(401, "Cần nhập mã PIN", code="auth")
    h = token_hash(token)
    row = con.execute("SELECT expires_at FROM auth_tokens WHERE token_hash = ?", (h,)).fetchone()
    if row is None or row["expires_at"] <= time.time():
        raise ApiError(401, "Phiên đã hết hạn, nhập lại mã PIN", code="auth")
    return h


# ---------------------------------------------------------------- API handlers
# Mỗi handler nhận (con, body, *path_args) và trả về dict JSON.

def h_state(con, body):
    return {"state": load_state(con)}


def h_settings(con, body):
    unit = as_int(body.get("unit"), 1, MAX_MONEY, "Giá 1 VIP")
    with write_tx(con):
        con.execute(
            "INSERT INTO settings(key, value) VALUES('unit', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(unit),),
        )
    return {"state": load_state(con)}


def h_player_create(con, body):
    name = clean_name(body.get("name"))
    key = name_key(name)
    with write_tx(con):
        row = con.execute("SELECT id FROM players WHERE name_key = ?", (key,)).fetchone()
        if row:
            # Trùng tên (không phân biệt hoa thường) thì dùng lại người cũ, bỏ ẩn nếu đang ẩn.
            pid = row["id"]
            con.execute("UPDATE players SET hidden = 0 WHERE id = ?", (pid,))
        else:
            pid = con.execute(
                "INSERT INTO players(name, name_key, created_at) VALUES(?, ?, ?)",
                (name, key, now_iso()),
            ).lastrowid
    return {"state": load_state(con), "player_id": pid}


def h_player_update(con, body, pid):
    pid = int(pid)
    with write_tx(con):
        if con.execute("SELECT 1 FROM players WHERE id = ?", (pid,)).fetchone() is None:
            raise ApiError(404, "Không tìm thấy người chơi")
        if "name" in body:
            name = clean_name(body["name"])
            key = name_key(name)
            clash = con.execute(
                "SELECT name FROM players WHERE name_key = ? AND id != ?", (key, pid)
            ).fetchone()
            if clash:
                raise ApiError(409, f"Đã có người chơi tên “{clash['name']}”")
            con.execute("UPDATE players SET name = ?, name_key = ? WHERE id = ?", (name, key, pid))
        if "hidden" in body:
            if not isinstance(body["hidden"], bool):
                raise ApiError(400, "hidden phải là true/false")
            con.execute("UPDATE players SET hidden = ? WHERE id = ?", (int(body["hidden"]), pid))
    return {"state": load_state(con)}


def h_session_create(con, body):
    name = clean_name(body.get("name"), "Tên buổi")
    unit = body.get("unit")
    with write_tx(con):
        unit = get_unit(con) if unit is None else as_int(unit, 1, MAX_MONEY, "Giá 1 VIP")
        sid = con.execute(
            "INSERT INTO sessions(name, unit, created_at) VALUES(?, ?, ?)",
            (name, unit, now_iso()),
        ).lastrowid
        # Tuỳ chọn: mời lại danh sách người chơi của một buổi trước, VIP về 1, chưa có số dư.
        src = body.get("copy_players_from")
        if src is not None:
            src = as_int(src, 1, 2**62, "copy_players_from")
            con.execute(
                "INSERT INTO entries(session_id, player_id, pos, vip, balance) "
                "SELECT ?, e.player_id, e.pos, 1, NULL FROM entries e "
                "JOIN players p ON p.id = e.player_id "
                "WHERE e.session_id = ? AND p.hidden = 0",
                (sid, src),
            )
    return {"state": load_state(con), "session_id": sid}


def h_session_update(con, body, sid):
    sid = int(sid)
    with write_tx(con):
        row = get_session(con, sid)
        if "name" in body:
            con.execute("UPDATE sessions SET name = ? WHERE id = ?",
                        (clean_name(body["name"], "Tên buổi"), sid))
        if "unit" in body:
            require_open(row)
            con.execute("UPDATE sessions SET unit = ? WHERE id = ?",
                        (as_int(body["unit"], 1, MAX_MONEY, "Giá 1 VIP"), sid))
    return {"state": load_state(con)}


def h_session_delete(con, body, sid):
    sid = int(sid)
    with write_tx(con):
        get_session(con, sid)
        con.execute("DELETE FROM sessions WHERE id = ?", (sid,))
    return {"state": load_state(con)}


def h_entries(con, body, sid):
    sid = int(sid)
    items = body.get("entries")
    if not isinstance(items, list) or len(items) > MAX_ENTRIES:
        raise ApiError(400, "Danh sách người chơi không hợp lệ")
    rows, seen = [], set()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise ApiError(400, "Danh sách người chơi không hợp lệ")
        pid = as_int(it.get("player_id"), 1, 2**62, "player_id")
        if pid in seen:
            continue
        seen.add(pid)
        rows.append((sid, pid, i,
                     as_int(it.get("vip"), 1, MAX_VIP, "Số VIP"),
                     as_int(it.get("balance"), 0, MAX_MONEY, "Số dư cuối buổi", allow_none=True)))
    with write_tx(con):
        require_open(get_session(con, sid))
        if seen:
            marks = ",".join("?" * len(seen))
            found = con.execute(f"SELECT COUNT(*) FROM players WHERE id IN ({marks})", tuple(seen)).fetchone()[0]
            if found != len(seen):
                raise ApiError(400, "Có người chơi không tồn tại")
        con.execute("DELETE FROM entries WHERE session_id = ?", (sid,))
        con.executemany(
            "INSERT INTO entries(session_id, player_id, pos, vip, balance) VALUES(?, ?, ?, ?, ?)", rows
        )
    return {"ok": True}


LECH_STEP = 5
LECH_MIN_SHARE = 5  # người thắng ít nhất bị trừ tối đa 1/5 số thắng


def split_diff(nets: list, diff: int) -> list:
    """Chia độ lệch cho người dương theo tỉ lệ số thắng: thắng nhiều chia nhiều, thắng ít chia ít.

    nets: [(player_id, net)] theo thứ tự trong buổi. Trả về [(player_id, adjust)].
    diff > 0 (dương nhiều hơn âm): người dương bị trừ; diff < 0: người dương được cộng thêm.
    - Mọi phần chia là bội của 5; độ lệch làm tròn tới bội 5 gần nhất (thực tế luôn chia hết).
    - Bị trừ: không ai bị trừ quá số mình thắng; người thắng ít nhất (khi còn người thắng nhiều hơn)
      bị trừ tối đa 1/5 số thắng. Phần vượt mức trần chia tiếp theo tỉ lệ cho những người còn lại.
      Không chia hết được thì phần còn lại để nguyên là lệch.
    Làm tròn kiểu "phần dư lớn nhất". Thuật toán phải giống splitDiff trong static/app.js.
    """
    winners = sorted((p for p in nets if p[1] > 0), key=lambda p: -p[1])  # sort ổn định: bằng nhau giữ thứ tự buổi
    if not winners or not diff:
        return []
    sign = 1 if diff > 0 else -1
    units = (abs(diff) + LECH_STEP // 2) // LECH_STEP
    if not units:
        return []
    k = len(winners)
    lo, hi = winners[-1][1], winners[0][1]
    if sign > 0:  # trần tính theo số bội 5
        caps = [n // (LECH_STEP * LECH_MIN_SHARE) if n == lo < hi else n // LECH_STEP for _, n in winners]
    else:
        caps = [units] * k
    # Chia theo tỉ lệ; ai vượt trần thì giữ ở trần, phần dư chia lại cho những người còn lại.
    alloc, rems, active, left = [0] * k, [0] * k, set(range(k)), units
    while active and left:
        total = sum(winners[i][1] for i in active)
        over = [i for i in active if left * winners[i][1] > caps[i] * total]
        if over:
            for i in over:
                alloc[i] = caps[i]
                left -= caps[i]
                active.discard(i)
            continue
        for i in active:
            alloc[i], rems[i] = divmod(left * winners[i][1], total)
        left -= sum(alloc[i] for i in active)
        break
    order = sorted(range(k), key=lambda i: (-rems[i], i))
    while left:
        given = False
        for i in order:
            if left and alloc[i] < caps[i]:
                alloc[i] += 1
                left -= 1
                given = True
        if not given:
            break
    return [(pid, sign * a * LECH_STEP) for (pid, _), a in zip(winners, alloc) if a]


def h_session_close(con, body, sid):
    sid = int(sid)
    force = body.get("force") is True
    with write_tx(con):
        row = get_session(con, sid)
        require_open(row)
        entries = con.execute(
            "SELECT player_id, vip, balance FROM entries WHERE session_id = ? ORDER BY pos", (sid,)
        ).fetchall()
        if not entries:
            raise ApiError(409, "Buổi chưa có người chơi nào")
        missing = sum(1 for e in entries if e["balance"] is None)
        if missing:
            raise ApiError(409, f"Còn {missing} người chưa nhập số dư cuối buổi", code="missing")
        nets = [(e["player_id"], e["balance"] - row["unit"] * e["vip"]) for e in entries]
        diff = sum(n for _, n in nets)
        con.execute("UPDATE entries SET adjust = 0 WHERE session_id = ?", (sid,))
        if diff:
            if not force:
                raise ApiError(409, "Tổng dương và tổng âm chưa khớp", code="mismatch", diff=diff)
            if not any(n > 0 for _, n in nets):
                raise ApiError(409, "Không có người dương để chia phần lệch", code="mismatch", diff=diff)
            shares = split_diff(nets, diff)  # có thể rỗng: lệch dưới 3 thì không chia
            con.executemany(
                "UPDATE entries SET adjust = ? WHERE session_id = ? AND player_id = ?",
                [(amt, sid, pid) for pid, amt in shares],
            )
        con.execute("UPDATE sessions SET closed_at = ? WHERE id = ?", (now_iso(), sid))
    return {"state": load_state(con)}


def h_session_reopen(con, body, sid):
    sid = int(sid)
    with write_tx(con):
        get_session(con, sid)
        con.execute("UPDATE sessions SET closed_at = NULL, reopened = 1 WHERE id = ?", (sid,))
        con.execute("UPDATE entries SET adjust = 0 WHERE session_id = ?", (sid,))
    return {"state": load_state(con)}


def h_auth_pin(con, body):
    """PIN đã được handle_api kiểm tra (kèm giới hạn số lần sai); tới đây là đúng: cấp token."""
    return issue_token(con)


def h_auth_check(con, body):
    return {"ok": True}


def h_auth_logout(con, body):
    return {"ok": True}  # handle_api đã xoá token


# ---------------------------------------------------------------- đếm chip từ ảnh

_scan_hits: dict[str, list[float]] = {}
_scan_lock = threading.Lock()


def scan_rate_limit(ip: str) -> None:
    now = time.monotonic()
    with _scan_lock:
        hits = [t for t in _scan_hits.get(ip, []) if now - t < 60]
        if len(hits) >= SCAN_PER_MINUTE:
            raise ApiError(429, "Chụp nhanh quá, đợi một phút rồi thử lại")
        hits.append(now)
        _scan_hits[ip] = hits


def chip_prompt() -> str:
    lines = "\n".join(f"- {c['value']}: {c['look']}" for c in CHIPS)
    return (
        "You are counting casino poker chips in a photo, to cash out a player.\n"
        "Clay chips with the value printed on the face (\"POKER\" and a number). "
        "Denominations by colour:\n"
        f"{lines}\n"
        "Chips may be in one or more stacks seen from the side, spread flat, or mixed. "
        "Count every chip you can see, one by one along each stack's edge. "
        "Stacks are often MIXED colours, so count each colour band chip by chip. "
        "Edge stripes/inserts of a different colour do not change a chip's denomination: "
        "use its main body colour. If a chip's colour is ambiguous, pick the most likely "
        "denomination and mention it in note. Do not guess chips you cannot see.\n"
        "Return counts for every denomination (0 if none), and a short note in Vietnamese "
        "only if something is uncertain (blurry, hidden chips, ambiguous colour), else an empty string."
    )


def gemini_generate(payload: bytes):
    """Gọi generateContent, model lỗi tạm thời thì chuyển model kế. Trả (json | None, mã lỗi cuối)."""
    last_code = None
    for model in GEMINI_MODELS:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{quote(model, safe='')}:generateContent")
        req = Request(url, data=payload, method="POST", headers={
            "Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY,
        })
        try:
            with urlopen(req, timeout=GEMINI_TIMEOUT) as res:
                return json.loads(res.read()), None
        except HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace").replace("\n", " ")
            sys.stderr.write(f"Gemini {model} HTTP {e.code}: {detail}\n")
            last_code = e.code
            if e.code not in GEMINI_RETRY_CODES:
                break
        except (URLError, TimeoutError) as e:
            sys.stderr.write(f"Gemini {model}: {e!r}\n")
            last_code = None
    return None, last_code


def h_chip_scan(con, body):
    if not GEMINI_API_KEY:
        raise ApiError(503, "Chưa bật đếm chip: máy chủ chưa có GEMINI_API_KEY")
    image = body.get("image")
    mime = body.get("mime") or "image/jpeg"
    if mime not in ("image/jpeg", "image/png", "image/webp") or not isinstance(image, str) or not image:
        raise ApiError(400, "Thiếu ảnh")
    try:
        base64.b64decode(image, validate=True)
    except ValueError:
        raise ApiError(400, "Ảnh không hợp lệ")

    values = [c["value"] for c in CHIPS]
    schema = {
        "type": "OBJECT",
        "properties": {
            "counts": {
                "type": "OBJECT",
                "properties": {f"v{v}": {"type": "INTEGER"} for v in values},
                "required": [f"v{v}" for v in values],
            },
            "note": {"type": "STRING"},
        },
        "required": ["counts", "note"],
    }
    req = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": mime, "data": image}},
            {"text": chip_prompt()},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema},
    }
    out, last_code = gemini_generate(json.dumps(req).encode())
    if out is None:
        if last_code == 429:
            raise ApiError(429, "Hết lượt miễn phí của Gemini, thử lại sau")
        if last_code in (503, 500, 504, None):
            raise ApiError(503, "Dịch vụ đếm chip đang quá tải, thử lại sau ít phút")
        raise ApiError(502, f"Dịch vụ đếm chip lỗi ({last_code})")

    try:
        text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
        data = json.loads(text)
        raw = data["counts"]
    except (KeyError, IndexError, TypeError, ValueError):
        sys.stderr.write(f"Gemini trả về lạ: {json.dumps(out)[:500]}\n")
        raise ApiError(502, "Không đọc được ảnh, chụp lại rõ hơn")
    counts = {}
    for v in values:
        try:
            counts[str(v)] = max(0, min(999, int(raw.get(f"v{v}", 0))))
        except (TypeError, ValueError):
            counts[str(v)] = 0
    note = data.get("note") if isinstance(data.get("note"), str) else ""
    return {"counts": counts, "total": sum(v * counts[str(v)] for v in values), "note": note[:300]}


SAMPLES_DIR = Path(os.environ.get("CALC_SAMPLES", Path(DB_PATH).parent / "samples"))
MAX_SAMPLES = 2000


def h_sample_upload(con, body):
    """Lưu ảnh chip mẫu (JPEG) vào SAMPLES_DIR để xem lại / huấn luyện model đếm chip."""
    try:
        data = base64.b64decode(body.get("image") or "", validate=True)
    except (ValueError, TypeError):
        raise ApiError(400, "Ảnh không hợp lệ")
    if not data.startswith(b"\xff\xd8"):
        raise ApiError(400, "Chỉ nhận ảnh JPEG")
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    if sum(1 for _ in SAMPLES_DIR.glob("*.jpg")) >= MAX_SAMPLES:
        raise ApiError(507, "Thư mục ảnh mẫu đã đầy")
    counts = None
    if body.get("counts") is not None:
        raw = body["counts"]
        if not isinstance(raw, dict):
            raise ApiError(400, "Số chip không hợp lệ")
        counts = {str(c["value"]): as_int(raw.get(str(c["value"]), 0), 0, 999, f"Số chip {c['value']}")
                  for c in CHIPS}
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    (SAMPLES_DIR / f"{stem}.jpg").write_bytes(data)
    if counts is not None:
        # Số chip thật của ảnh: dùng để huấn luyện và đo độ chính xác của bộ đếm.
        (SAMPLES_DIR / f"{stem}.json").write_text(json.dumps({"counts": counts}, ensure_ascii=False))
    return {"ok": True, "name": f"{stem}.jpg"}


# Guard của từng route, kiểm ở server (không tin gì từ giao diện):
#   None   : ai cũng gọi được
#   "pin"  : body.pin phải đúng mã PIN (giới hạn số lần sai theo IP)
#   "token": header "Authorization: Bearer <token>" phải là token còn hạn
#   "token_if_reopened": như "token" nếu buổi (nhóm 1 của path) đã từng chốt rồi mở lại;
#            buổi mới đang chơi thì ai cũng nhập số / chốt được
#   "scan" : ai cũng gọi được nhưng giới hạn SCAN_PER_MINUTE lần/phút mỗi IP
ROUTES = [
    ("GET",    r"/api/state",                      h_state,          None),
    ("POST",   r"/api/auth/pin",                   h_auth_pin,       "pin"),
    ("GET",    r"/api/auth",                       h_auth_check,     "token"),
    ("POST",   r"/api/auth/logout",                h_auth_logout,    "token"),
    ("PUT",    r"/api/settings",                   h_settings,       "token"),
    ("POST",   r"/api/players",                    h_player_create,  None),
    ("PATCH",  r"/api/players/(\d+)",              h_player_update,  "token"),
    ("POST",   r"/api/sessions",                   h_session_create, None),
    ("PATCH",  r"/api/sessions/(\d+)",             h_session_update, "token"),
    ("DELETE", r"/api/sessions/(\d+)",             h_session_delete, "token"),
    ("PUT",    r"/api/sessions/(\d+)/entries",     h_entries,        "token_if_reopened"),
    ("POST",   r"/api/sessions/(\d+)/close",       h_session_close,  "token_if_reopened"),
    ("POST",   r"/api/sessions/(\d+)/reopen",      h_session_reopen, "token"),
    ("POST",   r"/api/chips/scan",                 h_chip_scan,      "scan"),
    ("POST",   r"/api/samples",                    h_sample_upload,  "token"),
]
ROUTES = [(m, re.compile(p + r"$"), h, guard) for m, p, h, guard in ROUTES]


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "calculator"
    sys_version = ""

    # -- plumbing

    def client_ip(self) -> str:
        # Chạy sau reverse proxy: địa chỉ socket là của proxy, IP thật nằm trong header.
        ip = self.headers.get("CF-Connecting-IP") or ""
        if not ip:
            ip = (self.headers.get("X-Forwarded-For") or "").split(",")[0]
        return ip.strip() or self.client_address[0]

    def send(self, status: int, body: bytes, ctype: str, headers: dict | None = None, head_only=False):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def send_json(self, status: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
        self.send(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def read_json(self, limit: int = MAX_BODY) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > limit:
            raise ApiError(413, "Dữ liệu gửi lên quá lớn")
        if length == 0:
            return {}
        try:
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "JSON không hợp lệ")
        if not isinstance(body, dict):
            raise ApiError(400, "JSON phải là object")
        return body

    def log_message(self, fmt, *args):
        if self.path.startswith("/healthz"):
            return
        sys.stderr.write(f"[{datetime.now():%H:%M:%S}] {self.client_ip()} {fmt % args}\n")

    # -- verbs

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("HEAD")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method: str) -> None:
        path = urlsplit(self.path).path
        try:
            if path == "/healthz":
                return self.send(200, b"ok\n", "text/plain", {"Cache-Control": "no-store"},
                                 head_only=method == "HEAD")
            if path.startswith("/api/"):
                return self.handle_api(method, path)
            if method in ("GET", "HEAD"):
                return self.serve_static(path, head_only=method == "HEAD")
            raise ApiError(405, "Method not allowed")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message, **e.extra})
        except Exception as e:  # noqa: BLE001 — log rồi trả 500, không để lộ traceback ra client
            sys.stderr.write(f"LOI {method} {path}: {e!r}\n")
            self.send_json(500, {"error": "Lỗi máy chủ"})

    def handle_api(self, method: str, path: str) -> None:
        for m, rx, handler, guard in ROUTES:
            match = rx.match(path)
            if match and m == method:
                if guard == "scan":
                    body = self.read_json(MAX_PHOTO_BODY)  # đọc hết body trước, kể cả khi bị chặn
                    scan_rate_limit(self.client_ip())
                    # Gọi Gemini mất vài giây: không giữ kết nối DB trong lúc chờ.
                    return self.send_json(200, h_chip_scan(None, body))
                big = guard == "token" and handler is h_sample_upload
                body = self.read_json(MAX_PHOTO_BODY if big else MAX_BODY) if method != "GET" else {}
                con = connect()
                try:
                    if guard == "pin":
                        check_pin(con, body.get("pin"), self.client_ip())
                    elif guard == "token_if_reopened":
                        row = con.execute("SELECT reopened FROM sessions WHERE id = ?",
                                          (int(match.group(1)),)).fetchone()
                        if row is not None and row["reopened"]:
                            require_token(con, self.headers.get("Authorization"))
                    elif guard == "token":
                        h = require_token(con, self.headers.get("Authorization"))
                        if handler is h_auth_logout:
                            with write_tx(con):
                                con.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (h,))
                    result = handler(con, body, *match.groups())
                finally:
                    con.close()
                return self.send_json(200, result)
        raise ApiError(404, "Không có API này")

    def serve_static(self, path: str, head_only: bool) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        ctype = CONTENT_TYPES.get(target.suffix.lower())
        if not ctype or not target.is_relative_to(STATIC_DIR) or not target.is_file():
            return self.send(404, b"Not found\n", "text/plain; charset=utf-8")
        st = target.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        body = None
        if rel == "index.html":
            # Cloudflare ghi đè Cache-Control của .js/.css thành max-age 4 giờ, nên iPhone giữ
            # bản cũ dù đã deploy. index.html thì không bị ghi đè: gắn ?v=<phiên bản file> vào
            # link app.js/app.css, deploy mới là URL mới, trình duyệt buộc phải tải lại.
            vers = {}
            for name in ("app.js", "app.css"):
                a = (STATIC_DIR / name).stat()
                vers[name] = f"{a.st_mtime_ns:x}{a.st_size:x}"
            body = target.read_bytes()
            for name, v in vers.items():
                body = body.replace(f'"/{name}"'.encode(), f'"/{name}?v={v}"'.encode())
            etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}-{vers['app.js']}-{vers['app.css']}"'
        # no-cache = luôn hỏi lại server (rẻ nhờ ETag/304).
        headers = {"Cache-Control": "no-cache", "ETag": etag}
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send(200, body if body is not None else target.read_bytes(), ctype, headers, head_only=head_only)


# ---------------------------------------------------------------- entrypoints

def backup_to_stdout() -> None:
    """Bản sao nhất quán của DB ra stdout, đã qua integrity_check. Dùng cho script backup định kỳ."""
    src = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "calculator.db"
        dst = sqlite3.connect(out)
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        dst.close()
        src.close()
        if result != "ok":
            sys.exit(f"integrity_check: {result}")
        sys.stdout.buffer.write(out.read_bytes())
        sys.stdout.buffer.flush()


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "backup":
        return backup_to_stdout()
    if len(sys.argv) > 1 and sys.argv[1] == "set-pin":
        init_db()
        con = connect()
        try:
            store_pin(con, sys.stdin.read().strip())
        except ValueError as e:
            sys.exit(str(e))
        finally:
            con.close()
        print("Đã đặt mã PIN", file=sys.stderr)
        return
    if not (STATIC_DIR / "index.html").is_file():
        sys.exit(f"Không thấy {STATIC_DIR / 'index.html'}")
    init_db()
    # Python chạy làm PID 1 trong container: kernel bỏ qua SIGTERM nếu không có handler,
    # khiến `docker stop` phải chờ 10 giây rồi SIGKILL.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"calculator listening on {HOST}:{PORT}, db={DB_PATH}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
