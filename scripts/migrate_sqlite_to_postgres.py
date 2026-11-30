"""
migrate_sqlite_to_postgres.py

Chuyển toàn bộ dữ liệu từ SQLite (`tablereserve.db`) sang Neon.tech / PostgreSQL
theo đúng thứ tự khóa ngoại và đồng bộ sequence `id` cho từng bảng.

Chạy:
    .\\.venv\\Scripts\\python.exe -X utf8 scripts/migrate_sqlite_to_postgres.py
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Numeric, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import models  # noqa: F401,E402
from backend.database import Base, engine, ensure_schema_migrations  # noqa: E402

SQLITE_PATH = ROOT / "tablereserve.db"

TABLE_SEQUENCE = [
    ("users", models.User.__table__),
    ("customers", models.Customer.__table__),
    ("restaurants", models.Restaurant.__table__),
    ("branches", models.Branch.__table__),
    ("restaurant_photos", models.RestaurantPhoto.__table__),
    ("reviews", models.Review.__table__),
    ("articles", models.Article.__table__),
    ("reservations", models.Reservation.__table__),
]


def convert_value(col: Any, val: Any) -> Any:
    if val is None:
        return None
    col_type = col.type
    if isinstance(col_type, Boolean):
        return bool(val)
    if isinstance(col_type, DateTime):
        if isinstance(val, datetime):
            return val
        raw = str(val).strip().replace("Z", "")
        return datetime.fromisoformat(raw)
    if isinstance(col_type, (Float, Numeric)):
        return float(val)
    if hasattr(col_type, "enum_class") and col_type.enum_class is not None:
        return col_type.enum_class(val)
    return val


def main() -> None:
    if str(engine.url).startswith("sqlite"):
        raise RuntimeError(
            "DATABASE_URL vẫn đang trỏ về SQLite. Hãy đặt DATABASE_URL PostgreSQL trong .env."
        )
    if not SQLITE_PATH.exists():
        raise FileNotFoundError(f"Không tìm thấy SQLite DB: {SQLITE_PATH}")

    print("Đang kết nối tới:", engine.url.render_as_string(hide_password=True))
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()

    sq_conn = sqlite3.connect(SQLITE_PATH)
    sq_conn.row_factory = sqlite3.Row

    try:
        with engine.begin() as pg_conn:
            for table_name, table in TABLE_SEQUENCE:
                sqlite_rows = sq_conn.execute(f"SELECT * FROM {table_name} ORDER BY id").fetchall()
                payload: list[dict[str, Any]] = []
                for row in sqlite_rows:
                    row_dict = dict(row)
                    converted = {
                        col.name: convert_value(col, row_dict[col.name])
                        for col in table.columns
                        if col.name in row_dict
                    }
                    payload.append(converted)

                if payload:
                    stmt = pg_insert(table).values(payload)
                    update_cols = {
                        c.name: stmt.excluded[c.name]
                        for c in table.columns
                        if c.name != "id"
                    }
                    if update_cols:
                        stmt = stmt.on_conflict_do_update(
                            index_elements=["id"],
                            set_=update_cols,
                        )
                    else:
                        stmt = stmt.on_conflict_do_nothing(index_elements=["id"])
                    pg_conn.execute(stmt)

                pg_conn.execute(
                    text(
                        f"""
                        SELECT setval(
                            pg_get_serial_sequence('{table_name}', 'id'),
                            COALESCE((SELECT MAX(id) FROM {table_name}), 1),
                            (SELECT MAX(id) IS NOT NULL FROM {table_name})
                        )
                        """
                    )
                )

                pg_count = pg_conn.execute(
                    text(f"SELECT COUNT(*) FROM {table_name}")
                ).scalar_one()
                sq_count = len(sqlite_rows)
                print(f"  ✓ {table_name:<18} SQLite={sq_count:<4} Neon={pg_count:<4}")
                assert pg_count == sq_count, (
                    f"Lệch số dòng ở bảng {table_name}: SQLite={sq_count}, Neon={pg_count}"
                )
    finally:
        sq_conn.close()

    print("Hoàn tất chuyển dữ liệu và đồng bộ sequence sang Neon.tech PostgreSQL!")


if __name__ == "__main__":
    main()
