"""
dijkstra_service.py

Dịch vụ tính toán khoảng cách đường bộ và tìm các chi nhánh nhà hàng gần nhất.
Sử dụng đồ thị nén CSR (`CompactRoadGraph`, format `compact_csr_v1`) chỉ bằng
`array` chuẩn của Python + `heapq` + lưới không gian 0.01°, giảm RAM từ ~350 MB
(3 bản sao `nx.MultiDiGraph` + `shapely.LineString`) xuống còn ~7-12 MB mà vẫn
giữ đầy đủ đường cong phố và tên đường thực tế.
Tự động chuyển sang khoảng cách Haversine khi tọa độ ngoài vùng phủ cache.
"""

from __future__ import annotations

import asyncio
import gc
import heapq
import logging
import math
import os
import pickle
import re
import zlib
from array import array
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable, Sequence

logger = logging.getLogger(__name__)

# Các hằng số cấu hình cơ bản
MAX_NEARBY_BRANCHES: int = 1500
OSM_GRAPH_RADIUS_METERS: int = 10_000
MAX_SNAP_DISTANCE_METERS: float = 1_800.0
ROAD_NETWORK_TYPE: str = "drive"
CACHE_DIR: Path = Path("backend/cache/osm_graphs")
COMPACT_FORMAT_TAG: str = "compact_csr_v1"
_GRID_SCALE: float = 100.0  # ô lưới ~1.1 km
_MAX_COORD_CACHE_SIZE: int = 2048
_INF: float = float("inf")

_MERGED_GRAPH: CompactRoadGraph | None = None
_COORD_NODE_CACHE: OrderedDict[tuple[int, float, float], int] = OrderedDict()
_CACHE_FILE_RE = re.compile(r"^osm_(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)_(\d+)m\.pkl$")


class NodeOutOfRangeError(ValueError):
    """Tọa độ nằm ngoài vùng phủ đồ thị đường bộ."""


class PathNotFoundError(ValueError):
    """Không tìm thấy đường đi giữa hai node trên đồ thị."""


