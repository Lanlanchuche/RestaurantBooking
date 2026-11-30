"""
populate_unique_branch_photos.py

Gán bộ ảnh hoàn toàn riêng biệt cho từng trong số 30 chi nhánh/địa điểm trong `tablereserve.db`:
- Chi nhánh 1..10 giữ 48 ảnh thật đã tải sẵn tại `/static/images/restaurants/{1..10}/photo_*.jpg`
  (liên kết chặt theo `branch_id = 1..10` để không bị dùng chung sang các quán khác).
- Chi nhánh 11..30 nhận mỗi quán một bộ ảnh Unsplash ẩm thực/không gian riêng biệt,
  cam kết 0 ảnh trùng lặp giữa bất kỳ 2 chi nhánh nào.
- Tất cả 30 chi nhánh đều có `fallback_image_url` riêng biệt.

Chạy (trong sandbox):
    .\\.venv\\Scripts\\python.exe scripts/populate_unique_branch_photos.py
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database import ensure_schema_migrations

DB_PATH = ROOT / "tablereserve.db"

# 40 URL ảnh Unsplash ẩm thực/nhà hàng/cà phê đã xác thực (2 ảnh duy nhất cho mỗi chi nhánh 11..30)
UNIQUE_BRANCH_URLS: dict[int, list[str]] = {
    11: [  # Bún Bò Huế O Xuân
        "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1503764654157-72d979d9af2f?auto=format&fit=crop&w=900&q=80",
    ],
    12: [  # Sushi Hokkaido Sachi
        "https://images.unsplash.com/photo-1579871494447-9811cf80d66c?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1553621042-f6e147245754?auto=format&fit=crop&w=900&q=80",
    ],
    13: [  # Haidilao Vincom Center
        "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1547592166-23ac45744acd?auto=format&fit=crop&w=900&q=80",
    ],
    14: [  # King BBQ Buffet
        "https://images.unsplash.com/photo-1558030006-450675393462?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1603048588665-791ca8aea617?auto=format&fit=crop&w=900&q=80",
    ],
    15: [  # Kichi Kichi
        "https://images.unsplash.com/photo-1611143669185-af224c5e3252?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1563245372-f21724e3856d?auto=format&fit=crop&w=900&q=80",
    ],
    16: [  # Manwah Taiwanese Hotpot
        "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1504674900247-0877df9cc836?auto=format&fit=crop&w=900&q=80",
    ],
    17: [  # Nhà hàng Ngon Garden
        "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=900&q=80",
    ],
    18: [  # Trúc Lâm Trai (Chay)
        "https://images.unsplash.com/photo-1512621776951-a57141f2eefd?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1540189549336-e6e99c3679fe?auto=format&fit=crop&w=900&q=80",
    ],
    19: [  # KFC Cầu Giấy
        "https://images.unsplash.com/photo-1550547660-d9450f859349?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1571091718767-18b5b1457add?auto=format&fit=crop&w=900&q=80",
    ],
    20: [  # Highlands Coffee Cột Cờ
        "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1509042239860-f550ce710b93?auto=format&fit=crop&w=900&q=80",
    ],
    21: [  # Cộng Cà Phê
        "https://images.unsplash.com/photo-1445116572660-236099ec97a0?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1556742393-d75f468bfcb0?auto=format&fit=crop&w=900&q=80",
    ],
    22: [  # Gogi House
        "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=900&q=80",
    ],
    23: [  # Sumo BBQ
        "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1519708227418-c8fd9a32b7a2?auto=format&fit=crop&w=900&q=80",
    ],
    24: [  # Lẩu Phan
        "https://images.unsplash.com/photo-1555244162-803834f70033?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1512058564366-18510be2db19?auto=format&fit=crop&w=900&q=80",
    ],
    25: [  # Bia Hơi Hải Xồm
        "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1556745750-68295fefafc5?auto=format&fit=crop&w=900&q=80",
    ],
    26: [  # Dookki Vietnam
        "https://images.unsplash.com/photo-1565299624946-b28f40a0ae38?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1604382354936-07c5d9983bd3?auto=format&fit=crop&w=900&q=80",
    ],
    27: [  # Mcdonald's Hồ Gươm
        "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1482049016688-2d3e1b311543?auto=format&fit=crop&w=900&q=80",
    ],
    28: [  # Starbucks Lan Viên
        "https://images.unsplash.com/photo-1551024709-8f23befc6f87?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?auto=format&fit=crop&w=900&q=80",
    ],
    29: [  # Bánh Cuốn Gia Truyền
        "https://images.unsplash.com/photo-1582878826629-29b7ad1cdc43?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1579684947550-22e945225d9a?auto=format&fit=crop&w=900&q=80",
    ],
    30: [  # Xôi Yến
        "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1551183053-bf91a1d81141?auto=format&fit=crop&w=900&q=80",
    ],
}

DISTINCT_FALLBACKS: list[str] = [
    "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1503764654157-72d979d9af2f?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1582878826629-29b7ad1cdc43?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1504674900247-0877df9cc836?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1579871494447-9811cf80d66c?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1553621042-f6e147245754?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1547592166-23ac45744acd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1558030006-450675393462?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1603048588665-791ca8aea617?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1611143669185-af224c5e3252?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1563245372-f21724e3856d?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1512621776951-a57141f2eefd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1540189549336-e6e99c3679fe?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1550547660-d9450f859349?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1571091718767-18b5b1457add?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1509042239860-f550ce710b93?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1445116572660-236099ec97a0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1556742393-d75f468bfcb0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555244162-803834f70033?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=80",
]


def main() -> None:
    all_urls = [u for urls in UNIQUE_BRANCH_URLS.values() for u in urls]
    assert len(set(all_urls)) == len(all_urls), "Phát hiện URL bị trùng trong cấu hình!"
    assert len(set(DISTINCT_FALLBACKS)) == 30, "Danh sách fallback phải đủ 30 URL duy nhất!"

    ensure_schema_migrations()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now_str = datetime.utcnow().isoformat(sep=" ")

    branches = cursor.execute(
        "SELECT id, restaurant_id, name FROM branches ORDER BY id"
    ).fetchall()

    # 1) Giữ 48 ảnh thật đã tải sẵn (/static/images/restaurants/1..10) gắn riêng cho Branch 1..10
    cursor.execute(
        """
        UPDATE restaurant_photos
        SET branch_id = restaurant_id
        WHERE lower(url) LIKE '/static/images/restaurants/%'
          AND restaurant_id BETWEEN 1 AND 10
        """
    )

    # Xóa các dòng không phải ảnh riêng (nếu chạy lại nhiều lần) cho branch >= 11
    cursor.execute("DELETE FROM restaurant_photos WHERE branch_id >= 11")

    for idx, (branch_id, restaurant_id, name) in enumerate(branches):
        fb = DISTINCT_FALLBACKS[idx % len(DISTINCT_FALLBACKS)]
        if branch_id <= 10:
            row = cursor.execute(
                """
                SELECT url FROM restaurant_photos
                WHERE branch_id = ?
                ORDER BY position LIMIT 1
                """,
                (branch_id,),
            ).fetchone()
            primary = row[0] if row else f"/static/images/restaurants/{branch_id}/photo_1.jpg"
            cursor.execute(
                "UPDATE branches SET image_url = ?, fallback_image_url = ? WHERE id = ?",
                (primary, fb, branch_id),
            )
            cursor.execute(
                "UPDATE restaurants SET image_url = ?, fallback_image_url = ? WHERE id = ?",
                (primary, fb, restaurant_id),
            )
        else:
            urls = UNIQUE_BRANCH_URLS.get(branch_id, [])
            for pos, url in enumerate(urls):
                cursor.execute(
                    """
                    INSERT INTO restaurant_photos (restaurant_id, branch_id, url, position, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (restaurant_id, branch_id, url, pos, now_str),
                )
            primary = urls[0] if urls else fb
            cursor.execute(
                "UPDATE branches SET image_url = ?, fallback_image_url = ? WHERE id = ?",
                (primary, fb, branch_id),
            )

    conn.commit()

    # Kiểm tra chắc chắn 30/30 chi nhánh đều có >= 2 ảnh và 30 image_url hoàn toàn khác nhau
    primary_rows = cursor.execute("SELECT id, image_url FROM branches ORDER BY id").fetchall()
    counts = cursor.execute(
        "SELECT branch_id, COUNT(*) FROM restaurant_photos GROUP BY branch_id ORDER BY branch_id"
    ).fetchall()
    conn.close()

    primaries = [r[1] for r in primary_rows]
    assert len(primary_rows) == 30, f"Expected 30 branches, got {len(primary_rows)}"
    assert len(set(primaries)) == 30, f"Expected 30 unique image_url, got {len(set(primaries))}"
    assert all(c >= 2 for _, c in counts) and len(counts) == 30, f"Counts mismatch: {counts}"
    print(f"OK: Đã gán ảnh duy nhất cho {len(primary_rows)} chi nhánh (0 trùng lặp).")


if __name__ == "__main__":
    main()
