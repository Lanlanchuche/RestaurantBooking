"""
migrate_articles_photos.py

- Thêm cột `restaurants.fallback_image_url`, chuyển các URL ảnh Unsplash cũ
  (đang nằm trong `image_url`) sang cột dự phòng, trả `image_url` về rỗng để
  script cào Google Maps điền ảnh thật.
- Tạo bảng `restaurant_photos` và `articles`.

Chạy: PYTHONUTF8=1 .venv/Scripts/python scripts/migrate_articles_photos.py
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "tablereserve.db"


def add_column(cursor: sqlite3.Cursor, table: str, column: str, ddl: str) -> None:
    existing = [row[1] for row in cursor.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        print(f"  + thêm cột {table}.{column}")


def main() -> None:
    connection = sqlite3.connect(DB_PATH)
    cursor = connection.cursor()

    print("Bảng restaurants:")
    add_column(cursor, "restaurants", "fallback_image_url", "VARCHAR(500)")

    # Ảnh Unsplash trước đây là ảnh dự phòng, không phải ảnh Google Maps thật.
    cursor.execute(
        """
        UPDATE restaurants
        SET fallback_image_url = COALESCE(fallback_image_url, image_url),
            image_url = NULL
        WHERE image_url IS NOT NULL
          AND image_url NOT LIKE '%googleusercontent.com%'
          AND image_url NOT LIKE '%ggpht.com%'
        """
    )
    print(f"  • đã chuyển ảnh cũ sang fallback: {cursor.rowcount} dòng")

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS restaurant_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER NOT NULL,
            url VARCHAR(1000) NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS ix_restaurant_photos_restaurant_id "
        "ON restaurant_photos (restaurant_id)"
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category VARCHAR(40) NOT NULL,
            title VARCHAR(300) NOT NULL,
            summary TEXT NOT NULL,
            content TEXT NOT NULL,
            thumbnail_url VARCHAR(1000),
            source_url VARCHAR(1000),
            created_at DATETIME NOT NULL
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS ix_articles_category ON articles (category)"
    )

    connection.commit()
    connection.close()
    print("Hoàn tất migrate articles + photos.")


if __name__ == "__main__":
    main()