def _haversine(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Tính khoảng cách đường tròn lớn giữa hai tọa độ GPS theo đơn vị mét."""
    earth_radius_m = 6_371_008.8

    lat1_f = float(lat1)
    lon1_f = float(lon1)
    lat2_f = float(lat2)
    lon2_f = float(lon2)

    phi1 = math.radians(lat1_f)
    phi2 = math.radians(lat2_f)
    delta_phi = math.radians(lat2_f - lat1_f)
    delta_lambda = math.radians(lon2_f - lon1_f)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

    return earth_radius_m * c


def _extract_edge_name(raw_name: Any) -> str:
    if isinstance(raw_name, list):
        raw_name = raw_name[0] if raw_name else ""
    if not raw_name:
        return ""
    return str(raw_name).strip()


def _extract_curved_points(geom: Any) -> list[tuple[float, float]] | None:
    if geom is None or not hasattr(geom, "coords"):
        return None
    try:
        pts = list(geom.coords)
    except Exception:  # noqa: BLE001
        return None
    if len(pts) <= 2:
        return None
    return [(float(lat_val), float(lon_val)) for lon_val, lat_val in pts]


class CompactRoadGraph:
    """Đồ thị đường bộ nén CSR siêu nhẹ (~7-12 MB RAM cho >50k node, >120k cạnh)."""

    __slots__ = (
        "node_ids",
        "node_lat",
        "node_lon",
        "fwd_offsets",
        "fwd_targets",
        "fwd_lengths",
        "fwd_names",
        "fwd_geom_offsets",
        "geom_coords",
        "rev_offsets",
        "rev_sources",
        "rev_lengths",
        "rev_fwd_edge",
        "street_names",
        "grid",
        "center_lat",
        "center_lon",
        "radius_m",
    )

    def __init__(
        self,
        node_ids: array,
        node_lat: array,
        node_lon: array,
        fwd_offsets: array,
        fwd_targets: array,
        fwd_lengths: array,
        fwd_names: array,
        fwd_geom_offsets: array,
        geom_coords: array,
        street_names: list[str],
        center_lat: float = 21.0285,
        center_lon: float = 105.8542,
        radius_m: int = OSM_GRAPH_RADIUS_METERS,
    ) -> None:
        self.node_ids = node_ids
        self.node_lat = node_lat
        self.node_lon = node_lon
        self.fwd_offsets = fwd_offsets
        self.fwd_targets = fwd_targets
        self.fwd_lengths = fwd_lengths
        self.fwd_names = fwd_names
        self.fwd_geom_offsets = fwd_geom_offsets
        self.geom_coords = geom_coords
        self.street_names = street_names
        self.center_lat = float(center_lat)
        self.center_lon = float(center_lon)
        self.radius_m = int(radius_m)

        self.rev_offsets, self.rev_sources, self.rev_lengths, self.rev_fwd_edge = (
            self._build_reverse_csr()
        )
        self.grid = self._build_spatial_grid()

    @property
    def nodes_count(self) -> int:
        return len(self.node_lat)

    @property
    def edges_count(self) -> int:
        return len(self.fwd_targets)

    # Compatibility shim for callers reading len(g.nodes) / len(g.edges)
    @property
    def nodes(self) -> range:
        return range(len(self.node_lat))

    @property
    def edges(self) -> range:
        return range(len(self.fwd_targets))

    def _build_reverse_csr(self) -> tuple[array, array, array, array]:
        n = len(self.node_lat)
        m = len(self.fwd_targets)
        counts = array("I", [0]) * n
        fwd_targets = self.fwd_targets
        for e in range(m):
            counts[fwd_targets[e]] += 1

        rev_offsets = array("I", [0]) * (n + 1)
        acc = 0
        for i in range(n):
            rev_offsets[i] = acc
            acc += counts[i]
        rev_offsets[n] = acc

        cursor = array("I", rev_offsets[:-1])
        rev_sources = array("I", [0]) * m
        rev_lengths = array("f", [0.0]) * m
        rev_fwd_edge = array("I", [0]) * m

        fwd_offsets = self.fwd_offsets
        fwd_lengths = self.fwd_lengths
        for u in range(n):
            start = fwd_offsets[u]
            end = fwd_offsets[u + 1]
            for e in range(start, end):
                v = fwd_targets[e]
                pos = cursor[v]
                cursor[v] = pos + 1
                rev_sources[pos] = u
                rev_lengths[pos] = fwd_lengths[e]
                rev_fwd_edge[pos] = e

        return rev_offsets, rev_sources, rev_lengths, rev_fwd_edge

    def _build_spatial_grid(self) -> dict[tuple[int, int], array]:
        buckets: dict[tuple[int, int], list[int]] = {}
        node_lat = self.node_lat
        node_lon = self.node_lon
        for idx in range(len(node_lat)):
            key = (
                int(math.floor(node_lat[idx] * _GRID_SCALE)),
                int(math.floor(node_lon[idx] * _GRID_SCALE)),
            )
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = [idx]
            else:
                bucket.append(idx)
        return {k: array("I", v) for k, v in buckets.items()}

    def nearest_node_idx(
        self,
        lat: float,
        lon: float,
        max_snap_m: float = MAX_SNAP_DISTANCE_METERS,
    ) -> int:
        n = len(self.node_lat)
        if n == 0:
            raise NodeOutOfRangeError("Đồ thị không có node tọa độ hợp lệ.")

        lat_f = float(lat)
        lon_f = float(lon)
        cache_key = None
        if max_snap_m == MAX_SNAP_DISTANCE_METERS:
            cache_key = (id(self), round(lat_f, 5), round(lon_f, 5))
            cached = _COORD_NODE_CACHE.get(cache_key)
            if cached is not None:
                _COORD_NODE_CACHE.move_to_end(cache_key)
                return cached

        cos_lat = math.cos(math.radians(lat_f))
        node_lat = self.node_lat
        node_lon = self.node_lon
        cy = int(math.floor(lat_f * _GRID_SCALE))
        cx = int(math.floor(lon_f * _GRID_SCALE))

        best_idx = -1
        best_d2 = _INF
        grid = self.grid

        # Tìm nhanh theo ô lưới 3x3 (~3.3 km), mở rộng 5x5 nếu thưa
        for ring in (1, 2):
            for dy_cell in range(-ring, ring + 1):
                for dx_cell in range(-ring, ring + 1):
                    if ring == 2 and abs(dy_cell) <= 1 and abs(dx_cell) <= 1:
                        continue
                    bucket = grid.get((cy + dy_cell, cx + dx_cell))
                    if bucket is None:
                        continue
                    for idx in bucket:
                        dy = node_lat[idx] - lat_f
                        dx = (node_lon[idx] - lon_f) * cos_lat
                        d2 = dy * dy + dx * dx
                        if d2 < best_d2:
                            best_d2 = d2
                            best_idx = idx
            if best_idx >= 0:
                break

        if best_idx < 0:
            # Fallback quét toàn bộ nếu điểm quá xa mọi ô lưới
            for idx in range(n):
                dy = node_lat[idx] - lat_f
                dx = (node_lon[idx] - lon_f) * cos_lat
                d2 = dy * dy + dx * dx
                if d2 < best_d2:
                    best_d2 = d2
                    best_idx = idx

        if best_idx < 0:
            raise NodeOutOfRangeError("Đồ thị không có node tọa độ hợp lệ.")

        if _haversine(lat_f, lon_f, node_lat[best_idx], node_lon[best_idx]) > max_snap_m:
            raise NodeOutOfRangeError(
                f"Tọa độ ({lat_f}, {lon_f}) nằm ngoài vùng phủ đồ thị đường bộ (> {max_snap_m}m)."
            )

        if cache_key is not None:
            _COORD_NODE_CACHE[cache_key] = best_idx
            while len(_COORD_NODE_CACHE) > _MAX_COORD_CACHE_SIZE:
                _COORD_NODE_CACHE.popitem(last=False)

        return best_idx

    def single_source_lengths(self, source_idx: int, undirected: bool = False) -> array:
        n = len(self.node_lat)
        dist = array("d", [_INF]) * n
        dist[source_idx] = 0.0
        heap: list[tuple[float, int]] = [(0.0, source_idx)]

        fwd_offsets = self.fwd_offsets
        fwd_targets = self.fwd_targets
        fwd_lengths = self.fwd_lengths
        rev_offsets = self.rev_offsets
        rev_sources = self.rev_sources
        rev_lengths = self.rev_lengths

        heappop = heapq.heappop
        heappush = heapq.heappush

        while heap:
            d, u = heappop(heap)
            if d > dist[u]:
                continue
            start = fwd_offsets[u]
            end = fwd_offsets[u + 1]
            for e in range(start, end):
                v = fwd_targets[e]
                nd = d + fwd_lengths[e]
                if nd < dist[v]:
                    dist[v] = nd
                    heappush(heap, (nd, v))
            if undirected:
                r_start = rev_offsets[u]
                r_end = rev_offsets[u + 1]
                for e in range(r_start, r_end):
                    v = rev_sources[e]
                    nd = d + rev_lengths[e]
                    if nd < dist[v]:
                        dist[v] = nd
                        heappush(heap, (nd, v))

        return dist

    def shortest_path_indices(
        self,
        source_idx: int,
        target_idx: int,
        undirected: bool = False,
    ) -> list[int]:
        if source_idx == target_idx:
            return [source_idx]

        n = len(self.node_lat)
        dist = array("d", [_INF]) * n
        parent = array("i", [-1]) * n
        dist[source_idx] = 0.0
        heap: list[tuple[float, int]] = [(0.0, source_idx)]

        fwd_offsets = self.fwd_offsets
        fwd_targets = self.fwd_targets
        fwd_lengths = self.fwd_lengths
        rev_offsets = self.rev_offsets
        rev_sources = self.rev_sources
        rev_lengths = self.rev_lengths

        heappop = heapq.heappop
        heappush = heapq.heappush
        found = False

        while heap:
            d, u = heappop(heap)
            if d > dist[u]:
                continue
            if u == target_idx:
                found = True
                break
            start = fwd_offsets[u]
            end = fwd_offsets[u + 1]
            for e in range(start, end):
                v = fwd_targets[e]
                nd = d + fwd_lengths[e]
                if nd < dist[v]:
                    dist[v] = nd
                    parent[v] = u
                    heappush(heap, (nd, v))
            if undirected:
                r_start = rev_offsets[u]
                r_end = rev_offsets[u + 1]
                for e in range(r_start, r_end):
                    v = rev_sources[e]
                    nd = d + rev_lengths[e]
                    if nd < dist[v]:
                        dist[v] = nd
                        parent[v] = u
                        heappush(heap, (nd, v))

        if not found:
            raise PathNotFoundError(
                f"Không có đường đi từ node {source_idx} tới {target_idx}."
            )

        path: list[int] = []
        cur = target_idx
        while cur != -1:
            path.append(cur)
            if cur == source_idx:
                break
            cur = parent[cur]
        path.reverse()
        return path

    def edge_route_segment(
        self,
        u_idx: int,
        v_idx: int,
    ) -> tuple[float, str | None, list[list[float]]]:
        best_e = -1
        best_len = _INF
        reversed_dir = False

        fwd_offsets = self.fwd_offsets
        fwd_targets = self.fwd_targets
        fwd_lengths = self.fwd_lengths
        for e in range(fwd_offsets[u_idx], fwd_offsets[u_idx + 1]):
            if fwd_targets[e] == v_idx and fwd_lengths[e] < best_len:
                best_len = fwd_lengths[e]
                best_e = e

        if best_e < 0:
            rev_offsets = self.rev_offsets
            rev_sources = self.rev_sources
            rev_lengths = self.rev_lengths
            rev_fwd_edge = self.rev_fwd_edge
            for r in range(rev_offsets[u_idx], rev_offsets[u_idx + 1]):
                if rev_sources[r] == v_idx and rev_lengths[r] < best_len:
                    best_len = rev_lengths[r]
                    best_e = rev_fwd_edge[r]
                    reversed_dir = True

        if best_e < 0:
            pts = [
                [round(float(self.node_lat[u_idx]), 6), round(float(self.node_lon[u_idx]), 6)],
                [round(float(self.node_lat[v_idx]), 6), round(float(self.node_lon[v_idx]), 6)],
            ]
            return 0.0, None, pts

        name_idx = self.fwd_names[best_e]
        street = self.street_names[name_idx] if 0 < name_idx < len(self.street_names) else None

        g_start = self.fwd_geom_offsets[best_e]
        g_end = self.fwd_geom_offsets[best_e + 1]
        if g_end > g_start:
            coords = self.geom_coords
            pts = [
                [round(float(coords[k]), 6), round(float(coords[k + 1]), 6)]
                for k in range(g_start, g_end, 2)
            ]
            if reversed_dir:
                pts.reverse()
        else:
            pts = [
                [round(float(self.node_lat[u_idx]), 6), round(float(self.node_lon[u_idx]), 6)],
                [round(float(self.node_lat[v_idx]), 6), round(float(self.node_lon[v_idx]), 6)],
            ]

        return float(best_len), (street or None), pts

    def to_compact_dict(self) -> dict[str, Any]:
        return {
            "format": COMPACT_FORMAT_TAG,
            "node_ids": self.node_ids.tobytes(),
            "node_lat": self.node_lat.tobytes(),
            "node_lon": self.node_lon.tobytes(),
            "fwd_offsets": self.fwd_offsets.tobytes(),
            "fwd_targets": self.fwd_targets.tobytes(),
            "fwd_lengths": self.fwd_lengths.tobytes(),
            "fwd_names": self.fwd_names.tobytes(),
            "fwd_geom_offsets": self.fwd_geom_offsets.tobytes(),
            "geom_coords": self.geom_coords.tobytes(),
            "street_names": self.street_names,
            "center_lat": self.center_lat,
            "center_lon": self.center_lon,
            "radius_m": self.radius_m,
        }

    @classmethod
    def from_compact_dict(cls, data: dict[str, Any]) -> CompactRoadGraph:
        def _arr(typecode: str, raw: bytes) -> array:
            a = array(typecode)
            a.frombytes(raw)
            return a

        return cls(
            node_ids=_arr("q", data["node_ids"]),
            node_lat=_arr("f", data["node_lat"]),
            node_lon=_arr("f", data["node_lon"]),
            fwd_offsets=_arr("I", data["fwd_offsets"]),
            fwd_targets=_arr("I", data["fwd_targets"]),
            fwd_lengths=_arr("f", data["fwd_lengths"]),
            fwd_names=_arr("I", data["fwd_names"]),
            fwd_geom_offsets=_arr("I", data["fwd_geom_offsets"]),
            geom_coords=_arr("f", data["geom_coords"]),
            street_names=list(data.get("street_names") or [""]),
            center_lat=float(data.get("center_lat", 21.0285)),
            center_lon=float(data.get("center_lon", 105.8542)),
            radius_m=int(data.get("radius_m", OSM_GRAPH_RADIUS_METERS)),
        )

    @classmethod
    def from_sources(
        cls,
        sources: Iterable[Any],
        center_lat: float = 21.0285,
        center_lon: float = 105.8542,
        radius_m: int = OSM_GRAPH_RADIUS_METERS,
    ) -> CompactRoadGraph:
        """Gộp tuần tự một hoặc nhiều đồ thị (`CompactRoadGraph` hoặc `nx.MultiDiGraph`)."""
        id_to_idx: dict[int, int] = {}
        node_ids = array("q")
        node_lat = array("f")
        node_lon = array("f")

        name_to_idx: dict[str, int] = {"": 0}
        street_names: list[str] = [""]

        # (u_idx, v_idx) -> (length_m, name_idx, curved_pts_or_None)
        edge_map: dict[tuple[int, int], tuple[float, int, list[tuple[float, float]] | None]] = {}

        def _get_name_idx(name: str) -> int:
            if not name:
                return 0
            idx = name_to_idx.get(name)
            if idx is None:
                idx = len(street_names)
                name_to_idx[name] = idx
                street_names.append(name)
            return idx

        for src in sources:
            if isinstance(src, CompactRoadGraph):
                local_map: dict[int, int] = {}
                for li in range(src.nodes_count):
                    osm_id = int(src.node_ids[li])
                    gi = id_to_idx.get(osm_id)
                    if gi is None:
                        gi = len(node_ids)
                        id_to_idx[osm_id] = gi
                        node_ids.append(osm_id)
                        node_lat.append(src.node_lat[li])
                        node_lon.append(src.node_lon[li])
                    local_map[li] = gi

                for lu in range(src.nodes_count):
                    gu = local_map[lu]
                    for e in range(src.fwd_offsets[lu], src.fwd_offsets[lu + 1]):
                        gv = local_map[src.fwd_targets[e]]
                        length = float(src.fwd_lengths[e])
                        key = (gu, gv)
                        existing = edge_map.get(key)
                        if existing is not None and existing[0] <= length:
                            continue
                        n_idx_local = src.fwd_names[e]
                        s_name = src.street_names[n_idx_local] if 0 < n_idx_local < len(src.street_names) else ""
                        g_start = src.fwd_geom_offsets[e]
                        g_end = src.fwd_geom_offsets[e + 1]
                        curved = None
                        if g_end > g_start:
                            coords = src.geom_coords
                            curved = [
                                (float(coords[k]), float(coords[k + 1]))
                                for k in range(g_start, g_end, 2)
                            ]
                        edge_map[key] = (length, _get_name_idx(s_name), curved)
            else:
                # Legacy NetworkX MultiDiGraph / DiGraph
                for nid, data in src.nodes(data=True):
                    ny = data.get("y")
                    nx_lon = data.get("x")
                    if ny is None or nx_lon is None:
                        continue
                    osm_id = int(nid)
                    if osm_id not in id_to_idx:
                        id_to_idx[osm_id] = len(node_ids)
                        node_ids.append(osm_id)
                        node_lat.append(float(ny))
                        node_lon.append(float(nx_lon))

                for u, v, data in src.edges(data=True):
                    gu = id_to_idx.get(int(u))
                    gv = id_to_idx.get(int(v))
                    if gu is None or gv is None:
                        continue
                    length = float(data.get("length", 0.0) or 0.0)
                    key = (gu, gv)
                    existing = edge_map.get(key)
                    if existing is not None and existing[0] <= length:
                        continue
                    s_name = _extract_edge_name(data.get("name"))
                    curved = _extract_curved_points(data.get("geometry"))
                    edge_map[key] = (length, _get_name_idx(s_name), curved)

            del src
            gc.collect()

        n = len(node_ids)
        adj_buckets: list[list[tuple[int, float, int, list[tuple[float, float]] | None]]] = [
            [] for _ in range(n)
        ]
        for (gu, gv), (length, n_idx, curved) in edge_map.items():
            adj_buckets[gu].append((gv, length, n_idx, curved))
        edge_map.clear()
        del edge_map

        fwd_offsets = array("I", [0]) * (n + 1)
        fwd_targets = array("I")
        fwd_lengths = array("f")
        fwd_names = array("I")
        fwd_geom_offsets = array("I", [0])
        geom_coords = array("f")

        edge_counter = 0
        for u in range(n):
            fwd_offsets[u] = edge_counter
            for gv, length, n_idx, curved in adj_buckets[u]:
                fwd_targets.append(gv)
                fwd_lengths.append(length)
                fwd_names.append(n_idx)
                if curved:
                    for clat, clon in curved:
                        geom_coords.append(clat)
                        geom_coords.append(clon)
                fwd_geom_offsets.append(len(geom_coords))
                edge_counter += 1
            adj_buckets[u] = []
        fwd_offsets[n] = edge_counter
        del adj_buckets, id_to_idx, name_to_idx
        gc.collect()

        return cls(
            node_ids=node_ids,
            node_lat=node_lat,
            node_lon=node_lon,
            fwd_offsets=fwd_offsets,
            fwd_targets=fwd_targets,
            fwd_lengths=fwd_lengths,
            fwd_names=fwd_names,
            fwd_geom_offsets=fwd_geom_offsets,
            geom_coords=geom_coords,
            street_names=street_names,
            center_lat=center_lat,
            center_lon=center_lon,
            radius_m=radius_m,
        )


def serialize_graph_zlib(graph: Any) -> tuple[bytes, int]:
    """Chuyển đồ thị sang nhị phân compact_csr_v1 nén zlib (bytes_zlib, raw_size_bytes)."""
    if isinstance(graph, CompactRoadGraph):
        payload = graph.to_compact_dict()
    elif isinstance(graph, dict) and graph.get("format") == COMPACT_FORMAT_TAG:
        payload = graph
    else:
        compact = CompactRoadGraph.from_sources([graph])
        payload = compact.to_compact_dict()
    raw = pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL)
    return zlib.compress(raw, level=6), len(raw)


def deserialize_graph_zlib(blob: bytes) -> CompactRoadGraph:
    """Giải nén đồ thị từ BYTEA nén zlib trong Neon; ưu tiên compact_csr_v1 (không import shapely/osmnx)."""
    raw = zlib.decompress(bytes(blob))
    obj = pickle.loads(raw)
    del raw
    if isinstance(obj, CompactRoadGraph):
        return obj
    if isinstance(obj, dict) and obj.get("format") == COMPACT_FORMAT_TAG:
        return CompactRoadGraph.from_compact_dict(obj)
    # Fallback nếu gặp bản pickle cũ dạng nx.MultiDiGraph — chuyển ngay sang CompactRoadGraph
    compact = CompactRoadGraph.from_sources([obj])
    del obj
    gc.collect()
    return compact


def _iter_neon_graph_rows():
    """Đọc và giải phóng TỪNG đồ thị một từ bảng osm_graph_caches trên Neon để tránh nhân đôi RAM."""
    try:
        from backend import models
        from backend.database import SessionLocal

        db = SessionLocal()
        try:
            meta_rows = (
                db.query(
                    models.OsmGraphCache.id,
                    models.OsmGraphCache.cache_key,
                    models.OsmGraphCache.center_lat,
                    models.OsmGraphCache.center_lon,
                    models.OsmGraphCache.radius_m,
                )
                .order_by(models.OsmGraphCache.cache_key.asc())
                .all()
            )
            for row_id, cache_key, c_lat, c_lon, c_radius in meta_rows:
                blob = (
                    db.query(models.OsmGraphCache.graph_zlib)
                    .filter(models.OsmGraphCache.id == row_id)
                    .scalar()
                )
                if not blob:
                    continue
                g = deserialize_graph_zlib(blob)
                g.center_lat = float(c_lat)
                g.center_lon = float(c_lon)
                g.radius_m = int(c_radius)
                del blob
                logger.debug("Đã nạp tạm đồ thị %s từ Neon (%d nodes).", cache_key, g.nodes_count)
                yield g
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được bảng osm_graph_caches từ Neon (%s).", exc)


def _iter_local_pkl_graphs():
    """Đọc tuần tự từng file cache local để gộp thành CompactRoadGraph mà không giữ bản sao."""
    if not CACHE_DIR.exists():
        return
    for path in sorted(CACHE_DIR.glob("osm_*_*_*m.pkl")):
        try:
            with open(path, "rb") as f:
                obj = pickle.load(f)
            if isinstance(obj, dict) and obj.get("format") == COMPACT_FORMAT_TAG:
                yield CompactRoadGraph.from_compact_dict(obj)
            elif isinstance(obj, CompactRoadGraph):
                yield obj
            else:
                yield obj
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không thể đọc cache file %s: %s.", path, exc)


def _save_graph_to_neon(
    cache_key: str,
    lat: float,
    lon: float,
    radius_m: int,
    graph: Any,
) -> None:
    """Nén zlib dạng compact_csr_v1 và upsert lên bảng osm_graph_caches trên Neon."""
    try:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from backend import models
        from backend.database import SessionLocal, engine

        compact = graph if isinstance(graph, CompactRoadGraph) else CompactRoadGraph.from_sources(
            [graph], center_lat=lat, center_lon=lon, radius_m=radius_m
        )
        compressed, raw_len = serialize_graph_zlib(compact)
        nodes_count = compact.nodes_count
        edges_count = compact.edges_count

        if str(engine.url).startswith("postgresql"):
            stmt = pg_insert(models.OsmGraphCache.__table__).values(
                cache_key=cache_key,
                center_lat=float(lat),
                center_lon=float(lon),
                radius_m=int(radius_m),
                nodes_count=nodes_count,
                edges_count=edges_count,
                raw_size_bytes=raw_len,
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
        else:
            db = SessionLocal()
            try:
                existing = (
                    db.query(models.OsmGraphCache)
                    .filter(models.OsmGraphCache.cache_key == cache_key)
                    .first()
                )
                if existing:
                    existing.center_lat = float(lat)
                    existing.center_lon = float(lon)
                    existing.radius_m = int(radius_m)
                    existing.nodes_count = nodes_count
                    existing.edges_count = edges_count
                    existing.raw_size_bytes = raw_len
                    existing.compressed_size_bytes = len(compressed)
                    existing.graph_zlib = compressed
                else:
                    db.add(
                        models.OsmGraphCache(
                            cache_key=cache_key,
                            center_lat=float(lat),
                            center_lon=float(lon),
                            radius_m=int(radius_m),
                            nodes_count=nodes_count,
                            edges_count=edges_count,
                            raw_size_bytes=raw_len,
                            compressed_size_bytes=len(compressed),
                            graph_zlib=compressed,
                        )
                    )
                db.commit()
            finally:
                db.close()
        logger.info(
            "Đã lưu đồ thị nén %s lên Neon PostgreSQL (%d nodes, %d KB zlib).",
            cache_key,
            nodes_count,
            round(len(compressed) / 1024),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không lưu được đồ thị %s lên Neon: %s", cache_key, exc)


def load_merged_cached_graph() -> CompactRoadGraph | None:
    """Ghép toàn bộ đồ thị OSM thành MỘT `CompactRoadGraph` duy nhất trong RAM."""
    global _MERGED_GRAPH
    if _MERGED_GRAPH is not None:
        return _MERGED_GRAPH

    merged = CompactRoadGraph.from_sources(_iter_neon_graph_rows())
    if merged.nodes_count > 0:
        _MERGED_GRAPH = merged
        _COORD_NODE_CACHE.clear()
        gc.collect()
        logger.info(
            "Đã nạp đồ thị đường bộ nén CSR từ Neon PostgreSQL (%d nodes, %d edges).",
            merged.nodes_count,
            merged.edges_count,
        )
        return merged

    merged_local = CompactRoadGraph.from_sources(_iter_local_pkl_graphs())
    if merged_local.nodes_count > 0:
        _MERGED_GRAPH = merged_local
        _COORD_NODE_CACHE.clear()
        gc.collect()
        logger.info(
            "Đã nạp đồ thị đường bộ nén CSR từ cache local (%d nodes, %d edges).",
            merged_local.nodes_count,
            merged_local.edges_count,
        )
        return merged_local

    return None


def is_merged_graph_ready() -> bool:
    """Kiểm tra xem đồ thị nén toàn vùng đã được nạp sẵn vào RAM chưa."""
    return _MERGED_GRAPH is not None


def nearest_graph_node(
    graph: Any,
    lat: float,
    lon: float,
    max_snap_m: float = MAX_SNAP_DISTANCE_METERS,
) -> int:
    """Tìm chỉ số node gần (lat, lon) nhất trên đồ thị."""
    if isinstance(graph, CompactRoadGraph):
        return graph.nearest_node_idx(lat, lon, max_snap_m=max_snap_m)

    # Compatibility fallback for plain NetworkX graphs if ever passed
    cos_lat = math.cos(math.radians(lat))
    best_node = None
    best_lat = 0.0
    best_lon = 0.0
    best_dist2 = _INF
    for node_id, data in graph.nodes(data=True):
        ny = data.get("y")
        nx_lon = data.get("x")
        if ny is None or nx_lon is None:
            continue
        dy = float(ny) - lat
        dx = (float(nx_lon) - lon) * cos_lat
        d2 = dy * dy + dx * dx
        if d2 < best_dist2:
            best_dist2 = d2
            best_node = node_id
            best_lat = float(ny)
            best_lon = float(nx_lon)
    if best_node is None:
        raise NodeOutOfRangeError("Đồ thị không có node tọa độ hợp lệ.")
    if _haversine(lat, lon, best_lat, best_lon) > max_snap_m:
        raise NodeOutOfRangeError(
            f"Tọa độ ({lat}, {lon}) nằm ngoài vùng phủ đồ thị đường bộ (> {max_snap_m}m)."
        )
    return best_node


def _live_osmnx_download_allowed() -> bool:
    if os.getenv("ENABLE_OSMNX_DOWNLOAD") == "1":
        return True
    if os.getenv("RENDER"):
        return False
    return os.getenv("DISABLE_OSMNX_DOWNLOAD", "1") != "1"


def load_graph_for_points(points: Sequence[tuple[float, float]]) -> CompactRoadGraph:
    """Dùng `CompactRoadGraph` đã nạp sẵn trong RAM; không giữ nhiều đồ thị rời rạc."""
    merged = load_merged_cached_graph()
    if merged is not None and points:
        try:
            for pt_lat, pt_lon in points:
                merged.nearest_node_idx(float(pt_lat), float(pt_lon))
            return merged
        except NodeOutOfRangeError:
            pass

    if not _live_osmnx_download_allowed():
        raise NodeOutOfRangeError("Tọa độ nằm ngoài vùng phủ cache OSM (đã tắt tải trực tiếp OSMnx để tiết kiệm RAM).")

    if points:
        lat, lon = float(points[0][0]), float(points[0][1])
    else:
        lat, lon = 21.0285, 105.8542

    import osmnx as ox

    logger.info("Đang tải mạng lưới đường bộ từ OpenStreetMap xung quanh (%s, %s)...", lat, lon)
    raw_graph = ox.graph_from_point(
        (lat, lon),
        dist=OSM_GRAPH_RADIUS_METERS,
        network_type=ROAD_NETWORK_TYPE,
        simplify=True,
    )
    compact = CompactRoadGraph.from_sources([raw_graph], center_lat=lat, center_lon=lon)
    del raw_graph
    gc.collect()

    cache_filename = f"osm_{round(lat, 3)}_{round(lon, 3)}_{OSM_GRAPH_RADIUS_METERS}m.pkl"
    _save_graph_to_neon(cache_filename, lat, lon, OSM_GRAPH_RADIUS_METERS, compact)
    return compact


def _validate_coordinates(latitude: float, longitude: float) -> None:
    if not -90.0 <= latitude <= 90.0:
        raise ValueError("Latitude (vĩ độ) phải nằm trong khoảng từ -90 đến 90.")
    if not -180.0 <= longitude <= 180.0:
        raise ValueError("Longitude (kinh độ) phải nằm trong khoảng từ -180 đến 180.")


def _get_branch_attr(branch: Any, attr: str, default: Any = None) -> Any:
    if isinstance(branch, dict):
        return branch.get(attr, default)
    return getattr(branch, attr, default)


def _get_active_branches(branches: Sequence[Any]) -> list[Any]:
    active_branches = []
    for branch in branches:
        is_active = _get_branch_attr(branch, "is_active", True)
        if not is_active:
            continue
        try:
            lat = float(_get_branch_attr(branch, "latitude"))
            lon = float(_get_branch_attr(branch, "longitude"))
            _validate_coordinates(lat, lon)
            active_branches.append(branch)
        except (TypeError, ValueError):
            branch_id = _get_branch_attr(branch, "id", "unknown")
            logger.warning("Bỏ qua chi nhánh %s do tọa độ không hợp lệ.", branch_id)
    return active_branches


async def find_nearest_branches(
    customer_lat: float,
    customer_lon: float,
    branches: Sequence[Any],
    limit: int = MAX_NEARBY_BRANCHES,
) -> list[dict[str, Any]]:
    """Tìm danh sách các chi nhánh gần nhất bằng Dijkstra trên `CompactRoadGraph`."""
    _validate_coordinates(customer_lat, customer_lon)
    if not 1 <= limit <= MAX_NEARBY_BRANCHES:
        raise ValueError(f"limit phải nằm trong khoảng từ 1 đến {MAX_NEARBY_BRANCHES}.")

    active_branches = _get_active_branches(branches)
    if not active_branches:
        return []

    results: list[dict[str, Any]] = []

    try:
        if is_merged_graph_ready():
            graph = load_graph_for_points([(customer_lat, customer_lon)])
        else:
            graph = await asyncio.to_thread(
                load_graph_for_points,
                [(customer_lat, customer_lon)],
            )
        customer_node = graph.nearest_node_idx(customer_lat, customer_lon)
    except Exception as exc:
        logger.warning(
            "Không dùng được đồ thị đường bộ (%s). Fallback Haversine.",
            exc,
        )
        for branch in active_branches:
            b_lat = float(_get_branch_attr(branch, "latitude"))
            b_lon = float(_get_branch_attr(branch, "longitude"))
            results.append(
                {
                    "branch": branch,
                    "distance_m": round(_haversine(customer_lat, customer_lon, b_lat, b_lon), 1),
                }
            )
        results.sort(key=lambda item: item["distance_m"])
        return results[:limit]

    directed_lengths = graph.single_source_lengths(customer_node, undirected=False)
    undirected_lengths: array | None = None

    for branch in active_branches:
        b_lat = float(_get_branch_attr(branch, "latitude"))
        b_lon = float(_get_branch_attr(branch, "longitude"))
        h_dist = _haversine(customer_lat, customer_lon, b_lat, b_lon)

        try:
            branch_node = graph.nearest_node_idx(b_lat, b_lon)
            distance_m = directed_lengths[branch_node]
            if not math.isfinite(distance_m):
                if undirected_lengths is None:
                    undirected_lengths = graph.single_source_lengths(customer_node, undirected=True)
                distance_m = undirected_lengths[branch_node]
            if not math.isfinite(distance_m):
                raise PathNotFoundError("Không có đường nối tới chi nhánh.")
            results.append({"branch": branch, "distance_m": round(float(distance_m), 1)})
        except (NodeOutOfRangeError, PathNotFoundError):
            results.append({"branch": branch, "distance_m": round(h_dist, 1)})
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Lỗi xử lý Dijkstra cho branch %s (%s). Fallback Haversine.",
                _get_branch_attr(branch, "id", "unknown"),
                exc,
            )
            results.append({"branch": branch, "distance_m": round(h_dist, 1)})

    results.sort(key=lambda item: item["distance_m"])
    return results[:limit]


async def find_group_midpoint_branches(
    origins: Sequence[tuple[float, float]],
    branches: Sequence[Any],
    mode: str = "min_max",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Multi-source Dijkstra trên `CompactRoadGraph` tìm điểm hẹn công bằng nhất cho nhóm."""
    if len(origins) < 2:
        raise ValueError("Cần ít nhất 2 điểm xuất phát để tìm điểm hẹn nhóm.")

    active_branches = _get_active_branches(branches)
    if not active_branches:
        return []

    graph: CompactRoadGraph | None = None
    origin_directed_lengths: list[array | None] = []
    origin_undirected_lengths: list[array | None] = [None] * len(origins)
    origin_nodes: list[int | None] = [None] * len(origins)

    try:
        points = [(float(lat), float(lon)) for lat, lon in origins]
        if is_merged_graph_ready():
            graph = load_graph_for_points(points)
        else:
            graph = await asyncio.to_thread(load_graph_for_points, points)

        for idx, (olat, olon) in enumerate(points):
            try:
                node_idx = graph.nearest_node_idx(olat, olon)
                origin_nodes[idx] = node_idx
                origin_directed_lengths.append(
                    graph.single_source_lengths(node_idx, undirected=False)
                )
            except Exception:
                origin_directed_lengths.append(None)
    except Exception as exc:
        logger.warning("Không dùng được đồ thị cho multi-source Dijkstra (%s), dùng Haversine.", exc)
        origin_directed_lengths = [None] * len(origins)

    scored_results: list[dict[str, Any]] = []
    for branch in active_branches:
        b_lat = float(_get_branch_attr(branch, "latitude"))
        b_lon = float(_get_branch_attr(branch, "longitude"))
        b_node: int | None = None
        if graph is not None:
            try:
                b_node = graph.nearest_node_idx(b_lat, b_lon)
            except Exception:
                b_node = None

        member_dists_m: list[float] = []
        for idx, (olat, olon) in enumerate(origins):
            d_m: float | None = None
            d_arr = origin_directed_lengths[idx]
            if d_arr is not None and b_node is not None and graph is not None:
                cand = float(d_arr[b_node])
                if not math.isfinite(cand) and origin_nodes[idx] is not None:
                    if origin_undirected_lengths[idx] is None:
                        origin_undirected_lengths[idx] = graph.single_source_lengths(
                            origin_nodes[idx], undirected=True
                        )
                    cand = float(origin_undirected_lengths[idx][b_node])
                if math.isfinite(cand):
                    d_m = cand
            if d_m is None:
                d_m = _haversine(float(olat), float(olon), b_lat, b_lon)
            member_dists_m.append(d_m)

        member_kms = [round(d / 1000.0, 2) for d in member_dists_m]
        member_mins = [max(1, round((d / 1000.0) / 30.0 * 60)) for d in member_dists_m]
        max_m = max(member_dists_m)
        total_m = sum(member_dists_m)
        avg_m = total_m / len(member_dists_m)
        score = total_m if mode == "min_total" else (max_m + 0.25 * avg_m)

        scored_results.append(
            {
                "branch": branch,
                "score": score,
                "member_distances_km": member_kms,
                "member_times_min": member_mins,
                "max_distance_km": round(max_m / 1000.0, 2),
                "total_distance_km": round(total_m / 1000.0, 2),
                "max_time_minutes": max(member_mins),
                "spread_minutes": max(member_mins) - min(member_mins),
            }
        )

    scored_results.sort(key=lambda item: item["score"])
    return scored_results[:limit]
