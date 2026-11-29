"""
restaurants_router.py

API công khai cho trang chi tiết nhà hàng:
- Ảnh thực tế từ Mapillary (có fallback ảnh đại diện).
- Đánh giá lưu trong SQLite (Foody.vn + khách đặt bàn).
- Chỉ đường bằng thuật toán nội bộ, không dùng Google Maps.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.database import get_db
from backend.services import routing_service

router = APIRouter(prefix="/api/restaurants", tags=["Restaurants"])


def _get_restaurant(db: Session, restaurant_id: int) -> models.Restaurant:
    restaurant = (
        db.query(models.Restaurant)
        .filter(models.Restaurant.id == restaurant_id)
        .first()
    )
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy nhà hàng.",
        )
    return restaurant


def _restaurant_coordinates(
    restaurant: models.Restaurant,
) -> tuple[Optional[float], Optional[float]]:
    """Ưu tiên toạ độ của nhà hàng, sau đó tới chi nhánh đầu tiên."""

    if restaurant.latitude is not None and restaurant.longitude is not None:
        return float(restaurant.latitude), float(restaurant.longitude)

    for branch in restaurant.branches:
        if branch.latitude is not None and branch.longitude is not None:
            return float(branch.latitude), float(branch.longitude)

    return None, None


def _is_real_photo_url(url: str) -> bool:
    """Kiểm tra xem URL có phải là ảnh thực tế (local hoặc Google Maps) hay là UI/chrome."""
    if not url:
        return False
    u = url.lower().strip()
    # Ảnh local đã tải về - luôn chấp nhận
    if u.startswith("/static/images/restaurants/"):
        return True
    # Bỏ URLs là chrome default avatar, map tiles, logo, icon
    if "ogw/" in u or "default-user" in u:
        return False
    if "grass-cs/" in u or "=s32" in u or "=s44" in u or "=s64" in u:
        return False
    # Chấp nhận googleusercontent thực (AF1Qip, /p/, gps-cs-s photos...) với kích thước phù hợp
    if "googleusercontent.com" in u:
        # Loại map tile rõ ràng
        if "/grass-cs/" in u:
            return False
        # Chấp nhận nếu có kích thước chuẩn hóa hoặc là ảnh place/photo
        has_size = "=w800-h600" in u or "=w1200" in u or "=s1200" in u
        is_place_photo = "af1qip" in u or "/p/" in u or "gps-cs-s" in u
        return has_size or is_place_photo
    # Chấp nhận URL http khác nếu trông như ảnh thật (không phải unsplash fallback marker chung)
    if u.startswith("http://") or u.startswith("https://"):
        return True
    return False


def _real_photo_urls(restaurant: models.Restaurant) -> list[str]:
    """Danh sách URLs ảnh thực tế (googleusercontent.com, chuẩn hóa w800-h600)."""
    urls = [photo.url for photo in restaurant.photos if _is_real_photo_url(photo.url)]
    return urls


def _first_real_photo_url(restaurant: models.Restaurant) -> str | None:
    """URL ảnh thật đầu tiên, hoặc None nếu không có ảnh thực."""
    urls = _real_photo_urls(restaurant)
    if urls:
        return urls[0]
    return None


@router.get(
    "",
    response_model=list[schemas.RestaurantImageResponse],
    status_code=status.HTTP_200_OK,
)
def list_restaurants(
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[schemas.RestaurantImageResponse]:
    """Danh sách nhà hàng kèm ảnh thật và ảnh dự phòng (đọc từ SQLite)."""

    restaurants = (
        db.query(models.Restaurant).order_by(models.Restaurant.id).limit(limit).all()
    )
    return [
        schemas.RestaurantImageResponse(
            id=item.id,
            name=item.name,
            address=item.address,
            image_url=_first_real_photo_url(item),
            fallback_image_url=item.fallback_image_url,
            photos=_real_photo_urls(item),
        )
        for item in restaurants
    ]


@router.get(
    "/{restaurant_id}/photos",
    response_model=schemas.PhotoListResponse,
    status_code=status.HTTP_200_OK,
)
def get_restaurant_photos(
    restaurant_id: int,
    limit: int = Query(6, ge=1, le=12),
    db: Session = Depends(get_db),
) -> schemas.PhotoListResponse:
    """Ảnh thật đã cào từ Google Maps, trả ngay từ SQLite (không gọi Mapillary)."""

    restaurant = _get_restaurant(db, restaurant_id)
    photos = _real_photo_urls(restaurant)[:limit]

    return schemas.PhotoListResponse(
        restaurant_id=restaurant.id,
        photos=photos,
        fallback_image_url=restaurant.fallback_image_url,
        source="google_maps" if photos else "fallback",
    )


@router.get(
    "/{restaurant_id}/reviews",
    response_model=schemas.ReviewListResponse,
    status_code=status.HTTP_200_OK,
)
def get_restaurant_reviews(
    restaurant_id: int,
    rating: Optional[int] = Query(None, ge=1, le=5),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> schemas.ReviewListResponse:
    """Danh sách đánh giá, có lọc theo số sao và phân trang."""

    _get_restaurant(db, restaurant_id)

    query = db.query(models.Review).filter(
        models.Review.restaurant_id == restaurant_id
    )
    if rating is not None:
        query = query.filter(models.Review.rating >= rating)

    reviews = (
        query.order_by(models.Review.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    stats = (
        db.query(
            func.avg(models.Review.rating),
            func.count(models.Review.id),
        )
        .filter(models.Review.restaurant_id == restaurant_id)
        .first()
    )
    average = round(float(stats[0]), 1) if stats and stats[0] is not None else 0.0
    total = int(stats[1]) if stats else 0

    distribution = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}
    rows = (
        db.query(models.Review.rating, func.count(models.Review.id))
        .filter(models.Review.restaurant_id == restaurant_id)
        .group_by(models.Review.rating)
        .all()
    )
    for star, count in rows:
        bucket = str(max(1, min(5, round(float(star)))))
        distribution[bucket] += int(count)

    return schemas.ReviewListResponse(
        reviews=[schemas.ReviewResponse.model_validate(item) for item in reviews],
        average_rating=average,
        total_reviews=total,
        distribution=distribution,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/{restaurant_id}/reviews",
    response_model=schemas.ReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_restaurant_review(
    restaurant_id: int,
    data: schemas.ReviewCreate,
    db: Session = Depends(get_db),
) -> models.Review:
    """Khách đặt bàn gửi đánh giá mới cho nhà hàng."""

    _get_restaurant(db, restaurant_id)

    review = models.Review(
        restaurant_id=restaurant_id,
        author_name=(data.author_name or "").strip() or "Khách đặt bàn",
        rating=round(float(data.rating), 1),
        comment=data.comment.strip(),
        source="user",
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


@router.get("/{restaurant_id}/directions")
async def get_restaurant_directions(
    restaurant_id: int,
    from_lat: float = Query(..., ge=-90, le=90),
    from_lng: float = Query(..., ge=-180, le=180),
    db: Session = Depends(get_db),
) -> dict:
    """Lộ trình tới nhà hàng do thuật toán Dijkstra nội bộ tính toán."""

    restaurant = _get_restaurant(db, restaurant_id)
    lat, lng = _restaurant_coordinates(restaurant)
    if lat is None or lng is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nhà hàng chưa có toạ độ để chỉ đường.",
        )

    route = await routing_service.get_route(from_lat, from_lng, lat, lng)
    route.update(
        {
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "destination": {"lat": lat, "lng": lng},
        }
    )
    return route
