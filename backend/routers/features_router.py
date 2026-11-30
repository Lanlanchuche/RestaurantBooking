"""
features_router.py

Router tổng hợp cho 10 tính năng nâng cấp:
1. Sơ đồ bàn SVG thời gian thực (/api/customer/branches/{branch_id}/floor-plan)
2. Vé QR check-in, xuất lịch .ics & chủ quán check-in hoàn tất đơn
3. Thực đơn đặt trước & tính VietQR đặt cọc (/api/restaurants/branch/{branch_id}/menu)
4. Điểm hẹn tối ưu cho nhóm bạn Multi-source Dijkstra (/api/customer/branches/group-midpoint)
5. Trợ lý tìm quán ngôn ngữ tự nhiên Smart Concierge (/api/customer/concierge)
6. Lọc bán kính thời gian di chuyển đường bộ thực (/api/customer/branches/within-drive)
7. Hàng chờ thông minh Smart Waitlist (/api/customer/waitlist, /api/restaurant/me/waitlist)
8. Danh sách Yêu thích, Bộ sưu tập & Bình chọn nhóm (/api/customer/favorites, /api/customer/polls, /api/restaurants/polls)
9. Bộ kiểm tra Voucher & Điểm thưởng thành viên (/api/customer/vouchers, /api/customer/loyalty)
10. Thống kê giờ cao điểm, tỷ lệ lấp đầy & doanh thu đặt trước (/api/restaurant/me/analytics)
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from backend import auth, models, schemas
from backend.database import get_db
from backend.dependencies import get_current_restaurant_owner, get_current_user
from backend.routers.customer_router import _attach_branch_online_media, _attach_branch_review_stats
from backend.routers.restaurant_router import _build_reservation_dict
from backend.services import (
    concierge_service,
    dijkstra_service,
    menu_voucher_service,
    reservation_service,
    routing_service,
)
from backend.services.websocket_manager import manager

router = APIRouter(tags=["Features"])


def _get_customer(db: Session, current_user: models.User) -> models.Customer:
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


def _optional_customer(
    authorization: Optional[str],
    db: Session,
) -> models.Customer | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    if not token or token == "demo-session-token":
        return None
    try:
        token_data = auth.decode_token(token)
        if not token_data or not token_data.email:
            return None
        user = db.query(models.User).filter(models.User.email == token_data.email).first()
        if user is None:
            return None
        return db.query(models.Customer).filter(models.Customer.user_id == user.id).first()
    except Exception:
        return None


def _branch_summary_dict(b: models.Branch) -> dict[str, Any]:
    return {
        "id": b.id,
        "restaurant_id": b.restaurant_id,
        "name": b.name,
        "address": b.address,
        "latitude": float(b.latitude),
        "longitude": float(b.longitude),
        "phone": b.phone,
        "total_tables": b.total_tables,
        "available_tables": b.available_tables,
        "image_url": getattr(b, "image_url", None),
        "fallback_image_url": getattr(b, "fallback_image_url", None),
        "photos": getattr(b, "photos", []),
        "average_rating": getattr(b, "average_rating", None),
        "reviews_count": getattr(b, "reviews_count", 0),
        "cuisine_id": menu_voucher_service.detect_cuisine_id(b.name, b.address),
    }


# =========================================================
# #1 SƠ ĐỒ BÀN SVG
# =========================================================

@router.get("/api/customer/branches/{branch_id}/floor-plan")
def get_branch_floor_plan(
    branch_id: int,
    reservation_time: Optional[datetime] = Query(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")
    return menu_voucher_service.build_branch_floor_plan(db, branch, reservation_time)


# =========================================================
# #2 VÉ QR CHECK-IN & LỊCH .ICS
# =========================================================

@router.get("/api/customer/reservations/{reservation_id}/ics")
def download_reservation_ics(
    reservation_id: int,
    code: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Response:
    reservation = db.query(models.Reservation).filter(models.Reservation.id == reservation_id).first()
    if reservation is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn đặt bàn.")

    expected_code = models.ensure_checkin_code(reservation.id, reservation.checkin_code)
    customer = _optional_customer(authorization, db)
    allowed = (customer is not None and customer.id == reservation.customer_id) or (
        code is not None and code.strip().upper() == expected_code.upper()
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Không có quyền tải file lịch cho đơn đặt bàn này.")

    branch = db.query(models.Branch).filter(models.Branch.id == reservation.branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")

    ics_content = menu_voucher_service.generate_reservation_ics(reservation, branch)
    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="TableReserve-{expected_code}.ics"',
        },
    )


@router.patch("/api/restaurant/me/reservations/{reservation_id}/complete")
async def complete_res(
    reservation_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
) -> dict[str, Any]:
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=403, detail="Bạn chưa có hồ sơ nhà hàng.")

    res_check = (
        db.query(models.Reservation)
        .join(models.Branch)
        .filter(
            models.Reservation.id == reservation_id,
            models.Branch.restaurant_id == restaurant.id,
        )
        .first()
    )
    if not res_check:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn đặt bàn thuộc nhà hàng của bạn.")

    reservation, points_earned = await reservation_service.complete_reservation(db, reservation_id)
    out = _build_reservation_dict(reservation)
    out["points_awarded"] = points_earned
    return out


@router.post("/api/restaurant/me/checkin")
async def owner_qr_checkin(
    payload: schemas.CheckinRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
) -> dict[str, Any]:
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=403, detail="Bạn chưa có hồ sơ nhà hàng.")

    raw_input = (payload.code or "").strip()
    if raw_input.startswith("{"):
        try:
            parsed_qr = json.loads(raw_input)
            if isinstance(parsed_qr, dict):
                raw_input = str(
                    parsed_qr.get("code")
                    or parsed_qr.get("checkin_code")
                    or parsed_qr.get("id")
                    or raw_input
                ).strip()
        except Exception:
            pass

    raw_code = raw_input.upper()
    q = db.query(models.Reservation).join(models.Branch).filter(models.Branch.restaurant_id == restaurant.id)

    res = q.filter(models.Reservation.checkin_code == raw_code).first()
    if res is None:
        m = re.search(r"(?:TR-)?0*(\d+)(?:-[A-Z0-9]+)?$", raw_code)
        if m:
            rid = int(m.group(1))
            res = q.filter(models.Reservation.id == rid).first()

    if res is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy đơn với mã '{payload.code}'.")

    reservation, points_earned = await reservation_service.complete_reservation(db, int(res.id))
    out = _build_reservation_dict(reservation)
    out["points_awarded"] = points_earned
    out["detail"] = f"Check-in thành công đơn #{reservation.id}! Khách nhận +{points_earned} điểm."
    return out


# =========================================================
# #3 THỰC ĐƠN ĐẶT TRƯỚC
# =========================================================

@router.get("/api/restaurants/branch/{branch_id}/menu")
def get_branch_menu_endpoint(
    branch_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")
    return menu_voucher_service.get_branch_menu(branch)


# =========================================================
# #4 ĐIỂM HẸN TỐI ƯU NHÓM (MULTI-SOURCE DIJKSTRA)
# =========================================================

@router.post("/api/customer/branches/group-midpoint")
async def find_group_midpoint(
    payload: schemas.GroupMidpointRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .order_by(models.Branch.id)
        .all()
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)

    origins = [(float(m.lat), float(m.lng)) for m in payload.members]
    ranked = await dijkstra_service.find_group_midpoint_branches(
        origins=origins,
        branches=branches,
        mode=payload.mode,
        limit=payload.limit,
    )

    candidates = []
    for item in ranked:
        b = item["branch"]
        candidates.append(
            {
                "branch": _branch_summary_dict(b),
                "member_distances_km": item["member_distances_km"],
                "member_times_min": item["member_times_min"],
                "max_distance_km": item["max_distance_km"],
                "total_distance_km": item["total_distance_km"],
                "max_time_minutes": item["max_time_minutes"],
                "spread_minutes": item["spread_minutes"],
            }
        )

    routes_for_top: list[dict[str, Any]] = []
    if payload.include_routes and candidates:
        top_b = candidates[0]["branch"]
        for idx, member in enumerate(payload.members):
            route = await routing_service.get_route(
                float(member.lat),
                float(member.lng),
                float(top_b["latitude"]),
                float(top_b["longitude"]),
            )
            routes_for_top.append(
                {
                    "member_index": idx,
                    "label": member.label,
                    "origin": {"lat": float(member.lat), "lng": float(member.lng)},
                    "distance_km": route.get("distance_km"),
                    "duration_minutes": route.get("duration_minutes"),
                    "geometry": route.get("geometry", []),
                    "source": route.get("source"),
                }
            )

    return {
        "mode": payload.mode,
        "members": [m.model_dump() for m in payload.members],
        "candidates": candidates,
        "top_routes": routes_for_top,
    }


@router.post("/api/customer/branches/{branch_id}/group-routes")
async def get_group_routes_for_branch(
    branch_id: int,
    members: list[schemas.GroupMidpointMember],
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")
    routes = []
    for idx, member in enumerate(members[:6]):
        route = await routing_service.get_route(
            float(member.lat),
            float(member.lng),
            float(branch.latitude),
            float(branch.longitude),
        )
        routes.append(
            {
                "member_index": idx,
                "label": member.label,
                "origin": {"lat": float(member.lat), "lng": float(member.lng)},
                "distance_km": route.get("distance_km"),
                "duration_minutes": route.get("duration_minutes"),
                "geometry": route.get("geometry", []),
                "source": route.get("source"),
            }
        )
    return {"branch_id": branch.id, "routes": routes}


# =========================================================
# #5 SMART CONCIERGE & #6 LỌC BÁN KÍNH THỜI GIAN DI CHUYỂN
# =========================================================

@router.post("/api/customer/concierge")
async def concierge_search(
    payload: schemas.ConciergeRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return await concierge_service.search_concierge(
        db=db,
        query=payload.query,
        user_lat=payload.user_lat,
        user_lng=payload.user_lng,
        limit=payload.limit,
    )


@router.get("/api/customer/branches/within-drive")
async def branches_within_drive_time(
    lat: float = Query(21.0285, ge=-90.0, le=90.0),
    lng: float = Query(105.8542, ge=-180.0, le=180.0),
    max_minutes: int = Query(15, ge=1, le=120),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .all()
    )
    results = await dijkstra_service.find_nearest_branches(
        customer_lat=lat,
        customer_lon=lng,
        branches=branches,
        limit=min(len(branches), 1500),
    )
    matches = []
    for item in results:
        b = item["branch"]
        dist_km = round(float(item["distance_m"]) / 1000.0, 2)
        eta_min = max(1, round(dist_km / 30.0 * 60))
        if eta_min <= max_minutes:
            matches.append(
                {
                    "branch_id": b.id,
                    "distance_km": dist_km,
                    "estimated_time_minutes": eta_min,
                }
            )
    return {
        "origin": {"lat": lat, "lng": lng},
        "max_minutes": max_minutes,
        "count": len(matches),
        "matches": matches,
    }


# =========================================================
# #7 HÀNG CHỜ THÔNG MINH (SMART WAITLIST)
# =========================================================

@router.post("/api/customer/waitlist", status_code=status.HTTP_201_CREATED)
def join_waitlist(
    payload: schemas.WaitlistCreateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    branch = db.query(models.Branch).filter(models.Branch.id == payload.branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")

    existing = (
        db.query(models.WaitlistEntry)
        .filter(
            models.WaitlistEntry.customer_id == customer.id,
            models.WaitlistEntry.branch_id == branch.id,
            models.WaitlistEntry.status.in_(["WAITING", "NOTIFIED"]),
        )
        .first()
    )
    if existing:
        return {
            "id": existing.id,
            "branch_id": branch.id,
            "branch_name": branch.name,
            "status": existing.status,
            "guest_count": existing.guest_count,
            "detail": f"Bạn đã nằm trong hàng chờ tại {branch.name}.",
        }

    pref = payload.preferred_time
    if pref is not None and pref.tzinfo is not None:
        pref = pref.astimezone(timezone.utc).replace(tzinfo=None)
    if pref is None:
        pref = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)

    entry = models.WaitlistEntry(
        customer_id=customer.id,
        branch_id=branch.id,
        guest_count=payload.guest_count,
        preferred_time=pref,
        customer_phone=(payload.customer_phone or customer.phone or "").strip() or None,
        note=(payload.note or "").strip() or None,
        status="WAITING",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {
        "id": entry.id,
        "branch_id": branch.id,
        "branch_name": branch.name,
        "status": entry.status,
        "guest_count": entry.guest_count,
        "detail": f"Đã đăng ký hàng chờ tại {branch.name}. Hệ thống sẽ báo ngay khi có bàn trống!",
    }


@router.get("/api/customer/waitlist")
def list_my_waitlist(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    customer = _get_customer(db, current_user)
    rows = (
        db.query(models.WaitlistEntry)
        .filter(
            models.WaitlistEntry.customer_id == customer.id,
            models.WaitlistEntry.status.in_(["WAITING", "NOTIFIED"]),
        )
        .order_by(models.WaitlistEntry.created_at.desc())
        .all()
    )
    out = []
    for w in rows:
        b = w.branch
        out.append(
            {
                "id": w.id,
                "branch_id": w.branch_id,
                "branch_name": b.name if b else "Chi nhánh",
                "branch_address": b.address if b else "",
                "available_tables": int(b.available_tables) if b else 0,
                "guest_count": w.guest_count,
                "preferred_time": w.preferred_time.isoformat() if w.preferred_time else None,
                "status": w.status,
                "note": w.note,
                "notified_at": w.notified_at.isoformat() if w.notified_at else None,
                "hold_expires_at": w.hold_expires_at.isoformat() if w.hold_expires_at else None,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
        )
    return out


@router.delete("/api/customer/waitlist/{entry_id}")
def cancel_waitlist_entry(
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, str]:
    customer = _get_customer(db, current_user)
    entry = (
        db.query(models.WaitlistEntry)
        .filter(
            models.WaitlistEntry.id == entry_id,
            models.WaitlistEntry.customer_id == customer.id,
        )
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt hàng chờ.")
    entry.status = "CANCELLED"
    db.commit()
    return {"detail": "Đã rời khỏi hàng chờ."}


@router.post("/api/customer/waitlist/{entry_id}/claim", response_model=schemas.ReservationResponse)
async def claim_waitlist_slot(
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> models.Reservation:
    customer = _get_customer(db, current_user)
    entry = (
        db.query(models.WaitlistEntry)
        .filter(
            models.WaitlistEntry.id == entry_id,
            models.WaitlistEntry.customer_id == customer.id,
        )
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt hàng chờ.")
    if entry.status == "CONVERTED":
        raise HTTPException(status_code=400, detail="Lượt hàng chờ này đã được chuyển thành đơn đặt bàn.")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    res_time = entry.preferred_time if entry.preferred_time and entry.preferred_time > now else (now + timedelta(hours=2))
    res = await reservation_service.create_reservation(
        db=db,
        customer_id=customer.id,
        branch_id=int(entry.branch_id),
        guest_count=int(entry.guest_count or 2),
        reservation_time=res_time,
        special_request=f"[Nhận bàn từ Hàng chờ] {entry.note or ''}".strip(),
        customer_name=customer.full_name,
        customer_phone=entry.customer_phone or customer.phone,
    )
    entry.status = "CONVERTED"
    db.commit()
    if res.branch is not None:
        _attach_branch_review_stats(db, [res.branch])
        _attach_branch_online_media(db, [res.branch])
    return res


@router.get("/api/restaurant/me/waitlist")
def owner_list_waitlist(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
) -> list[dict[str, Any]]:
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        return []
    rows = (
        db.query(models.WaitlistEntry)
        .join(models.Branch)
        .filter(
            models.Branch.restaurant_id == restaurant.id,
            models.WaitlistEntry.status.in_(["WAITING", "NOTIFIED"]),
        )
        .order_by(models.WaitlistEntry.created_at.asc())
        .all()
    )
    out = []
    for w in rows:
        out.append(
            {
                "id": w.id,
                "branch_id": w.branch_id,
                "branch_name": w.branch.name if w.branch else "Chi nhánh",
                "customer_name": w.customer.full_name if w.customer else "Khách hàng",
                "customer_phone": w.customer_phone or (w.customer.phone if w.customer else None),
                "guest_count": w.guest_count,
                "preferred_time": w.preferred_time.isoformat() if w.preferred_time else None,
                "status": w.status,
                "note": w.note,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
        )
    return out


@router.post("/api/restaurant/me/waitlist/{entry_id}/notify")
async def owner_notify_waitlist(
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
) -> dict[str, Any]:
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=403, detail="Bạn chưa có hồ sơ nhà hàng.")
    entry = (
        db.query(models.WaitlistEntry)
        .join(models.Branch)
        .filter(
            models.WaitlistEntry.id == entry_id,
            models.Branch.restaurant_id == restaurant.id,
        )
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy khách trong hàng chờ.")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    entry.status = "NOTIFIED"
    entry.notified_at = now
    entry.hold_expires_at = now + timedelta(minutes=10)
    db.commit()

    if entry.customer and entry.customer.user_id:
        await manager.broadcast_to_user(
            int(entry.customer.user_id),
            {
                "event": "waitlist_table_ready",
                "waitlist_id": int(entry.id),
                "branch_id": int(entry.branch_id),
                "branch_name": entry.branch.name if entry.branch else "Nhà hàng",
                "hold_minutes": 10,
            },
        )
    return {"detail": "Đã gửi thông báo giữ bàn 10 phút tới khách hàng.", "status": "NOTIFIED"}


# =========================================================
# #8 WISHLIST & BỘ SƯU TẬP + BÌNH CHỌN NHÓM
# =========================================================

@router.get("/api/customer/favorites")
def list_favorites(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    rows = (
        db.query(models.FavoriteBranch)
        .filter(models.FavoriteBranch.customer_id == customer.id)
        .order_by(models.FavoriteBranch.created_at.desc())
        .all()
    )
    branches = [r.branch for r in rows if r.branch is not None]
    if branches:
        _attach_branch_review_stats(db, branches)
        _attach_branch_online_media(db, branches)

    items = []
    collections: dict[str, int] = {}
    for r in rows:
        if r.branch is None:
            continue
        collections[r.collection_name] = collections.get(r.collection_name, 0) + 1
        items.append(
            {
                "id": r.id,
                "branch_id": r.branch_id,
                "collection_name": r.collection_name,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "branch": _branch_summary_dict(r.branch),
            }
        )
    return {
        "total": len(items),
        "collections": [{"name": k, "count": v} for k, v in collections.items()],
        "items": items,
    }


@router.post("/api/customer/favorites")
def upsert_favorite(
    payload: schemas.FavoriteUpsertRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    branch = db.query(models.Branch).filter(models.Branch.id == payload.branch_id).first()
    if branch is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chi nhánh.")

    existing = (
        db.query(models.FavoriteBranch)
        .filter(
            models.FavoriteBranch.customer_id == customer.id,
            models.FavoriteBranch.branch_id == branch.id,
        )
        .first()
    )
    col_name = payload.collection_name.strip() or "Yêu thích"
    if existing:
        existing.collection_name = col_name
        db.commit()
        return {"id": existing.id, "branch_id": branch.id, "collection_name": col_name, "saved": True}

    fav = models.FavoriteBranch(
        customer_id=customer.id,
        branch_id=branch.id,
        collection_name=col_name,
    )
    db.add(fav)
    db.commit()
    db.refresh(fav)
    return {"id": fav.id, "branch_id": branch.id, "collection_name": col_name, "saved": True}


@router.delete("/api/customer/favorites/{branch_id}")
def delete_favorite(
    branch_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    row = (
        db.query(models.FavoriteBranch)
        .filter(
            models.FavoriteBranch.customer_id == customer.id,
            models.FavoriteBranch.branch_id == branch_id,
        )
        .first()
    )
    if row:
        db.delete(row)
        db.commit()
    return {"branch_id": branch_id, "saved": False}


def _serialize_poll(db: Session, poll: models.GroupPoll) -> dict[str, Any]:
    try:
        branch_ids = [int(x) for x in json.loads(poll.branch_ids_json or "[]")]
    except Exception:
        branch_ids = []

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.id.in_(branch_ids))
        .all()
        if branch_ids
        else []
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)
    branch_map = {int(b.id): b for b in branches}

    votes_by_branch: dict[int, list[str]] = {bid: [] for bid in branch_ids}
    for v in poll.votes:
        votes_by_branch.setdefault(int(v.branch_id), []).append(v.voter_name)

    options = []
    total_votes = 0
    for bid in branch_ids:
        b = branch_map.get(bid)
        if b is None:
            continue
        voters = votes_by_branch.get(bid, [])
        total_votes += len(voters)
        options.append(
            {
                "branch": _branch_summary_dict(b),
                "vote_count": len(voters),
                "voters": voters,
            }
        )

    options.sort(key=lambda o: o["vote_count"], reverse=True)
    return {
        "id": poll.id,
        "share_code": poll.share_code,
        "title": poll.title,
        "creator_name": poll.creator_name,
        "event_time_text": poll.event_time_text,
        "total_votes": total_votes,
        "created_at": poll.created_at.isoformat() if poll.created_at else None,
        "options": options,
    }


@router.post("/api/customer/polls", status_code=status.HTTP_201_CREATED)
def create_group_poll(
    payload: schemas.PollCreateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    clean_ids = list(dict.fromkeys(int(bid) for bid in payload.branch_ids))
    if len(clean_ids) < 2:
        raise HTTPException(status_code=400, detail="Cần chọn ít nhất 2 quán để tạo bình chọn nhóm.")

    share_code = secrets.token_urlsafe(5).replace("-", "").replace("_", "")[:8].upper()
    poll = models.GroupPoll(
        share_code=share_code,
        creator_customer_id=customer.id,
        creator_name=customer.full_name or "Bạn bè",
        title=payload.title.strip(),
        event_time_text=(payload.event_time_text or "").strip() or None,
        branch_ids_json=json.dumps(clean_ids),
    )
    db.add(poll)
    db.commit()
    db.refresh(poll)
    return _serialize_poll(db, poll)


@router.get("/api/customer/polls/mine")
def list_my_polls(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    customer = _get_customer(db, current_user)
    polls = (
        db.query(models.GroupPoll)
        .filter(models.GroupPoll.creator_customer_id == customer.id)
        .order_by(models.GroupPoll.created_at.desc())
        .limit(10)
        .all()
    )
    return [_serialize_poll(db, p) for p in polls]


@router.get("/api/restaurants/polls/{share_code}")
def get_public_poll(
    share_code: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    poll = (
        db.query(models.GroupPoll)
        .filter(models.GroupPoll.share_code == share_code.strip().upper())
        .first()
    )
    if poll is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bảng bình chọn nhóm.")
    return _serialize_poll(db, poll)


@router.post("/api/restaurants/polls/{share_code}/vote")
def vote_public_poll(
    share_code: str,
    payload: schemas.PollVoteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    poll = (
        db.query(models.GroupPoll)
        .filter(models.GroupPoll.share_code == share_code.strip().upper())
        .first()
    )
    if poll is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bảng bình chọn nhóm.")

    voter = payload.voter_name.strip()
    existing = (
        db.query(models.GroupPollVote)
        .filter(
            models.GroupPollVote.poll_id == poll.id,
            models.GroupPollVote.branch_id == payload.branch_id,
            models.GroupPollVote.voter_name == voter,
        )
        .first()
    )
    if existing:
        db.delete(existing)
    else:
        db.add(
            models.GroupPollVote(
                poll_id=poll.id,
                branch_id=payload.branch_id,
                voter_name=voter,
            )
        )
    db.commit()
    db.refresh(poll)
    return _serialize_poll(db, poll)


# =========================================================
# #9 VOUCHERS & LOYALTY POINTS
# =========================================================

@router.get("/api/customer/vouchers")
def list_vouchers(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    customer = _optional_customer(authorization, db)
    points = int(customer.loyalty_points or 120) if customer else 120
    return {
        "vouchers": menu_voucher_service.VOUCHERS,
        "loyalty": menu_voucher_service.compute_loyalty_tier(points),
    }


@router.post("/api/customer/vouchers/validate")
def validate_voucher_endpoint(
    payload: schemas.VoucherValidateRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    customer = _optional_customer(authorization, db)
    points = int(customer.loyalty_points or 120) if customer else 120
    return menu_voucher_service.validate_voucher(
        code=payload.code,
        guest_count=payload.guest_count,
        reservation_time=payload.reservation_time,
        subtotal=payload.subtotal,
        customer_points=points,
    )


@router.get("/api/customer/loyalty")
def get_my_loyalty(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    customer = _get_customer(db, current_user)
    info = menu_voucher_service.compute_loyalty_tier(int(customer.loyalty_points or 0))
    res_count = (
        db.query(models.Reservation)
        .filter(models.Reservation.customer_id == customer.id)
        .count()
    )
    completed_count = (
        db.query(models.Reservation)
        .filter(
            models.Reservation.customer_id == customer.id,
            models.Reservation.status == models.ReservationStatus.COMPLETED,
        )
        .count()
    )
    info["total_reservations"] = res_count
    info["completed_reservations"] = completed_count
    return info


# =========================================================
# #10 OWNER ANALYTICS (GIỜ CAO ĐIỂM & TỶ LỆ LẤP ĐẦY)
# =========================================================

@router.get("/api/restaurant/me/analytics")
def get_owner_analytics(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
) -> dict[str, Any]:
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Chưa có hồ sơ nhà hàng.")

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.restaurant_id == restaurant.id)
        .order_by(models.Branch.id)
        .all()
    )
    reservations = (
        db.query(models.Reservation)
        .join(models.Branch)
        .filter(models.Branch.restaurant_id == restaurant.id)
        .all()
    )

    waitlist_counts_rows = (
        db.query(models.WaitlistEntry.branch_id)
        .join(models.Branch)
        .filter(
            models.Branch.restaurant_id == restaurant.id,
            models.WaitlistEntry.status.in_(["WAITING", "NOTIFIED"]),
        )
        .all()
    )
    waitlist_by_branch: dict[int, int] = {}
    for (bid,) in waitlist_counts_rows:
        waitlist_by_branch[int(bid)] = waitlist_by_branch.get(int(bid), 0) + 1

    hourly_map: dict[int, dict[str, int]] = {
        h: {"hour": h, "label": f"{h:02d}:00", "orders": 0, "guests": 0}
        for h in range(10, 23)
    }
    weekday_labels = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    weekday_map: dict[int, dict[str, Any]] = {
        i: {"day": i, "label": weekday_labels[i], "orders": 0, "guests": 0}
        for i in range(7)
    }

    status_counts = {
        "PENDING": 0,
        "CONFIRMED": 0,
        "COMPLETED": 0,
        "CANCELLED": 0,
        "REJECTED": 0,
    }
    preorder_revenue = 0
    total_guests_served = 0

    for r in reservations:
        st = r.status.value if hasattr(r.status, "value") else str(r.status)
        status_counts[st] = status_counts.get(st, 0) + 1
        guests = int(r.guest_count or 0)
        if st not in ("CANCELLED", "REJECTED"):
            total_guests_served += guests
            preorder_revenue += int(getattr(r, "estimated_total", 0) or 0)

        if r.reservation_time:
            h = max(10, min(22, int(r.reservation_time.hour)))
            hourly_map[h]["orders"] += 1
            hourly_map[h]["guests"] += guests
            wd = r.reservation_time.weekday()
            weekday_map[wd]["orders"] += 1
            weekday_map[wd]["guests"] += guests

    hourly_distribution = list(hourly_map.values())
    weekday_distribution = list(weekday_map.values())
    peak_hours = sorted(
        [h for h in hourly_distribution if h["orders"] > 0],
        key=lambda x: (x["orders"], x["guests"]),
        reverse=True,
    )[:3]

    total_res = len(reservations)
    cancelled_total = status_counts["CANCELLED"] + status_counts["REJECTED"]
    active_success = status_counts["CONFIRMED"] + status_counts["COMPLETED"]
    cancellation_rate = round((cancelled_total / total_res) * 100, 1) if total_res else 0.0
    completion_rate = round((active_success / total_res) * 100, 1) if total_res else 0.0

    branch_occupancy = []
    total_tables_all = 0
    occupied_tables_all = 0
    for b in branches:
        tot = max(1, int(b.total_tables or 1))
        avail = max(0, min(tot, int(b.available_tables or 0)))
        occ = tot - avail
        total_tables_all += tot
        occupied_tables_all += occ
        branch_occupancy.append(
            {
                "branch_id": b.id,
                "branch_name": b.name,
                "total_tables": tot,
                "available_tables": avail,
                "occupied_tables": occ,
                "occupancy_pct": round((occ / tot) * 100, 1),
                "waitlist_count": waitlist_by_branch.get(int(b.id), 0),
            }
        )

    overall_occupancy = round((occupied_tables_all / max(1, total_tables_all)) * 100, 1)

    return {
        "restaurant_name": restaurant.name,
        "total_reservations": total_res,
        "status_breakdown": {
            **status_counts,
            "cancellation_rate_pct": cancellation_rate,
            "completion_rate_pct": completion_rate,
        },
        "hourly_distribution": hourly_distribution,
        "weekday_distribution": weekday_distribution,
        "peak_hours": peak_hours,
        "branch_occupancy": branch_occupancy,
        "overall_occupancy_pct": overall_occupancy,
        "revenue_summary": {
            "preorder_revenue": preorder_revenue,
            "total_guests_served": total_guests_served,
            "active_waitlist_total": sum(waitlist_by_branch.values()),
        },
    }
