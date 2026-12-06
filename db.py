import base64
import json
import os
import queue
import re
import sqlite3
import ssl
import struct
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

import infra

_LOG = infra.get_logger("kalikadevi.db")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("KALIKADEVI_DB_PATH", str(BASE_DIR / "kalikadevi.db")))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")

_PG_POOL: queue.LifoQueue = queue.LifoQueue(maxsize=6)
_PG_CONN_MAX_AGE = 180.0

_CACHE: dict = {
    "rates": None,
    "rates_ts": 0.0,
    "products": None,
    "products_ts": 0.0,
    "settings": None,
    "settings_ts": 0.0,
}
CACHE_TTL = 60.0
_INIT_LOCK = threading.Lock()
_DB_READY = False


def invalidate_cache() -> None:
    _CACHE["rates"] = None
    _CACHE["rates_ts"] = 0.0
    _CACHE["products"] = None
    _CACHE["products_ts"] = 0.0
    _CACHE["settings"] = None
    _CACHE["settings_ts"] = 0.0


class RowDict(dict):
    """Dictionary row that also supports positional indexing like sqlite3.Row."""

    def __init__(self, cols, vals):
        super().__init__(zip(cols, vals))
        self._vals = list(vals)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)


class PgCursorWrapper:
    def __init__(self, cur, conn_wrapper=None):
        self._cur = cur
        self._wrapper = conn_wrapper

    def execute(self, sql: str, params=()):
        pg_sql = sql.replace("?", "%s")
        try:
            self._cur.execute(pg_sql, tuple(params) if params else ())
        except Exception as exc:
            if self._wrapper is not None and isinstance(exc, OSError):
                self._wrapper._broken = True
            raise
        return self

    def executemany(self, sql: str, seq):
        pg_sql = sql.replace("?", "%s")
        try:
            self._cur.executemany(pg_sql, [tuple(p) for p in seq])
        except Exception as exc:
            if self._wrapper is not None and isinstance(exc, OSError):
                self._wrapper._broken = True
            raise
        return self

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in self._cur.description]
        return RowDict(cols, row)

    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows:
            return []
        cols = [d[0] for d in self._cur.description]
        return [RowDict(cols, r) for r in rows]


class PgConnWrapper:
    def __init__(self, conn, created_at: float | None = None, pooled: bool = True):
        self._conn = conn
        self._created_at = created_at if created_at is not None else time.monotonic()
        self._pooled = pooled
        self._closed = False
        self._broken = False

    def cursor(self):
        return PgCursorWrapper(self._conn.cursor(), conn_wrapper=self)

    def execute(self, sql: str, params=()):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executemany(self, sql: str, seq):
        cur = self.cursor()
        cur.executemany(sql, seq)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._closed:
            return
        self._closed = True
        if not self._pooled or self._broken or (time.monotonic() - self._created_at) > _PG_CONN_MAX_AGE:
            try:
                self._conn.close()
            except Exception:
                pass
            return
        try:
            self._conn.rollback()
            _PG_POOL.put_nowait((self._conn, self._created_at))
        except Exception:
            try:
                self._conn.close()
            except Exception:
                pass


def _open_raw_pg_conn():
    import pg8000.dbapi

    u = urllib.parse.urlparse(DATABASE_URL)
    qs = urllib.parse.parse_qs(u.query)
    use_ssl = qs.get("sslmode", [""])[0] in ("require", "verify-ca", "verify-full") or u.hostname not in ("localhost", "127.0.0.1")
    ssl_ctx = ssl.create_default_context() if use_ssl else None
    return pg8000.dbapi.connect(
        user=urllib.parse.unquote(u.username or ""),
        password=urllib.parse.unquote(u.password or ""),
        host=u.hostname or "localhost",
        port=u.port or 5432,
        database=u.path.lstrip("/"),
        ssl_context=ssl_ctx,
        timeout=10,
    )


def get_conn():
    if IS_POSTGRES:
        while True:
            try:
                raw_conn, created_at = _PG_POOL.get_nowait()
            except queue.Empty:
                break
            if (time.monotonic() - created_at) > _PG_CONN_MAX_AGE:
                try:
                    raw_conn.close()
                except Exception:
                    pass
                continue
            try:
                c = raw_conn.cursor()
                c.execute("SELECT 1")
                c.fetchone()
                raw_conn.rollback()
                return PgConnWrapper(raw_conn, created_at=created_at, pooled=True)
            except Exception:
                try:
                    raw_conn.close()
                except Exception:
                    pass
        return PgConnWrapper(_open_raw_pg_conn(), pooled=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db() -> None:
    global _DB_READY
    with _INIT_LOCK:
        if _DB_READY:
            return
        _init_db_locked()
        _DB_READY = True


_DEDICATED_PRODUCT_IMAGE_UPDATES = [
    ("traditional-gold-nose-pin", "/static/images/ornament-chains.jpg", "/static/images/ornament-nosepin.jpg"),
    ("pure-silver-payal-anklets", "/static/images/ornament-silver.jpg", "/static/images/ornament-payal.jpg"),
    ("silver-pooja-diya-kalash", "/static/images/ornament-silver.jpg", "/static/images/ornament-pooja.jpg"),
    ("kids-gold-kada-bracelet", "/static/images/ornament-bangles.jpg", "/static/images/ornament-kids.jpg"),
    ("pure-24k-gold-coin-custom", "/static/images/ornament-necklace.jpg", "/static/images/ornament-coin.jpg"),
    ("kasina-sara-heritage-necklace", "/static/images/ornament-necklace.jpg", "/static/images/ornament-kasinasara.jpg"),
]


def _sync_dedicated_product_images(conn, cur) -> None:
    """Replace legacy shared starter images on seeded products with dedicated photos."""
    cur.execute(
        """
        SELECT COUNT(*) FROM products WHERE
            (slug = 'traditional-gold-nose-pin' AND image_url = '/static/images/ornament-chains.jpg') OR
            (slug = 'pure-silver-payal-anklets' AND image_url = '/static/images/ornament-silver.jpg') OR
            (slug = 'silver-pooja-diya-kalash' AND image_url = '/static/images/ornament-silver.jpg') OR
            (slug = 'kids-gold-kada-bracelet' AND image_url = '/static/images/ornament-bangles.jpg') OR
            (slug = 'pure-24k-gold-coin-custom' AND image_url = '/static/images/ornament-necklace.jpg') OR
            (slug = 'kasina-sara-heritage-necklace' AND image_url = '/static/images/ornament-necklace.jpg')
        """
    )
    if cur.fetchone()[0] > 0:
        for slug, old_url, new_url in _DEDICATED_PRODUCT_IMAGE_UPDATES:
            cur.execute(
                "UPDATE products SET image_url = ? WHERE slug = ? AND image_url = ?",
                (new_url, slug, old_url),
            )
        conn.commit()
        invalidate_cache()


_INDEX_STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS idx_orders_phone ON orders (phone)",
    "CREATE INDEX IF NOT EXISTS idx_orders_created_at ON orders (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_custom_repairs_phone ON custom_repairs (phone)",
    "CREATE INDEX IF NOT EXISTS idx_password_resets_user_id ON password_resets (user_id)",
    "CREATE INDEX IF NOT EXISTS idx_email_otps_email ON email_otps (email)",
    "CREATE INDEX IF NOT EXISTS idx_email_logs_created_at ON email_logs (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_whatsapp_logs_created_at ON whatsapp_logs (created_at)",
]

