"""Chuyển đổi toàn bộ đồ thị OSM trên Neon PostgreSQL (`osm_graph_caches`)
và các file local `backend/cache/osm_graphs/*.pkl` sang định dạng nén CSR
(`compact_csr_v1`) để Render 512 MB không phải import `shapely`/`osmnx`/`networkx`
khi khởi động.
"""

from __future__ import annotations

import gc
import pickle
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from backend import models
from backend.database import SessionLocal
from backend.services.dijkstra_service import (
    CACHE_DIR,
    COMPACT_FORMAT_TAG,
    CompactRoadGraph,
    serialize_graph_zlib,
)


def upgrade_neon_rows() -> None:
    db = SessionLocal()
    try:
        rows = (
            db.query(
                models.OsmGraphCache.id,
                models.OsmGraphCache.cache_key,
                models.OsmGraphCache.center_lat,
                models.OsmGraphCache.center_lon,
                models.OsmGraphCache.radius_m,
                models.OsmGraphCache.compressed_size_bytes,
                models.OsmGraphCache.raw_size_bytes,
            )
            .order_by(models.OsmGraphCache.cache_key.asc())
            .all()
        )
        print(f"Found {len(rows)} row(s) in Neon osm_graph_caches")
        for row_id, cache_key, c_lat, c_lon, c_radius, old_comp, old_raw in rows:
            blob = (
                db.query(models.OsmGraphCache.graph_zlib)
                .filter(models.OsmGraphCache.id == row_id)
                .scalar()
            )
            if not blob:
                continue
            raw_obj = pickle.loads(zlib.decompress(bytes(blob)))
            if isinstance(raw_obj, dict) and raw_obj.get("format") == COMPACT_FORMAT_TAG:
                print(f"  [SKIP] {cache_key} already {COMPACT_FORMAT_TAG} ({old_comp/1024:.0f} KB zlib)")
                del raw_obj, blob
                continue

            compact = CompactRoadGraph.from_sources(
                [raw_obj],
                center_lat=float(c_lat),
                center_lon=float(c_lon),
                radius_m=int(c_radius),
            )
            del raw_obj, blob
            gc.collect()

            new_blob, new_raw_len = serialize_graph_zlib(compact)
            db.query(models.OsmGraphCache).filter(models.OsmGraphCache.id == row_id).update(
                {
                    "nodes_count": compact.nodes_count,
                    "edges_count": compact.edges_count,
                    "raw_size_bytes": new_raw_len,
                    "compressed_size_bytes": len(new_blob),
                    "graph_zlib": new_blob,
                },
                synchronize_session=False,
            )
            db.commit()
            print(
                f"  [OK] {cache_key}: {compact.nodes_count} nodes, {compact.edges_count} edges | "
                f"raw {old_raw/1048576:.1f} MB -> {new_raw_len/1048576:.1f} MB | "
                f"zlib {old_comp/1024:.0f} KB -> {len(new_blob)/1024:.0f} KB"
            )
            del compact, new_blob
            gc.collect()
    finally:
        db.close()


def upgrade_local_pkls() -> None:
    if not CACHE_DIR.exists():
        return
    files = sorted(CACHE_DIR.glob("osm_*_*_*m.pkl"))
    print(f"Found {len(files)} local pkl file(s) in {CACHE_DIR}")
    for path in files:
        with open(path, "rb") as f:
            obj = pickle.load(f)
        if isinstance(obj, dict) and obj.get("format") == COMPACT_FORMAT_TAG:
            print(f"  [SKIP] {path.name} already {COMPACT_FORMAT_TAG}")
            del obj
            continue
        old_size = path.stat().st_size
        compact = CompactRoadGraph.from_sources([obj])
        del obj
        gc.collect()
        payload = compact.to_compact_dict()
        with open(path, "wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        new_size = path.stat().st_size
        print(
            f"  [OK] {path.name}: {compact.nodes_count} nodes, {compact.edges_count} edges | "
            f"{old_size/1048576:.1f} MB -> {new_size/1048576:.1f} MB"
        )
        del compact, payload
        gc.collect()


if __name__ == "__main__":
    upgrade_neon_rows()
    upgrade_local_pkls()
    print("DONE converting OSM graphs to compact_csr_v1.")
