"""
dijkstra_service.py

Dịch vụ tính toán khoảng cách đường bộ và tìm các chi nhánh nhà hàng gần nhất.
Sử dụng OSMnx + NetworkX với thuật toán Dijkstra và cơ chế lưu trữ cache đồ thị (.pkl).
Tự động chuyển sang khoảng cách Haversine khi đồ thị không khả dụng.
"""

from __future__ import annotations

import asyncio
import logging
import math
import pickle
import re
import zlib
from pathlib import Path
from typing import Any, Sequence

import networkx as nx


logger = logging.getLogger(__name__)

# Các hằng số cấu hình cơ bản
MAX_NEARBY_BRANCHES: int = 1500
OSM_GRAPH_RADIUS_METERS: int = 10_000
MAX_SNAP_DISTANCE_METERS: float = 1_800.0
ROAD_NETWORK_TYPE: str = "drive"
CACHE_DIR: Path = Path("backend/cache/osm_graphs")
_GRAPH_MEMORY_CACHE: dict[str, nx.MultiDiGraph] = {}
_MERGED_GRAPH: nx.MultiDiGraph | None = None
_GRAPH_NODE_INDEX: dict[int, list[tuple[Any, float, float]]] = {}
_COORD_NODE_CACHE: dict[tuple[int, float, float], Any] = {}
_CACHE_FILE_RE = re.compile(r"^osm_(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)_(\d+)m\.pkl$")


def _haversine(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """
    Tính khoảng cách đường tròn lớn giữa hai tọa độ GPS theo đơn vị mét.

    Args:
        lat1: Vĩ độ điểm thứ nhất.
        lon1: Kinh độ điểm thứ nhất.
        lat2: Vĩ độ điểm thứ hai.
        lon2: Kinh độ điểm thứ hai.

    Returns:
        Khoảng cách tính theo mét (float).
    """
    earth_radius_m = 6_371_008.8  # Bán kính Trái Đất trung bình (mét)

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


def _find_covering_cached_graph(lat: float, lon: float) -> Path | None:
    """Tìm file cache .pkl đã có bao phủ toạ độ (lat, lon) trong 85% bán kính."""
    if not CACHE_DIR.exists():
        return None
    best_path: Path | None = None
    best_dist = float("inf")
    for path in CACHE_DIR.glob("osm_*_*_*m.pkl"):
        m = _CACHE_FILE_RE.match(path.name)
        if not m:
            continue
        c_lat, c_lon, c_radius = float(m.group(1)), float(m.group(2)), int(m.group(3))
        dist_m = _haversine(lat, lon, c_lat, c_lon)
        if dist_m <= c_radius * 0.85 and dist_m < best_dist:
            best_dist = dist_m
            best_path = path
    return best_path


def _load_pickle_graph(filepath: Path) -> nx.MultiDiGraph:
    key = str(filepath.resolve())
    cached = _GRAPH_MEMORY_CACHE.get(key)
    if cached is not None:
        return cached
    with open(filepath, "rb") as f:
        graph = pickle.load(f)
    _GRAPH_MEMORY_CACHE[key] = graph
    return graph


def serialize_graph_zlib(graph: nx.MultiDiGraph) -> tuple[bytes, int]:
    """Chuyển đồ thị NetworkX sang nhị phân zlib (trả về bytes_zlib, raw_size_bytes)."""
    raw = pickle.dumps(graph, protocol=pickle.HIGHEST_PROTOCOL)
    return zlib.compress(raw, level=6), len(raw)


def deserialize_graph_zlib(blob: bytes) -> nx.MultiDiGraph:
    """Giải nén đồ thị NetworkX từ dữ liệu BYTEA nén zlib trong Neon PostgreSQL."""
    raw = zlib.decompress(bytes(blob))
    return pickle.loads(raw)


def _load_graphs_from_neon() -> list[nx.MultiDiGraph]:
    """Nạp toàn bộ đồ thị đường bộ từ bảng osm_graph_caches trên Neon PostgreSQL."""
    try:
        from backend import models
        from backend.database import SessionLocal

        db = SessionLocal()
        try:
            rows = (
                db.query(models.OsmGraphCache)
                .order_by(models.OsmGraphCache.cache_key.asc())
                .all()
            )
            graphs: list[nx.MultiDiGraph] = []
            for row in rows:
                cached = _GRAPH_MEMORY_CACHE.get(row.cache_key)
                if cached is None:
                    cached = deserialize_graph_zlib(row.graph_zlib)
                    _GRAPH_MEMORY_CACHE[row.cache_key] = cached
                graphs.append(cached)
            return graphs
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được bảng osm_graph_caches từ Neon (%s).", exc)
        return []


def _find_covering_neon_graph(lat: float, lon: float) -> nx.MultiDiGraph | None:
    """Tìm đồ thị bao phủ tọa độ (lat, lon) trực tiếp trên Neon PostgreSQL."""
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
                .all()
            )
            best_row = None
            best_dist = float("inf")
            for row_id, c_key, c_lat, c_lon, c_radius in meta_rows:
                dist_m = _haversine(lat, lon, float(c_lat), float(c_lon))
                if dist_m <= float(c_radius) * 0.85 and dist_m < best_dist:
                    best_dist = dist_m
                    best_row = (row_id, c_key)
            if best_row is None:
                return None
            row_id, c_key = best_row
            if c_key in _GRAPH_MEMORY_CACHE:
                return _GRAPH_MEMORY_CACHE[c_key]
            full_row = (
                db.query(models.OsmGraphCache)
                .filter(models.OsmGraphCache.id == row_id)
                .first()
            )
            if full_row is None:
                return None
            graph = deserialize_graph_zlib(full_row.graph_zlib)
            _GRAPH_MEMORY_CACHE[c_key] = graph
            return graph
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi tìm đồ thị trên Neon (%s).", exc)
        return None


