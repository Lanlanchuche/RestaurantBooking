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
from backend.services import gmaps_photo_service, routing_service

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
    # Bỏ URLs là chrome default avatar, logo, icon
    if "ogw/" in u or "default-user" in u or "aabkmle5fiwquxu16" in u:
        return False
    if "=s32" in u or "=s44" in u or "=s64" in u:
        return False
    # Chấp nhận googleusercontent thực (AF1Qip, /p/, gps-cs-s, grass-cs, gps-proxy photos...) với kích thước phù hợp
    if "googleusercontent.com" in u:
        # Chấp nhận nếu có kích thước chuẩn hóa hoặc là ảnh place/photo
        has_size = "=w800-h600" in u or "=w1200" in u or "=s1200" in u
        is_place_photo = (
            "af1qip" in u
            or "/p/" in u
            or "gps-cs-s" in u
            or "grass-cs/" in u
            or "gps-proxy/" in u
        )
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
    """Danh sách nhà hàng kèm ảnh Google Maps từ cache trực tuyến (không lưu trong DB)."""

    restaurants = (
        db.query(models.Restaurant).order_by(models.Restaurant.id).limit(limit).all()
    )
    first_branch_map = dict(
        db.query(models.Branch.restaurant_id, func.min(models.Branch.id))
        .group_by(models.Branch.restaurant_id)
        .all()
    )
    results: list[schemas.RestaurantImageResponse] = []
    for item in restaurants:
        primary_branch_id = first_branch_map.get(item.id) or item.id
        primary, fallback, photos = gmaps_photo_service.get_cached_branch_media(int(primary_branch_id))
        results.append(
            schemas.RestaurantImageResponse(
                id=item.id,
                name=item.name,
                address=item.address,
                image_url=primary,
                fallback_image_url=fallback,
                photos=photos,
            )
        )
    return results


@router.get(
    "/branch/{branch_id}/photos",
    response_model=schemas.PhotoListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_branch_online_photos(
    branch_id: int,
    limit: int = Query(5, ge=1, le=10),
    db: Session = Depends(get_db),
) -> schemas.PhotoListResponse:
    """Lấy ảnh thật trực tuyến từ Google Maps cho 1 chi nhánh (không lưu vào DB)."""
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id).first()
    if branch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy chi nhánh.",
        )
    photos = await gmaps_photo_service.get_or_fetch_branch_photos(
        branch.id, branch.name, branch.address, limit=limit
    )
    return schemas.PhotoListResponse(
        restaurant_id=branch.restaurant_id,
        branch_id=branch.id,
        photos=photos,
        fallback_image_url=gmaps_photo_service.fallback_photo_for_branch(branch.id),
        source="google_maps" if photos else "fallback",
    )


@router.get("/directions/route")
async def get_branch_directions(
    from_lat: float = Query(..., ge=-90, le=90),
    from_lng: float = Query(..., ge=-180, le=180),
    to_lat: Optional[float] = Query(None, ge=-90, le=90),
    to_lng: Optional[float] = Query(None, ge=-180, le=180),
    branch_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    """Lộ trình Dijkstra tới chi nhánh hoặc toạ độ đích cụ thể."""

    branch = None
    if branch_id is not None:
        branch = (
            db.query(models.Branch)
            .filter(models.Branch.id == branch_id)
            .first()
        )
        if branch is None and (to_lat is None or to_lng is None):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy chi nhánh để chỉ đường.",
            )

    dest_lat = to_lat if to_lat is not None else (float(branch.latitude) if branch else None)
    dest_lng = to_lng if to_lng is not None else (float(branch.longitude) if branch else None)

    if dest_lat is None or dest_lng is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần truyền branch_id hoặc to_lat/to_lng để chỉ đường.",
        )

    route = await routing_service.get_route(from_lat, from_lng, dest_lat, dest_lng)
    route.update(
        {
            "branch_id": branch.id if branch else branch_id,
            "branch_name": branch.name if branch else "Chi nhánh",
            "restaurant_id": branch.restaurant_id if branch else None,
            "destination": {"lat": dest_lat, "lng": dest_lng},
        }
    )
    return route


