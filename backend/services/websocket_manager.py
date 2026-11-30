"""
websocket_manager.py

Quản lý các kết nối WebSocket thời gian thực giữa server và:
- Nhà hàng (dashboard nhận đơn mới & check-in).
- Chi nhánh (sơ đồ bàn SVG cập nhật trực tiếp).
- Khách hàng (thông báo hàng chờ thông minh khi có bàn trống).
"""

from typing import Dict, List
from fastapi import WebSocket


class ConnectionManager:
    """Trình quản lý các kết nối WebSocket theo restaurant_id, branch_id và user_id."""

    def __init__(self):
        self._connections: Dict[int, List[WebSocket]] = {}
        self._branch_connections: Dict[int, List[WebSocket]] = {}
        self._user_connections: Dict[int, List[WebSocket]] = {}

    async def _accept_and_add(self, pool: Dict[int, List[WebSocket]], key: int, websocket: WebSocket):
        await websocket.accept()
        if key not in pool:
            pool[key] = []
        pool[key].append(websocket)

    def _remove(self, pool: Dict[int, List[WebSocket]], key: int, websocket: WebSocket):
        if key in pool:
            if websocket in pool[key]:
                pool[key].remove(websocket)
            if not pool[key]:
                del pool[key]

    async def _broadcast(self, pool: Dict[int, List[WebSocket]], key: int, payload: dict):
        if key not in pool:
            return
        dead_connections = []
        for connection in list(pool[key]):
            try:
                await connection.send_json(payload)
            except Exception:
                dead_connections.append(connection)
        for dead in dead_connections:
            self._remove(pool, key, dead)

    async def connect(self, websocket: WebSocket, restaurant_id: int):
        await self._accept_and_add(self._connections, restaurant_id, websocket)

    def disconnect(self, websocket: WebSocket, restaurant_id: int):
        self._remove(self._connections, restaurant_id, websocket)

    async def broadcast_to_restaurant(self, restaurant_id: int, payload: dict):
        await self._broadcast(self._connections, restaurant_id, payload)

    async def connect_branch(self, websocket: WebSocket, branch_id: int):
        await self._accept_and_add(self._branch_connections, branch_id, websocket)

    def disconnect_branch(self, websocket: WebSocket, branch_id: int):
        self._remove(self._branch_connections, branch_id, websocket)

    async def broadcast_to_branch(self, branch_id: int, payload: dict):
        await self._broadcast(self._branch_connections, branch_id, payload)

    async def connect_user(self, websocket: WebSocket, user_id: int):
        await self._accept_and_add(self._user_connections, user_id, websocket)

    def disconnect_user(self, websocket: WebSocket, user_id: int):
        self._remove(self._user_connections, user_id, websocket)

    async def broadcast_to_user(self, user_id: int, payload: dict):
        await self._broadcast(self._user_connections, user_id, payload)


manager = ConnectionManager()