def _save_graph_to_neon(
    cache_key: str,
    lat: float,
    lon: float,
    radius_m: int,
    graph: nx.MultiDiGraph,
) -> None:
    """Nén zlib và upsert đồ thị đường bộ mới lên bảng osm_graph_caches trên Neon."""
    try:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from backend import models
        from backend.database import engine, SessionLocal

        compressed, raw_len = serialize_graph_zlib(graph)
        nodes_count = len(graph.nodes)
        edges_count = len(graph.edges)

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
            "Đã lưu đồ thị %s lên Neon PostgreSQL (%d nodes, %d KB zlib).",
            cache_key,
            nodes_count,
            round(len(compressed) / 1024),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không lưu được đồ thị %s lên Neon: %s", cache_key, exc)


def load_merged_cached_graph() -> nx.MultiDiGraph | None:
    """Ghép toàn bộ đồ thị OSM: ưu tiên nạp trực tiếp từ Neon PostgreSQL osm_graph_caches."""
    global _MERGED_GRAPH
    if _MERGED_GRAPH is not None:
        return _MERGED_GRAPH

    neon_graphs = _load_graphs_from_neon()
    if neon_graphs:
        merged = neon_graphs[0] if len(neon_graphs) == 1 else nx.compose_all(neon_graphs)
        _MERGED_GRAPH = merged
        logger.info(
            "Đã nạp đồ thị đường bộ tổng hợp từ Neon PostgreSQL (%d nodes, %d edges từ %d vùng).",
            len(merged.nodes),
            len(merged.edges),
            len(neon_graphs),
        )
        return merged

    if not CACHE_DIR.exists():
        return None
    cache_files = sorted(CACHE_DIR.glob("osm_*_*_*m.pkl"))
    if not cache_files:
        return None
    graphs: list[nx.MultiDiGraph] = []
    for path in cache_files:
        try:
            graphs.append(_load_pickle_graph(path))
        except Exception as exc:
            logger.warning("Không thể đọc cache file %s: %s.", path, exc)
    if not graphs:
        return None
    merged = graphs[0] if len(graphs) == 1 else nx.compose_all(graphs)
    _MERGED_GRAPH = merged
    logger.info(
        "Đã nạp đồ thị đường bộ tổng hợp từ cache local (%d nodes, %d edges từ %d file cache).",
        len(merged.nodes),
        len(merged.edges),
        len(graphs),
    )
    return merged