@router.get(
    "/{restaurant_id}/photos",
    response_model=schemas.PhotoListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_restaurant_photos(
    restaurant_id: int,
    branch_id: Optional[int] = Query(None, ge=1),
    limit: int = Query(6, ge=1, le=12),
    db: Session = Depends(get_db),
) -> schemas.PhotoListResponse:
    """Lấy ảnh thật trực tuyến từ Google Maps theo từng chi nhánh (không đọc ảnh từ DB)."""

    restaurant = _get_restaurant(db, restaurant_id)
    branch = None
    if branch_id is not None:
        branch = (
            db.query(models.Branch)
            .filter(
                models.Branch.id == branch_id,
                models.Branch.restaurant_id == restaurant_id,
            )
            .first()
        )
    if branch is None and restaurant.branches:
        branch = restaurant.branches[0]

    target_id = branch.id if branch is not None else restaurant.id
    target_name = branch.name if branch is not None else restaurant.name
    target_addr = branch.address if branch is not None else (restaurant.address or "Hà Nội")

    photos = await gmaps_photo_service.get_or_fetch_branch_photos(
        target_id, target_name, target_addr, limit=limit
    )
    fallback_url = gmaps_photo_service.fallback_photo_for_branch(target_id)

    return schemas.PhotoListResponse(
        restaurant_id=restaurant.id,
        branch_id=branch.id if branch is not None else branch_id,
        photos=photos,
        fallback_image_url=fallback_url,
        source="google_maps" if photos else "fallback",
    )


@router.get(
    "/{restaurant_id}/reviews",
    response_model=schemas.ReviewListResponse,
    status_code=status.HTTP_200_OK,
)
def get_restaurant_reviews(
    restaurant_id: int,
    branch_id: Optional[int] = Query(None, ge=1),
    rating: Optional[int] = Query(None, ge=1, le=5),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> schemas.ReviewListResponse:
    """Danh sách đánh giá, ưu tiên lọc theo từng chi nhánh/địa điểm."""

    _get_restaurant(db, restaurant_id)

    base_filter = (
        models.Review.branch_id == branch_id
        if branch_id is not None
        else models.Review.restaurant_id == restaurant_id
    )

    query = db.query(models.Review).filter(base_filter)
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
        .filter(base_filter)
        .first()
    )
    average = round(float(stats[0]), 1) if stats and stats[0] is not None else 0.0
    total = int(stats[1]) if stats else 0

    distribution = {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}
    rows = (
        db.query(models.Review.rating, func.count(models.Review.id))
        .filter(base_filter)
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
    """Khách đặt bàn gửi đánh giá mới cho nhà hàng/chi nhánh."""

    _get_restaurant(db, restaurant_id)

    review = models.Review(
        restaurant_id=restaurant_id,
        branch_id=data.branch_id,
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
    branch_id: Optional[int] = Query(None, ge=1),
    to_lat: Optional[float] = Query(None, ge=-90, le=90),
    to_lng: Optional[float] = Query(None, ge=-180, le=180),
    db: Session = Depends(get_db),
) -> dict:
    """Lộ trình tới nhà hàng/chi nhánh do thuật toán Dijkstra nội bộ tính toán."""

    restaurant = _get_restaurant(db, restaurant_id)
    branch = None
    if branch_id is not None:
        branch = (
            db.query(models.Branch)
            .filter(
                models.Branch.id == branch_id,
                models.Branch.restaurant_id == restaurant_id,
            )
            .first()
        )
    if to_lat is not None and to_lng is not None:
        lat, lng = to_lat, to_lng
    elif branch is not None and branch.latitude is not None and branch.longitude is not None:
        lat, lng = float(branch.latitude), float(branch.longitude)
    else:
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
            "restaurant_name": branch.name if branch else restaurant.name,
            "branch_id": branch.id if branch else branch_id,
            "destination": {"lat": lat, "lng": lng},
        }
    )
    return route
