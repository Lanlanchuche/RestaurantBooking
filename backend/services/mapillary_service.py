"""
mapillary_service.py

Lấy ảnh đường phố thực tế quanh một nhà hàng từ Mapillary Graph API.

Ghi chú kỹ thuật:
- `thumb_1024_url` là URL có thời hạn (TTL), nên KHÔNG lưu vào SQLite.
  Kết quả được cache trong RAM theo `restaurant_id`, hết hạn sau 1 giờ.
- Nếu Mapillary không có ảnh (quán trong ngõ nhỏ) hoặc lỗi mạng/timeout,
  tự động trả về ảnh dự phòng `image_url` của nhà hàng.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

MAPILLARY_IMAGES_URL = "https://graph.mapillary.com/images"
MAPILLARY_TOKEN = os.getenv("MAPILLARY_ACCESS_TOKEN", "").strip()

# Bán kính khung tìm ảnh (độ). Mapillary từ chối khung 0.004 x 0.004 độ
# ("Please reduce the amount of data"), nên dùng khung 0.002 x 0.002 độ
# (~220 m mỗi cạnh) — vẫn nằm dưới giới hạn 0.01 độ vuông của API v4.
BBOX_DELTA = 0.001
CACHE_TTL_SECONDS = 60 * 60
# Mapillary có thể mất 8–12 giây cho khung ảnh có nhiều kết quả.
REQUEST_TIMEOUT = 9.0
# Mapillary trả kết quả mẫu ngẫu nhiên: cùng một bbox có lần rỗng, lần có ảnh.
MAX_ATTEMPTS = 2

# restaurant_id -> {"expires_at": float, "photos": list[str]}
_photo_cache: dict[int, dict[str, Any]] = {}


def _fallback_photo(image_url: str | None) -> str | None:
    return image_url or None


async def get_nearby_photos(
    lat: float | None,
    lng: float | None,
    *,
    restaurant_id: int | None = None,
    image_url: str | None = None,
    limit: int = 6,
) -> list[str]:
    """Trả về tối đa `limit` URL ảnh Mapillary quanh (lat, lng).

    Không bao giờ raise: mọi lỗi đều fallback về `image_url`.
    """

    now = time.time()
    if restaurant_id is not None:
        cached = _photo_cache.get(restaurant_id)
        if cached and cached["expires_at"] > now:
            return list(cached["photos"])

    photos: list[str] = []
    from_mapillary = False

    if lat is not None and lng is not None and MAPILLARY_TOKEN:
        params_base = {
            "access_token": MAPILLARY_TOKEN,
            "fields": "id,thumb_1024_url,captured_at,geometry",
            "limit": max(1, min(int(limit), 20)),
        }
        # Mapillary lấy mẫu ngẫu nhiên trong bbox nên cùng một khung có thể
        # trả rỗng ở lần này và có ảnh ở lần sau; thử tối đa 3 lần, mỗi lần
        # dịch khung một chút để tăng khả năng gặp ảnh.
        for attempt in range(MAX_ATTEMPTS):
            offset = attempt * 0.0004
            bbox = ",".join(
                str(round(value, 6))
                for value in (
                    lng - BBOX_DELTA + offset,
                    lat - BBOX_DELTA + offset,
                    lng + BBOX_DELTA + offset,
                    lat + BBOX_DELTA + offset,
                )
            )
            try:
                params = {**params_base, "bbox": bbox}
                async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                    response = await client.get(MAPILLARY_IMAGES_URL, params=params)
                response.raise_for_status()
                payload = response.json()
                for item in payload.get("data", []):
                    url = item.get("thumb_1024_url")
                    if url and url not in photos:
                        photos.append(url)
                if photos:
                    break
            except Exception as exc:  # noqa: BLE001 - luôn fallback
                logger.warning(
                    "Mapillary lỗi cho nhà hàng %s (lần %s): %s",
                    restaurant_id,
                    attempt + 1,
                    exc or type(exc).__name__,
                )
        from_mapillary = bool(photos)

    if not photos:
        fallback = _fallback_photo(image_url)
        if fallback:
            photos = [fallback]

    if restaurant_id is not None:
        # Chỉ cache lâu khi có ảnh Mapillary. Fallback (có thể do mạng tạm lỗi)
        # chỉ giữ 1 phút để lần tải sau thử lại được.
        ttl = CACHE_TTL_SECONDS if from_mapillary else 60
        _photo_cache[restaurant_id] = {
            "expires_at": now + ttl,
            "photos": photos,
        }

    return photos