def is_merged_graph_ready() -> bool:
    """Kiểm tra xem đồ thị ghép toàn vùng đã được nạp sẵn vào RAM chưa."""
    return _MERGED_GRAPH is not None


def _get_node_index(graph: nx.MultiDiGraph) -> list[tuple[Any, float, float]]:
    """Cache danh sách (node_id, lat, lon) theo đồ thị để tìm node gần nhất nhanh."""
    gid = id(graph)
    cached = _GRAPH_NODE_INDEX.get(gid)
    if cached is not None:
        return cached
    index: list[tuple[Any, float, float]] = []
    for node_id, data in graph.nodes(data=True):
        ny = data.get("y")
        nx_lon = data.get("x")
        if ny is not None and nx_lon is not None:
            index.append((node_id, float(ny), float(nx_lon)))
    _GRAPH_NODE_INDEX[gid] = index
    return index


def nearest_graph_node(
    graph: nx.MultiDiGraph,
    lat: float,
    lon: float,
    max_snap_m: float = MAX_SNAP_DISTANCE_METERS,
) -> Any:
    """Tìm node gần (lat, lon) nhất trên đồ thị không cần scikit-learn."""
    cache_key = None
    if max_snap_m == MAX_SNAP_DISTANCE_METERS:
        cache_key = (id(graph), round(float(lat), 5), round(float(lon), 5))
        if cache_key in _COORD_NODE_CACHE:
            return _COORD_NODE_CACHE[cache_key]

    cos_lat = math.cos(math.radians(lat))
    best_node = None
    best_lat = 0.0
    best_lon = 0.0
    best_dist2 = float("inf")
    for node_id, ny, nx_lon in _get_node_index(graph):
        dy = ny - lat
        dx = (nx_lon - lon) * cos_lat
        d2 = dy * dy + dx * dx
        if d2 < best_dist2:
            best_dist2 = d2
            best_node = node_id
            best_lat = ny
            best_lon = nx_lon
    if best_node is None:
        raise nx.NodeNotFound("Đồ thị không có node toạ độ hợp lệ.")
    if _haversine(lat, lon, best_lat, best_lon) > max_snap_m:
        raise nx.NodeNotFound(
            f"Tọa độ ({lat}, {lon}) nằm ngoài vùng phủ đồ thị đường bộ (> {max_snap_m}m)."
        )
    if cache_key is not None:
        _COORD_NODE_CACHE[cache_key] = best_node
    return best_node


def load_graph_for_points(points: Sequence[tuple[float, float]]) -> nx.MultiDiGraph:
    """
    Ưu tiên đồ thị ghép từ cache nếu tất cả điểm đều nằm trong vùng phủ;
    nếu không có hoặc ngoài vùng phủ thì tải đồ thị quanh điểm đầu tiên.
    """
    merged = load_merged_cached_graph()
    if merged is not None and points:
        try:
            for pt_lat, pt_lon in points:
                nearest_graph_node(merged, float(pt_lat), float(pt_lon))
            return merged
        except nx.NodeNotFound:
            pass
    if points:
        return _load_graph(float(points[0][0]), float(points[0][1]))
    return _load_graph(21.0285, 105.8542)


