"""
reservation_service.py

Dịch vụ đặt chỗ cho TableReserve.

Chức năng:
- Tạo đặt chỗ
- Hủy đặt chỗ
- Xác nhận đặt chỗ
- Từ chối đặt chỗ
- Lấy lịch sử đặt chỗ

Sử dụng asyncio.Lock theo từng branch để hạn chế race condition
trong cùng một process.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from backend.models import (
    Branch,
    Customer,
    Reservation,
    ReservationStatus,
    Restaurant,
    WaitlistEntry,
    ensure_checkin_code,
)
from backend.services import menu_voucher_service
from backend.services.email_service import email_service
from backend.services.websocket_manager import manager


logger = logging.getLogger(__name__)


# CONSTANTS


MIN_GUEST_COUNT = 1
CANCELLATION_LIMIT_HOURS = 24
VN_TZ = timezone(timedelta(hours=7))



# BRANCH LOCKS


_branch_locks: dict[int, asyncio.Lock] = {}
_branch_locks_guard = asyncio.Lock()


async def _get_branch_lock(branch_id: int) -> asyncio.Lock:
    """Lấy hoặc tạo asyncio.Lock cho một chi nhánh."""

    async with _branch_locks_guard:
        if branch_id not in _branch_locks:
            _branch_locks[branch_id] = asyncio.Lock()

        return _branch_locks[branch_id]


# =========================================================
# DATETIME HELPERS
# =========================================================

def _utc_now() -> datetime:
    """
    Trả về thời gian hiện tại theo múi giờ Việt Nam (UTC+7, naive)
    để khớp với giờ đặt bàn địa phương do người dùng gửi lên.
    """

    return datetime.now(VN_TZ).replace(tzinfo=None)


def _normalize_datetime(value: datetime) -> datetime:
    """
    Chuẩn hóa datetime về giờ Việt Nam (UTC+7, naive).
    """

    if value.tzinfo is None:
        return value

    return value.astimezone(VN_TZ).replace(tzinfo=None)


# =========================================================
# VALIDATION
# =========================================================

def _validate_guest_count(guest_count: int) -> None:
    """Kiểm tra số lượng khách."""

    if guest_count < MIN_GUEST_COUNT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Số lượng khách phải ít nhất là 1.",
        )


def _validate_branch_availability(branch: Branch) -> None:
    """
    Kiểm tra tính hợp lệ của bộ đếm bàn.

    Điều kiện:
        0 <= available_tables <= total_tables
    """

    if branch.total_tables < 0:
        logger.error(
            "Branch %s has invalid total_tables=%s.",
            branch.id,
            branch.total_tables,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Dữ liệu số lượng bàn của chi nhánh không hợp lệ.",
        )

    if branch.available_tables < 0:
        logger.error(
            "Branch %s has invalid available_tables=%s.",
            branch.id,
            branch.available_tables,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Dữ liệu số bàn trống của chi nhánh không hợp lệ.",
        )

    if branch.available_tables > branch.total_tables:
        logger.error(
            "Branch %s has available_tables=%s > total_tables=%s.",
            branch.id,
            branch.available_tables,
            branch.total_tables,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Dữ liệu số bàn của chi nhánh không nhất quán.",
        )


def _validate_can_return_table(branch: Branch) -> None:
    """
    Kiểm tra trước khi trả lại một bàn cho branch.

    Nếu available_tables đã bằng total_tables thì database đang
    ở trạng thái không nhất quán.
    """

    _validate_branch_availability(branch)

    if branch.available_tables >= branch.total_tables:
        logger.error(
            "Cannot return table to branch %s: "
            "available_tables=%s, total_tables=%s.",
            branch.id,
            branch.available_tables,
            branch.total_tables,
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Không thể hoàn trả bàn do dữ liệu số bàn không nhất quán.",
        )


# =========================================================
# EXTERNAL SERVICES
# =========================================================

# Giữ tham chiếu tới các background task để tránh bị garbage collector
# thu hồi trước khi chúng chạy xong.
_background_tasks: set[asyncio.Task] = set()


def _load_notification_context(
    db: Session,
    reservation_id: int,
) -> Reservation | None:
    """
    Nạp reservation kèm toàn bộ quan hệ cần cho việc gửi thông báo.

    Email/WebSocket chạy trong background task, có thể sau khi request
    session đã đóng. Vì vậy phải eager-load trước:
    - reservation.customer.user (email khách hàng)
    - reservation.branch.restaurant.owner (email chủ nhà hàng)

    Nếu không eager-load, việc truy cập các quan hệ này trong background
    task sẽ phát sinh lazy load trên session đã đóng và gây lỗi.
    """

    return (
        db.query(Reservation)
        .options(
            joinedload(Reservation.customer).joinedload(Customer.user),
            joinedload(Reservation.branch)
            .joinedload(Branch.restaurant)
            .joinedload(Restaurant.owner),
        )
        .filter(Reservation.id == reservation_id)
        .first()
    )


def _build_notification_snapshot(
    notification: Reservation,
) -> tuple[SimpleNamespace, SimpleNamespace, SimpleNamespace]:
    """
    Sao chép dữ liệu cần thiết sang SimpleNamespace tách rời khỏi SQLAlchemy session.
    Tránh lỗi DetachedInstanceError khi background task gửi email chạy sau lúc
    request đã đóng session hoặc gọi db.expunge().
    """
    customer = notification.customer
    cust_user = getattr(customer, "user", None)
    branch = notification.branch
    restaurant = getattr(branch, "restaurant", None)
    owner = getattr(restaurant, "owner", None)

    customer_snap = SimpleNamespace(
        id=getattr(customer, "id", None),
        full_name=getattr(customer, "full_name", None) or "Quý khách",
        phone=getattr(customer, "phone", None),
        loyalty_points=getattr(customer, "loyalty_points", None),
        user=SimpleNamespace(email=getattr(cust_user, "email", None)) if cust_user else None,
    )
    restaurant_snap = (
        SimpleNamespace(
            id=getattr(restaurant, "id", None),
            name=getattr(restaurant, "name", None),
            description=getattr(restaurant, "description", None),
            owner=SimpleNamespace(email=getattr(owner, "email", None)) if owner else None,
        )
        if restaurant
        else None
    )
    branch_snap = SimpleNamespace(
        id=getattr(branch, "id", None),
        restaurant_id=getattr(branch, "restaurant_id", None),
        name=getattr(branch, "name", None) or "TableReserve",
        address=getattr(branch, "address", None),
        phone=getattr(branch, "phone", None),
        restaurant=restaurant_snap,
    )
    reservation_snap = SimpleNamespace(
        id=getattr(notification, "id", None),
        table_number=getattr(notification, "table_number", None),
        seating_area=getattr(notification, "seating_area", None),
        checkin_code=getattr(notification, "checkin_code", None),
        voucher_code=getattr(notification, "voucher_code", None),
        discount_amount=getattr(notification, "discount_amount", 0),
        guest_count=getattr(notification, "guest_count", 1),
        reservation_time=getattr(notification, "reservation_time", None),
        special_request=getattr(notification, "special_request", None),
        status=getattr(notification, "status", None),
    )
    return customer_snap, branch_snap, reservation_snap


async def _run_external_task(
    task_name: str,
    coroutine,
) -> None:
    """
    Chạy service bên ngoài mà không làm ảnh hưởng transaction chính.

    Nếu Email/WebSocket lỗi, chỉ ghi log.
    """

    try:
        await coroutine
    except Exception:
        logger.exception(
            "External service task failed: %s",
            task_name,
        )


def _create_external_task(
    task_name: str,
    coroutine,
) -> None:
    """
    Tạo background task an toàn.

    Lỗi của Email/WebSocket không làm request chính thất bại.
    """

    task = asyncio.create_task(
        _run_external_task(
            task_name,
            coroutine,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


# =========================================================
# CREATE RESERVATION
# =========================================================

async def create_reservation(
    db: Session,
    customer_id: int,
    branch_id: int,
    guest_count: int,
    reservation_time: datetime,
    special_request: str | None = None,
    table_number: int | None = None,
    seating_area: str | None = None,
    pre_ordered_dishes: list | None = None,
    voucher_code: str | None = None,
    customer_name: str | None = None,
    customer_phone: str | None = None,
) -> Reservation:
    """
    Tạo một đặt chỗ mới.

    Luồng:
    1. Validate dữ liệu.
    2. Lock branch.
    3. Kiểm tra branch.
    4. Kiểm tra bàn trống.
    5. Cập nhật thông tin liên hệ của khách (nếu form có nhập).
    6. Tạo reservation PENDING.
    7. Giảm available_tables.
    8. Commit transaction.
    9. Gửi notification/background task.
    """

    # -----------------------------------------------------
    # 1. Validate input
    # -----------------------------------------------------

    _validate_guest_count(guest_count)

    reservation_time = _normalize_datetime(reservation_time)

    if reservation_time <= _utc_now():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể đặt bàn vào khung giờ đã qua. Vui lòng chọn thời gian lớn hơn hiện tại.",
        )

    # -----------------------------------------------------
    # 2. Get branch lock
    # -----------------------------------------------------

    lock = await _get_branch_lock(branch_id)

    # -----------------------------------------------------
    # 3. Critical section
    # -----------------------------------------------------

    async with lock:

        branch = (
            db.query(Branch)
            .filter(Branch.id == branch_id)
            .first()
        )

        if branch is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy chi nhánh.",
            )

        if not branch.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chi nhánh hiện không hoạt động.",
            )

        _validate_branch_availability(branch)

        # -------------------------------------------------
        # 4. Check available tables
        # -------------------------------------------------

        if branch.available_tables <= 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Xin lỗi, chi nhánh này đã hết bàn trống.",
            )

        # -------------------------------------------------
        # 5. Cập nhật thông tin liên hệ của khách hàng
        # -------------------------------------------------

        # Form đặt bàn cho phép khách nhập tên/số điện thoại liên hệ.
        # Lưu vào hồ sơ Customer để email thông báo và dashboard nhà hàng
        # hiển thị đúng số điện thoại (trước đây các giá trị này bị bỏ qua).
        customer = (
            db.query(Customer)
            .filter(Customer.id == customer_id)
            .first()
        )

        if customer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy hồ sơ khách hàng.",
            )

        if customer_name:
            customer.full_name = customer_name

        if customer_phone:
            customer.phone = customer_phone

        # Kiểm tra trùng bàn cụ thể nếu khách đã chọn trên sơ đồ SVG
        if table_number is not None:
            table_conflict = (
                db.query(Reservation)
                .filter(
                    Reservation.branch_id == branch_id,
                    Reservation.table_number == int(table_number),
                    Reservation.status.in_(
                        [ReservationStatus.PENDING, ReservationStatus.CONFIRMED]
                    ),
                    Reservation.reservation_time >= reservation_time - timedelta(hours=2),
                    Reservation.reservation_time <= reservation_time + timedelta(hours=2),
                )
                .first()
            )
            if table_conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Bàn số {table_number} vừa có khách đặt trong khung giờ này, vui lòng chọn bàn khác trên sơ đồ.",
                )

        # Tính tổng món đặt trước + tiền cọc + kiểm tra voucher + điểm thưởng
        clean_dishes, subtotal, deposit_amount = menu_voucher_service.compute_preorder_totals(
            pre_ordered_dishes or [], guest_count
        )
        discount_amount = 0
        applied_voucher = None
        if voucher_code and voucher_code.strip():
            v_check = menu_voucher_service.validate_voucher(
                code=voucher_code,
                guest_count=guest_count,
                reservation_time=reservation_time,
                subtotal=subtotal,
                customer_points=int(customer.loyalty_points or 0),
            )
            if not v_check.get("valid"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=v_check.get("reason") or "Mã ưu đãi không hợp lệ.",
                )
            applied_voucher = v_check["code"]
            discount_amount = int(v_check["discount_amount"] or 0)
            pts_cost = int(v_check.get("points_cost") or 0)
            if pts_cost > 0:
                customer.loyalty_points = max(0, int(customer.loyalty_points or 0) - pts_cost)

        # Thưởng +15 điểm mỗi lượt đặt bàn
        customer.loyalty_points = int(customer.loyalty_points or 0) + 15
        estimated_total = max(0, subtotal - discount_amount)

        # -------------------------------------------------
        # 6. Create reservation
        # -------------------------------------------------

        reservation = Reservation(
            customer_id=customer_id,
            branch_id=branch_id,
            table_number=table_number,
            seating_area=seating_area,
            pre_ordered_dishes_json=json.dumps(clean_dishes, ensure_ascii=False) if clean_dishes else None,
            voucher_code=applied_voucher,
            discount_amount=discount_amount,
            estimated_total=estimated_total,
            deposit_amount=deposit_amount,
            guest_count=guest_count,
            reservation_time=reservation_time,
            special_request=special_request,
            status=ReservationStatus.PENDING,
        )

        # -------------------------------------------------
        # 7. Decrease available tables
        # -------------------------------------------------

        branch.available_tables -= 1

        db.add(reservation)

        # -------------------------------------------------
        # 8. Commit
        # -------------------------------------------------

        try:
            db.flush()
            reservation.checkin_code = ensure_checkin_code(reservation.id)
            db.commit()

            db.refresh(reservation)
            db.refresh(branch)

        except Exception:
            db.rollback()

            logger.exception(
                "Failed to create reservation. "
                "customer_id=%s, branch_id=%s",
                customer_id,
                branch_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Lỗi hệ thống khi tạo đặt bàn.",
            )

        # -------------------------------------------------
        # 9. External services
        # -------------------------------------------------

        notification = _load_notification_context(db, reservation.id)

        if (
            notification is None
            or notification.customer is None
            or notification.branch is None
        ):
            logger.warning(
                "Không tìm thấy đủ dữ liệu để gửi thông báo cho reservation %s.",
                reservation.id,
            )
        else:
            cust_snap, branch_snap, res_snap = _build_notification_snapshot(notification)
            _create_external_task(
                "send_booking_received",
                email_service.send_booking_received(
                    cust_snap,
                    branch_snap,
                    res_snap,
                ),
            )

            _create_external_task(
                "broadcast_new_reservation",
                manager.broadcast_to_restaurant(
                    int(branch_snap.restaurant_id),
                    {
                        "event": "new_reservation",
                        "data": reservation.id,
                    },
                ),
            )
            _create_external_task(
                "broadcast_floor_plan_create",
                manager.broadcast_to_branch(
                    int(branch.id),
                    {
                        "event": "floor_plan_updated",
                        "branch_id": int(branch.id),
                        "available_tables": int(branch.available_tables),
                    },
                ),
            )

        return reservation


# =========================================================
# CANCEL RESERVATION
# =========================================================

async def cancel_reservation(
    db: Session,
    reservation_id: int,
    customer_id: int,
) -> Reservation:
    """
    Hủy đặt bàn của khách hàng.

    Điều kiện:
    - Reservation thuộc customer.
    - Status là PENDING hoặc CONFIRMED.
    - Còn ít nhất 24 giờ trước reservation_time.

    Khi hủy:
    - Status -> CANCELLED
    - available_tables + 1
    """

    # -----------------------------------------------------
    # 1. Find reservation
    # -----------------------------------------------------

    reservation = (
        db.query(Reservation)
        .filter(
            Reservation.id == reservation_id,
            Reservation.customer_id == customer_id,
        )
        .first()
    )

    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy thông tin đặt bàn.",
        )

    # -----------------------------------------------------
    # 2. Validate status
    # -----------------------------------------------------

    if reservation.status not in (
        ReservationStatus.PENDING,
        ReservationStatus.CONFIRMED,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chỉ những đơn PENDING hoặc CONFIRMED mới có thể hủy.",
        )

    # -----------------------------------------------------
    # 3. Validate 24-hour rule
    # -----------------------------------------------------

    reservation_time = _normalize_datetime(
        reservation.reservation_time
    )

    deadline = reservation_time - timedelta(
        hours=CANCELLATION_LIMIT_HOURS
    )

    if _utc_now() > deadline:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể hủy đặt bàn khi còn dưới 24 giờ.",
        )

    # -----------------------------------------------------
    # 4. Lock branch
    # -----------------------------------------------------

    branch_id = int(reservation.branch_id)

    lock = await _get_branch_lock(branch_id)

    async with lock:

        # -------------------------------------------------
        # 5. Re-query reservation after lock
        # -------------------------------------------------

        reservation = (
            db.query(Reservation)
            .filter(
                Reservation.id == reservation_id,
                Reservation.customer_id == customer_id,
            )
            .first()
        )

        if reservation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy thông tin đặt bàn.",
            )

        if reservation.status not in (
            ReservationStatus.PENDING,
            ReservationStatus.CONFIRMED,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Đơn đặt bàn này đã được xử lý hoặc đã hủy.",
            )

        # -------------------------------------------------
        # 6. Re-check 24-hour rule inside lock
        # -------------------------------------------------

        reservation_time = _normalize_datetime(
            reservation.reservation_time
        )

        deadline = reservation_time - timedelta(
            hours=CANCELLATION_LIMIT_HOURS
        )

        if _utc_now() > deadline:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Không thể hủy đặt bàn khi còn dưới 24 giờ.",
            )

        # -------------------------------------------------
        # 7. Find branch
        # -------------------------------------------------

        branch = (
            db.query(Branch)
            .filter(Branch.id == reservation.branch_id)
            .first()
        )

        if branch is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy chi nhánh của đặt bàn.",
            )

        _validate_can_return_table(branch)

        # -------------------------------------------------
        # 8. Return table
        # -------------------------------------------------

        branch.available_tables += 1

        # -------------------------------------------------
        # 9. Change status
        # -------------------------------------------------

        reservation.status = ReservationStatus.CANCELLED

        # -------------------------------------------------
        # 10. Commit
        # -------------------------------------------------

        try:
            db.commit()

            db.refresh(reservation)
            db.refresh(branch)

        except Exception:
            db.rollback()

            logger.exception(
                "Failed to cancel reservation %s.",
                reservation_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Lỗi hệ thống khi hủy đặt bàn.",
            )

        # -------------------------------------------------
        # 11. External service
        # -------------------------------------------------

        notification = _load_notification_context(db, reservation.id)

        if (
            notification is None
            or notification.customer is None
            or notification.branch is None
        ):
            logger.warning(
                "Không tìm thấy đủ dữ liệu để gửi email hủy cho reservation %s.",
                reservation.id,
            )
        else:
            cust_snap, branch_snap, res_snap = _build_notification_snapshot(notification)
            _create_external_task(
                "send_cancelled",
                email_service.send_cancelled(
                    cust_snap,
                    branch_snap,
                    res_snap,
                ),
            )
            _create_external_task(
                "broadcast_floor_plan_cancel",
                manager.broadcast_to_branch(
                    int(branch.id),
                    {
                        "event": "floor_plan_updated",
                        "branch_id": int(branch.id),
                        "available_tables": int(branch.available_tables),
                    },
                ),
            )

        _trigger_waitlist_notification(db, branch)
        return reservation


# =========================================================
# CONFIRM RESERVATION
# =========================================================

async def confirm_reservation(
    db: Session,
    reservation_id: int,
    table_number: int | None = None,
) -> Reservation:
    """
    Xác nhận reservation PENDING.

    Khi CONFIRMED:
    - Status -> CONFIRMED
    - available_tables không thay đổi
    """

    # -----------------------------------------------------
    # 1. Find reservation
    # -----------------------------------------------------

    reservation = (
        db.query(Reservation)
        .filter(Reservation.id == reservation_id)
        .first()
    )

    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy đặt bàn.",
        )

    # -----------------------------------------------------
    # 2. Lock branch
    # -----------------------------------------------------

    lock = await _get_branch_lock(
        int(reservation.branch_id)
    )

    async with lock:

        # -------------------------------------------------
        # 3. Re-query
        # -------------------------------------------------

        reservation = (
            db.query(Reservation)
            .filter(Reservation.id == reservation_id)
            .first()
        )

        if reservation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy đặt bàn.",
            )

        # -------------------------------------------------
        # 4. Validate status
        # -------------------------------------------------

        if reservation.status != ReservationStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chỉ có thể xác nhận đơn đang PENDING.",
            )

        # -------------------------------------------------
        # 5. Change status & optional table assignment
        # -------------------------------------------------

        reservation.status = ReservationStatus.CONFIRMED
        if table_number is not None:
            reservation.table_number = int(table_number)
        if not reservation.checkin_code:
            reservation.checkin_code = ensure_checkin_code(reservation.id)

        # -------------------------------------------------
        # 6. Commit
        # -------------------------------------------------

        try:
            db.commit()
            db.refresh(reservation)

        except Exception:
            db.rollback()

            logger.exception(
                "Failed to confirm reservation %s.",
                reservation_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Lỗi hệ thống khi xác nhận đặt bàn.",
            )

        # -------------------------------------------------
        # 7. External service
        # -------------------------------------------------

        notification = _load_notification_context(db, reservation.id)

        if (
            notification is None
            or notification.customer is None
            or notification.branch is None
        ):
            logger.warning(
                "Không tìm thấy đủ dữ liệu để gửi email xác nhận cho reservation %s.",
                reservation.id,
            )
        else:
            cust_snap, branch_snap, res_snap = _build_notification_snapshot(notification)
            _create_external_task(
                "send_confirmed",
                email_service.send_confirmed(
                    cust_snap,
                    branch_snap,
                    res_snap,
                ),
            )

        return reservation


# =========================================================
# REJECT RESERVATION
# =========================================================

async def reject_reservation(
    db: Session,
    reservation_id: int,
    rejection_reason: str,
) -> Reservation:
    """
    Từ chối reservation PENDING.

    Điều kiện:
    - rejection_reason không được rỗng.
    - Reservation phải PENDING.

    Khi REJECTED:
    - Status -> REJECTED
    - rejection_reason được lưu.
    - available_tables + 1
    """

    # -----------------------------------------------------
    # 1. Validate reason
    # -----------------------------------------------------

    reason = rejection_reason.strip()

    if not reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phải cung cấp lý do từ chối.",
        )

    # -----------------------------------------------------
    # 2. Find reservation
    # -----------------------------------------------------

    reservation = (
        db.query(Reservation)
        .filter(Reservation.id == reservation_id)
        .first()
    )

    if reservation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy đặt bàn.",
        )

    # -----------------------------------------------------
    # 3. Lock branch
    # -----------------------------------------------------

    lock = await _get_branch_lock(
        int(reservation.branch_id)
    )

    async with lock:

        # -------------------------------------------------
        # 4. Re-query
        # -------------------------------------------------

        reservation = (
            db.query(Reservation)
            .filter(Reservation.id == reservation_id)
            .first()
        )

        if reservation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy đặt bàn.",
            )

        # -------------------------------------------------
        # 5. Validate status
        # -------------------------------------------------

        if reservation.status != ReservationStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chỉ có thể từ chối đơn đang PENDING.",
            )

        # -------------------------------------------------
        # 6. Find branch
        # -------------------------------------------------

        branch = (
            db.query(Branch)
            .filter(Branch.id == reservation.branch_id)
            .first()
        )

        if branch is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Không tìm thấy chi nhánh của đặt bàn.",
            )

        _validate_can_return_table(branch)

        # -------------------------------------------------
        # 7. Return table
        # -------------------------------------------------

        branch.available_tables += 1

        # -------------------------------------------------
        # 8. Update reservation
        # -------------------------------------------------

        reservation.status = ReservationStatus.REJECTED
        reservation.rejection_reason = reason

        # -------------------------------------------------
        # 9. Commit
        # -------------------------------------------------

        try:
            db.commit()

            db.refresh(reservation)
            db.refresh(branch)

        except Exception:
            db.rollback()

            logger.exception(
                "Failed to reject reservation %s.",
                reservation_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Lỗi hệ thống khi từ chối đặt bàn.",
            )

        # -------------------------------------------------
        # 10. External service
        # -------------------------------------------------

        notification = _load_notification_context(db, reservation.id)

        if (
            notification is None
            or notification.customer is None
            or notification.branch is None
        ):
            logger.warning(
                "Không tìm thấy đủ dữ liệu để gửi email từ chối cho reservation %s.",
                reservation.id,
            )
        else:
            cust_snap, branch_snap, res_snap = _build_notification_snapshot(notification)
            _create_external_task(
                "send_rejected",
                email_service.send_rejected(
                    cust_snap,
                    branch_snap,
                    res_snap,
                    reason,
                ),
            )
            _create_external_task(
                "broadcast_floor_plan_reject",
                manager.broadcast_to_branch(
                    int(branch.id),
                    {
                        "event": "floor_plan_updated",
                        "branch_id": int(branch.id),
                        "available_tables": int(branch.available_tables),
                    },
                ),
            )

        _trigger_waitlist_notification(db, branch)
        return reservation


def _trigger_waitlist_notification(db: Session, branch: Branch) -> None:
    """Thông báo cho khách đầu hàng chờ nếu chi nhánh vừa có thêm bàn trống."""
    if int(branch.available_tables or 0) <= 0:
        return
    entry = (
        db.query(WaitlistEntry)
        .options(joinedload(WaitlistEntry.customer).joinedload(Customer.user))
        .filter(
            WaitlistEntry.branch_id == branch.id,
            WaitlistEntry.status == "WAITING",
        )
        .order_by(WaitlistEntry.created_at.asc(), WaitlistEntry.id.asc())
        .first()
    )
    if entry is None:
        return
    now = _utc_now()
    entry.status = "NOTIFIED"
    entry.notified_at = now
    entry.hold_expires_at = now + timedelta(minutes=10)
    try:
        db.commit()
    except Exception:
        db.rollback()
        return

    if entry.customer and entry.customer.user_id:
        _create_external_task(
            "broadcast_waitlist_ready",
            manager.broadcast_to_user(
                int(entry.customer.user_id),
                {
                    "event": "waitlist_table_ready",
                    "waitlist_id": int(entry.id),
                    "branch_id": int(branch.id),
                    "branch_name": branch.name,
                    "hold_minutes": 10,
                },
            ),
        )


# =========================================================
# COMPLETE / CHECK-IN RESERVATION
# =========================================================

async def complete_reservation(
    db: Session,
    reservation_id: int,
) -> tuple[Reservation, int]:
    """Chuyển đơn sang COMPLETED (check-in xong bàn), hoàn bàn và cộng điểm thành viên."""
    reservation = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if reservation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đặt bàn.")

    lock = await _get_branch_lock(int(reservation.branch_id))
    async with lock:
        reservation = db.query(Reservation).filter(Reservation.id == reservation_id).first()
        if reservation is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy đặt bàn.")
        if reservation.status not in (ReservationStatus.CONFIRMED, ReservationStatus.PENDING):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chỉ có thể check-in / hoàn tất đơn đang PENDING hoặc CONFIRMED.",
            )
        branch = db.query(Branch).filter(Branch.id == reservation.branch_id).first()
        customer = db.query(Customer).filter(Customer.id == reservation.customer_id).first()

        reservation.status = ReservationStatus.COMPLETED
        if not reservation.checkin_code:
            reservation.checkin_code = ensure_checkin_code(reservation.id)
        if branch is not None and int(branch.available_tables or 0) < int(branch.total_tables or 0):
            branch.available_tables += 1

        points_earned = 50 + int(reservation.guest_count or 1) * 10
        if customer is not None:
            customer.loyalty_points = int(customer.loyalty_points or 0) + points_earned

        try:
            db.commit()
            db.refresh(reservation)
            if branch is not None:
                db.refresh(branch)
        except Exception:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Lỗi hệ thống khi check-in hoàn tất đơn.",
            )

        notification = _load_notification_context(db, reservation.id)
        if (
            notification is not None
            and notification.customer is not None
            and notification.branch is not None
        ):
            cust_snap, branch_snap, res_snap = _build_notification_snapshot(notification)
            _create_external_task(
                "send_completed",
                email_service.send_completed(
                    cust_snap,
                    branch_snap,
                    res_snap,
                    points_earned=points_earned,
                ),
            )

        if branch is not None:
            _create_external_task(
                "broadcast_floor_plan_complete",
                manager.broadcast_to_branch(
                    int(branch.id),
                    {
                        "event": "floor_plan_updated",
                        "branch_id": int(branch.id),
                        "available_tables": int(branch.available_tables),
                    },
                ),
            )
            _trigger_waitlist_notification(db, branch)

        return reservation, points_earned


# =========================================================
# GET CUSTOMER RESERVATIONS
# =========================================================

def get_customer_reservations(
    db: Session,
    customer_id: int,
    status: ReservationStatus | None = None,
    skip: int = 0,
    limit: int = 20,
) -> list[Reservation]:
    """
    Lấy lịch sử đặt bàn của customer.

    Kết quả:
    - Mới nhất trước.
    - Có thể lọc theo status.
    - Có phân trang.
    """

    if skip < 0:
        skip = 0

    if limit <= 0:
        limit = 20

    query = (
        db.query(Reservation)
        .filter(
            Reservation.customer_id == customer_id
        )
    )

    if status is not None:
        query = query.filter(
            Reservation.status == status
        )

    return (
        query
        .order_by(
            # Mới nhất theo THỜI ĐIỂM ĐẶT (created_at), không theo giờ bữa ăn:
            # nếu sort theo reservation_time, một đơn vừa đặt cho khung giờ sớm
            # sẽ bị chìm phía dưới các đơn cũ đặt cho khung giờ muộn hơn.
            Reservation.created_at.desc(),
            Reservation.id.desc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )


# =========================================================
# GET ONE CUSTOMER RESERVATION
# =========================================================

def get_customer_reservation(
    db: Session,
    reservation_id: int,
    customer_id: int,
) -> Reservation | None:
    """Lấy một reservation thuộc về customer."""

    return (
        db.query(Reservation)
        .filter(
            Reservation.id == reservation_id,
            Reservation.customer_id == customer_id,
        )
        .first()
    )