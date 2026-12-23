"""
websocket_router.py

Cung cấp endpoint WebSocket thời gian thực cho:
- Chủ nhà hàng (/ws/restaurant/{restaurant_id})
- Sơ đồ bàn SVG chi nhánh (/ws/branch/{branch_id})
- Thông báo hàng chờ khách hàng (/ws/customer/{user_id})
"""

import json

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from backend.services.websocket_manager import manager

router = APIRouter(prefix="/ws", tags=["WebSocket"])


def _is_ping(raw: str) -> bool:
    if raw == "ping":
        return True
    try:
        parsed = json.loads(raw)
        return isinstance(parsed, dict) and parsed.get("type") == "ping"
    except Exception:
        return False


@router.websocket("/restaurant/{restaurant_id}")
async def websocket_endpoint(websocket: WebSocket, restaurant_id: int, token: str = Query(None)):
    """Endpoint WebSocket dành cho chủ nhà hàng."""
    if not token:
        await websocket.close(code=1008)
        return

    await manager.connect(websocket, restaurant_id)
    try:
        while True:
            data = await websocket.receive_text()
            if _is_ping(data):
                await websocket.send_text("pong")
    except (WebSocketDisconnect, Exception):  # noqa: BLE001
        pass
    finally:
        manager.disconnect(websocket, restaurant_id)


@router.websocket("/branch/{branch_id}")
async def branch_floor_ws(websocket: WebSocket, branch_id: int):
    """Endpoint WebSocket công khai cập nhật sơ đồ bàn SVG theo chi nhánh."""
    await manager.connect_branch(websocket, branch_id)
    try:
        while True:
            data = await websocket.receive_text()
            if _is_ping(data):
                await websocket.send_text("pong")
    except (WebSocketDisconnect, Exception):  # noqa: BLE001
        pass
    finally:
        manager.disconnect_branch(websocket, branch_id)


@router.websocket("/customer/{user_id}")
async def customer_waitlist_ws(websocket: WebSocket, user_id: int, token: str = Query(None)):
    """Endpoint WebSocket thông báo hàng chờ & ưu đãi cho khách hàng."""
    if not token:
        await websocket.close(code=1008)
        return

    await manager.connect_user(websocket, user_id)
    try:
        while True:
            data = await websocket.receive_text()
            if _is_ping(data):
                await websocket.send_text("pong")
    except (WebSocketDisconnect, Exception):  # noqa: BLE001
        pass
    finally:
        manager.disconnect_user(websocket, user_id)
