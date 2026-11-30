"""
Customer Router - TableReserve.

Các API dành cho khách hàng:
- Tìm chi nhánh gần nhất.
- Tạo đặt bàn.
- Xem lịch sử đặt bàn.
- Xem chi tiết đặt bàn.
- Hủy đặt bàn.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import models
from backend import schemas
from backend.database import get_db
from backend.dependencies import get_current_user
from backend.services import dijkstra_service, gmaps_photo_service, reservation_service


router = APIRouter(
    prefix="/api/customer",
    tags=["Customer"],
)


# Dùng tốc độ trung bình để quy đổi khoảng cách đường bộ sang thời gian.
# Đây là giá trị ước tính, không phải thời gian giao thông thực tế.
AVERAGE_DRIVING_SPEED_KMH = 30.0


def _get_customer(
    db: Session,
    current_user: models.User,
) -> models.Customer:
    """Lấy hồ sơ Customer tương ứng với tài khoản đang đăng nhập."""

    customer = (
        db.query(models.Customer)
        .filter(models.Customer.user_id == current_user.id)
        .first()
    )

    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy hồ sơ khách hàng.",
        )

    return customer


def _attach_branch_review_stats(db: Session, branches: list[models.Branch]) -> None:
    """Gắn điểm trung bình và tổng số đánh giá thật cho từng chi nhánh (Foody hoặc Google Maps)."""
    stats_rows = (
        db.query(
            models.Review.branch_id,
            func.avg(models.Review.rating),
            func.count(models.Review.id),
        )
        .filter(models.Review.branch_id.isnot(None))
        .group_by(models.Review.branch_id)
        .all()
    )
    stats_map = {
        int(bid): (round(float(avg_val), 1), int(cnt_val))
        for bid, avg_val, cnt_val in stats_rows
        if bid is not None and avg_val is not None
    }
    for branch in branches:
        hit = stats_map.get(int(branch.id))
        if hit and hit[1] > 0:
            branch.average_rating, branch.reviews_count = hit
        elif branch.gmaps_rating is not None:
            branch.average_rating = round(float(branch.gmaps_rating), 1)
            branch.reviews_count = int(branch.gmaps_reviews_count or 0)
        else:
            branch.average_rating = None
            branch.reviews_count = 0


def _attach_branch_online_media(db: Session, branches: list[models.Branch]) -> None:
    """Gắn URL ảnh trực tuyến từ cache RAM (nạp từ Neon) kết hợp cột image_url trên Neon."""
    for branch in branches:
        avg_val = getattr(branch, "average_rating", None)
        cnt_val = getattr(branch, "reviews_count", 0)
        db_primary = getattr(branch, "image_url", None)
        db_fallback = getattr(branch, "fallback_image_url", None)
        if branch in db:
            db.expunge(branch)
        primary, fallback, photos = gmaps_photo_service.get_cached_branch_media(int(branch.id))
        if not photos and db_primary:
            photos = [db_primary]
        branch._online_photos = photos
        branch.image_url = primary or db_primary
        branch.fallback_image_url = db_fallback or fallback
        branch.average_rating = avg_val
        branch.reviews_count = cnt_val


@router.get(
    "/branches",
    response_model=list[schemas.BranchResponse],
    status_code=status.HTTP_200_OK,
)
async def list_active_branches(
    db: Session = Depends(get_db),
) -> list[models.Branch]:
    """Danh sách toàn bộ chi nhánh đang hoạt động (dùng cho trang đặt bàn)."""

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .order_by(models.Branch.id)
        .all()
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)
    return branches


def _build_nearby_branch_responses(
    results: list[dict],
) -> list[schemas.NearbyBranchResponse]:
    response: list[schemas.NearbyBranchResponse] = []
    for item in results:
        branch = item["branch"]
        distance_m = float(item["distance_m"])
        distance_km = round(distance_m / 1000.0, 2)
        estimated_time = max(
            1,
            round(distance_km / AVERAGE_DRIVING_SPEED_KMH * 60),
        )
        response.append(
            schemas.NearbyBranchResponse(
                **{
                    **{
                        column.name: getattr(branch, column.name)
                        for column in models.Branch.__table__.columns
                    },
                    "photos": branch.photos,
                    "average_rating": getattr(branch, "average_rating", None),
                    "reviews_count": getattr(branch, "reviews_count", 0),
                    "distance_km": distance_km,
                    "estimated_time_minutes": estimated_time,
                }
            )
        )
    return response


@router.get(
    "/branches/nearest",
    response_model=list[schemas.NearbyBranchResponse],
    status_code=status.HTTP_200_OK,
)
async def get_public_nearest_branches(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    limit: int = Query(5, ge=1, le=1500),
    db: Session = Depends(get_db),
) -> list[schemas.NearbyBranchResponse]:
    """Tìm các chi nhánh gần nhất theo khoảng cách đường bộ Dijkstra (endpoint công khai)."""

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .all()
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)

    try:
        results = await dijkstra_service.find_nearest_branches(
            customer_lat=lat,
            customer_lon=lng,
            branches=branches,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Không thể tìm chi nhánh gần nhất.",
        ) from exc

    return _build_nearby_branch_responses(results)


@router.get(
    "/branches/nearby",
    response_model=list[schemas.NearbyBranchResponse],
    status_code=status.HTTP_200_OK,
)
async def get_nearby_branches(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    limit: int = Query(5, ge=1, le=1500),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[schemas.NearbyBranchResponse]:
    """Tìm các chi nhánh đang hoạt động gần vị trí khách hàng."""

    _ = _get_customer(db, current_user)

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .all()
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)

    try:
        results = await dijkstra_service.find_nearest_branches(
            customer_lat=lat,
            customer_lon=lng,
            branches=branches,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Không thể tìm chi nhánh gần nhất.",
        ) from exc

    return _build_nearby_branch_responses(results)


def _attach_reservation_branch_media(db: Session, res: models.Reservation) -> models.Reservation:
    if res and res.branch is not None:
        _attach_branch_review_stats(db, [res.branch])
        _attach_branch_online_media(db, [res.branch])
    return res


@router.post(
    "/reservations",
    response_model=schemas.ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_reservation(
    data: schemas.ReservationCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> models.Reservation:
    """Tạo một reservation mới cho customer đang đăng nhập."""

    customer = _get_customer(db, current_user)

    contact_name = (data.customer_name or "").strip()
    contact_phone = (data.customer_phone or "").strip()

    if len(contact_phone) > 15:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Số điện thoại không hợp lệ (tối đa 15 ký tự).",
        )

    res = await reservation_service.create_reservation(
        db=db,
        customer_id=customer.id,
        branch_id=data.branch_id,
        guest_count=data.guest_count,
        reservation_time=data.reservation_time,
        special_request=data.special_request,
        table_number=data.table_number,
        seating_area=data.seating_area,
        pre_ordered_dishes=data.pre_ordered_dishes,
        voucher_code=data.voucher_code,
        customer_name=contact_name or None,
        customer_phone=contact_phone or None,
    )
    return _attach_reservation_branch_media(db, res)


@router.get(
    "/reservations",
    response_model=list[schemas.ReservationResponse],
    status_code=status.HTTP_200_OK,
)
def get_reservations(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    reservation_status: models.ReservationStatus | None = Query(
        default=None,
        alias="status",
    ),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[models.Reservation]:
    """Lấy lịch sử reservation của customer hiện tại."""

    customer = _get_customer(db, current_user)
    skip = (page - 1) * limit

    rows = reservation_service.get_customer_reservations(
        db=db,
        customer_id=customer.id,
        status=reservation_status,
        skip=skip,
        limit=limit,
    )
    branches = [r.branch for r in rows if r.branch is not None]
    if branches:
        _attach_branch_review_stats(db, branches)
        _attach_branch_online_media(db, branches)
    return rows


@router.get(
    "/reservations/{reservation_id}",
    response_model=schemas.ReservationResponse,
    status_code=status.HTTP_200_OK,
)
def get_reservation(
    reservation_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> models.Reservation:
    """Lấy chi tiết một reservation thuộc customer hiện tại."""

    customer = _get_customer(db, current_user)

    reservation = reservation_service.get_customer_reservation(
        db=db,
        reservation_id=reservation_id,
        customer_id=customer.id,
    )

    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy thông tin đặt bàn.",
        )

    return _attach_reservation_branch_media(db, reservation)


@router.patch(
    "/reservations/{reservation_id}/cancel",
    response_model=schemas.ReservationResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_reservation(
    reservation_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> models.Reservation:
    """Hủy reservation của customer hiện tại."""

    customer = _get_customer(db, current_user)

    res = await reservation_service.cancel_reservation(
        db=db,
        reservation_id=reservation_id,
        customer_id=customer.id,
    )
    return _attach_reservation_branch_media(db, res)
