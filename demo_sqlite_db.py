from __future__ import annotations

import re
import sqlite3
import time
from typing import Any, Iterable

_BLOCKED_KEYWORDS = re.compile(
    r"(?is)\b(attach|detach|pragma|vacuum|drop|alter|create|insert|update|delete|"
    r"replace|reindex|analyze)\b"
)
_SELECT_STAR = re.compile(r"(?is)\bselect\s+(distinct\s+)?\*[\s,]")
_SELECT_STAR_QUALIFIED = re.compile(r"(?is)\bselect\s+(distinct\s+)?[a-z_]\w*\.\*[\s,]")
_TABLE_REF = re.compile(r"(?is)\b(from|join)\s+([a-z_][\w]*)")


def setup_demo_db(path: str = "demo.db", *, check_same_thread: bool = False) -> sqlite3.Connection:
    """Create a small SQLite database with sample data."""
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.executescript(
        """
        PRAGMA foreign_keys=ON;

        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name   TEXT NOT NULL,
            email       TEXT NOT NULL UNIQUE,
            created_at  TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id   INTEGER PRIMARY KEY,
            name         TEXT NOT NULL,
            category     TEXT NOT NULL,
            price_cents  INTEGER NOT NULL
        );

        CREATE TABLE orders (
            order_id     INTEGER PRIMARY KEY,
            customer_id  INTEGER NOT NULL,
            order_date   TEXT NOT NULL,
            status       TEXT NOT NULL CHECK (status IN ('paid','cancelled','refunded')),
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        );

        CREATE TABLE order_items (
            order_item_id     INTEGER PRIMARY KEY,
            order_id          INTEGER NOT NULL,
            product_id        INTEGER NOT NULL,
            quantity          INTEGER NOT NULL CHECK (quantity > 0),
            unit_price_cents  INTEGER NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (product_id) REFERENCES products(product_id)
        );

        CREATE INDEX idx_orders_customer_date ON orders(customer_id, order_date);
        CREATE INDEX idx_order_items_order ON order_items(order_id);
        CREATE INDEX idx_order_items_product ON order_items(product_id);
        """
    )

    customers = [
        (1, "Ada Lovelace", "ada@example.com", "2025-01-05"),
        (2, "Grace Hopper", "grace@example.com", "2025-02-11"),
        (3, "Linus Torvalds", "linus@example.com", "2025-03-20"),
        (4, "Katherine Johnson", "katherine@example.com", "2025-04-02"),
        (5, "Margaret Hamilton", "margaret@example.com", "2025-04-18"),
    ]

    products = [
        (1, "Notebook", "stationery", 599),
        (2, "Pen", "stationery", 199),
        (3, "Coffee Beans", "grocery", 1299),
        (4, "USB-C Cable", "electronics", 899),
        (5, "Headphones", "electronics", 4999),
    ]

    orders = [
        (1001, 1, "2025-05-01", "paid"),
        (1002, 1, "2025-06-15", "paid"),
        (1003, 2, "2025-06-18", "cancelled"),
        (1004, 2, "2025-07-03", "paid"),
        (1005, 3, "2025-07-21", "paid"),
        (1006, 4, "2025-08-02", "paid"),
        (1007, 4, "2025-08-12", "refunded"),
        (1008, 5, "2025-09-05", "paid"),
    ]

    order_items = [
        (1, 1001, 1, 2, 599),
        (2, 1001, 2, 3, 199),
        (3, 1002, 5, 1, 4999),
        (4, 1003, 3, 2, 1299),
        (5, 1004, 3, 1, 1299),
        (6, 1004, 4, 2, 899),
        (7, 1005, 2, 10, 199),
        (8, 1006, 5, 1, 4999),
        (9, 1007, 5, 1, 4999),
        (10, 1008, 4, 3, 899),
    ]

    cur.executemany("INSERT INTO customers VALUES (?,?,?,?)", customers)
    cur.executemany("INSERT INTO products VALUES (?,?,?,?)", products)
    cur.executemany("INSERT INTO orders VALUES (?,?,?,?)", orders)
    cur.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", order_items)

    conn.commit()
    return conn


def schema_summary(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Return a compact schema summary (table -> list of columns)."""
    tables = [
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    out: dict[str, list[dict[str, Any]]] = {}
    for t in tables:
        cols: list[dict[str, Any]] = []
        for r in conn.execute(f"PRAGMA table_info({t})"):
            cols.append(
                {
                    "name": r["name"],
                    "type": r["type"],
                    "notnull": bool(r["notnull"]),
                    "pk": bool(r["pk"]),
                }
            )
        out[t] = cols
    return out


def _extract_cte_names(sql: str) -> set[str]:
    names = set(re.findall(r"(?is)\bwith\s+([a-z_]\w*)\s+as\s*\(", sql))
    names.update(re.findall(r"(?is),\s*([a-z_]\w*)\s+as\s*\(", sql))
    return names


def _extract_table_names(sql: str) -> set[str]:
    return {m.group(2) for m in _TABLE_REF.finditer(sql)}


def _normalize_sql(sql: str) -> str:
    s = (sql or "").strip()
    if not s:
        raise ValueError("Empty SQL")
    if ";" in s[:-1]:
        raise ValueError("Multiple statements are not allowed")
    if s.endswith(";"):
        s = s[:-1].rstrip()
    return s


def _validate_readonly_sql(
    sql: str,
    *,
    allowed_tables: Iterable[str] | None = None,
    disallowed_columns: Iterable[str] | None = None,
) -> str:
    s = _normalize_sql(sql)
    if not re.match(r"(?is)^(with|select)\b", s):
        raise ValueError("Only SELECT queries (optionally starting with WITH) are allowed")
    if _BLOCKED_KEYWORDS.search(s):
        raise ValueError("Disallowed keyword detected")
    if _SELECT_STAR.search(s) or _SELECT_STAR_QUALIFIED.search(s):
        raise ValueError("SELECT * is not allowed")

    if disallowed_columns:
        for col in disallowed_columns:
            if re.search(rf"(?is)\b{re.escape(col)}\b", s):
                raise ValueError(f"Disallowed column detected: {col}")

    if allowed_tables:
        allowed_set = {t.lower() for t in allowed_tables}
        ctes = {c.lower() for c in _extract_cte_names(s)}
        found = {t.lower() for t in _extract_table_names(s)}
        disallowed = sorted(t for t in found if t not in allowed_set and t not in ctes)
        if disallowed:
            raise ValueError(f"Disallowed table(s): {', '.join(disallowed)}")
    return s


def safe_execute_sqlite(
    conn: sqlite3.Connection,
    sql: str,
    params: dict[str, Any] | None = None,
    *,
    hard_limit: int = 200,
    timeout_seconds: float = 2.0,
    allowed_tables: Iterable[str] | None = None,
    disallowed_columns: Iterable[str] | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Execute read-only SQL with a hard limit and timeout."""
    if params is None:
        params = {}

    s = _validate_readonly_sql(
        sql,
        allowed_tables=allowed_tables,
        disallowed_columns=disallowed_columns,
    )

    wrapped_sql = "SELECT * FROM (" + s + ") AS __q LIMIT :__hard_limit"
    exec_params = dict(params)
    exec_params["__hard_limit"] = int(hard_limit)

    start = time.time()

    def progress_handler() -> int:
        return 1 if (time.time() - start) > timeout_seconds else 0

    conn.set_progress_handler(progress_handler, 10_000)
    try:
        cur = conn.execute(wrapped_sql, exec_params)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []
        return cols, [dict(r) for r in rows]
    finally:
        conn.set_progress_handler(None, 0)