def _load_graph(
    lat: float,
    lon: float,
    radius_m: int = OSM_GRAPH_RADIUS_METERS,
) -> nx.MultiDiGraph:
    """
    Tải đồ thị mạng lưới đường bộ: ưu tiên RAM -> Neon PostgreSQL -> file .pkl -> OSMnx.
    """
    cache_filename = f"osm_{round(lat, 3)}_{round(lon, 3)}_{radius_m}m.pkl"
    if cache_filename in _GRAPH_MEMORY_CACHE:
        return _GRAPH_MEMORY_CACHE[cache_filename]

    # 1. Kiểm tra đồ thị bao phủ trên Neon PostgreSQL
    neon_graph = _find_covering_neon_graph(lat, lon)
    if neon_graph is not None:
        logger.info("Đã nạp OSMnx graph bao phủ (%s, %s) từ Neon PostgreSQL.", lat, lon)
        return neon_graph

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_filepath = CACHE_DIR / cache_filename

    # 2. Kiểm tra cache local khớp trực tiếp hoặc file cache bao phủ vùng
    candidate_paths = [cache_filepath] if cache_filepath.exists() else []
    covering = _find_covering_cached_graph(lat, lon)
    if covering is not None and covering not in candidate_paths:
        candidate_paths.append(covering)

    for candidate in candidate_paths:
        try:
            graph = _load_pickle_graph(candidate)
            logger.info("Đã tải thành công OSMnx graph từ cache local: %s", candidate)
            return graph
        except Exception as exc:
            logger.warning("Không thể đọc cache file %s: %s.", candidate, exc)

    # 3. Tải trực tiếp từ OSMnx nếu chưa có cache
    import osmnx as ox

    logger.info("Đang tải mạng lưới đường bộ từ OpenStreetMap xung quanh (%s, %s)...", lat, lon)
    graph = ox.graph_from_point(
        (lat, lon),
        dist=radius_m,
        network_type=ROAD_NETWORK_TYPE,
        simplify=True,
    )

    # 4. Đẩy lên Neon PostgreSQL + lưu bản sao cache local + memory cache
    _GRAPH_MEMORY_CACHE[cache_filename] = graph
    _save_graph_to_neon(cache_filename, lat, lon, radius_m, graph)
    try:
        with open(cache_filepath, "wb") as f:
            pickle.dump(graph, f, protocol=pickle.HIGHEST_PROTOCOL)
        _GRAPH_MEMORY_CACHE[str(cache_filepath.resolve())] = graph
        logger.info("Đã lưu OSMnx graph vào cache file: %s", cache_filepath)
    except Exception as exc:
        logger.warning("Không thể lưu cache file %s: %s", cache_filepath, exc)

    return graph


def _validate_coordinates(latitude: float, longitude: float) -> None:
    """Kiểm tra tính hợp lệ của tọa độ địa lý (Lat: -90 đến 90, Lon: -180 đến 180)."""
    if not -90.0 <= latitude <= 90.0:
        raise ValueError("Latitude (vĩ độ) phải nằm trong khoảng từ -90 đến 90.")
    if not -180.0 <= longitude <= 180.0:
        raise ValueError("Longitude (kinh độ) phải nằm trong khoảng từ -180 đến 180.")


def _get_branch_attr(branch: Any, attr: str, default: Any = None) -> Any:
    """Hàm bổ trợ lấy thuộc tính từ đối tượng ORM/Pydantic hoặc Dict."""
    if isinstance(branch, dict):
        return branch.get(attr, default)
    return getattr(branch, attr, default)


