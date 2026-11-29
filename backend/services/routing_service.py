"""
routing_service.py

Chỉ đường nội bộ, KHÔNG phụ thuộc Google Maps.

- Dùng Dijkstra trên đồ thị OpenStreetMap (NetworkX) để lấy lộ trình ngắn nhất
  theo chiều dài đường thực tế, kèm danh sách toạ độ để vẽ bản đồ SVG.
- Nếu không tải được đồ thị (offline, ngoài bán kính, quán trong ngõ không có
  node), fallback sang lộ trình đường chim bay cùng hướng đi ước lượng.
"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

import networkx as nx
import osmnx as ox

from backend.services.dijkstra_service import _haversine, _load_graph

logger = logging.getLogger(__name__)

AVERAGE_SPEED_KMH = 28.0
MAX_GRAPH_RADIUS_METERS = 10_000


def _bearing_label(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Đổi hướng di chuyển sang mô tả tiếng Việt."""

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_lambda = math.radians(lon2 - lon1)
    y = math.sin(delta_lambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(
        delta_lambda
    )
    bearing = (math.degrees(math.atan2(y, x)) + 360) % 360

    labels = [
        (22.5, "Bắc"),
        (67.5, "Đông Bắc"),
        (112.5, "Đông"),
        (157.5, "Đông Nam"),
        (202.5, "Nam"),
        (247.5, "Tây Nam"),
        (292.5, "Tây"),
        (337.5, "Tây Bắc"),
        (360.0, "Bắc"),
    ]
    for limit, label in labels:
        if bearing < limit:
            return label
    return "Bắc"


def _street_name(graph: nx.MultiDiGraph, u: int, v: int) -> str | None:
    """Lấy tên đường của cạnh nếu có."""

    try:
        edges = graph.get_edge_data(u, v) or {}
    except Exception:  # noqa: BLE001
        return None

    for data in edges.values():
        name = data.get("name")
        if isinstance(name, list):
            name = name[0] if name else None
        if name:
            return str(name)
    return None


def _fallback_route(
    from_lat: float,
    from_lng: float,
    to_lat: float,
    to_lng: float,
) -> dict[str, Any]:
    """Lộ trình ước lượng khi không có đồ thị đường bộ."""

    distance_m = _haversine(from_lat, from_lng, to_lat, to_lng)
    direction = _bearing_label(from_lat, from_lng, to_lat, to_lng)
    duration_min = max(1, round(distance_m / 1000.0 / AVERAGE_SPEED_KMH * 60))

    # Chia đường chim bay thành các điểm để vẽ SVG, kèm một điểm gấp khúc nhẹ
    # mô phỏng đường đi thực tế.
    points: list[list[float]] = []
    steps = 24
    for index in range(steps + 1):
        ratio = index / steps
        curve = math.sin(ratio * math.pi) * 0.12
        points.append(
            [
                round(from_lat + (to_lat - from_lat) * ratio + curve * 0.0015, 6),
                round(from_lng + (to_lng - from_lng) * ratio + curve * 0.0015, 6),
            ]
        )

    return {
        "source": "haversine",
        "distance_km": round(distance_m / 1000.0, 2),
        "duration_minutes": duration_min,
        "geometry": points,
        "steps": [
            {
                "instruction": f"Xuất phát và đi về hướng {direction}",
                "distance_m": round(distance_m * 0.7),
            },
            {
                "instruction": f"Tiếp tục về hướng {direction} tới địa chỉ nhà hàng",
                "distance_m": round(distance_m * 0.3),
            },
        ],
    }


async def get_route(
    from_lat: float,
    from_lng: float,
    to_lat: float,
    to_lng: float,
) -> dict[str, Any]:
    """Tính lộ trình từ vị trí khách tới nhà hàng bằng thuật toán nội bộ."""

    straight_m = _haversine(from_lat, from_lng, to_lat, to_lng)
    if straight_m < 25:
        return {
            "source": "same_point",
            "distance_km": round(straight_m / 1000.0, 2),
            "duration_minutes": 1,
            "geometry": [
                [round(from_lat, 6), round(from_lng, 6)],
                [round(to_lat, 6), round(to_lng, 6)],
            ],
            "steps": [{"instruction": "Bạn đang ở rất gần nhà hàng", "distance_m": 0}],
        }

    if straight_m > MAX_GRAPH_RADIUS_METERS * 1.8:
        return _fallback_route(from_lat, from_lng, to_lat, to_lng)

    try:
        # Không để request bị treo khi phải tải đồ thị OSM từ Internet.
        graph = await asyncio.wait_for(
            asyncio.to_thread(_load_graph, from_lat, from_lng),
            timeout=12,
        )
        origin = ox.distance.nearest_nodes(graph, X=from_lng, Y=from_lat)
        target = ox.distance.nearest_nodes(graph, X=to_lng, Y=to_lat)

        try:
            nodes = nx.shortest_path(
                graph, source=origin, target=target, weight="length", method="dijkstra"
            )
            working_graph = graph
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            working_graph = graph.to_undirected(as_view=True)
            nodes = nx.shortest_path(
                working_graph,
                source=origin,
                target=target,
                weight="length",
                method="dijkstra",
            )

        geometry = [
            [round(float(graph.nodes[node]["y"]), 6), round(float(graph.nodes[node]["x"]), 6)]
            for node in nodes
        ]

        steps: list[dict[str, Any]] = []
        total_m = 0.0
        for u, v in zip(nodes, nodes[1:]):
            edge_data = graph.get_edge_data(u, v) or graph.get_edge_data(v, u) or {}
            length = 0.0
            for data in edge_data.values():
                length = float(data.get("length", 0.0) or 0.0)
                break
            total_m += length
            street = _street_name(graph, u, v) or _street_name(graph, v, u)
            instruction = (
                f"Đi theo đường {street}" if street else "Tiếp tục theo tuyến đường"
            )
            if steps and steps[-1]["instruction"] == instruction:
                steps[-1]["distance_m"] = round(steps[-1]["distance_m"] + length)
            else:
                steps.append({"instruction": instruction, "distance_m": round(length)})

        # Rút gọn lộ trình để payload nhẹ và SVG mượt.
        if len(geometry) > 160:
            step = max(1, len(geometry) // 160)
            geometry = geometry[::step] + [geometry[-1]]

        if total_m <= 0:
            total_m = straight_m

        return {
            "source": "osmnx-dijkstra",
            "distance_km": round(total_m / 1000.0, 2),
            "duration_minutes": max(1, round(total_m / 1000.0 / AVERAGE_SPEED_KMH * 60)),
            "geometry": geometry,
            "steps": steps[:12],
        }
    except Exception as exc:  # noqa: BLE001 - luôn có lộ trình dự phòng
        logger.warning("Không dựng được lộ trình Dijkstra (%s). Dùng ước lượng.", exc)
        return _fallback_route(from_lat, from_lng, to_lat, to_lng)
