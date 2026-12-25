#!/usr/bin/env python3
"""Công cụ tính toán.

Ghi số dư cuối buổi của từng người chơi, tính âm/dương, chốt buổi, tổng hợp theo tuần.

Chỉ dùng thư viện chuẩn (http.server + sqlite3): image không cần pip install,
không có dependency nào phải theo dõi bản vá.

Ảnh chip mẫu (POST /api/samples, cần token) lưu ở /data/samples để làm model đếm chip riêng:
xem docs/chip-model.md.

Ảnh evidence lúc cashout (bấm avatar người chơi trong buổi đang mở) lưu ở /data/evidence, mỗi
người một ảnh mỗi buổi (chụp lại thì thay ảnh cũ), một dòng trong bảng evidence.

Đồng bộ nhiều máy: GET /api/events là luồng Server-Sent Events. Mỗi lần dữ liệu đổi, server gửi
"event: change" (kèm số phiên bản); client tự GET /api/state rồi gộp vào phần đang gõ. Thay đổi do
chính máy đó gây ra (header X-Client-Id trùng ?client= của luồng) thì không báo lại.

Trang chỉ xem lại được KEEP_MONTHS tháng (minWeekStart trong app.js). Quá mốc đó thì server xoá
buổi đã chốt (kèm số liệu từng người) và ảnh evidence (record lẫn file), lúc khởi động và mỗi 6 giờ.

Ai có link là ghi được số của buổi đang chơi. Các thao tác sửa (đổi tên, đổi giá VIP,
mở lại, xoá buổi, tạo/sửa người chơi) cần token: POST /api/auth/pin với mã PIN đúng thì nhận
token (hết hạn sau TOKEN_TTL), gửi lại qua header "Authorization: Bearer <token>".
Server chỉ lưu bản băm PBKDF2 của PIN và bản băm SHA-256 của token.

Chạy:
    CALC_DB=./data/calculator.db python server.py
Backup nhất quán (dùng SQLite backup API, an toàn khi app đang ghi), xuất ra stdout:
    python server.py backup > calculator.db
Đặt/đổi mã PIN (đọc từ stdin để PIN không nằm trong lịch sử shell hay danh sách tiến trình):
    printf '%s' "$PIN" | python server.py set-pin    # thay TẤT CẢ mã đang có bằng mã này
    printf '%s' "$PIN" | python server.py add-pin    # thêm một mã, các mã cũ vẫn dùng được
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
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DB_PATH = os.environ.get("CALC_DB", "/data/calculator.db")
STATIC_DIR = Path(os.environ.get("CALC_STATIC", Path(__file__).with_name("static"))).resolve()
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))

DEFAULT_UNIT = 200
MAX_BODY = 256 * 1024
MAX_VIP = 999
MAX_MONEY = 10**12
MAX_ENTRIES = 60
DEFAULT_FUND_RATE = 10    # % số thắng của người dương thu vào quỹ khi chốt tuần
MAX_FUND_RATE = 50
FUND_STEP = 5             # phần quỹ làm tròn LÊN tới bội của 5
NOTE_MIN, NOTE_MAX = 3, 200
FUND_CATEGORIES = ("reward", "supply", "other")  # phần thưởng / vật dụng / khác
# Tuần tính theo giờ trên điện thoại (Việt Nam, UTC+7, không đổi giờ mùa hè).
UTC_OFFSET = timedelta(hours=int(os.environ.get("CALC_UTC_OFFSET", "7")))
NAME_MAX = 40
PIN_ITER = 200_000
PIN_MAX_FAIL = 5          # sai quá số lần này thì khoá IP đó
PIN_LOCK_SECONDS = 300
TOKEN_TTL = 12 * 3600     # giây

MAX_PHOTO_BODY = 4 * 1024 * 1024  # ảnh chip mẫu, ảnh evidence
# Bộ chip đang dùng: Tournament Poker (1996V), clay lõi thép, mặt chip in số mệnh giá.
# "color" hiện trong app, "hex" là màu chấm tròn, "look" là mô tả viền chip (tiếng Anh).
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
CREATE TABLE IF NOT EXISTS evidence (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    player_id  INTEGER NOT NULL REFERENCES players(id),
    file       TEXT NOT NULL UNIQUE,      -- tên file trong EVIDENCE_DIR, ngẫu nhiên, khó đoán
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS evidence_session ON evidence(session_id);
CREATE INDEX IF NOT EXISTS evidence_created ON evidence(created_at);
CREATE TABLE IF NOT EXISTS transfers (
    id          INTEGER PRIMARY KEY,
    week        TEXT NOT NULL,            -- YYYY-MM-DD, thứ hai của tuần (theo giờ trên điện thoại)
    from_player INTEGER NOT NULL REFERENCES players(id), -- người thắng chuyển đi: tổng tuần bị trừ
    to_player   INTEGER NOT NULL REFERENCES players(id), -- người thua nhận: tổng tuần được cộng
    amount      INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS transfers_week ON transfers(week);
CREATE TABLE IF NOT EXISTS weeks (
    week      TEXT PRIMARY KEY,           -- YYYY-MM-DD, thứ hai của tuần
    closed_at TEXT,                       -- NULL = chưa chốt / đang mở lại để sửa
    rate      INTEGER NOT NULL,           -- % thu quỹ lúc chốt, để đổi tỉ lệ sau không ảnh hưởng tuần cũ
    reopened  INTEGER NOT NULL DEFAULT 0  -- 1 = đã từng chốt rồi mở lại: chốt lại cần token
);
-- Sổ quỹ, giữ mãi (không xoá theo 2 tháng như buổi): tổng quỹ = tổng thu − tổng chi.
CREATE TABLE IF NOT EXISTS fund (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('in', 'out')),
    week       TEXT,                      -- dòng thu: tuần đã chốt
    player_id  INTEGER REFERENCES players(id), -- dòng thu: người đóng
    base       INTEGER,                   -- dòng thu: số thắng tuần của người đó lúc chốt
    amount     INTEGER NOT NULL,          -- luôn dương
    category   TEXT,                      -- dòng chi: reward / supply / other
    note       TEXT,                      -- dòng chi: lý do rút, bắt buộc
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS fund_week ON fund(week);
CREATE TABLE IF NOT EXISTS paid (
    week      TEXT NOT NULL,              -- YYYY-MM-DD, thứ hai của tuần
    player_id INTEGER NOT NULL REFERENCES players(id),
    paid_at   TEXT NOT NULL,
    PRIMARY KEY (week, player_id)
);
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
        con.execute("PRAGMA user_version = 4")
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


def get_fund_rate(con) -> int:
    row = con.execute("SELECT value FROM settings WHERE key = 'fund_rate'").fetchone()
    try:
        return int(row["value"]) if row else DEFAULT_FUND_RATE
    except ValueError:
        return DEFAULT_FUND_RATE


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
            "entries": [], "evidence": [],
        }
        sessions.append(s)
        by_id[s["id"]] = s
    for r in con.execute("SELECT * FROM entries ORDER BY session_id, pos"):
        s = by_id.get(r["session_id"])
        if s is not None:
            s["entries"].append({
                "player_id": r["player_id"], "vip": r["vip"], "balance": r["balance"], "adjust": r["adjust"],
            })
    for r in con.execute("SELECT * FROM evidence ORDER BY session_id, id"):
        s = by_id.get(r["session_id"])
        if s is not None:
            s["evidence"].append({
                "id": r["id"], "player_id": r["player_id"], "file": r["file"], "created_at": r["created_at"],
            })
    transfers = [
        {"id": r["id"], "week": r["week"], "from": r["from_player"], "to": r["to_player"],
         "amount": r["amount"], "created_at": r["created_at"]}
        for r in con.execute("SELECT * FROM transfers ORDER BY week, id")
    ]
    paid = [
        {"week": r["week"], "player_id": r["player_id"], "paid_at": r["paid_at"]}
        for r in con.execute("SELECT * FROM paid ORDER BY week, player_id")
    ]
    weeks = [
        {"week": r["week"], "closed_at": r["closed_at"], "rate": r["rate"], "reopened": bool(r["reopened"])}
        for r in con.execute("SELECT * FROM weeks ORDER BY week")
    ]
    fund = [
        {"id": r["id"], "kind": r["kind"], "week": r["week"], "player_id": r["player_id"], "base": r["base"],
         "amount": r["amount"], "category": r["category"], "note": r["note"], "created_at": r["created_at"]}
        for r in con.execute("SELECT * FROM fund ORDER BY created_at, id")
    ]
    return {
        "settings": {"unit": get_unit(con), "fund_rate": get_fund_rate(con), "chips": CHIPS},
        "players": players, "sessions": sessions, "transfers": transfers, "paid": paid,
        "weeks": weeks, "fund": fund,
    }


def get_session(con, sid: int):
    row = con.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
    if row is None:
        raise ApiError(404, "Không tìm thấy buổi này")
    return row


def require_open(row) -> None:
    if row["closed_at"]:
        raise ApiError(409, "Buổi đã chốt. Mở lại buổi trước khi sửa.", code="closed")


# ---------------------------------------------------------------- báo thay đổi cho các máy đang mở (SSE)

SSE_PING = 25      # giây; Cloudflare cắt kết nối im lặng quá 100 giây
MAX_STREAMS = 64   # mỗi luồng giữ một thread


class ChangeFeed:
    """Số phiên bản dữ liệu tăng sau mỗi lần ghi; các luồng SSE chờ trên Condition."""

    def __init__(self):
        self.cond = threading.Condition()
        self.version = 0
        self.log: list[tuple[int, str]] = []  # (version, client id gây ra thay đổi), giữ 200 mục cuối
        self.streams = 0

    def bump(self, origin: str = "") -> None:
        with self.cond:
            self.version += 1
            self.log.append((self.version, origin))
            del self.log[:-200]
            self.cond.notify_all()

    def origins_since(self, v: int) -> set | None:
        """Các client gây ra thay đổi sau phiên bản v; None nếu log đã trôi mất (không biết)."""
        got = [o for ver, o in self.log if ver > v]
        return set(got) if len(got) == self.version - v else None


FEED = ChangeFeed()
CLIENT_ID_RX = re.compile(r"[A-Za-z0-9_-]{1,40}")


def client_id(value) -> str:
    return value if isinstance(value, str) and CLIENT_ID_RX.fullmatch(value) else ""


# ---------------------------------------------------------------- mã PIN + token

_pin_fail: dict[str, tuple[int, float]] = {}  # ip -> (số lần sai, khoá tới thời điểm)
_pin_mutex = threading.Lock()


def valid_pin_format(pin) -> bool:
    return isinstance(pin, str) and pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12


def hash_pin(pin: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PIN_ITER)


def encode_pin(pin: str) -> str:
    if not valid_pin_format(pin):
        raise ValueError("Mã PIN phải gồm 4–12 chữ số")
    salt = os.urandom(16)
    return f"{salt.hex()}${hash_pin(pin, salt).hex()}"


def pin_hashes(con) -> list[str]:
    """Mọi mã PIN đang dùng được: mã chính (key 'pin') và các mã thêm (key 'pin:<id>')."""
    rows = con.execute("SELECT value FROM settings WHERE key = 'pin' OR key LIKE 'pin:%' ORDER BY key")
    return [r["value"] for r in rows]


def pin_matches(pin: str, stored: list[str]) -> bool:
    """So với tất cả mã, không dừng sớm, để thời gian trả lời không lộ mã nào khớp."""
    ok = False
    for value in stored:
        salt_hex, _, want_hex = value.partition("$")
        ok |= hmac.compare_digest(hash_pin(pin, bytes.fromhex(salt_hex)).hex(), want_hex)
    return ok


def add_pin(con, pin: str) -> bool:
    """Thêm một mã PIN, giữ các mã cũ và các phiên đang mở. Mã đã có thì trả về False."""
    value = encode_pin(pin)
    with write_tx(con):
        if pin_matches(pin, pin_hashes(con)):
            return False
        con.execute("INSERT INTO settings(key, value) VALUES(?, ?)", (f"pin:{secrets.token_hex(4)}", value))
    return True


def store_pin(con, pin: str) -> None:
    """Đặt mã PIN duy nhất: thay mã chính và xoá mọi mã thêm."""
    value = encode_pin(pin)
    with write_tx(con):
        con.execute("DELETE FROM settings WHERE key LIKE 'pin:%'")
        con.execute(
            "INSERT INTO settings(key, value) VALUES('pin', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (value,),
        )
        con.execute("DELETE FROM auth_tokens")  # đổi PIN là thu hồi mọi phiên cũ


def check_pin(con, pin, ip: str) -> None:
    """Khớp một mã bất kỳ là qua. Không đúng thì raise ApiError(403, code="pin"); sai liên tục thì khoá IP một lúc."""
    now = time.monotonic()
    with _pin_mutex:
        fails, until = _pin_fail.get(ip, (0, 0.0))
        if until > now:
            raise ApiError(429, f"Nhập sai quá nhiều, thử lại sau {int(until - now) // 60 + 1} phút",
                           code="pin_locked")
    stored = pin_hashes(con)
    if not stored:
        raise ApiError(503, "Máy chủ chưa đặt mã PIN", code="pin")
    if not pin:
        raise ApiError(403, "Chưa nhập mã PIN", code="pin")
    ok = valid_pin_format(pin) and pin_matches(pin, stored)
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
    """Sửa giá 1 VIP mặc định và/hoặc % thu quỹ; chỉ đụng tới trường được gửi lên."""
    vals = {}
    if "unit" in body:
        vals["unit"] = as_int(body["unit"], 1, MAX_MONEY, "Giá 1 VIP")
    if "fund_rate" in body:
        vals["fund_rate"] = as_int(body["fund_rate"], 0, MAX_FUND_RATE, "Phần trăm thu quỹ")
    if not vals:
        raise ApiError(400, "Không có gì để lưu")
    with write_tx(con):
        con.executemany(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [(k, str(v)) for k, v in vals.items()],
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
        row = get_session(con, sid)
        if row["closed_at"]:
            require_week_open(con, week_of(row["created_at"]))
        files = [r["file"] for r in con.execute("SELECT file FROM evidence WHERE session_id = ?", (sid,))]
        con.execute("DELETE FROM sessions WHERE id = ?", (sid,))  # evidence xoá theo ON DELETE CASCADE
    remove_evidence_files(files)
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


def get_entry(con, sid: int, pid: int):
    row = con.execute("SELECT * FROM entries WHERE session_id = ? AND player_id = ?", (sid, pid)).fetchone()
    if row is None:
        raise ApiError(404, "Người chơi này không còn trong buổi", code="no_entry")
    return row


def h_entry_update(con, body, sid, pid):
    """Sửa số VIP / số dư của một người. Chỉ đụng tới trường được gửi lên, nên hai máy sửa hai người
    (hoặc hai trường) khác nhau cùng lúc không đè mất số của nhau."""
    sid, pid = int(sid), int(pid)
    sets, args = [], []
    if "vip" in body:
        sets.append("vip = ?")
        args.append(as_int(body["vip"], 1, MAX_VIP, "Số VIP"))
    if "balance" in body:
        sets.append("balance = ?")
        args.append(as_int(body["balance"], 0, MAX_MONEY, "Số dư cuối buổi", allow_none=True))
    if not sets:
        raise ApiError(400, "Không có gì để sửa")
    with write_tx(con):
        require_open(get_session(con, sid))
        get_entry(con, sid, pid)
        con.execute(f"UPDATE entries SET {', '.join(sets)} WHERE session_id = ? AND player_id = ?",
                    (*args, sid, pid))
    return {"ok": True}


def h_entry_add(con, body, sid):
    """Thêm người chơi vào cuối buổi (VIP 1, chưa có số dư). Ai đã có trong buổi thì bỏ qua."""
    sid = int(sid)
    ids = body.get("player_ids")
    if not isinstance(ids, list) or not ids or len(ids) > MAX_ENTRIES:
        raise ApiError(400, "Danh sách người chơi không hợp lệ")
    ids = list(dict.fromkeys(as_int(i, 1, 2**62, "player_id") for i in ids))
    with write_tx(con):
        require_open(get_session(con, sid))
        marks = ",".join("?" * len(ids))
        found = con.execute(f"SELECT COUNT(*) FROM players WHERE id IN ({marks})", ids).fetchone()[0]
        if found != len(ids):
            raise ApiError(400, "Có người chơi không tồn tại")
        have = {r["player_id"] for r in con.execute("SELECT player_id FROM entries WHERE session_id = ?", (sid,))}
        new = [i for i in ids if i not in have]
        if len(have) + len(new) > MAX_ENTRIES:
            raise ApiError(400, f"Một buổi tối đa {MAX_ENTRIES} người")
        pos = con.execute("SELECT COALESCE(MAX(pos), -1) + 1 FROM entries WHERE session_id = ?", (sid,)).fetchone()[0]
        con.executemany(
            "INSERT INTO entries(session_id, player_id, pos, vip, balance) VALUES(?, ?, ?, 1, NULL)",
            [(sid, pid, pos + i) for i, pid in enumerate(new)],
        )
    return {"state": load_state(con)}


def h_entry_delete(con, body, sid, pid):
    sid, pid = int(sid), int(pid)
    with write_tx(con):
        require_open(get_session(con, sid))
        con.execute("DELETE FROM entries WHERE session_id = ? AND player_id = ?", (sid, pid))
    return {"state": load_state(con)}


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


def parse_shares(raw, pids: set, diff: int) -> list:
    """Phần lệch người dùng tự chia: [{player_id, amt}], amt cùng dấu với độ lệch (dương = bị trừ).
    Tổng không được vượt quá độ lệch; chia thiếu thì phần còn lại để nguyên là lệch."""
    if not isinstance(raw, list):
        raise ApiError(400, "Phần chia lệch không hợp lệ")
    out, seen, total = [], set(), 0
    for it in raw:
        if not isinstance(it, dict):
            raise ApiError(400, "Phần chia lệch không hợp lệ")
        pid = as_int(it.get("player_id"), 1, 2**62, "Người chơi")
        if pid not in pids or pid in seen:
            raise ApiError(400, "Người chơi trong phần chia lệch không hợp lệ")
        seen.add(pid)
        amt = as_int(it.get("amt"), -MAX_MONEY, MAX_MONEY, "Phần chia lệch")
        if amt and (amt > 0) != (diff > 0):
            raise ApiError(400, "Phần chia lệch phải cùng chiều với độ lệch")
        if amt:
            out.append((pid, amt))
            total += amt
    if abs(total) > abs(diff):
        raise ApiError(409, "Chia quá độ lệch", code="mismatch", diff=diff)
    return out


def h_session_close(con, body, sid):
    sid = int(sid)
    force = body.get("force") is True
    with write_tx(con):
        row = get_session(con, sid)
        require_open(row)
        require_week_open(con, week_of(row["created_at"]))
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
            if body.get("shares") is not None:
                shares = parse_shares(body["shares"], {pid for pid, _ in nets}, diff)
            else:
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
        require_week_open(con, week_of(get_session(con, sid)["created_at"]))
        con.execute("UPDATE sessions SET closed_at = NULL, reopened = 1 WHERE id = ?", (sid,))
        con.execute("UPDATE entries SET adjust = 0 WHERE session_id = ?", (sid,))
    return {"state": load_state(con)}


def week_of(created_at: str) -> str:
    """Thứ hai của tuần chứa thời điểm tạo buổi, theo giờ trên điện thoại (giống weekStart trong app.js)."""
    d = (datetime.fromisoformat(created_at.replace("Z", "+00:00")) + UTC_OFFSET).date()
    return str(d - timedelta(days=d.weekday()))


def week_closed(con, week: str) -> bool:
    row = con.execute("SELECT closed_at FROM weeks WHERE week = ?", (week,)).fetchone()
    return bool(row and row["closed_at"])


def require_week_open(con, week: str) -> None:
    if week_closed(con, week):
        raise ApiError(409, "Tuần này đã chốt. Mở lại tuần trước khi sửa.", code="week_closed")


def fund_fee(net: int, rate: int) -> int:
    """Phần quỹ của một người dương: rate% số thắng, làm tròn LÊN tới bội của 5, không quá số thắng.
    Thuật toán phải giống fundFee trong static/app.js."""
    if net <= 0 or rate <= 0:
        return 0
    step = 100 * FUND_STEP
    return min(net, (net * rate + step - 1) // step * FUND_STEP)


def week_nets(con, week: str) -> tuple[dict, list]:
    """Số cuối tuần của từng người (các buổi đã chốt + chuyển số dư), và danh sách buổi đang mở trong tuần."""
    nets, open_ids = {}, []
    for s in con.execute("SELECT id, unit, created_at, closed_at FROM sessions"):
        if week_of(s["created_at"]) != week:
            continue
        if not s["closed_at"]:
            open_ids.append(s["id"])
            continue
        for e in con.execute("SELECT player_id, vip, balance, adjust FROM entries WHERE session_id = ?", (s["id"],)):
            if e["balance"] is not None:
                nets[e["player_id"]] = nets.get(e["player_id"], 0) + e["balance"] - s["unit"] * e["vip"] - e["adjust"]
    for t in con.execute("SELECT from_player, to_player, amount FROM transfers WHERE week = ?", (week,)):
        nets[t["from_player"]] = nets.get(t["from_player"], 0) - t["amount"]
        nets[t["to_player"]] = nets.get(t["to_player"], 0) + t["amount"]
    return nets, open_ids


def money(n: int) -> str:
    """1250000 → "1.250.000", như fmt trong app.js."""
    return f"{n:,}".replace(",", ".")


def fund_balance(con) -> int:
    row = con.execute(
        "SELECT COALESCE(SUM(CASE kind WHEN 'in' THEN amount ELSE -amount END), 0) AS b FROM fund"
    ).fetchone()
    return row["b"]


def h_week_close(con, body, week):
    """Chốt tuần: thu quỹ rate% từ người dương, khoá buổi và chuyển số dư của tuần.
    expect = tổng quỹ trang đang hiển thị; khác số server tính (máy khác vừa sửa) thì không chốt."""
    week = as_week(week)
    expect = as_int(body.get("expect"), 0, MAX_MONEY, "Tổng quỹ", allow_none=True)
    with write_tx(con):
        require_week_open(con, week)
        nets, open_ids = week_nets(con, week)
        if open_ids:
            raise ApiError(409, f"Còn {len(open_ids)} buổi đang mở trong tuần, chốt các buổi đó trước")
        if not nets:
            raise ApiError(409, "Tuần chưa có buổi nào đã chốt")
        rate = get_fund_rate(con)
        fees = [(pid, net, fund_fee(net, rate)) for pid, net in nets.items()]
        total = sum(f for _, _, f in fees)
        if expect is not None and expect != total:
            raise ApiError(409, "Số liệu tuần vừa thay đổi, xem lại rồi chốt lại", code="stale")
        now = now_iso()
        con.execute(
            "INSERT INTO weeks(week, closed_at, rate) VALUES(?, ?, ?) "
            "ON CONFLICT(week) DO UPDATE SET closed_at = excluded.closed_at, rate = excluded.rate",
            (week, now, rate),
        )
        con.execute("DELETE FROM fund WHERE kind = 'in' AND week = ?", (week,))
        con.executemany(
            "INSERT INTO fund(kind, week, player_id, base, amount, created_at) VALUES('in', ?, ?, ?, ?, ?)",
            [(week, pid, net, fee, now) for pid, net, fee in fees if fee],
        )
    return {"state": load_state(con)}


def h_week_reopen(con, body, week):
    """Mở lại tuần để sửa: gỡ khoản quỹ đã thu của tuần. Không cho nếu quỹ đã rút tới mức sẽ âm."""
    week = as_week(week)
    with write_tx(con):
        if not week_closed(con, week):
            raise ApiError(409, "Tuần này chưa chốt")
        took = con.execute("SELECT COALESCE(SUM(amount), 0) AS t FROM fund WHERE kind = 'in' AND week = ?",
                           (week,)).fetchone()["t"]
        left = fund_balance(con) - took
        if left < 0:
            raise ApiError(409, f"Quỹ đã chi, mở lại tuần sẽ làm quỹ âm {money(-left)}. Xoá bớt lần rút trước.")
        con.execute("DELETE FROM fund WHERE kind = 'in' AND week = ?", (week,))
        con.execute("UPDATE weeks SET closed_at = NULL, reopened = 1 WHERE week = ?", (week,))
    return {"state": load_state(con)}


def h_fund_withdraw(con, body):
    amount = as_int(body.get("amount"), 1, MAX_MONEY, "Số tiền rút")
    category = body.get("category")
    if category not in FUND_CATEGORIES:
        raise ApiError(400, "Chọn loại chi: phần thưởng, vật dụng hoặc khác")
    note = body.get("note")
    note = " ".join(note.split()) if isinstance(note, str) else ""
    if len(note) < NOTE_MIN:
        raise ApiError(400, "Phải ghi lý do rút quỹ")
    if len(note) > NOTE_MAX:
        raise ApiError(400, f"Lý do tối đa {NOTE_MAX} ký tự")
    with write_tx(con):
        bal = fund_balance(con)
        if amount > bal:
            raise ApiError(409, f"Quỹ chỉ còn {money(bal)}")
        con.execute(
            "INSERT INTO fund(kind, amount, category, note, created_at) VALUES('out', ?, ?, ?, ?)",
            (amount, category, note, now_iso()),
        )
    return {"state": load_state(con)}


def h_fund_delete(con, body, fid):
    with write_tx(con):
        if not con.execute("DELETE FROM fund WHERE id = ? AND kind = 'out'", (int(fid),)).rowcount:
            raise ApiError(404, "Không tìm thấy lần rút này")
    return {"state": load_state(con)}


def as_week(week) -> str:
    """Tuần gửi lên phải là YYYY-MM-DD của một ngày thứ hai."""
    try:
        ok = isinstance(week, str) and len(week) == 10 and date.fromisoformat(week).weekday() == 0
    except ValueError:
        ok = False
    if not ok:
        raise ApiError(400, "Tuần không hợp lệ")
    return week


def h_paid(con, body, week, pid):
    """Đánh dấu / bỏ đánh dấu một người đã thanh toán xong trong tuần (tuần chốt một lần)."""
    week, pid = as_week(week), int(pid)
    paid = body.get("paid")
    if not isinstance(paid, bool):
        raise ApiError(400, "Thiếu trạng thái thanh toán")
    with write_tx(con):
        if con.execute("SELECT 1 FROM players WHERE id = ?", (pid,)).fetchone() is None:
            raise ApiError(404, "Không tìm thấy người chơi")
        if not week_closed(con, week):
            raise ApiError(409, "Chốt tuần trước khi đánh dấu thanh toán", code="week_open")
        if paid:
            con.execute("INSERT OR IGNORE INTO paid(week, player_id, paid_at) VALUES(?, ?, ?)", (week, pid, now_iso()))
        else:
            con.execute("DELETE FROM paid WHERE week = ? AND player_id = ?", (week, pid))
    return {"state": load_state(con)}


def h_transfer_create(con, body):
    """Chuyển số dư trong một tuần: người thắng (from) chuyển cho người thua (to).
    Giới hạn theo số thắng/thua còn lại do trang kiểm tra (tuần tính theo giờ trên điện thoại)."""
    week = as_week(body.get("week"))
    src = as_int(body.get("from"), 1, 2**62, "Người chuyển")
    dst = as_int(body.get("to"), 1, 2**62, "Người nhận")
    if src == dst:
        raise ApiError(400, "Người chuyển và người nhận phải khác nhau")
    amount = as_int(body.get("amount"), 1, MAX_MONEY, "Số tiền chuyển")
    with write_tx(con):
        require_week_open(con, week)
        found = con.execute("SELECT COUNT(*) FROM players WHERE id IN (?, ?)", (src, dst)).fetchone()[0]
        if found != 2:
            raise ApiError(400, "Có người chơi không tồn tại")
        con.execute(
            "INSERT INTO transfers(week, from_player, to_player, amount, created_at) VALUES(?, ?, ?, ?, ?)",
            (week, src, dst, amount, now_iso()),
        )
    return {"state": load_state(con)}


def h_transfer_delete(con, body, tid):
    with write_tx(con):
        row = con.execute("SELECT week FROM transfers WHERE id = ?", (int(tid),)).fetchone()
        if row is None:
            raise ApiError(404, "Không tìm thấy lần chuyển này")
        require_week_open(con, row["week"])
        con.execute("DELETE FROM transfers WHERE id = ?", (int(tid),))
    return {"state": load_state(con)}


def h_auth_pin(con, body):
    """PIN đã được handle_api kiểm tra (kèm giới hạn số lần sai); tới đây là đúng: cấp token."""
    return issue_token(con)


def h_auth_check(con, body):
    return {"ok": True}


def h_auth_logout(con, body):
    return {"ok": True}  # handle_api đã xoá token


# ---------------------------------------------------------------- ảnh chip mẫu (để làm model đếm chip)

SAMPLES_DIR = Path(os.environ.get("CALC_SAMPLES", Path(DB_PATH).parent / "samples"))
MAX_SAMPLES = 2000


def h_sample_upload(con, body):
    """Lưu ảnh chip mẫu (JPEG) vào SAMPLES_DIR để xem lại / huấn luyện model đếm chip."""
    data = decode_jpeg(body)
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


# ---------------------------------------------------------------- ảnh evidence lúc cashout

EVIDENCE_DIR = Path(os.environ.get("CALC_EVIDENCE", Path(DB_PATH).parent / "evidence"))
KEEP_MONTHS = 2                 # bằng khoảng xem lại được trên trang (minWeekStart trong app.js)
PURGE_EVERY = 6 * 3600          # giây
EVIDENCE_FILE_RX = re.compile(r"/api/evidence/([0-9]{8}-[0-9a-f]{32}\.jpg)$")


def decode_jpeg(body) -> bytes:
    try:
        data = base64.b64decode(body.get("image") or "", validate=True)
    except (ValueError, TypeError):
        raise ApiError(400, "Ảnh không hợp lệ")
    if not data.startswith(b"\xff\xd8"):
        raise ApiError(400, "Chỉ nhận ảnh JPEG")
    return data


def remove_evidence_files(files) -> None:
    for name in files:
        try:
            (EVIDENCE_DIR / name).unlink(missing_ok=True)
        except OSError as e:
            sys.stderr.write(f"LOI xoa anh evidence {name}: {e!r}\n")


def keep_cutoff(today: date | None = None) -> str:
    """Mốc ISO (UTC): buổi/ảnh tạo trước mốc này đã nằm ngoài khoảng xem lại được trên trang.

    Trang cho xem từ thứ hai của tuần chứa ngày cách đây KEEP_MONTHS tháng. Trừ thêm 1 ngày
    cho chênh múi giờ giữa server (UTC) và điện thoại (UTC+7): thà giữ dư một ngày còn hơn xoá sớm.
    """
    d = today or datetime.now(timezone.utc).date()
    y, m = divmod(d.year * 12 + d.month - 1 - KEEP_MONTHS, 12)
    m += 1
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
    d = date(y, m, min(d.day, last))
    monday = d - timedelta(days=d.weekday())
    return f"{monday - timedelta(days=1)}T00:00:00Z"


def purge_old() -> tuple[int, int]:
    """Xoá buổi đã chốt quá hạn (entries + evidence theo ON DELETE CASCADE), ảnh evidence quá hạn
    và file ảnh mồ côi (không còn record). Buổi chưa chốt thì giữ dù cũ. Trả về (số buổi, số ảnh)."""
    con = connect()
    try:
        with write_tx(con):
            cutoff = keep_cutoff()
            old_sessions = [r["id"] for r in con.execute(
                "SELECT id FROM sessions WHERE closed_at IS NOT NULL AND created_at < ?", (cutoff,))]
            old = [r["file"] for r in con.execute(
                "SELECT file FROM evidence WHERE created_at < ? OR session_id IN "
                "(SELECT id FROM sessions WHERE closed_at IS NOT NULL AND created_at < ?)", (cutoff, cutoff))]
            con.execute("DELETE FROM evidence WHERE created_at < ?", (cutoff,))
            con.execute("DELETE FROM sessions WHERE closed_at IS NOT NULL AND created_at < ?", (cutoff,))
            con.execute("DELETE FROM transfers WHERE week < ?", (cutoff[:10],))
            con.execute("DELETE FROM paid WHERE week < ?", (cutoff[:10],))
        known = {r["file"] for r in con.execute("SELECT file FROM evidence")}
    finally:
        con.close()
    remove_evidence_files(old)
    # File không có record (buổi bị xoá khi đang ghi, lỗi giữa chừng...): xoá nếu đã cũ hơn 1 ngày.
    orphans = []
    if EVIDENCE_DIR.is_dir():
        stale = time.time() - 86400
        for f in EVIDENCE_DIR.iterdir():
            if f.is_file() and f.name not in known:
                try:
                    if f.stat().st_mtime < stale:
                        orphans.append(f.name)
                except OSError:
                    pass
    remove_evidence_files(orphans)
    if old_sessions or old:
        FEED.bump()
    if old_sessions or old or orphans:
        print(f"Da xoa {len(old_sessions)} buoi va {len(old)} anh evidence qua han (truoc {cutoff}), "
              f"{len(orphans)} file mo coi", flush=True)
    return len(old_sessions), len(old) + len(orphans)


def purge_loop() -> None:
    while True:
        try:
            purge_old()
        except Exception as e:  # noqa: BLE001 — lần sau thử lại
            sys.stderr.write(f"LOI don du lieu cu: {e!r}\n")
        time.sleep(PURGE_EVERY)


def h_evidence_upload(con, body, sid, pid):
    """Lưu ảnh evidence lúc cashout của một người chơi trong buổi đang mở.

    Mỗi người một ảnh mỗi buổi: chụp lại thì ảnh mới thay ảnh cũ (xoá cả record lẫn file cũ).
    """
    sid, pid = int(sid), int(pid)
    data = decode_jpeg(body)
    name = f"{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(16)}.jpg"
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = EVIDENCE_DIR / f".{name}.tmp"
    tmp.write_bytes(data)
    try:
        with write_tx(con):
            require_open(get_session(con, sid))
            if con.execute("SELECT 1 FROM entries WHERE session_id = ? AND player_id = ?",
                           (sid, pid)).fetchone() is None:
                raise ApiError(404, "Người chơi không có trong buổi này")
            old = [r["file"] for r in con.execute(
                "SELECT file FROM evidence WHERE session_id = ? AND player_id = ?", (sid, pid))]
            con.execute("DELETE FROM evidence WHERE session_id = ? AND player_id = ?", (sid, pid))
            con.execute(
                "INSERT INTO evidence(session_id, player_id, file, created_at) VALUES(?, ?, ?, ?)",
                (sid, pid, name, now_iso()),
            )
            tmp.replace(EVIDENCE_DIR / name)
    finally:
        tmp.unlink(missing_ok=True)
    remove_evidence_files(old)
    return {"state": load_state(con)}


def h_evidence_delete(con, body, eid):
    with write_tx(con):
        row = con.execute("SELECT file FROM evidence WHERE id = ?", (int(eid),)).fetchone()
        if row is None:
            raise ApiError(404, "Không tìm thấy ảnh")
        con.execute("DELETE FROM evidence WHERE id = ?", (int(eid),))
    remove_evidence_files([row["file"]])
    return {"state": load_state(con)}


# Guard của từng route, kiểm ở server (không tin gì từ giao diện):
#   None   : ai cũng gọi được
#   "pin"  : body.pin phải khớp một mã PIN đang có (giới hạn số lần sai theo IP)
#   "token": header "Authorization: Bearer <token>" phải là token còn hạn
#   "token_if_reopened": như "token" nếu buổi (nhóm 1 của path) đã từng chốt rồi mở lại;
#            buổi mới đang chơi thì ai cũng nhập số / chốt được
#   "token_if_week_reopened": như "token" nếu tuần (nhóm 1 của path) đã từng chốt rồi mở lại
ROUTES = [
    ("GET",    r"/api/state",                      h_state,          None),
    ("POST",   r"/api/auth/pin",                   h_auth_pin,       "pin"),
    ("GET",    r"/api/auth",                       h_auth_check,     "token"),
    ("POST",   r"/api/auth/logout",                h_auth_logout,    "token"),
    ("PUT",    r"/api/settings",                   h_settings,       "token"),
    # Tạo tên mới cần PIN: người không có PIN chỉ chọn được tên đã có, tránh tạo tên tràn lan.
    ("POST",   r"/api/players",                    h_player_create,  "token"),
    ("PATCH",  r"/api/players/(\d+)",              h_player_update,  "token"),
    ("POST",   r"/api/sessions",                   h_session_create, None),
    ("PATCH",  r"/api/sessions/(\d+)",             h_session_update, "token"),
    ("DELETE", r"/api/sessions/(\d+)",             h_session_delete, "token"),
    # PUT ghi đè cả danh sách: chỉ còn cho app bản cũ đang mở; app mới sửa từng người.
    ("PUT",    r"/api/sessions/(\d+)/entries",     h_entries,        "token_if_reopened"),
    ("POST",   r"/api/sessions/(\d+)/entries",     h_entry_add,      "token_if_reopened"),
    ("PATCH",  r"/api/sessions/(\d+)/entries/(\d+)", h_entry_update, "token_if_reopened"),
    ("DELETE", r"/api/sessions/(\d+)/entries/(\d+)", h_entry_delete, "token_if_reopened"),
    ("POST",   r"/api/sessions/(\d+)/close",       h_session_close,  "token_if_reopened"),
    ("POST",   r"/api/sessions/(\d+)/reopen",      h_session_reopen, "token"),
    ("POST",   r"/api/samples",                    h_sample_upload,  "token"),
    ("POST",   r"/api/sessions/(\d+)/players/(\d+)/evidence", h_evidence_upload, "token_if_reopened"),
    ("DELETE", r"/api/evidence/(\d+)",              h_evidence_delete, "token"),
    ("POST",   r"/api/transfers",                  h_transfer_create, "token"),
    ("DELETE", r"/api/transfers/(\d+)",             h_transfer_delete, "token"),
    ("PUT",    r"/api/weeks/(\d{4}-\d{2}-\d{2})/paid/(\d+)", h_paid, "token"),
    # Chốt tuần như chốt buổi: lần đầu ai cũng chốt được, chốt lại sau khi mở lại thì cần token.
    ("POST",   r"/api/weeks/(\d{4}-\d{2}-\d{2})/close",  h_week_close,  "token_if_week_reopened"),
    ("POST",   r"/api/weeks/(\d{4}-\d{2}-\d{2})/reopen", h_week_reopen, "token"),
    ("POST",   r"/api/fund/withdraw",              h_fund_withdraw,  "token"),
    ("DELETE", r"/api/fund/(\d+)",                 h_fund_delete,    "token"),
]
PHOTO_ROUTES = (h_sample_upload, h_evidence_upload)  # nhận body lớn (ảnh base64)
NO_CHANGE = (h_auth_pin, h_auth_logout, h_sample_upload)  # ghi nhưng không đổi dữ liệu trên trang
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
            if method in ("GET", "HEAD") and (m := EVIDENCE_FILE_RX.match(path)):
                return self.serve_evidence(m.group(1), head_only=method == "HEAD")
            if path == "/api/events" and method == "GET":
                return self.serve_events()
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
                big = handler in PHOTO_ROUTES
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
                    elif guard == "token_if_week_reopened":
                        row = con.execute("SELECT reopened FROM weeks WHERE week = ?", (match.group(1),)).fetchone()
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
                if method != "GET" and handler not in NO_CHANGE:
                    FEED.bump(client_id(self.headers.get("X-Client-Id")))
                return self.send_json(200, result)
        raise ApiError(404, "Không có API này")

    def serve_events(self) -> None:
        """Luồng SSE: "change" khi dữ liệu đổi, comment ping định kỳ để proxy không cắt kết nối."""
        me = client_id(parse_qs(urlsplit(self.path).query).get("client", [""])[0])
        with FEED.cond:
            if FEED.streams >= MAX_STREAMS:
                raise ApiError(503, "Quá nhiều máy đang kết nối")
            FEED.streams += 1
            last = FEED.version
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            # no-transform: proxy không nén/gom luồng; X-Accel-Buffering: không đệm.
            self.send_header("Cache-Control", "no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(f"retry: 3000\nevent: hello\ndata: {last}\n\n".encode())
            self.wfile.flush()
            while True:
                with FEED.cond:
                    FEED.cond.wait_for(lambda: FEED.version != last, timeout=SSE_PING)
                    v, origins = FEED.version, FEED.origins_since(last)
                if v == last:
                    msg = ": ping\n\n"
                elif me and origins == {me}:
                    last = v  # chỉ là thay đổi của chính máy này
                    continue
                else:
                    msg, last = f"event: change\ndata: {v}\n\n", v
                self.wfile.write(msg.encode())
                self.wfile.flush()
        except OSError:
            pass  # máy kia đóng trang / mất mạng
        finally:
            with FEED.cond:
                FEED.streams -= 1

    def serve_evidence(self, name: str, head_only: bool) -> None:
        # Tên file ngẫu nhiên 128 bit, chỉ có trong /api/state: ai xem được buổi thì xem được ảnh.
        target = EVIDENCE_DIR / name
        if not target.is_file():
            return self.send(404, b"Not found\n", "text/plain; charset=utf-8")
        # Tên file không bao giờ đổi nội dung: cache lâu, nhưng chỉ ở máy người xem (private).
        self.send(200, target.read_bytes(), "image/jpeg",
                  {"Cache-Control": "private, max-age=604800, immutable"}, head_only=head_only)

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
    if len(sys.argv) > 1 and sys.argv[1] in ("set-pin", "add-pin"):
        init_db()
        con = connect()
        try:
            pin = sys.stdin.read().strip()
            if sys.argv[1] == "set-pin":
                store_pin(con, pin)
                done = "Đã đặt mã PIN"
            else:
                done = "Đã thêm mã PIN" if add_pin(con, pin) else "Mã PIN này đã có sẵn"
        except ValueError as e:
            sys.exit(str(e))
        finally:
            con.close()
        print(done, file=sys.stderr)
        return
    if not (STATIC_DIR / "index.html").is_file():
        sys.exit(f"Không thấy {STATIC_DIR / 'index.html'}")
    init_db()
    threading.Thread(target=purge_loop, name="purge-old", daemon=True).start()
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