def _get_active_branches(branches: Sequence[Any]) -> list[Any]:
    """Lọc danh sách các chi nhánh đang hoạt động có tọa độ hợp lệ."""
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
    """
    Tìm danh sách các chi nhánh gần nhất theo khoảng cách di chuyển thực tế.

    Sử dụng Dijkstra trên đồ thị OSMnx/NetworkX. Nếu không thể tải đồ thị,
    toàn bộ kết quả sẽ fallback sang Haversine. Nếu chỉ một chi nhánh
    không có node hoặc không có đường đi, chỉ chi nhánh đó fallback.

    Args:
        customer_lat: Vĩ độ của khách hàng.
        customer_lon: Kinh độ của khách hàng.
        branches: Danh sách chi nhánh (Đối tượng Model/Dict).
        limit: Số lượng chi nhánh tối đa cần trả về (Mặc định: 5).

    Returns:
        Danh sách dict chứa đối tượng chi nhánh và khoảng cách distance_m
        tính theo mét, được sắp xếp tăng dần theo khoảng cách.

    Raises:
        ValueError: Nếu limit không nằm trong khoảng từ 1 đến 5.
    """
    _validate_coordinates(customer_lat, customer_lon)

    if not 1 <= limit <= MAX_NEARBY_BRANCHES:
        raise ValueError(
            f"limit phải nằm trong khoảng từ 1 đến {MAX_NEARBY_BRANCHES}."
        )

    active_branches = _get_active_branches(branches)

    if not active_branches:
        return []

    results: list[dict[str, Any]] = []

    try:
        # Nếu đồ thị ghép đã sẵn trong RAM thì dùng ngay; ngược lại tải trong thread riêng.
        if is_merged_graph_ready():
            graph = load_graph_for_points([(customer_lat, customer_lon)])
        else:
            graph = await asyncio.to_thread(
                load_graph_for_points,
                [(customer_lat, customer_lon)],
            )

        # Lỗi tại đây nghĩa là graph không khả dụng -> fallback toàn bộ.
        customer_node = nearest_graph_node(
            graph,
            customer_lat,
            customer_lon,
        )

    except Exception as exc:
        logger.warning(
            "Không thể tải hoặc xác định node khách hàng từ OSMnx "
            "(%s). Sử dụng Haversine cho toàn bộ chi nhánh.",
            exc,
        )

        for branch in active_branches:
            b_lat = float(_get_branch_attr(branch, "latitude"))
            b_lon = float(_get_branch_attr(branch, "longitude"))
            h_dist = _haversine(
                customer_lat,
                customer_lon,
                b_lat,
                b_lon,
            )
            results.append(
                {
                    "branch": branch,
                    "distance_m": round(h_dist, 1),
                }
            )

        results.sort(key=lambda item: item["distance_m"])
        return results[:limit]

    # Graph đã tải thành công. Chạy Dijkstra 1 lần từ vị trí khách để lấy khoảng cách đường bộ tới mọi node.
    directed_lengths = nx.single_source_dijkstra_path_length(
        graph,
        source=customer_node,
        weight="length",
    )
    undirected_lengths: dict[Any, float] | None = None

    for branch in active_branches:
        b_lat = float(_get_branch_attr(branch, "latitude"))
        b_lon = float(_get_branch_attr(branch, "longitude"))

        # 1. Tính khoảng cách Haversine sơ bộ
        h_dist = _haversine(
            customer_lat,
            customer_lon,
            b_lat,
            b_lon,
        )

        try:
            branch_node = nearest_graph_node(
                graph,
                b_lat,
                b_lon,
            )

            distance_m = directed_lengths.get(branch_node)
            if distance_m is None:
                # Dự phòng 1: Nếu đường 1 chiều bị cắt cụt do biên đồ thị hoặc không có đường có hướng,
                # thử Dijkstra trên đồ thị vô hướng
                if undirected_lengths is None:
                    undirected_graph = graph.to_undirected(as_view=True)
                    undirected_lengths = nx.single_source_dijkstra_path_length(
                        undirected_graph,
                        source=customer_node,
                        weight="length",
                    )
                distance_m = undirected_lengths.get(branch_node)

            if distance_m is None:
                raise nx.NetworkXNoPath(f"Không có đường đi tới node {branch_node}")

            results.append(
                {
                    "branch": branch,
                    "distance_m": round(float(distance_m), 1),
                }
            )

        except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
            # Dự phòng 2: Nếu cả đồ thị vô hướng cũng không có đường đi (hòn đảo độc lập)
            # -> Fallback sang Haversine một cách êm ái
            logger.info(
                "Chi nhánh %s không có đường Dijkstra nối tới (%s). Sử dụng khoảng cách Haversine.",
                _get_branch_attr(branch, "id", "unknown"),
                exc,
            )

            results.append(
                {
                    "branch": branch,
                    "distance_m": round(h_dist, 1),
                }
            )

        except Exception as exc:
            # Lỗi bất thường của riêng branch cũng không làm mất Dijkstra
            # của các branch còn lại.
            logger.warning(
                "Lỗi xử lý Dijkstra cho branch %s (%s). "
                "Fallback Haversine cho branch này.",
                _get_branch_attr(branch, "id", "unknown"),
                exc,
            )

            results.append(
                {
                    "branch": branch,
                    "distance_m": round(h_dist, 1),
                }
            )

    # Sắp xếp danh sách kết quả tăng dần theo distance_m.
    results.sort(key=lambda item: item["distance_m"])

    return results[:limit]


