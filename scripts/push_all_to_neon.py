"""
push_all_to_neon.py

Đẩy toàn bộ dữ liệu bộ nhớ đệm cục bộ lên Neon.tech PostgreSQL:
1. Toàn bộ link ảnh Google Maps từ `backend/cache/gmaps_photos_cache.json`
   vào bảng `restaurant_photos` và cập nhật `branches.image_url`,
   `branches.fallback_image_url`, `restaurants.image_url`,
   `restaurants.fallback_image_url`.
2. Toàn bộ các file đồ thị đường bộ OpenStreetMap (`.pkl`) trong
   `backend/cache/osm_graphs/` (nén zlib) vào bảng `osm_graph_caches`.
3. In báo cáo dung lượng mới của Neon PostgreSQL theo từng bảng.
"""

from __future__ import annotations

import json
import pickle
import re
import sys
import zlib
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import models  # noqa: E402
from backend.database import Base, engine, ensure_schema_migrations  # noqa: E402
from backend.services.gmaps_photo_service import (  # noqa: E402
    CACHE_FILE,
    MAX_PHOTOS,
    fallback_photo_for_branch,
    normalize_gmaps_photo_url,
)

OSM_DIR = ROOT / "backend" / "cache" / "osm_graphs"
_OSM_NAME_RE = re.compile(r"^osm_(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)_(\d+)m\.pkl$")


