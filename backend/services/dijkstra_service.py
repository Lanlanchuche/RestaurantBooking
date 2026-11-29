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
from pathlib import Path
from typing import Any, Sequence

import networkx as nx


logger = logging.getLogger(__name__)

# Các hằng số cấu hình cơ bản
MAX_NEARBY_BRANCHES: int = 5
OSM_GRAPH_RADIUS_METERS: int = 10_000
ROAD_NETWORK_TYPE: str = "drive"
CACHE_DIR: Path = Path("backend/cache/osm_graphs")
_GRAPH_MEMORY_CACHE: dict[str, nx.MultiDiGraph] = {}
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


def nearest_graph_node(graph: nx.MultiDiGraph, lat: float, lon: float) -> int:
    """Tìm node gần (lat, lon) nhất trên đồ thị không cần scikit-learn."""
    cos_lat = math.cos(math.radians(lat))
    best_node = None
    best_dist2 = float("inf")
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
    if best_node is None:
        raise nx.NodeNotFound("Đồ thị không có node toạ độ hợp lệ.")
    return best_node


def _load_graph(
    lat: float,
    lon: float,
    radius_m: int = OSM_GRAPH_RADIUS_METERS,
) -> nx.MultiDiGraph:
    """
    Tải đồ thị mạng lưới đường bộ từ cache file .pkl hoặc tải trực tiếp qua OSMnx.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    cache_filename = f"osm_{round(lat, 3)}_{round(lon, 3)}_{radius_m}m.pkl"
    cache_filepath = CACHE_DIR / cache_filename

    # 1. Kiểm tra cache khớp trực tiếp hoặc file cache bao phủ vùng (VD đồ thị Hà Nội 10km)
    candidate_paths = [cache_filepath] if cache_filepath.exists() else []
    covering = _find_covering_cached_graph(lat, lon)
    if covering is not None and covering not in candidate_paths:
        candidate_paths.append(covering)

    for candidate in candidate_paths:
        try:
            graph = _load_pickle_graph(candidate)
            logger.info("Đã tải thành công OSMnx graph từ cache: %s", candidate)
            return graph
        except Exception as exc:
            logger.warning("Không thể đọc cache file %s: %s.", candidate, exc)

    # 2. Tải trực tiếp từ OSMnx nếu chưa có cache
    import osmnx as ox

    logger.info("Đang tải mạng lưới đường bộ từ OpenStreetMap xung quanh (%s, %s)...", lat, lon)
    graph = ox.graph_from_point(
        (lat, lon),
        dist=radius_m,
        network_type=ROAD_NETWORK_TYPE,
        simplify=True,
    )

    # 3. Lưu vào cache file .pkl + memory cache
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
        # Tải đồ thị trong thread riêng để không block Event Loop.
        graph = await asyncio.to_thread(
            _load_graph,
            customer_lat,
            customer_lon,
            OSM_GRAPH_RADIUS_METERS,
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

    # Graph đã tải thành công.
    # Lỗi của từng branch chỉ ảnh hưởng đến branch đó.
    undirected_graph = None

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

        # 2. Nếu chi nhánh nằm ngoài bán kính tải đồ thị (OSM_GRAPH_RADIUS_METERS),
        # sử dụng khoảng cách Haversine trực tiếp, tránh việc ép snap vào các node rìa biên
        # (boundary nodes) của đồ thị vốn dễ bị cụt đường dẫn hoặc một chiều.
        if h_dist > OSM_GRAPH_RADIUS_METERS:
            results.append(
                {
                    "branch": branch,
                    "distance_m": round(h_dist, 1),
                }
            )
            continue

        try:
            branch_node = nearest_graph_node(
                graph,
                b_lat,
                b_lon,
            )

            # Chạy thuật toán Dijkstra (ưu tiên đồ thị có hướng theo luật giao thông)
            try:
                distance_m = nx.shortest_path_length(
                    graph,
                    source=customer_node,
                    target=branch_node,
                    weight="length",
                    method="dijkstra",
                )
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                # Dự phòng 1: Nếu đường 1 chiều bị cắt cụt do biên đồ thị hoặc không có đường có hướng,
                # thử Dijkstra trên đồ thị vô hướng
                if undirected_graph is None:
                    undirected_graph = graph.to_undirected(as_view=True)
                distance_m = nx.shortest_path_length(
                    undirected_graph,
                    source=customer_node,
                    target=branch_node,
                    weight="length",
                    method="dijkstra",
                )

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