async def find_group_midpoint_branches(
    origins: Sequence[tuple[float, float]],
    branches: Sequence[Any],
    mode: str = "min_max",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """
    #4 Điểm hẹn tối ưu cho nhóm bạn (Multi-source Dijkstra):
    Tính khoảng cách đường bộ từ TẤT CẢ vị trí thành viên tới từng chi nhánh,
    xếp hạng sao cho quãng đường xa nhất nhỏ nhất (min-max) hoặc tổng ngắn nhất.
    """
    if len(origins) < 2:
        raise ValueError("Cần ít nhất 2 điểm xuất phát để tìm điểm hẹn nhóm.")

    active_branches = _get_active_branches(branches)
    if not active_branches:
        return []

    graph = None
    undirected_graph = None
    origin_directed_lengths: list[dict[Any, float] | None] = []
    origin_undirected_lengths: list[dict[Any, float] | None] = [None] * len(origins)
    origin_nodes: list[Any] = [None] * len(origins)

    try:
        points = [(float(lat), float(lon)) for lat, lon in origins]
        if is_merged_graph_ready():
            graph = load_graph_for_points(points)
        else:
            graph = await asyncio.to_thread(load_graph_for_points, points)

        for idx, (olat, olon) in enumerate(points):
            try:
                node = nearest_graph_node(graph, olat, olon)
                origin_nodes[idx] = node
                origin_directed_lengths.append(
                    nx.single_source_dijkstra_path_length(graph, source=node, weight="length")
                )
            except Exception:
                origin_directed_lengths.append(None)
    except Exception as exc:
        logger.warning("Không thể tải đồ thị cho multi-source Dijkstra (%s), dùng Haversine.", exc)
        origin_directed_lengths = [None] * len(origins)

    scored_results: list[dict[str, Any]] = []
    for branch in active_branches:
        b_lat = float(_get_branch_attr(branch, "latitude"))
        b_lon = float(_get_branch_attr(branch, "longitude"))
        b_node = None
        if graph is not None:
            try:
                b_node = nearest_graph_node(graph, b_lat, b_lon)
            except Exception:
                b_node = None

        member_dists_m: list[float] = []
        for idx, (olat, olon) in enumerate(origins):
            d_m = None
            d_map = origin_directed_lengths[idx]
            if d_map is not None and b_node is not None:
                d_m = d_map.get(b_node)
                if d_m is None and origin_nodes[idx] is not None and graph is not None:
                    if origin_undirected_lengths[idx] is None:
                        if undirected_graph is None:
                            undirected_graph = graph.to_undirected(as_view=True)
                        origin_undirected_lengths[idx] = nx.single_source_dijkstra_path_length(
                            undirected_graph,
                            source=origin_nodes[idx],
                            weight="length",
                        )
                    d_m = origin_undirected_lengths[idx].get(b_node)
            if d_m is None:
                d_m = _haversine(float(olat), float(olon), b_lat, b_lon)
            member_dists_m.append(float(d_m))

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