def _reset_serial_sequence(conn: Any, table_name: str) -> None:
    conn.execute(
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


def push_photos_to_neon() -> tuple[int, int]:
    if not CACHE_FILE.exists():
        print("Khong tim thay file cache anh Google Maps:", CACHE_FILE)
        return 0, 0

    raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    with engine.begin() as conn:
        branch_rows = conn.execute(
            text("SELECT id, restaurant_id FROM branches ORDER BY id ASC")
        ).fetchall()
        branch_map = {int(r[0]): int(r[1]) for r in branch_rows}

        photo_records: list[dict[str, Any]] = []
        branch_updates: list[dict[str, Any]] = []
        restaurant_primary: dict[int, tuple[str | None, str]] = {}

        for bid in sorted(branch_map):
            rid = branch_map[bid]
            entry = raw.get(str(bid)) or {}
            clean_urls: list[str] = []
            seen: set[str] = set()
            for u in entry.get("photos") or []:
                if not isinstance(u, str):
                    continue
                norm = normalize_gmaps_photo_url(u)
                if norm and norm not in seen:
                    seen.add(norm)
                    clean_urls.append(norm)
                if len(clean_urls) >= MAX_PHOTOS:
                    break

            for pos, url in enumerate(clean_urls):
                photo_records.append(
                    {
                        "restaurant_id": rid,
                        "branch_id": bid,
                        "url": url,
                        "position": pos,
                    }
                )

            primary_url = clean_urls[0] if clean_urls else None
            fallback_url = fallback_photo_for_branch(bid)
            branch_updates.append(
                {
                    "b_id": bid,
                    "img": primary_url,
                    "fb": fallback_url,
                }
            )
            if rid not in restaurant_primary or (
                restaurant_primary[rid][0] is None and primary_url is not None
            ):
                restaurant_primary[rid] = (primary_url, fallback_url)

        conn.execute(text("DELETE FROM restaurant_photos"))
        if photo_records:
            conn.execute(models.RestaurantPhoto.__table__.insert(), photo_records)
        _reset_serial_sequence(conn, "restaurant_photos")

        if branch_updates:
            conn.execute(
                text(
                    "UPDATE branches SET image_url = :img, fallback_image_url = :fb WHERE id = :b_id"
                ),
                branch_updates,
            )

        rest_updates = [
            {"r_id": rid, "img": imgs[0], "fb": imgs[1]}
            for rid, imgs in restaurant_primary.items()
        ]
        if rest_updates:
            conn.execute(
                text(
                    "UPDATE restaurants SET image_url = :img, fallback_image_url = :fb WHERE id = :r_id"
                ),
                rest_updates,
            )

    cached_branch_count = sum(1 for item in branch_updates if item["img"] is not None)
    print(
        f"✓ Ảnh Google Maps -> Neon: {len(photo_records)} ảnh cho {cached_branch_count}/{len(branch_updates)} chi nhánh"
    )
    return len(photo_records), cached_branch_count


def push_osm_graphs_to_neon() -> int:
    if not OSM_DIR.exists():
        print("Không tìm thấy thư mục đồ thị OSM:", OSM_DIR)
        return 0

    pkl_files = sorted(OSM_DIR.glob("osm_*_*_*m.pkl"))
    uploaded = 0
    for path in pkl_files:
        m = _OSM_NAME_RE.match(path.name)
        if not m:
            continue
        c_lat, c_lon, c_radius = float(m.group(1)), float(m.group(2)), int(m.group(3))
        raw_bytes = path.read_bytes()
        graph = pickle.loads(raw_bytes)
        nodes_count = len(graph.nodes)
        edges_count = len(graph.edges)
        compressed = zlib.compress(raw_bytes, level=6)

        stmt = pg_insert(models.OsmGraphCache.__table__).values(
            cache_key=path.name,
            center_lat=c_lat,
            center_lon=c_lon,
            radius_m=c_radius,
            nodes_count=nodes_count,
            edges_count=edges_count,
            raw_size_bytes=len(raw_bytes),
            compressed_size_bytes=len(compressed),
            graph_zlib=compressed,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["cache_key"],
            set_={
                "center_lat": stmt.excluded.center_lat,
                "center_lon": stmt.excluded.center_lon,
                "radius_m": stmt.excluded.radius_m,
                "nodes_count": stmt.excluded.nodes_count,
                "edges_count": stmt.excluded.edges_count,
                "raw_size_bytes": stmt.excluded.raw_size_bytes,
                "compressed_size_bytes": stmt.excluded.compressed_size_bytes,
                "graph_zlib": stmt.excluded.graph_zlib,
            },
        )
        with engine.begin() as conn:
            conn.execute(stmt)
            _reset_serial_sequence(conn, "osm_graph_caches")

        uploaded += 1
        print(
            f"✓ Đồ thị {path.name} -> Neon: {nodes_count} nodes, {edges_count} edges, "
            f"raw={round(len(raw_bytes)/1024, 1)} KB, zlib={round(len(compressed)/1024, 1)} KB"
        )
    return uploaded


def print_neon_size_report() -> None:
    with engine.connect() as conn:
        db_pretty = conn.execute(
            text("SELECT pg_size_pretty(pg_database_size(current_database()))")
        ).scalar()
        db_bytes = conn.execute(
            text("SELECT pg_database_size(current_database())")
        ).scalar()
        rows = conn.execute(
            text(
                "SELECT relname, pg_total_relation_size(c.oid), "
                "pg_size_pretty(pg_total_relation_size(c.oid)), "
                "pg_size_pretty(pg_relation_size(c.oid)), "
                "pg_size_pretty(pg_indexes_size(c.oid)) "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relkind = chr(114) "
                "ORDER BY pg_total_relation_size(c.oid) DESC"
            )
        ).fetchall()

        print(f"\n=== DUNG LƯỢNG NEON POSTGRESQL SAU KHI ĐẨY ===")
        print(f"DB_TOTAL: {db_pretty} ({db_bytes} bytes)")
        sum_bytes = 0
        for relname, total_b, total_p, data_p, idx_p in rows:
            sum_bytes += int(total_b)
            cnt = conn.execute(text(f"SELECT COUNT(*) FROM {relname}")).scalar()
            print(
                f"  {relname:<20} | rows={cnt:<5} | total={total_p:<10} | data={data_p:<10} | idx={idx_p}"
            )
        print(f"SUM_TABLES: {round(sum_bytes / 1024, 1)} KB ({round(sum_bytes / (1024 * 1024), 2)} MB)")


def main() -> None:
    if str(engine.url).startswith("sqlite"):
        raise RuntimeError("DATABASE_URL đang trỏ về SQLite, hãy kiểm tra file .env.")
    print("Đang kết nối tới:", engine.url.render_as_string(hide_password=True))
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()

    push_photos_to_neon()
    push_osm_graphs_to_neon()
    print_neon_size_report()


if __name__ == "__main__":
    main()
