import json
import os
import re
import sqlite3
import ssl
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "kalikadevi.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")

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
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql: str, params=()):
        pg_sql = sql.replace("?", "%s")
        self._cur.execute(pg_sql, tuple(params) if params else ())
        return self

    def executemany(self, sql: str, seq):
        pg_sql = sql.replace("?", "%s")
        self._cur.executemany(pg_sql, [tuple(p) for p in seq])
        return self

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
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return PgCursorWrapper(self._conn.cursor())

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

    def close(self):
        self._conn.close()


def get_conn():
    if IS_POSTGRES:
        import pg8000.dbapi

        u = urllib.parse.urlparse(DATABASE_URL)
        qs = urllib.parse.parse_qs(u.query)
        use_ssl = qs.get("sslmode", [""])[0] in ("require", "verify-ca", "verify-full") or u.hostname not in ("localhost", "127.0.0.1")
        ssl_ctx = ssl.create_default_context() if use_ssl else None
        conn = pg8000.dbapi.connect(
            user=urllib.parse.unquote(u.username or ""),
            password=urllib.parse.unquote(u.password or ""),
            host=u.hostname or "localhost",
            port=u.port or 5432,
            database=u.path.lstrip("/"),
            ssl_context=ssl_ctx,
            timeout=10,
        )
        return PgConnWrapper(conn)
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


def _init_db_locked() -> None:
    conn = get_conn()
    cur = conn.cursor()

    # Fast path: if tables and seed already exist (e.g. Neon restart), skip DDL
    try:
        cur.execute("SELECT COUNT(*) FROM rates WHERE id = 1")
        r_cnt = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM products")
        p_cnt = cur.fetchone()[0]
        if r_cnt > 0 and p_cnt > 0:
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
    ]
    for stmt in statements:
        cur.execute(stmt)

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
                "/static/images/ornament-chains.jpg",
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
                "/static/images/ornament-silver.jpg",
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
                "/static/images/ornament-silver.jpg",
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
                "/static/images/ornament-bangles.jpg",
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
                "/static/images/ornament-necklace.jpg",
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
                "/static/images/ornament-necklace.jpg",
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

    conn.commit()
    conn.close()


def calculate_item_price(product: dict, rates: dict) -> dict:
    metal = product["metal"]
    weight = float(product["weight_grams"])
    making = float(product["making_charge"])

    if "24K" in metal:
        rate_per_gram = float(rates["gold_24k_10g"]) / 10.0
    elif "18K" in metal:
        rate_per_gram = float(rates["gold_18k_10g"]) / 10.0
    elif "Silver" in metal:
        rate_per_gram = float(rates["silver_1kg"]) / 1000.0
    else:
        # Default 22K Gold
        rate_per_gram = float(rates["gold_22k_10g"]) / 10.0

    metal_value = round(weight * rate_per_gram)
    estimated_total = round(metal_value + making)
    return {
        "rate_per_gram": round(rate_per_gram, 2),
        "metal_value": metal_value,
        "making_charge": round(making),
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
) -> dict:
    conn = get_conn()
    ts = now_str()
    conn.execute(
        """
        UPDATE rates
        SET gold_24k_10g = ?, gold_22k_10g = ?, gold_18k_10g = ?, silver_1kg = ?,
            source = ?, is_manual_override = ?, updated_at = ?
        WHERE id = 1
        """,
        (gold_24k_10g, gold_22k_10g, gold_18k_10g, silver_1kg, source, is_manual_override, ts),
    )
    conn.commit()
    conn.close()
    invalidate_cache()
    return get_rates()


def list_products(
    category: str | None = None,
    metal: str | None = None,
    query: str | None = None,
    rates: dict | None = None,
) -> list[dict]:
    rates = rates or get_rates()
    now = time.monotonic()
    if not category or category == "all":
        if (not metal or metal == "all") and not query:
            if _CACHE["products"] is not None and (now - _CACHE["products_ts"]) < CACHE_TTL:
                cached = [dict(r) for r in _CACHE["products"]]
                for r in cached:
                    r.update(calculate_item_price(r, rates))
                return cached

    conn = get_conn()
    sql = "SELECT * FROM products WHERE 1=1"
    params: list = []
    if category and category != "all":
        sql += " AND category = ?"
        params.append(category)
    if metal and metal != "all":
        sql += " AND metal LIKE ?"
        params.append(f"%{metal}%")
    if query:
        sql += " AND (name_en LIKE ? OR name_kn LIKE ? OR desc_en LIKE ? OR desc_kn LIKE ?)"
        q = f"%{query}%"
        params.extend([q, q, q, q])
    sql += " ORDER BY featured DESC, id ASC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()

    if (not category or category == "all") and (not metal or metal == "all") and not query:
        _CACHE["products"] = [dict(r) for r in rows]
        _CACHE["products_ts"] = now

    for r in rows:
        r.update(calculate_item_price(r, rates))
    return rows


def get_product(product_id: int) -> dict | None:
    rates = get_rates()
    conn = get_conn()
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d.update(calculate_item_price(d, rates))
    return d


def next_code(prefix: str, table: str, col: str) -> str:
    conn = get_conn()
    row = conn.execute(f"SELECT MAX(id) AS m FROM {table}").fetchone()
    conn.close()
    num = 1001 + (row["m"] or 0)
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
    total = 0.0
    for item in items:
        prod = get_product(int(item["product_id"]))
        if not prod:
            continue
        qty = max(1, int(item.get("quantity", 1)))
        line_total = prod["estimated_total"] * qty
        total += line_total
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
        raise ValueError("No valid ornaments in cart")

    order_code = next_code("KJ", "orders", "order_code")
    ts = now_str()
    conn = get_conn()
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
            customer_name.strip(),
            phone.strip(),
            village_address.strip(),
            payment_mode,
            delivery_mode,
            float(advance_amount or 0),
            advance_ref.strip(),
            json.dumps(enriched_items, ensure_ascii=False),
            round(total),
            rates["gold_22k_10g"],
            round(rates["silver_1kg"] / 1000.0, 2),
            notes.strip(),
            ts,
            ts,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM orders WHERE order_code = ?", (order_code,)).fetchone()
    conn.close()
    result = dict(row)
    result["items"] = json.loads(result["items_json"])
    return result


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
) -> dict:
    req_code = next_code("KR", "custom_repairs", "request_code")
    ts = now_str()
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO custom_repairs (
            request_code, request_type, customer_name, phone, village_address,
            ornament_type, metal, approx_weight, payment_mode, description, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            req_code,
            request_type,
            customer_name.strip(),
            phone.strip(),
            village_address.strip(),
            ornament_type.strip(),
            metal.strip(),
            approx_weight.strip(),
            payment_mode,
            description.strip(),
            ts,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM custom_repairs WHERE request_code = ?", (req_code,)).fetchone()
    conn.close()
    return dict(row)


def track_by_query(q: str) -> dict:
    clean = (q or "").strip()
    if not clean:
        return {"orders": [], "repairs": []}

    code_upper = clean.upper()
    digits = re.sub(r"\D", "", clean)
    conn = get_conn()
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