ALLOWED_STOCK_STATUSES = {"in_stock", "made_to_order", "out_of_stock", "sample_design"}
ALLOWED_USER_ROLES = {"buyer", "staff", "manager", "owner"}
ADMIN_ROLES = {"staff", "manager", "owner"}
ALLOWED_ORDER_STATUSES = ("pending", "confirmed", "crafting", "ready", "completed", "cancelled")
ALLOWED_TRANSITIONS = {
    "pending": {"confirmed", "crafting", "ready", "completed", "cancelled"},
    "confirmed": {"crafting", "ready", "completed", "cancelled"},
    "crafting": {"ready", "completed", "cancelled"},
    "ready": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def _ensure_sprint2_schema(conn, cur) -> None:
    """Create Sprint 2 history/audit tables and role/internal-note columns once."""
    cur.execute("SELECT value FROM settings WHERE key = 'schema_sprint2_v1'")
    row = cur.fetchone()
    if row and row[0] == "1":
        return

    id_col = "SERIAL PRIMARY KEY" if IS_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS rate_history (
            id {id_col},
            old_24k REAL NOT NULL,
            old_22k REAL NOT NULL,
            old_18k REAL NOT NULL,
            old_silver REAL NOT NULL,
            new_24k REAL NOT NULL,
            new_22k REAL NOT NULL,
            new_18k REAL NOT NULL,
            new_silver REAL NOT NULL,
            source TEXT NOT NULL DEFAULT '',
            is_manual_override INTEGER NOT NULL DEFAULT 0,
            actor TEXT NOT NULL DEFAULT 'system',
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS order_status_history (
            id {id_col},
            record_type TEXT NOT NULL,
            record_id INTEGER NOT NULL,
            record_code TEXT NOT NULL,
            from_status TEXT NOT NULL DEFAULT '',
            to_status TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT 'owner',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id {id_col},
            actor TEXT NOT NULL DEFAULT 'owner',
            role TEXT NOT NULL DEFAULT 'owner',
            action TEXT NOT NULL,
            target TEXT NOT NULL DEFAULT '',
            meta_json TEXT NOT NULL DEFAULT '{{}}',
            ip_address TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_rate_history_created_at ON rate_history (created_at)",
        "CREATE INDEX IF NOT EXISTS idx_status_history_record ON order_status_history (record_type, record_id)",
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs (created_at)",
    ]
    for stmt in statements:
        cur.execute(stmt)

    col_migrations = [
        ("orders", [("internal_notes", "TEXT NOT NULL DEFAULT ''")]),
        (
            "custom_repairs",
            [
                ("internal_notes", "TEXT NOT NULL DEFAULT ''"),
                ("updated_at", "TEXT NOT NULL DEFAULT ''"),
            ],
        ),
        (
            "users",
            [
                ("role", "TEXT NOT NULL DEFAULT 'buyer'"),
                ("totp_secret", "TEXT NOT NULL DEFAULT ''"),
                ("totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
            ],
        ),
    ]
    for table, cols in col_migrations:
        if IS_POSTGRES:
            for col_name, col_def in cols:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
        else:
            existing = {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
            for col_name, col_def in cols:
                if col_name not in existing:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    cur.execute("SELECT COUNT(*) FROM settings WHERE key = 'schema_sprint2_v1'")
    if cur.fetchone()[0]:
        cur.execute("UPDATE settings SET value = '1' WHERE key = 'schema_sprint2_v1'")
    else:
        cur.execute("INSERT INTO settings (key, value) VALUES ('schema_sprint2_v1', '1')")
    conn.commit()


ALLOWED_QUOTE_STATUSES = {"requested", "quoted", "approved", "declined"}


def _ensure_sprint3_schema(conn, cur) -> None:
    """Create Sprint 3 uploads, quotations, and wishlist tables once."""
    cur.execute("SELECT value FROM settings WHERE key = 'schema_sprint3_v1'")
    row = cur.fetchone()
    if row and row[0] == "1":
        return

    id_col = "SERIAL PRIMARY KEY" if IS_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS uploads (
            id {id_col},
            public_id TEXT UNIQUE NOT NULL,
            purpose TEXT NOT NULL DEFAULT 'reference',
            owner_user_id INTEGER,
            mime_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            data_b64 TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS quotations (
            id {id_col},
            quote_code TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            customer_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            metal TEXT NOT NULL,
            weight_grams REAL NOT NULL,
            wastage_pct REAL NOT NULL DEFAULT 0,
            making_mode TEXT NOT NULL DEFAULT 'per_gram',
            making_value REAL NOT NULL DEFAULT 0,
            include_gst INTEGER NOT NULL DEFAULT 1,
            estimated_metal_value REAL NOT NULL,
            estimated_wastage REAL NOT NULL DEFAULT 0,
            estimated_making REAL NOT NULL,
            estimated_gst REAL NOT NULL DEFAULT 0,
            estimated_total REAL NOT NULL,
            rate_snapshot_22k REAL NOT NULL,
            rate_snapshot_silver REAL NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            reference_upload_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'requested',
            shop_quoted_total REAL,
            shop_note TEXT NOT NULL DEFAULT '',
            quoted_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS wishlist (
            id {id_col},
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, product_id)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_uploads_public_id ON uploads (public_id)",
        "CREATE INDEX IF NOT EXISTS idx_quotations_user_id ON quotations (user_id)",
        "CREATE INDEX IF NOT EXISTS idx_wishlist_user_id ON wishlist (user_id)",
    ]
    for stmt in statements:
        cur.execute(stmt)

    if IS_POSTGRES:
        cur.execute("ALTER TABLE custom_repairs ADD COLUMN IF NOT EXISTS reference_upload_id TEXT NOT NULL DEFAULT ''")
    else:
        existing_cr = {r[1] for r in cur.execute("PRAGMA table_info(custom_repairs)").fetchall()}
        if "reference_upload_id" not in existing_cr:
            cur.execute("ALTER TABLE custom_repairs ADD COLUMN reference_upload_id TEXT NOT NULL DEFAULT ''")

    cur.execute("SELECT COUNT(*) FROM settings WHERE key = 'schema_sprint3_v1'")
    if cur.fetchone()[0]:
        cur.execute("UPDATE settings SET value = '1' WHERE key = 'schema_sprint3_v1'")
    else:
        cur.execute("INSERT INTO settings (key, value) VALUES ('schema_sprint3_v1', '1')")
    conn.commit()


def _ensure_product_columns(conn, cur) -> None:
    """Safely migrate existing SQLite / PostgreSQL databases with Sprint 1 product fields."""
    cur.execute("SELECT value FROM settings WHERE key = 'schema_product_cols_v1'")
    row = cur.fetchone()
    if row and row[0] == "1":
        return

    new_cols = [
        ("stock_status", "TEXT NOT NULL DEFAULT 'in_stock'"),
        ("net_weight_grams", "REAL"),
        ("huid_code", "TEXT NOT NULL DEFAULT ''"),
        ("is_archived", "INTEGER NOT NULL DEFAULT 0"),
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
    ]
    if IS_POSTGRES:
        for col_name, col_def in new_cols:
            cur.execute(f"ALTER TABLE products ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
    else:
        existing_cols = {r[1] for r in cur.execute("PRAGMA table_info(products)").fetchall()}
        for col_name, col_def in new_cols:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE products ADD COLUMN {col_name} {col_def}")

    cur.execute("UPDATE products SET stock_status = 'out_of_stock' WHERE in_stock = 0 AND stock_status = 'in_stock'")
    cur.execute("SELECT COUNT(*) FROM settings WHERE key = 'schema_product_cols_v1'")
    if cur.fetchone()[0]:
        cur.execute("UPDATE settings SET value = '1' WHERE key = 'schema_product_cols_v1'")
    else:
        cur.execute("INSERT INTO settings (key, value) VALUES ('schema_product_cols_v1', '1')")
    conn.commit()
    invalidate_cache()


def _ensure_indexes(conn, cur) -> None:
    """Create secondary query indexes once on existing databases without repeating DDL."""
    cur.execute("SELECT value FROM settings WHERE key = 'schema_indexes_v1'")
    row = cur.fetchone()
    if row and row[0] == "1":
        return
    for idx_sql in _INDEX_STATEMENTS:
        cur.execute(idx_sql)
    cur.execute("SELECT COUNT(*) FROM settings WHERE key = 'schema_indexes_v1'")
    if cur.fetchone()[0]:
        cur.execute("UPDATE settings SET value = '1' WHERE key = 'schema_indexes_v1'")
    else:
        cur.execute("INSERT INTO settings (key, value) VALUES ('schema_indexes_v1', '1')")
    conn.commit()


def _init_db_locked() -> None:
    conn = get_conn()
    cur = conn.cursor()

    # Fast path: if tables and seed already exist (e.g. Neon restart), skip DDL
    try:
        cur.execute("SELECT COUNT(*) FROM rates WHERE id = 1")
        r_cnt = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM products")
        p_cnt = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM users")
        cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM password_resets")
        cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM email_otps")
        cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM email_logs")
        cur.fetchone()
        if r_cnt > 0 and p_cnt > 0:
            _sync_dedicated_product_images(conn, cur)
            _ensure_indexes(conn, cur)
            _ensure_product_columns(conn, cur)
            _ensure_sprint2_schema(conn, cur)
            _ensure_sprint3_schema(conn, cur)
            conn.close()
            return
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        conn = get_conn()
        cur = conn.cursor()

    id_col = "SERIAL PRIMARY KEY" if IS_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"

    statements = [
        """
        CREATE TABLE IF NOT EXISTS rates (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            gold_24k_10g REAL NOT NULL,
            gold_22k_10g REAL NOT NULL,
            gold_18k_10g REAL NOT NULL,
            silver_1kg REAL NOT NULL,
            source TEXT NOT NULL,
            is_manual_override INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS products (
            id {id_col},
            slug TEXT UNIQUE NOT NULL,
            category TEXT NOT NULL,
            metal TEXT NOT NULL,
            name_en TEXT NOT NULL,
            name_kn TEXT NOT NULL,
            desc_en TEXT NOT NULL,
            desc_kn TEXT NOT NULL,
            weight_grams REAL NOT NULL,
            making_charge REAL NOT NULL,
            image_url TEXT NOT NULL,
            in_stock INTEGER NOT NULL DEFAULT 1,
            featured INTEGER NOT NULL DEFAULT 0,
            stock_status TEXT NOT NULL DEFAULT 'in_stock',
            net_weight_grams REAL,
            huid_code TEXT NOT NULL DEFAULT '',
            is_archived INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS orders (
            id {id_col},
            order_code TEXT UNIQUE NOT NULL,
            customer_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            village_address TEXT NOT NULL,
            payment_mode TEXT NOT NULL,
            delivery_mode TEXT NOT NULL,
            advance_amount REAL NOT NULL DEFAULT 0,
            advance_ref TEXT NOT NULL DEFAULT '',
            items_json TEXT NOT NULL,
            estimated_total REAL NOT NULL,
            gold_22k_rate_snapshot REAL NOT NULL,
            silver_1g_rate_snapshot REAL NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS custom_repairs (
            id {id_col},
            request_code TEXT UNIQUE NOT NULL,
            request_type TEXT NOT NULL,
            customer_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            village_address TEXT NOT NULL,
            ornament_type TEXT NOT NULL,
            metal TEXT NOT NULL,
            approx_weight TEXT NOT NULL DEFAULT '',
            payment_mode TEXT NOT NULL DEFAULT 'pay_at_shop',
            description TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS whatsapp_logs (
            id {id_col},
            ref_code TEXT NOT NULL,
            recipient_role TEXT NOT NULL,
            phone TEXT NOT NULL,
            mode TEXT NOT NULL,
            status TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS wa_sessions (
            phone TEXT PRIMARY KEY,
            lang TEXT NOT NULL DEFAULT 'en',
            step TEXT NOT NULL DEFAULT 'menu',
            data_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {id_col},
            full_name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE,
            village_address TEXT NOT NULL DEFAULT '',
            password_hash TEXT NOT NULL,
            email_verified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS password_resets (
            id {id_col},
            user_id INTEGER NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS email_otps (
            id {id_col},
            email TEXT NOT NULL,
            otp_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS email_logs (
            id {id_col},
            kind TEXT NOT NULL,
            to_email TEXT NOT NULL,
            provider TEXT NOT NULL,
            status TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
    ]
    for stmt in statements:
        cur.execute(stmt)
    _ensure_indexes(conn, cur)
    _ensure_product_columns(conn, cur)
    _ensure_sprint2_schema(conn, cur)
    _ensure_sprint3_schema(conn, cur)

    # Seed initial rates if missing
    cur.execute("SELECT COUNT(*) FROM rates WHERE id = 1")
    if cur.fetchone()[0] == 0:
        cur.execute(
            """
            INSERT INTO rates (id, gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, source, is_manual_override, updated_at)
            VALUES (1, 128240, 117550, 96180, 175000, 'Karnataka Live Bullion (Excl. 3% GST)', 0, ?)
            """,
            (now_str(),),
        )

    # Seed all ornament categories if products table is empty
    cur.execute("SELECT COUNT(*) FROM products")
    if cur.fetchone()[0] == 0:
        seed_products = [
            (
                "traditional-karnataka-mangalsutra",
                "mangalsutra",
                "22K Gold",
                "Traditional Karnataka Mangalsutra",
                "ಸಾಂಪ್ರದಾಯಿಕ ಕರ್ನಾಟಕ ಮಾಂಗಲ್ಯಸೂತ್ರ",
                "Handcrafted 22K gold vati/tali mangalsutra with authentic black beads and custom length.",
                "ಕೈಯಿಂದ ತಯಾರಿಸಿದ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ತಾಳಿ/ವಾಟಿ ಮಾಂಗಲ್ಯಸೂತ್ರ, ಕರಿಮಣಿ ಮತ್ತು ನಿಮ್ಮ ಅಳತೆಗೆ ತಕ್ಕಂತೆ.",
                18.5,
                6500,
                "/static/images/ornament-mangalsutra.jpg",
                1,
                1,
            ),
            (
                "bridal-lakshmi-temple-necklace",
                "necklace",
                "22K Gold",
                "Bridal Temple Lakshmi Haar",
                "ಮದುವೆ ದೇವಾಲಯ ಲಕ್ಷ್ಮಿ ಹಾರ",
                "Classic South Indian 22K bridal gold necklace crafted for weddings and auspicious occasions.",
                "ಮದುವೆ ಮತ್ತು ಶುಭ ಸಮಾರಂಭಗಳಿಗೆ ಸೂಕ್ತವಾದ ಶುದ್ಧ 22 ಕ್ಯಾರೆಟ್ ದಕ್ಷಿಣ ಭಾರತೀಯ ಲಕ್ಷ್ಮಿ ಹಾರ.",
                32.0,
                11200,
                "/static/images/ornament-necklace.jpg",
                1,
                1,
            ),
            (
                "carved-gold-bangles-pair",
                "bangles",
                "22K Gold",
                "Hand-Carved Gold Bangles (Pair)",
                "ಕೈಕೆತ್ತನೆಯ ಚಿನ್ನದ ಬಳೆಗಳು (ಜೋಡಿ)",
                "Durable daily & festive wear 22K pure gold bangles with fine traditional motif carving.",
                "ದೈನಂದಿನ ಮತ್ತು ಹಬ್ಬದ ಬಳಕೆಗೆ ಗಟ್ಟಿಯಾದ 22 ಕ್ಯಾರೆಟ್ ಶುದ್ಧ ಚಿನ್ನದ ಕೆತ್ತನೆಯ ಬಳೆಗಳು.",
                24.0,
                8400,
                "/static/images/ornament-bangles.jpg",
                1,
                1,
            ),
            (
                "temple-gold-jhumka-earrings",
                "earrings",
                "22K Gold",
                "Traditional Gold Jhumka Earrings",
                "ಸಾಂಪ್ರದಾಯಿಕ ಚಿನ್ನದ ಜುಮುಕಿ ಓಲೆಗಳು",
                "Detailed 22K gold bell jhumkas with fine granulation and secure screw-back lock.",
                "ಸೂಕ್ಷ್ಮ ಕುಸುರಿ ಕೆಲಸದ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ಜುಮುಕಿ ಓಲೆಗಳು ಮತ್ತು ಭದ್ರವಾದ ಸ್ಕ್ರೂ ಲಾಕ್.",
                10.5,
                4200,
                "/static/images/ornament-earrings.jpg",
                1,
                1,
            ),
            (
                "royal-signet-bridal-gold-ring",
                "rings",
                "22K Gold",
                "Classic Gold Ring (Men & Women)",
                "ಶುದ್ಧ ಚಿನ್ನದ ಉಂಗುರ (ಪುರುಷರು ಮತ್ತು ಮಹಿಳೆಯರು)",
                "Custom-sized 22K gold ring crafted to order in traditional floral or smooth signet style.",
                "ನಿಮ್ಮ ಬೆರಳಿನ ಅಳತೆಗೆ ತಕ್ಕಂತೆ ಮಾಡಿಕೊಡುವ 22 ಕ್ಯಾರೆಟ್ ಶುದ್ಧ ಚಿನ್ನದ ಉಂಗುರ.",
                6.0,
                2400,
                "/static/images/ornament-rings.jpg",
                1,
                1,
            ),
            (
                "braided-gold-chain",
                "chains",
                "22K Gold",
                "Braided 22K Gold Chain",
                "ಹೆಣೆದ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ಸರ",
                "Strong everyday-wear handmade gold chain available in 18, 20, and 22-inch lengths.",
                "ಪ್ರತಿದಿನ ಧರಿಸಲು ಗಟ್ಟಿಯಾದ ಕೈಯಿಂದ ಹೆಣೆದ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ಸರ (18, 20, 22 ಇಂಚು).",
                16.0,
                5600,
                "/static/images/ornament-chains.jpg",
                1,
                1,
            ),
            (
                "traditional-gold-nose-pin",
                "nosepin",
                "22K Gold",
                "Traditional Gold Nose Pin (Mukhuti / Nath)",
                "ಸಾಂಪ್ರದಾಯಿಕ ಚಿನ್ನದ ಮೂಗುತಿ / ನತ್ತು",
                "Delicate Karnataka-style 22K gold nose pin and bridal nath crafted with precision.",
                "ಕರ್ನಾಟಕ ಶೈಲಿಯ ಸೂಕ್ಷ್ಮ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ಮೂಗುತಿ ಮತ್ತು ಮದುವೆ ನತ್ತು.",
                1.8,
                950,
                "/static/images/ornament-nosepin.jpg",
                1,
                0,
            ),
            (
                "pure-silver-payal-anklets",
                "payal",
                "925 Silver",
                "Pure Silver Payal / Anklets (Pair)",
                "ಶುದ್ಧ ಬೆಳ್ಳಿಯ ಕಾಲ್ಗೆಜ್ಜೆ (ಜೋಡಿ)",
                "Traditional handmade pure silver anklets with soft musical ghungroo bells.",
                "ಸಾಂಪ್ರದಾಯಿಕ ಶುದ್ಧ ಬೆಳ್ಳಿಯ ಕಾಲ್ಗೆಜ್ಜೆ (ಪಾಯಲ್), ಮೃದುವಾದ ಗೆಜ್ಜೆ ಶಬ್ದದೊಂದಿಗೆ.",
                45.0,
                1200,
                "/static/images/ornament-payal.jpg",
                1,
                1,
            ),
            (
                "silver-pooja-diya-kalash",
                "pooja",
                "925 Silver",
                "Silver Pooja Diya & Kalash Set",
                "ಬೆಳ್ಳಿಯ ಪೂಜಾ ದೀಪ ಮತ್ತು ಕಳಸ ಸೆಟ್",
                "Pure silver pooja lamp, kalash, and kumkum bharani ideal for home pooja and gifting.",
                "ಮನೆ ಪೂಜೆ ಮತ್ತು ಉಡುಗೊರೆಗೆ ಶುದ್ಧ ಬೆಳ್ಳಿಯ ದೀಪ, ಕಳಸ ಮತ್ತು ಕುಂಕುಮ ಭರಣಿ.",
                65.0,
                1800,
                "/static/images/ornament-pooja.jpg",
                1,
                0,
            ),
            (
                "kids-gold-kada-bracelet",
                "kids",
                "22K Gold",
                "Kids Gold Kada & Naming Ceremony Set",
                "ಮಕ್ಕಳ ಚಿನ್ನದ ಕಡಗ ಮತ್ತು ನಾಮಕರಣ ಸೆಟ್",
                "Smooth-edged baby-safe 22K gold kada / bracelet crafted for naming ceremonies.",
                "ಮಕ್ಕಳ ನಾಮಕರಣಕ್ಕೆ ಮೃದುವಾದ ಅಂಚಿನ 22 ಕ್ಯಾರೆಟ್ ಚಿನ್ನದ ಕಡಗ / ಬಳೆ.",
                5.5,
                2200,
                "/static/images/ornament-kids.jpg",
                1,
                0,
            ),
            (
                "pure-24k-gold-coin-custom",
                "custom",
                "24K Gold",
                "24K Pure Gold Coin / Custom Blessing Bar",
                "24 ಕ್ಯಾರೆಟ್ ಶುದ್ಧ ಚಿನ್ನದ ನಾಣ್ಯ / ಕಸ್ಟಮ್ ಆಭರಣ",
                "999 pure 24K Lakshmi gold coin or custom-made ornament built to your exact design.",
                "999 ಶುದ್ಧ 24 ಕ್ಯಾರೆಟ್ ಲಕ್ಷ್ಮಿ ಚಿನ್ನದ ನಾಣ್ಯ ಅಥವಾ ನಿಮ್ಮಿಷ್ಟದ ಕಸ್ಟಮ್ ವಿನ್ಯಾಸ.",
                10.0,
                1500,
                "/static/images/ornament-coin.jpg",
                1,
                0,
            ),
            (
                "kasina-sara-heritage-necklace",
                "necklace",
                "22K Gold",
                "Kasina Sara (Coin Necklace)",
                "ಕಾಸಿನ ಸರ (ನಾಣ್ಯದ ಹಾರ)",
                "Traditional North Karnataka Kasina Sara crafted by Umesh Pattar with authentic coin motifs.",
                "ಉತ್ತರ ಕರ್ನಾಟಕದ ಪ್ರಸಿದ್ಧ ಸಾಂಪ್ರದಾಯಿಕ ಕಾಸಿನ ಸರ — ಉಮೇಶ್ ಪತ್ತಾರ್ ಅವರ ಕೈಚಳಕ.",
                28.0,
                9800,
                "/static/images/ornament-kasinasara.jpg",
                1,
                0,
            ),
        ]
        cur.executemany(
            """
            INSERT INTO products (
                slug, category, metal, name_en, name_kn, desc_en, desc_kn,
                weight_grams, making_charge, image_url, in_stock, featured, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now_str()) for row in seed_products],
        )
    else:
        _sync_dedicated_product_images(conn, cur)

    conn.commit()
    conn.close()


def calculate_item_price(product: dict, rates: dict) -> dict:
    """Calculate gold/silver price estimate using exact Decimal arithmetic (no float drift)."""
    metal = str(product["metal"])
    weight_d = Decimal(str(product["weight_grams"]))
    making_d = Decimal(str(product["making_charge"]))

    if "24K" in metal:
        rate_per_gram = Decimal(str(rates["gold_24k_10g"])) / Decimal("10")
    elif "18K" in metal:
        rate_per_gram = Decimal(str(rates["gold_18k_10g"])) / Decimal("10")
    elif "Silver" in metal:
        rate_per_gram = Decimal(str(rates["silver_1kg"])) / Decimal("1000")
    else:
        rate_per_gram = Decimal(str(rates["gold_22k_10g"])) / Decimal("10")

    metal_value_d = (weight_d * rate_per_gram).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    making_round_d = making_d.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    estimated_total = int(metal_value_d + making_round_d)
    return {
        "rate_per_gram": float(rate_per_gram.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "metal_value": int(metal_value_d),
        "making_charge": int(making_round_d),
        "estimated_total": estimated_total,
    }


def get_rates() -> dict:
    init_db()
    now = time.monotonic()
    if _CACHE["rates"] is not None and (now - _CACHE["rates_ts"]) < CACHE_TTL:
        return dict(_CACHE["rates"])
    conn = get_conn()
    row = conn.execute("SELECT * FROM rates WHERE id = 1").fetchone()
    conn.close()
    res = dict(row)
    _CACHE["rates"] = res
    _CACHE["rates_ts"] = now
    return dict(res)


def update_rates(
    gold_24k_10g: float,
    gold_22k_10g: float,
    gold_18k_10g: float,
    silver_1kg: float,
    source: str,
    is_manual_override: int = 1,
    actor: str = "system",
    reason: str = "",
) -> dict:
    init_db()
    conn = get_conn()
    ts = now_str()
    try:
        prev = conn.execute("SELECT * FROM rates WHERE id = 1").fetchone()
        conn.execute(
            """
            UPDATE rates
            SET gold_24k_10g = ?, gold_22k_10g = ?, gold_18k_10g = ?, silver_1kg = ?,
                source = ?, is_manual_override = ?, updated_at = ?
            WHERE id = 1
            """,
            (gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, source, is_manual_override, ts),
        )
        changed = (
            not prev
            or float(prev["gold_24k_10g"]) != float(gold_24k_10g)
            or float(prev["gold_22k_10g"]) != float(gold_22k_10g)
            or float(prev["gold_18k_10g"]) != float(gold_18k_10g)
            or float(prev["silver_1kg"]) != float(silver_1kg)
        )
        if is_manual_override or changed:
            conn.execute(
                """
                INSERT INTO rate_history (
                    old_24k, old_22k, old_18k, old_silver,
                    new_24k, new_22k, new_18k, new_silver,
                    source, is_manual_override, actor, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    float(prev["gold_24k_10g"]) if prev else float(gold_24k_10g),
                    float(prev["gold_22k_10g"]) if prev else float(gold_22k_10g),
                    float(prev["gold_18k_10g"]) if prev else float(gold_18k_10g),
                    float(prev["silver_1kg"]) if prev else float(silver_1kg),
                    float(gold_24k_10g),
                    float(gold_22k_10g),
                    float(gold_18k_10g),
                    float(silver_1kg),
                    (source or "")[:120],
                    int(bool(is_manual_override)),
                    (actor or "system")[:80],
                    (reason or "")[:240],
                    ts,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    invalidate_cache()
    return get_rates()


def list_rate_history(limit: int = 30) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM rate_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        ]
    finally:
        conn.close()


def list_products(
    category: str | None = None,
    metal: str | None = None,
    query: str | None = None,
    rates: dict | None = None,
    stock_status: str | None = None,
    sort: str = "featured",
    include_archived: bool = False,
) -> list[dict]:
    rates = rates or get_rates()
    now = time.monotonic()
    is_default_list = (
        (not category or category == "all")
        and (not metal or metal == "all")
        and not query
        and (not stock_status or stock_status == "all")
        and sort == "featured"
        and not include_archived
    )
    if is_default_list and _CACHE["products"] is not None and (now - _CACHE["products_ts"]) < CACHE_TTL:
        cached = [dict(r) for r in _CACHE["products"]]
        for r in cached:
            r.update(calculate_item_price(r, rates))
        return cached

    conn = get_conn()
    try:
        sql = "SELECT * FROM products WHERE 1=1"
        params: list = []
        if not include_archived:
            sql += " AND COALESCE(is_archived, 0) = 0"
        if category and category != "all":
            sql += " AND category = ?"
            params.append(category)
        if metal and metal != "all":
            sql += " AND LOWER(metal) LIKE LOWER(?)"
            params.append(f"%{metal}%")
        if stock_status and stock_status != "all":
            sql += " AND stock_status = ?"
            params.append(stock_status)
        if query:
            sql += " AND (LOWER(name_en) LIKE LOWER(?) OR LOWER(name_kn) LIKE LOWER(?) OR LOWER(desc_en) LIKE LOWER(?) OR LOWER(desc_kn) LIKE LOWER(?) OR LOWER(category) LIKE LOWER(?))"
            q = f"%{query}%"
            params.extend([q, q, q, q, q])
        if sort == "newest":
            sql += " ORDER BY id DESC"
        else:
            sql += " ORDER BY featured DESC, id ASC"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()

    if is_default_list:
        _CACHE["products"] = [dict(r) for r in rows]
        _CACHE["products_ts"] = now

    for r in rows:
        if not r.get("stock_status"):
            r["stock_status"] = "in_stock" if r.get("in_stock", 1) else "out_of_stock"
        r.update(calculate_item_price(r, rates))
    if sort == "price_asc":
        rows.sort(key=lambda item: item["estimated_total"])
    elif sort == "price_desc":
        rows.sort(key=lambda item: item["estimated_total"], reverse=True)
    return rows


def get_product_by_slug(slug: str, rates: dict | None = None) -> dict | None:
    rates = rates or get_rates()
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM products WHERE slug = ? AND COALESCE(is_archived, 0) = 0",
            ((slug or "").strip()[:160],),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    d = dict(row)
    if not d.get("stock_status"):
        d["stock_status"] = "in_stock" if d.get("in_stock", 1) else "out_of_stock"
    d.update(calculate_item_price(d, rates))
    return d


def get_product(product_id: int) -> dict | None:
    rates = get_rates()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    d = dict(row)
    if not d.get("stock_status"):
        d["stock_status"] = "in_stock" if d.get("in_stock", 1) else "out_of_stock"
    d.update(calculate_item_price(d, rates))
    return d


def update_product(
    product_id: int,
    *,
    category: str,
    metal: str,
    name_en: str,
    name_kn: str,
    desc_en: str,
    desc_kn: str,
    weight_grams: float,
    making_charge: float,
    image_url: str,
    stock_status: str = "in_stock",
    net_weight_grams: Optional[float] = None,
    huid_code: str = "",
) -> Optional[dict]:
    init_db()
    clean_stock = stock_status.strip() if stock_status.strip() in ALLOWED_STOCK_STATUSES else "in_stock"
    in_stock_flag = 0 if clean_stock == "out_of_stock" else 1
    conn = get_conn()
    try:
        existing = conn.execute("SELECT id FROM products WHERE id = ?", (int(product_id),)).fetchone()
        if not existing:
            return None
        conn.execute(
            """
            UPDATE products
            SET category = ?, metal = ?, name_en = ?, name_kn = ?, desc_en = ?, desc_kn = ?,
                weight_grams = ?, making_charge = ?, image_url = ?, in_stock = ?,
                stock_status = ?, net_weight_grams = ?, huid_code = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                category.strip()[:40],
                metal.strip()[:40],
                name_en.strip()[:120],
                name_kn.strip()[:120],
                desc_en.strip()[:400],
                desc_kn.strip()[:400],
                float(weight_grams),
                float(making_charge),
                image_url.strip()[:200],
                in_stock_flag,
                clean_stock,
                net_weight_grams,
                huid_code.strip().upper()[:20],
                now_str(),
                int(product_id),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    invalidate_cache()
    return get_product(int(product_id))


def set_product_archived(product_id: int, archived: bool) -> Optional[dict]:
    init_db()
    conn = get_conn()
    try:
        existing = conn.execute("SELECT id FROM products WHERE id = ?", (int(product_id),)).fetchone()
        if not existing:
            return None
        conn.execute(
            "UPDATE products SET is_archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, now_str(), int(product_id)),
        )
        conn.commit()
    finally:
        conn.close()
    invalidate_cache()
    return get_product(int(product_id))


def is_valid_status_transition(current_status: str, new_status: str) -> bool:
    if new_status not in ALLOWED_ORDER_STATUSES:
        return False
    if current_status == new_status:
        return True
    return new_status in ALLOWED_TRANSITIONS.get(current_status, set())


def _update_record_status_guarded(
    table: str,
    code_col: str,
    record_type: str,
    record_id: int,
    new_status: str,
    actor: str = "owner",
    note: str = "",
    internal_notes: Optional[str] = None,
) -> tuple[bool, Optional[dict], str]:
    init_db()
    if new_status not in ALLOWED_ORDER_STATUSES:
        return False, None, "Invalid status"
    conn = get_conn()
    ts = now_str()
    try:
        row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (int(record_id),)).fetchone()
        if not row:
            return False, None, "Record not found"
        old_status = str(row["status"])
        if not is_valid_status_transition(old_status, new_status):
            return False, None, f"Cannot change status from {old_status} to {new_status}"
        existing_internal = str(row["internal_notes"] or "") if "internal_notes" in (row.keys() if hasattr(row, "keys") else ()) else ""
        clean_internal = existing_internal if internal_notes is None else (internal_notes or "").strip()[:500]
        conn.execute(
            f"UPDATE {table} SET status = ?, internal_notes = ?, updated_at = ? WHERE id = ?",
            (new_status, clean_internal, ts, int(record_id)),
        )
        if old_status != new_status or note.strip():
            conn.execute(
                """
                INSERT INTO order_status_history (
                    record_type, record_id, record_code, from_status, to_status, actor, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_type,
                    int(record_id),
                    str(row[code_col]),
                    old_status,
                    new_status,
                    (actor or "owner")[:80],
                    (note or "")[:300],
                    ts,
                ),
            )
        updated = dict(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (int(record_id),)).fetchone())
        conn.commit()
        updated["_status_changed"] = old_status != new_status
        return True, updated, ""
    finally:
        conn.close()


def update_order_status_guarded(
    order_id: int,
    new_status: str,
    actor: str = "owner",
    note: str = "",
    internal_notes: Optional[str] = None,
) -> tuple[bool, Optional[dict], str]:
    return _update_record_status_guarded("orders", "order_code", "order", order_id, new_status, actor, note, internal_notes)


def update_repair_status_guarded(
    req_id: int,
    new_status: str,
    actor: str = "owner",
    note: str = "",
    internal_notes: Optional[str] = None,
) -> tuple[bool, Optional[dict], str]:
    return _update_record_status_guarded("custom_repairs", "request_code", "repair", req_id, new_status, actor, note, internal_notes)


def _list_filtered_records(table: str, code_col: str, q: str = "", status: str = "", limit: int = 200) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        sql = f"SELECT * FROM {table} WHERE 1=1"
        params: list = []
        clean_status = (status or "").strip()
        if clean_status and clean_status != "all":
            sql += " AND status = ?"
            params.append(clean_status)
        clean_q = (q or "").strip()
        if clean_q:
            sql += f" AND (LOWER({code_col}) LIKE LOWER(?) OR LOWER(customer_name) LIKE LOWER(?) OR phone LIKE ?)"
            pat = f"%{clean_q}%"
            params.extend([pat, pat, pat])
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def list_admin_orders(q: str = "", status: str = "", limit: int = 200) -> list[dict]:
    return _list_filtered_records("orders", "order_code", q=q, status=status, limit=limit)


def list_admin_repairs(q: str = "", status: str = "", limit: int = 200) -> list[dict]:
    return _list_filtered_records("custom_repairs", "request_code", q=q, status=status, limit=limit)


def log_audit(
    actor: str,
    role: str,
    action: str,
    target: str = "",
    meta: Optional[dict] = None,
    ip_address: str = "",
) -> None:
    conn = None
    try:
        init_db()
        conn = get_conn()
        conn.execute(
            """
            INSERT INTO audit_logs (actor, role, action, target, meta_json, ip_address, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (actor or "owner")[:80],
                (role or "owner")[:20],
                action[:60],
                (target or "")[:120],
                json.dumps(meta or {}, ensure_ascii=False)[:1000],
                (ip_address or "")[:64],
                now_str(),
            ),
        )
        conn.commit()
    except Exception as exc:
        _LOG.warning("Failed to write audit log", extra={"extra_data": {"err": str(exc)[:120]}})
    finally:
        if conn is not None:
            conn.close()


def list_audit_logs(limit: int = 60) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        ]
    finally:
        conn.close()


def list_status_history(limit: int = 100) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM order_status_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        ]
    finally:
        conn.close()


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 TOTP secret using stdlib CSPRNG."""
    return base64.b32encode(_secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at(secret_b32: str, counter: int) -> str:
    padded = secret_b32.strip().replace(" ", "").upper()
    pad_len = (-len(padded)) % 8
    key = base64.b32decode(padded + ("=" * pad_len), casefold=True)
    msg = struct.pack(">Q", counter)
    digest = _hmac.new(key, msg, _hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code_int:06d}"


def verify_totp(secret_b32: str, code: str, window: int = 1) -> bool:
    clean_code = re.sub(r"\s+", "", code or "")
    if not secret_b32 or not re.fullmatch(r"\d{6}", clean_code):
        return False
    now_step = int(time.time()) // 30
    try:
        for offset in range(-window, window + 1):
            if _hmac.compare_digest(_totp_at(secret_b32, now_step + offset), clean_code):
                return True
    except Exception:
        return False
    return False


def calculate_quote_estimate(
    metal: str,
    weight_grams: float,
    *,
    wastage_pct: float = 0.0,
    making_mode: str = "per_gram",
    making_value: float = 0.0,
    include_gst: bool = True,
    rates: Optional[dict] = None,
) -> dict:
    """Calculate gold/silver quotation breakdown using exact Decimal arithmetic."""
    rates = rates or get_rates()
    w = Decimal(str(weight_grams))
    if w <= 0 or w > Decimal("5000"):
        raise ValueError("Weight must be between 0.01g and 5000g")
    wastage_d = Decimal(str(wastage_pct or 0))
    if wastage_d < 0 or wastage_d > Decimal("50"):
        raise ValueError("Wastage % must be between 0 and 50")
    mv = Decimal(str(making_value or 0))
    if mv < 0 or mv > Decimal("500000"):
        raise ValueError("Making charge must be non-negative")
    mode = making_mode if making_mode in ("per_gram", "percent", "flat") else "per_gram"
    if mode == "percent" and mv > Decimal("100"):
        raise ValueError("Making percentage cannot exceed 100%")

    metal_str = str(metal or "22K Gold")
    if "24K" in metal_str:
        rate_per_gram = Decimal(str(rates["gold_24k_10g"])) / Decimal("10")
    elif "18K" in metal_str:
        rate_per_gram = Decimal(str(rates["gold_18k_10g"])) / Decimal("10")
    elif "Silver" in metal_str:
        rate_per_gram = Decimal(str(rates["silver_1kg"])) / Decimal("1000")
    else:
        rate_per_gram = Decimal(str(rates["gold_22k_10g"])) / Decimal("10")

    metal_amt = w * rate_per_gram
    wastage_amt = metal_amt * (wastage_d / Decimal("100"))
    if mode == "percent":
        making_amt = metal_amt * (mv / Decimal("100"))
    elif mode == "flat":
        making_amt = mv
    else:
        making_amt = w * mv

    metal_r = int(metal_amt.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    wastage_r = int(wastage_amt.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    making_r = int(making_amt.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    subtotal_d = Decimal(metal_r + wastage_r + making_r)
    gst_r = int((subtotal_d * Decimal("0.03")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if include_gst else 0
    total_r = metal_r + wastage_r + making_r + gst_r
    return {
        "metal": metal_str,
        "weight_grams": float(w),
        "rate_per_gram": float(rate_per_gram.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "estimated_metal_value": metal_r,
        "estimated_wastage": wastage_r,
        "estimated_making": making_r,
        "estimated_gst": gst_r,
        "estimated_total": total_r,
        "rate_snapshot_22k": float(rates["gold_22k_10g"]),
        "rate_snapshot_silver": round(float(rates["silver_1kg"]) / 1000.0, 2),
        "rate_source": rates.get("source", ""),
        "rate_updated_at": rates.get("updated_at", ""),
    }


def save_upload(purpose: str, owner_user_id: Optional[int], mime_type: str, clean_bytes: bytes) -> dict:
    init_db()
    clean_purpose = "product" if purpose == "product" else "reference"
    public_id = _secrets.token_urlsafe(16)
    sha256_hex = _hashlib.sha256(clean_bytes).hexdigest()
    data_b64 = base64.b64encode(clean_bytes).decode("ascii")
    ts = now_str()
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO uploads (public_id, purpose, owner_user_id, mime_type, size_bytes, sha256, data_b64, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (public_id, clean_purpose, owner_user_id, mime_type, len(clean_bytes), sha256_hex, data_b64, ts),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "public_id": public_id,
        "purpose": clean_purpose,
        "mime_type": mime_type,
        "size_bytes": len(clean_bytes),
        "url": f"/api/uploads/{public_id}",
    }


def get_upload(public_id: str) -> Optional[dict]:
    clean_id = (public_id or "").strip()
    if not clean_id or len(clean_id) > 64:
        return None
    init_db()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM uploads WHERE public_id = ?", (clean_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_quotation(
    *,
    user_id: int,
    customer_name: str,
    phone: str,
    metal: str,
    weight_grams: float,
    wastage_pct: float = 0.0,
    making_mode: str = "per_gram",
    making_value: float = 0.0,
    include_gst: bool = True,
    notes: str = "",
    reference_upload_id: str = "",
) -> dict:
    init_db()
    calc = calculate_quote_estimate(
        metal,
        weight_grams,
        wastage_pct=wastage_pct,
        making_mode=making_mode,
        making_value=making_value,
        include_gst=include_gst,
    )
    ts = now_str()
    for attempt in range(6):
        quote_code = (
            next_code("KQ", "quotations", "quote_code", offset=attempt)
            if attempt < 5
            else f"KQ-{int(time.time()) % 100000}-{_secrets.token_hex(2).upper()}"
        )
        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO quotations (
                    quote_code, user_id, customer_name, phone, metal, weight_grams, wastage_pct,
                    making_mode, making_value, include_gst, estimated_metal_value, estimated_wastage,
                    estimated_making, estimated_gst, estimated_total, rate_snapshot_22k, rate_snapshot_silver,
                    notes, reference_upload_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'requested', ?, ?)
                """,
                (
                    quote_code,
                    int(user_id),
                    customer_name.strip()[:120],
                    phone.strip()[:25],
                    calc["metal"],
                    calc["weight_grams"],
                    float(wastage_pct or 0),
                    making_mode if making_mode in ("per_gram", "percent", "flat") else "per_gram",
                    float(making_value or 0),
                    1 if include_gst else 0,
                    calc["estimated_metal_value"],
                    calc["estimated_wastage"],
                    calc["estimated_making"],
                    calc["estimated_gst"],
                    calc["estimated_total"],
                    calc["rate_snapshot_22k"],
                    calc["rate_snapshot_silver"],
                    (notes or "").strip()[:500],
                    (reference_upload_id or "").strip()[:64],
                    ts,
                    ts,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM quotations WHERE quote_code = ?", (quote_code,)).fetchone()
            return dict(row)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            msg = str(exc).lower()
            if ("unique" in msg or "duplicate" in msg) and attempt < 5:
                continue
            raise
        finally:
            conn.close()


def list_quotations_for_user(user_id: int) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM quotations WHERE user_id = ? ORDER BY id DESC LIMIT 50", (int(user_id),)).fetchall()
        ]
    finally:
        conn.close()


def list_admin_quotations(q: str = "", status: str = "", limit: int = 100) -> list[dict]:
    return _list_filtered_records("quotations", "quote_code", q=q, status=status, limit=limit)


def admin_submit_quote(quote_id: int, shop_quoted_total: float, shop_note: str, actor: str) -> tuple[bool, Optional[dict], str]:
    init_db()
    if shop_quoted_total <= 0:
        return False, None, "Confirmed shop quote must be positive"
    conn = get_conn()
    ts = now_str()
    try:
        row = conn.execute("SELECT * FROM quotations WHERE id = ?", (int(quote_id),)).fetchone()
        if not row:
            return False, None, "Quotation not found"
        if row["status"] in ("approved", "declined"):
            return False, None, f"Cannot modify quotation in {row['status']} state"
        conn.execute(
            """
            UPDATE quotations
            SET shop_quoted_total = ?, shop_note = ?, quoted_by = ?, status = 'quoted', updated_at = ?
            WHERE id = ?
            """,
            (float(shop_quoted_total), (shop_note or "").strip()[:400], (actor or "owner")[:80], ts, int(quote_id)),
        )
        updated = dict(conn.execute("SELECT * FROM quotations WHERE id = ?", (int(quote_id),)).fetchone())
        conn.commit()
        return True, updated, ""
    finally:
        conn.close()


def buyer_respond_quote(quote_id: int, user_id: int, decision: str) -> tuple[bool, Optional[dict], str]:
    init_db()
    clean_dec = (decision or "").strip().lower()
    if clean_dec not in ("approved", "declined"):
        return False, None, "Invalid decision"
    conn = get_conn()
    ts = now_str()
    try:
        row = conn.execute("SELECT * FROM quotations WHERE id = ? AND user_id = ?", (int(quote_id), int(user_id))).fetchone()
        if not row:
            return False, None, "Quotation not found"
        if row["status"] != "quoted":
            return False, None, "Only shop-quoted requests can be approved or declined"
        conn.execute(
            "UPDATE quotations SET status = ?, updated_at = ? WHERE id = ?",
            (clean_dec, ts, int(quote_id)),
        )
        updated = dict(conn.execute("SELECT * FROM quotations WHERE id = ?", (int(quote_id),)).fetchone())
        conn.commit()
        return True, updated, ""
    finally:
        conn.close()


def toggle_wishlist(user_id: int, product_id: int) -> tuple[bool, list[int]]:
    init_db()
    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT id FROM wishlist WHERE user_id = ? AND product_id = ?",
            (int(user_id), int(product_id)),
        ).fetchone()
        if existing:
            conn.execute("DELETE FROM wishlist WHERE id = ?", (int(existing["id"]),))
            saved = False
        else:
            conn.execute(
                "INSERT INTO wishlist (user_id, product_id, created_at) VALUES (?, ?, ?)",
                (int(user_id), int(product_id), now_str()),
            )
            saved = True
        conn.commit()
        ids = [
            int(r["product_id"])
            for r in conn.execute("SELECT product_id FROM wishlist WHERE user_id = ? ORDER BY id DESC", (int(user_id),)).fetchall()
        ]
        return saved, ids
    finally:
        conn.close()


def list_wishlist_product_ids(user_id: int) -> list[int]:
    init_db()
    conn = get_conn()
    try:
        return [
            int(r["product_id"])
            for r in conn.execute("SELECT product_id FROM wishlist WHERE user_id = ? ORDER BY id DESC", (int(user_id),)).fetchall()
        ]
    finally:
        conn.close()


def list_wishlist_products(user_id: int) -> list[dict]:
    ids = list_wishlist_product_ids(user_id)
    if not ids:
        return []
    prods = {p["id"]: p for p in list_products()}
    return [prods[pid] for pid in ids if pid in prods]


def next_code(prefix: str, table: str, col: str, offset: int = 0) -> str:
    conn = get_conn()
    try:
        row = conn.execute(f"SELECT MAX(id) AS m FROM {table}").fetchone()
    finally:
        conn.close()
    num = 1001 + (row["m"] or 0) + offset
    return f"{prefix}-{num}"


def create_order(
    customer_name: str,
    phone: str,
    village_address: str,
    payment_mode: str,
    delivery_mode: str,
    advance_amount: float,
    advance_ref: str,
    items: list[dict],
    notes: str = "",
) -> dict:
    rates = get_rates()
    enriched_items = []
    total_dec = Decimal("0")
    for item in items:
        prod = get_product(int(item["product_id"]))
        if not prod or prod.get("is_archived") or prod.get("stock_status") == "out_of_stock" or not prod.get("in_stock", 1):
            continue
        qty = max(1, int(item.get("quantity", 1)))
        line_total = int(Decimal(str(prod["estimated_total"])) * Decimal(qty))
        total_dec += Decimal(line_total)
        enriched_items.append(
            {
                "product_id": prod["id"],
                "name_en": prod["name_en"],
                "name_kn": prod["name_kn"],
                "metal": prod["metal"],
                "weight_grams": prod["weight_grams"],
                "unit_estimate": prod["estimated_total"],
                "quantity": qty,
                "line_total": line_total,
            }
        )

    if not enriched_items:
        raise ValueError("No valid available ornaments in cart")
    total = int(total_dec)

    ts = now_str()
    for attempt in range(6):
        order_code = (
            next_code("KJ", "orders", "order_code", offset=attempt)
            if attempt < 5
            else f"KJ-{int(time.time()) % 100000}-{_secrets.token_hex(2).upper()}"
        )
        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO orders (
                    order_code, customer_name, phone, village_address,
                    payment_mode, delivery_mode, advance_amount, advance_ref,
                    items_json, estimated_total, gold_22k_rate_snapshot, silver_1g_rate_snapshot,
                    notes, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    order_code,
                    customer_name.strip()[:120],
                    phone.strip()[:25],
                    village_address.strip()[:250],
                    payment_mode,
                    delivery_mode,
                    float(advance_amount or 0),
                    advance_ref.strip()[:120],
                    json.dumps(enriched_items, ensure_ascii=False),
                    round(total),
                    rates["gold_22k_10g"],
                    round(rates["silver_1kg"] / 1000.0, 2),
                    notes.strip()[:400],
                    ts,
                    ts,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM orders WHERE order_code = ?", (order_code,)).fetchone()
            result = dict(row)
            result["items"] = json.loads(result["items_json"])
            return result
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            msg = str(exc).lower()
            if ("unique" in msg or "duplicate" in msg) and attempt < 5:
                continue
            raise
        finally:
            conn.close()


def create_custom_repair(
    request_type: str,
    customer_name: str,
    phone: str,
    village_address: str,
    ornament_type: str,
    metal: str,
    approx_weight: str,
    payment_mode: str,
    description: str,
    reference_upload_id: str = "",
) -> dict:
    ts = now_str()
    for attempt in range(6):
        req_code = (
            next_code("KR", "custom_repairs", "request_code", offset=attempt)
            if attempt < 5
            else f"KR-{int(time.time()) % 100000}-{_secrets.token_hex(2).upper()}"
        )
        conn = get_conn()
        try:
            conn.execute(
                """
                INSERT INTO custom_repairs (
                    request_code, request_type, customer_name, phone, village_address,
                    ornament_type, metal, approx_weight, payment_mode, description,
                    reference_upload_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    req_code,
                    request_type,
                    customer_name.strip()[:120],
                    phone.strip()[:25],
                    village_address.strip()[:250],
                    ornament_type.strip()[:120],
                    metal.strip()[:50],
                    approx_weight.strip()[:40],
                    payment_mode,
                    description.strip()[:600],
                    (reference_upload_id or "").strip()[:64],
                    ts,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM custom_repairs WHERE request_code = ?", (req_code,)).fetchone()
            return dict(row)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            msg = str(exc).lower()
            if ("unique" in msg or "duplicate" in msg) and attempt < 5:
                continue
            raise
        finally:
            conn.close()


def track_by_query(q: str) -> dict:
    clean = (q or "").strip()
    if not clean:
        return {"orders": [], "repairs": []}

    code_upper = clean.upper()
    digits = re.sub(r"\D", "", clean)
    conn = get_conn()
    try:
        orders_raw = []
        repairs_raw = []

        if re.fullmatch(r"K[JR]-\d+", code_upper):
            orders_raw = conn.execute(
                "SELECT * FROM orders WHERE order_code = ? ORDER BY id DESC",
                (code_upper,),
            ).fetchall()
            repairs_raw = conn.execute(
                "SELECT * FROM custom_repairs WHERE request_code = ? ORDER BY id DESC",
                (code_upper,),
            ).fetchall()
        elif len(digits) >= 10:
            tail10 = digits[-10:]
            full12 = "91" + tail10
            orders_raw = conn.execute(
                "SELECT * FROM orders WHERE phone = ? OR phone = ? ORDER BY id DESC LIMIT 20",
                (tail10, full12),
            ).fetchall()
            repairs_raw = conn.execute(
                "SELECT * FROM custom_repairs WHERE phone = ? OR phone = ? ORDER BY id DESC LIMIT 20",
                (tail10, full12),
            ).fetchall()
    finally:
        conn.close()

    orders = []
    for r in orders_raw:
        d = dict(r)
        orders.append(
            {
                "order_code": d["order_code"],
                "customer_name": d["customer_name"],
                "payment_mode": d["payment_mode"],
                "delivery_mode": d["delivery_mode"],
                "estimated_total": d["estimated_total"],
                "status": d["status"],
                "created_at": d["created_at"],
                "items": json.loads(d["items_json"]),
            }
        )

    repairs = []
    for r in repairs_raw:
        d = dict(r)
        repairs.append(
            {
                "request_code": d["request_code"],
                "request_type": d["request_type"],
                "customer_name": d["customer_name"],
                "ornament_type": d["ornament_type"],
                "metal": d["metal"],
                "approx_weight": d["approx_weight"],
                "description": d["description"],
                "status": d["status"],
                "created_at": d["created_at"],
            }
        )

    return {"orders": orders, "repairs": repairs}



def restore_backup_data(backup_data: dict) -> dict:
    """
    Restore an exported JSON backup into the active database idempotently.
    Restored user rows use a non-loginable sentinel hash requiring email password reset.
    """
    if not isinstance(backup_data, dict):
        raise ValueError("Invalid backup payload")
    init_db()
    conn = get_conn()
    counts = {"products": 0, "orders": 0, "custom_repairs": 0, "users": 0}
    try:
        rates = backup_data.get("rates")
        if isinstance(rates, dict):
            conn.execute(
                """
                UPDATE rates
                SET gold_24k_10g = ?, gold_22k_10g = ?, gold_18k_10g = ?, silver_1kg = ?,
                    source = ?, is_manual_override = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    float(rates["gold_24k_10g"]),
                    float(rates["gold_22k_10g"]),
                    float(rates["gold_18k_10g"]),
                    float(rates["silver_1kg"]),
                    str(rates.get("source") or "Restored Backup"),
                    int(rates.get("is_manual_override") or 0),
                    str(rates.get("updated_at") or now_str()),
                ),
            )

        for p in backup_data.get("products") or []:
            slug = str(p.get("slug") or "").strip()
            if not slug:
                continue
            existing = conn.execute("SELECT id FROM products WHERE slug = ?", (slug,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE products
                    SET category = ?, metal = ?, name_en = ?, name_kn = ?, desc_en = ?, desc_kn = ?,
                        weight_grams = ?, making_charge = ?, image_url = ?, in_stock = ?, featured = ?
                    WHERE slug = ?
                    """,
                    (
                        p["category"],
                        p["metal"],
                        p["name_en"],
                        p["name_kn"],
                        p.get("desc_en", ""),
                        p.get("desc_kn", ""),
                        float(p["weight_grams"]),
                        float(p["making_charge"]),
                        p["image_url"],
                        int(p.get("in_stock", 1)),
                        int(p.get("featured", 0)),
                        slug,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO products (
                        slug, category, metal, name_en, name_kn, desc_en, desc_kn,
                        weight_grams, making_charge, image_url, in_stock, featured, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        p["category"],
                        p["metal"],
                        p["name_en"],
                        p["name_kn"],
                        p.get("desc_en", ""),
                        p.get("desc_kn", ""),
                        float(p["weight_grams"]),
                        float(p["making_charge"]),
                        p["image_url"],
                        int(p.get("in_stock", 1)),
                        int(p.get("featured", 0)),
                        str(p.get("created_at") or now_str()),
                    ),
                )
            counts["products"] += 1

        for u in backup_data.get("users") or []:
            phone = str(u.get("phone") or "").strip()
            if not phone:
                continue
            existing_u = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
            if not existing_u:
                conn.execute(
                    """
                    INSERT INTO users (
                        full_name, phone, email, village_address, password_hash, email_verified, role, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(u.get("full_name") or "Customer"),
                        phone,
                        u.get("email"),
                        str(u.get("village_address") or ""),
                        "!RESTORED_RESET_REQUIRED",
                        int(u.get("email_verified") or 0),
                        u.get("role") if u.get("role") in ALLOWED_USER_ROLES else "buyer",
                        str(u.get("created_at") or now_str()),
                    ),
                )
                counts["users"] += 1

        for o in backup_data.get("orders") or []:
            code = str(o.get("order_code") or "").strip()
            if not code:
                continue
            existing_o = conn.execute("SELECT id FROM orders WHERE order_code = ?", (code,)).fetchone()
            if not existing_o:
                conn.execute(
                    """
                    INSERT INTO orders (
                        order_code, customer_name, phone, village_address, payment_mode, delivery_mode,
                        advance_amount, advance_ref, items_json, estimated_total,
                        gold_22k_rate_snapshot, silver_1g_rate_snapshot, notes, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        o["customer_name"],
                        o["phone"],
                        o["village_address"],
                        o["payment_mode"],
                        o["delivery_mode"],
                        float(o.get("advance_amount") or 0),
                        str(o.get("advance_ref") or ""),
                        str(o.get("items_json") or "[]"),
                        float(o["estimated_total"]),
                        float(o["gold_22k_rate_snapshot"]),
                        float(o["silver_1g_rate_snapshot"]),
                        str(o.get("notes") or ""),
                        str(o.get("status") or "pending"),
                        str(o.get("created_at") or now_str()),
                        str(o.get("updated_at") or now_str()),
                    ),
                )
                counts["orders"] += 1

        for r in backup_data.get("custom_repairs") or []:
            rcode = str(r.get("request_code") or "").strip()
            if not rcode:
                continue
            existing_r = conn.execute("SELECT id FROM custom_repairs WHERE request_code = ?", (rcode,)).fetchone()
            if not existing_r:
                conn.execute(
                    """
                    INSERT INTO custom_repairs (
                        request_code, request_type, customer_name, phone, village_address,
                        ornament_type, metal, approx_weight, payment_mode, description, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rcode,
                        r["request_type"],
                        r["customer_name"],
                        r["phone"],
                        r["village_address"],
                        r["ornament_type"],
                        r["metal"],
                        str(r.get("approx_weight") or ""),
                        str(r.get("payment_mode") or "pay_at_shop"),
                        str(r.get("description") or ""),
                        str(r.get("status") or "pending"),
                        str(r.get("created_at") or now_str()),
                    ),
                )
                counts["custom_repairs"] += 1

        conn.commit()
        invalidate_cache()
        return counts
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def log_whatsapp(ref_code: str, recipient_role: str, phone: str, mode: str, status: str, detail: str = "") -> None:
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO whatsapp_logs (ref_code, recipient_role, phone, mode, status, detail, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (ref_code, recipient_role, phone, mode, status, detail, now_str()),
    )
    conn.commit()
    conn.close()


def list_whatsapp_logs(limit: int = 30) -> list[dict]:
    conn = get_conn()
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM whatsapp_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    ]
    conn.close()
    return rows


def get_all_settings() -> dict[str, str]:
    init_db()
    now = time.monotonic()
    if _CACHE["settings"] is not None and (now - _CACHE["settings_ts"]) < CACHE_TTL:
        return dict(_CACHE["settings"])
    conn = get_conn()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    conn.close()
    res = {r["key"]: r["value"] for r in rows}
    _CACHE["settings"] = res
    _CACHE["settings_ts"] = now
    return dict(res)


def get_setting(key: str, default: str = "") -> str:
    return get_all_settings().get(key, default)


def set_setting(key: str, value: str) -> None:
    init_db()
    conn = get_conn()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()
    conn.close()
    invalidate_cache()


def get_wa_session(phone: str) -> dict:
    conn = get_conn()
    row = conn.execute("SELECT * FROM wa_sessions WHERE phone = ?", (phone,)).fetchone()
    conn.close()
    if not row:
        return {"phone": phone, "lang": "en", "step": "menu", "data": {}}
    d = dict(row)
    d["data"] = json.loads(d.pop("data_json", "{}"))
    return d


def save_wa_session(phone: str, lang: str, step: str, data: dict) -> None:
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO wa_sessions (phone, lang, step, data_json, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(phone) DO UPDATE SET
            lang = excluded.lang,
            step = excluded.step,
            data_json = excluded.data_json,
            updated_at = excluded.updated_at
        """,
        (phone, lang, step, json.dumps(data, ensure_ascii=False), now_str()),
    )
    conn.commit()
    conn.close()


# ==============================================================================
# Customer Authentication, Password Resets, Email OTPs & Account History
# ==============================================================================
import hashlib as _hashlib
import hmac as _hmac
import re as _re
import secrets as _secrets


def normalize_phone(raw: str) -> str:
    """Normalize an Indian phone number string to 10 digits if valid, else return ''."""
    digits = _re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        return digits
    return ""


def normalize_email(raw: Optional[str]) -> Optional[str]:
    """Normalize and validate an email address, returning None if empty."""
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return None
    if len(cleaned) > 180 or " " in cleaned or "@" not in cleaned:
        return ""  # Sentinel for invalid non-empty email
    local, _, domain = cleaned.partition("@")
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return ""
    return cleaned


def hash_password(password: str) -> str:
    if not password or len(password) > 128:
        raise ValueError("Password must be 1 to 128 characters.")
    salt = _secrets.token_hex(16)
    iterations = 120_000
    dk = _hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        if not password or len(password) > 128 or not stored_hash:
            return False
        algo, iters_s, salt, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = _hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s))
        return _hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _pw_tag(password_hash: str) -> str:
    return _hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:12]


_SECRET_LOCK = threading.Lock()


def get_or_create_session_secret() -> str:
    """Return a persistent 256-bit cryptographic secret stored in DB settings."""
    with _SECRET_LOCK:
        val = get_setting("internal_session_secret", "")
        if len(val) >= 32:
            return val
        new_secret = _secrets.token_hex(32)
        set_setting("internal_session_secret", new_secret)
        return new_secret


def _sanitize_user_row(row) -> Optional[dict]:
    if not row:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    d.pop("totp_secret", None)
    d["role"] = d.get("role") or "buyer"
    d["totp_enabled"] = bool(d.get("totp_enabled"))
    return d


def set_user_role_by_identifier(identifier: str, role: str) -> tuple[bool, Optional[dict], str]:
    init_db()
    clean_role = (role or "").strip().lower()
    if clean_role not in ALLOWED_USER_ROLES:
        return False, None, "Invalid role"
    user = find_user_by_identifier(identifier, include_hash=False)
    if not user:
        return False, None, "Account not found"
    conn = get_conn()
    try:
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (clean_role, int(user["id"])))
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user["id"]),)).fetchone()
        conn.commit()
        return True, _sanitize_user_row(row), ""
    finally:
        conn.close()


def get_user_totp_secret(user_id: int) -> tuple[bool, str]:
    init_db()
    conn = get_conn()
    try:
        row = conn.execute("SELECT totp_enabled, totp_secret FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not row:
            return False, ""
        return bool(row["totp_enabled"]), str(row["totp_secret"] or "")
    finally:
        conn.close()


def set_user_totp(user_id: int, secret_b32: str, enabled: bool) -> bool:
    init_db()
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE users SET totp_secret = ?, totp_enabled = ? WHERE id = ?",
            ((secret_b32 or "").strip()[:64], 1 if enabled else 0, int(user_id)),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def get_user_by_id(user_id: int) -> Optional[dict]:
    init_db()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _sanitize_user_row(row)
    finally:
        conn.close()


def get_user_session_record(user_id: int) -> tuple[Optional[dict], str]:
    """Return (sanitized_user, 12-char pw_tag) for session invalidation across password resets."""
    init_db()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return None, ""
        tag = _pw_tag(row["password_hash"])
        return _sanitize_user_row(row), tag
    finally:
        conn.close()


def find_user_by_identifier(identifier: str, include_hash: bool = False) -> Optional[dict]:
    """Look up user by normalized 10-digit mobile OR lowercased email."""
    init_db()
    raw = (identifier or "").strip()
    if not raw:
        return None
    conn = get_conn()
    try:
        row = None
        if "@" in raw:
            email = normalize_email(raw)
            if email:
                row = conn.execute("SELECT * FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
        else:
            phone = normalize_phone(raw)
            if phone:
                row = conn.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return dict(row) if include_hash else _sanitize_user_row(row)


def authenticate_user(identifier: str, password: str) -> Optional[dict]:
    user = find_user_by_identifier(identifier, include_hash=True)
    if not user:
        return None
    if not verify_password(password or "", user.get("password_hash", "")):
        return None
    user.pop("password_hash", None)
    return user


def create_user(
    full_name: str,
    phone_raw: str,
    email_raw: Optional[str],
    village_address: str,
    password: str,
    email_verified: int = 0,
) -> tuple[Optional[dict], Optional[str]]:
    """Create a buyer account. Returns (user_dict, error_code) without raising on duplicates."""
    init_db()
    name = (full_name or "").strip()
    if len(name) < 2:
        return None, "invalid_name"
    phone = normalize_phone(phone_raw)
    if not phone:
        return None, "invalid_phone"
    email = normalize_email(email_raw)
    if email == "":
        return None, "invalid_email"
    if not password or len(password) < 6:
        return None, "weak_password"
    if len(password) > 128:
        return None, "too_long_password"

    pw_hash = hash_password(password)
    conn = get_conn()
    try:
        existing_phone = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
        if existing_phone:
            return None, "phone_exists"
        if email:
            existing_email = conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
            if existing_email:
                return None, "email_exists"

        now = now_str()
        if IS_POSTGRES:
            cur = conn.execute(
                """
                INSERT INTO users (full_name, phone, email, village_address, password_hash, email_verified, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (name, phone, email, (village_address or "").strip(), pw_hash, int(bool(email_verified)), now),
            )
            uid = cur.fetchone()[0]
        else:
            cur = conn.execute(
                """
                INSERT INTO users (full_name, phone, email, village_address, password_hash, email_verified, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, phone, email, (village_address or "").strip(), pw_hash, int(bool(email_verified)), now),
            )
            uid = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return _sanitize_user_row(row), None
    except Exception as exc:
        msg = str(exc).lower()
        try:
            conn.rollback()
        except Exception:
            pass
        if "phone" in msg:
            return None, "phone_exists"
        if "email" in msg:
            return None, "email_exists"
        if "unique" in msg or "duplicate" in msg:
            return None, "account_exists"
        return None, "server_error"
    finally:
        conn.close()


def update_user_profile(user_id: int, full_name: str, village_address: str, email_raw: Optional[str] = None) -> tuple[bool, Optional[str]]:
    init_db()
    name = (full_name or "").strip()
    if len(name) < 2:
        return False, "invalid_name"
    email = normalize_email(email_raw)
    if email == "":
        return False, "invalid_email"
    conn = get_conn()
    try:
        current = conn.execute("SELECT email, email_verified FROM users WHERE id = ?", (user_id,)).fetchone()
        if not current:
            return False, "not_found"
        new_verified = current["email_verified"]
        if email != current["email"]:
            if email:
                dup = conn.execute(
                    "SELECT id FROM users WHERE LOWER(email) = ? AND id != ?", (email, user_id)
                ).fetchone()
                if dup:
                    return False, "email_exists"
            new_verified = 0
        conn.execute(
            "UPDATE users SET full_name = ?, village_address = ?, email = ?, email_verified = ? WHERE id = ?",
            (name, (village_address or "").strip(), email, int(bool(new_verified)), user_id),
        )
        conn.commit()
        return True, None
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False, "server_error"
    finally:
        conn.close()


def mark_user_email_verified(email_raw: str) -> None:
    email = normalize_email(email_raw)
    if not email:
        return
    init_db()
    conn = get_conn()
    conn.execute("UPDATE users SET email_verified = 1 WHERE LOWER(email) = ?", (email,))
    conn.commit()
    conn.close()


def create_password_reset(email_raw: str, ttl_seconds: int = 1800) -> tuple[Optional[dict], Optional[str]]:
    """Create a 30-min reset token if a user with this email exists. Returns (user, raw_token)."""
    email = normalize_email(email_raw)
    if not email:
        return None, None
    init_db()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
        if not row:
            return None, None
        user = _sanitize_user_row(row)
        raw_token = _secrets.token_urlsafe(32)
        token_hash = _hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = int(time.time()) + ttl_seconds
        # Invalidate older unused tokens for this user
        conn.execute("UPDATE password_resets SET used = 1 WHERE user_id = ? AND used = 0", (user["id"],))
        conn.execute(
            """
            INSERT INTO password_resets (user_id, token_hash, expires_at, used, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (user["id"], token_hash, expires_at, now_str()),
        )
        conn.commit()
        return user, raw_token
    finally:
        conn.close()


def is_reset_token_valid(raw_token: str) -> bool:
    token = (raw_token or "").strip()
    if not token or len(token) < 16 or len(token) > 128:
        return False
    init_db()
    token_hash = _hashlib.sha256(token.encode("utf-8")).hexdigest()
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT id, expires_at, used FROM password_resets WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if not row:
            return False
        return int(row["used"]) == 0 and int(row["expires_at"]) > int(time.time())
    finally:
        conn.close()


def verify_and_consume_reset_token(raw_token: str, new_password: str) -> tuple[bool, Optional[str]]:
    """Verify reset token, update user's password, and mark token used."""
    token = (raw_token or "").strip()
    if not token or len(token) < 16 or len(token) > 128:
        return False, "invalid_token"
    if not new_password or len(new_password) < 6:
        return False, "weak_password"
    if len(new_password) > 128:
        return False, "too_long_password"
    init_db()
    token_hash = _hashlib.sha256(token.encode("utf-8")).hexdigest()
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM password_resets WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if not row or int(row["used"]) != 0 or int(row["expires_at"]) <= int(time.time()):
            return False, "invalid_or_expired_token"
        new_hash = hash_password(new_password)
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, row["user_id"]))
        conn.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (row["user_id"],))
        conn.commit()
        return True, None
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False, "server_error"
    finally:
        conn.close()


def create_email_otp(email_raw: str, ttl_seconds: int = 900) -> Optional[str]:
    email = normalize_email(email_raw)
    if not email:
        return None
    init_db()
    otp = f"{_secrets.randbelow(1000000):06d}"
    otp_hash = _hashlib.sha256(f"{email}:{otp}".encode("utf-8")).hexdigest()
    expires_at = int(time.time()) + ttl_seconds
    conn = get_conn()
    try:
        conn.execute("UPDATE email_otps SET used = 1 WHERE LOWER(email) = ? AND used = 0", (email,))
        conn.execute(
            """
            INSERT INTO email_otps (email, otp_hash, expires_at, used, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (email, otp_hash, expires_at, now_str()),
        )
        conn.commit()
        return otp
    finally:
        conn.close()


def verify_email_otp(email_raw: str, otp_raw: str) -> bool:
    email = normalize_email(email_raw)
    otp = _re.sub(r"\D", "", otp_raw or "")
    if not email or len(otp) != 6:
        return False
    init_db()
    otp_hash = _hashlib.sha256(f"{email}:{otp}".encode("utf-8")).hexdigest()
    conn = get_conn()
    try:
        row = conn.execute(
            """
            SELECT id, otp_hash, expires_at, used FROM email_otps
            WHERE LOWER(email) = ? AND used = 0
            ORDER BY id DESC LIMIT 1
            """,
            (email,),
        ).fetchone()
        if not row or int(row["expires_at"]) <= int(time.time()):
            return False
        if not _hmac.compare_digest(row["otp_hash"], otp_hash):
            return False
        conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (row["id"],))
        conn.execute("UPDATE users SET email_verified = 1 WHERE LOWER(email) = ?", (email,))
        conn.commit()
        return True
    finally:
        conn.close()


def get_user_orders_and_repairs(phone_raw: str) -> dict:
    """Fetch all ornament orders and repair/custom requests linked to the buyer's mobile."""
    init_db()
    norm = normalize_phone(phone_raw)
    if not norm:
        return {"orders": [], "repairs": []}
    conn = get_conn()
    try:
        order_rows = conn.execute(
            "SELECT * FROM orders WHERE phone = ? OR phone LIKE ? ORDER BY id DESC LIMIT 100",
            (norm, f"%{norm}"),
        ).fetchall()
        repair_rows = conn.execute(
            "SELECT * FROM custom_repairs WHERE phone = ? OR phone LIKE ? ORDER BY id DESC LIMIT 100",
            (norm, f"%{norm}"),
        ).fetchall()
    finally:
        conn.close()

    orders = []
    for r in order_rows:
        if normalize_phone(r["phone"]) != norm:
            continue
        d = dict(r)
        d.pop("internal_notes", None)
        try:
            d["items"] = json.loads(d.get("items_json") or "[]")
        except Exception:
            d["items"] = []
        orders.append(d)

    repairs = []
    for r in repair_rows:
        if normalize_phone(r["phone"]) != norm:
            continue
        d = dict(r)
        d.pop("internal_notes", None)
        repairs.append(d)

    return {"orders": orders, "repairs": repairs}


def log_email(kind: str, to_email: str, provider: str, status: str, detail: str = "") -> None:
    conn = None
    try:
        init_db()
        conn = get_conn()
        conn.execute(
            """
            INSERT INTO email_logs (kind, to_email, provider, status, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (kind[:40], (to_email or "")[:180], (provider or "")[:40], status[:30], (detail or "")[:300], now_str()),
        )
        conn.commit()
    except Exception as exc:
        _LOG.warning("Failed to record email log", extra={"extra_data": {"err": str(exc)[:120]}})
    finally:
        if conn is not None:
            conn.close()


def list_email_logs(limit: int = 25) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM email_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        ]
        return rows
    finally:
        conn.close()


def list_users_admin(limit: int = 30) -> list[dict]:
    init_db()
    conn = get_conn()
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, full_name, phone, email, village_address, email_verified, role, totp_enabled, created_at FROM users ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]
        return rows
    finally:
        conn.close()


def export_backup_data() -> dict:
    """Export non-secret business data (rates, products, orders, repairs, audit trails, user summaries) for disaster recovery."""
    init_db()
    conn = get_conn()
    try:
        rates_row = conn.execute("SELECT * FROM rates WHERE id = 1").fetchone()
        products_rows = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id ASC").fetchall()]
        orders_rows = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 1000").fetchall()]
        repairs_rows = [dict(r) for r in conn.execute("SELECT * FROM custom_repairs ORDER BY id DESC LIMIT 1000").fetchall()]
        rate_history_rows = [dict(r) for r in conn.execute("SELECT * FROM rate_history ORDER BY id DESC LIMIT 500").fetchall()]
        status_history_rows = [dict(r) for r in conn.execute("SELECT * FROM order_status_history ORDER BY id DESC LIMIT 1000").fetchall()]
        audit_rows = [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 1000").fetchall()]
        users_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, full_name, phone, email, village_address, email_verified, role, created_at FROM users ORDER BY id ASC LIMIT 2000"
            ).fetchall()
        ]
        return {
            "exported_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "database_engine": "postgresql" if IS_POSTGRES else "sqlite",
            "rates": dict(rates_row) if rates_row else None,
            "products": products_rows,
            "orders": orders_rows,
            "custom_repairs": repairs_rows,
            "rate_history": rate_history_rows,
            "order_status_history": status_history_rows,
            "audit_logs": audit_rows,
            "users": users_rows,
        }
    finally:
        conn.close()


def restore_backup_data(backup_data: dict) -> dict:
    """
    Restore an exported JSON backup into the active database idempotently.
    Restored user rows use a non-loginable sentinel hash requiring email password reset.
    """
    if not isinstance(backup_data, dict):
        raise ValueError("Invalid backup payload")
    init_db()
    conn = get_conn()
    counts = {"products": 0, "orders": 0, "custom_repairs": 0, "users": 0}
    try:
        rates = backup_data.get("rates")
        if isinstance(rates, dict):
            conn.execute(
                """
                UPDATE rates
                SET gold_24k_10g = ?, gold_22k_10g = ?, gold_18k_10g = ?, silver_1kg = ?,
                    source = ?, is_manual_override = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    float(rates["gold_24k_10g"]),
                    float(rates["gold_22k_10g"]),
                    float(rates["gold_18k_10g"]),
                    float(rates["silver_1kg"]),
                    str(rates.get("source") or "Restored Backup"),
                    int(rates.get("is_manual_override") or 0),
                    str(rates.get("updated_at") or now_str()),
                ),
            )

        for p in backup_data.get("products") or []:
            slug = str(p.get("slug") or "").strip()
            if not slug:
                continue
            existing = conn.execute("SELECT id FROM products WHERE slug = ?", (slug,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE products
                    SET category = ?, metal = ?, name_en = ?, name_kn = ?, desc_en = ?, desc_kn = ?,
                        weight_grams = ?, making_charge = ?, image_url = ?, in_stock = ?, featured = ?
                    WHERE slug = ?
                    """,
                    (
                        p["category"],
                        p["metal"],
                        p["name_en"],
                        p["name_kn"],
                        p.get("desc_en", ""),
                        p.get("desc_kn", ""),
                        float(p["weight_grams"]),
                        float(p["making_charge"]),
                        p["image_url"],
                        int(p.get("in_stock", 1)),
                        int(p.get("featured", 0)),
                        slug,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO products (
                        slug, category, metal, name_en, name_kn, desc_en, desc_kn,
                        weight_grams, making_charge, image_url, in_stock, featured, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        p["category"],
                        p["metal"],
                        p["name_en"],
                        p["name_kn"],
                        p.get("desc_en", ""),
                        p.get("desc_kn", ""),
                        float(p["weight_grams"]),
                        float(p["making_charge"]),
                        p["image_url"],
                        int(p.get("in_stock", 1)),
                        int(p.get("featured", 0)),
                        str(p.get("created_at") or now_str()),
                    ),
                )
            counts["products"] += 1

        for u in backup_data.get("users") or []:
            phone = str(u.get("phone") or "").strip()
            if not phone:
                continue
            existing_u = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
            if not existing_u:
                conn.execute(
                    """
                    INSERT INTO users (
                        full_name, phone, email, village_address, password_hash, email_verified, role, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(u.get("full_name") or "Customer"),
                        phone,
                        u.get("email"),
                        str(u.get("village_address") or ""),
                        "!RESTORED_RESET_REQUIRED",
                        int(u.get("email_verified") or 0),
                        u.get("role") if u.get("role") in ALLOWED_USER_ROLES else "buyer",
                        str(u.get("created_at") or now_str()),
                    ),
                )
                counts["users"] += 1

        for o in backup_data.get("orders") or []:
            code = str(o.get("order_code") or "").strip()
            if not code:
                continue
            existing_o = conn.execute("SELECT id FROM orders WHERE order_code = ?", (code,)).fetchone()
            if not existing_o:
                conn.execute(
                    """
                    INSERT INTO orders (
                        order_code, customer_name, phone, village_address, payment_mode, delivery_mode,
                        advance_amount, advance_ref, items_json, estimated_total,
                        gold_22k_rate_snapshot, silver_1g_rate_snapshot, notes, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        o["customer_name"],
                        o["phone"],
                        o["village_address"],
                        o["payment_mode"],
                        o["delivery_mode"],
                        float(o.get("advance_amount") or 0),
                        str(o.get("advance_ref") or ""),
                        str(o.get("items_json") or "[]"),
                        float(o["estimated_total"]),
                        float(o["gold_22k_rate_snapshot"]),
                        float(o["silver_1g_rate_snapshot"]),
                        str(o.get("notes") or ""),
                        str(o.get("status") or "pending"),
                        str(o.get("created_at") or now_str()),
                        str(o.get("updated_at") or now_str()),
                    ),
                )
                counts["orders"] += 1

        for r in backup_data.get("custom_repairs") or []:
            rcode = str(r.get("request_code") or "").strip()
            if not rcode:
                continue
            existing_r = conn.execute("SELECT id FROM custom_repairs WHERE request_code = ?", (rcode,)).fetchone()
            if not existing_r:
                conn.execute(
                    """
                    INSERT INTO custom_repairs (
                        request_code, request_type, customer_name, phone, village_address,
                        ornament_type, metal, approx_weight, payment_mode, description, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rcode,
                        r["request_type"],
                        r["customer_name"],
                        r["phone"],
                        r["village_address"],
                        r["ornament_type"],
                        r["metal"],
                        str(r.get("approx_weight") or ""),
                        str(r.get("payment_mode") or "pay_at_shop"),
                        str(r.get("description") or ""),
                        str(r.get("status") or "pending"),
                        str(r.get("created_at") or now_str()),
                    ),
                )
                counts["custom_repairs"] += 1

        conn.commit()
        invalidate_cache()
        return counts
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


