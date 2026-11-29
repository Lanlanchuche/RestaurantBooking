"""
migrate_places.py

Bổ sung cột toạ độ/ảnh cho bảng `restaurants` (SQLite) mà không mất dữ liệu,
tạo bảng `reviews` và gán toạ độ Hà Nội thực tế cho từng nhà hàng dựa trên
chi nhánh đầu tiên của nhà hàng đó.

Chạy: PYTHONUTF8=1 .venv/Scripts/python scripts/migrate_places.py
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "tablereserve.db"

# Ảnh dự phòng khi Mapillary không có ảnh quanh quán.
FALLBACK_IMAGES = [
    "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=1200&q=80",
    "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=1200&q=80",
    "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=1200&q=80",
    "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=1200&q=80",
    "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=1200&q=80",
    "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=1200&q=80",
]

# Toạ độ trung tâm từng quận của Hà Nội, dùng khi chi nhánh chưa có toạ độ.
HANOI_DISTRICTS = {
    "hoan kiem": (21.0285, 105.8542),
    "hai ba trung": (21.0140, 105.8550),
    "ba dinh": (21.0340, 105.8140),
    "dong da": (21.0120, 105.8280),
    "cau giay": (21.0320, 105.7900),
    "tay ho": (21.0680, 105.8200),
    "hoang mai": (20.9760, 105.8460),
}


def add_column(cursor: sqlite3.Cursor, column: str, ddl: str) -> None:
    existing = [row[1] for row in cursor.execute("PRAGMA table_info(restaurants)")]
    if column not in existing:
        cursor.execute(f"ALTER TABLE restaurants ADD COLUMN {column} {ddl}")
        print(f"  + thêm cột restaurants.{column}")


def main() -> None:
    connection = sqlite3.connect(DB_PATH)
    cursor = connection.cursor()

    print("Bảng restaurants:")
    add_column(cursor, "latitude", "FLOAT")
    add_column(cursor, "longitude", "FLOAT")
    add_column(cursor, "image_url", "VARCHAR(500)")

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER NOT NULL,
            author_name VARCHAR(120) NOT NULL,
            rating FLOAT NOT NULL,
            comment TEXT NOT NULL,
            source VARCHAR(20) NOT NULL DEFAULT 'foody',
            created_at DATETIME NOT NULL,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS ix_reviews_restaurant_id ON reviews (restaurant_id)"
    )

    restaurants = cursor.execute(
        "SELECT id, name, address, latitude, longitude, image_url FROM restaurants ORDER BY id"
    ).fetchall()

    for index, (restaurant_id, name, address, lat, lng, image_url) in enumerate(restaurants):
        if lat is not None and lng is not None:
            continue

        coords = None
        branch = cursor.execute(
            """
            SELECT latitude, longitude, address FROM branches
            WHERE restaurant_id = ? AND latitude IS NOT NULL
            ORDER BY id LIMIT 1
            """,
            (restaurant_id,),
        ).fetchone()
        if branch:
            coords = (float(branch[0]), float(branch[1]))
        else:
            haystack = f"{address or ''} {name or ''}".lower()
            for district, district_coords in HANOI_DISTRICTS.items():
                if district in haystack:
                    coords = district_coords
                    break

        if coords is None:
            coords = (21.0285, 105.8542)

        cursor.execute(
            "UPDATE restaurants SET latitude = ?, longitude = ?, image_url = COALESCE(image_url, ?) WHERE id = ?",
            (coords[0], coords[1], FALLBACK_IMAGES[index % len(FALLBACK_IMAGES)], restaurant_id),
        )
        print(f"  • {name}: {coords[0]}, {coords[1]}")

    connection.commit()
    connection.close()
    print("Hoàn tất migrate.")


if __name__ == "__main__":
    main()
