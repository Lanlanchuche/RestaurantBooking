"""
restaurant_router.py

Các API RESTful dành cho RESTAURANT_OWNER quản lý hồ sơ nhà hàng, chi nhánh 
và xử lý các yêu cầu đặt bàn (xác nhận/từ chối).
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_restaurant_owner
from backend import models, schemas
from backend.services import reservation_service
from backend.services.email_service import email_service

router = APIRouter(prefix="/api/restaurant", tags=["Restaurant"])

@router.post("/", response_model=schemas.RestaurantResponse, status_code=201)
async def create_restaurant(
    data: schemas.RestaurantCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Tạo mới hồ sơ nhà hàng cho tài khoản hiện tại.

    Args:
        data: Thông tin nhà hàng cần tạo.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại, bắt buộc role = RESTAURANT_OWNER.

    Returns:
        Đối tượng Restaurant vừa tạo.

    Raises:
        HTTPException(403): Nếu user không phải RESTAURANT_OWNER.
        HTTPException(400): Nếu user đã tạo nhà hàng rồi.
    """
    if current_user.role != models.UserRole.RESTAURANT_OWNER:
        raise HTTPException(status_code=403, detail="Chỉ RESTAURANT_OWNER mới có thể tạo nhà hàng")
    
    existing = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if existing:
        raise HTTPException(status_code=400, detail="Mỗi tài khoản chỉ được tạo 1 nhà hàng")
        
    restaurant = models.Restaurant(**data.model_dump(), owner_id=current_user.id)
    db.add(restaurant)
    db.commit()
    db.refresh(restaurant)
    return restaurant

@router.get("/me", response_model=schemas.RestaurantResponse)
async def get_my_restaurant(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Lấy thông tin nhà hàng của tài khoản hiện tại.

    Args:
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Đối tượng Restaurant.

    Raises:
        HTTPException(404): Nếu user chưa có hồ sơ nhà hàng.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Chưa có hồ sơ nhà hàng")
    return restaurant

@router.put("/me", response_model=schemas.RestaurantResponse)
async def update_my_restaurant(
    data: schemas.RestaurantCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Cập nhật thông tin hồ sơ nhà hàng.

    Args:
        data: Thông tin nhà hàng mới.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Đối tượng Restaurant sau khi cập nhật.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Chưa có hồ sơ nhà hàng")
    
    for key, value in data.model_dump().items():
        setattr(restaurant, key, value)
        
    db.commit()
    db.refresh(restaurant)
    return restaurant

@router.get("/me/branches", response_model=List[schemas.BranchResponse])
async def list_branches(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Lấy danh sách tất cả chi nhánh thuộc về nhà hàng của người dùng.

    Args:
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Danh sách các đối tượng Branch.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        return []
    return db.query(models.Branch).filter(models.Branch.restaurant_id == restaurant.id).all()

@router.post("/me/branches", response_model=schemas.BranchResponse, status_code=201)
async def add_branch(
    data: schemas.BranchCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Thêm một chi nhánh mới cho nhà hàng.
    Khởi tạo available_tables bằng total_tables.

    Args:
        data: Thông tin chi nhánh cần thêm.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Đối tượng Branch vừa tạo.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Chưa có hồ sơ nhà hàng")
        
    branch = models.Branch(
        **data.model_dump(), 
        restaurant_id=restaurant.id,
        available_tables=data.total_tables
    )
    db.add(branch)
    db.commit()
    db.refresh(branch)
    return branch

@router.patch("/me/branches/{branch_id}", response_model=schemas.BranchResponse)
async def edit_branch(
    branch_id: int,
    data: schemas.BranchUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Chỉnh sửa thông tin chi nhánh.
    Nếu thay đổi total_tables, available_tables sẽ được tự động điều chỉnh bù trừ.

    Args:
        branch_id: ID chi nhánh cần sửa.
        data: Dữ liệu cần sửa (có thể không truyền toàn bộ trường).
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Đối tượng Branch đã được sửa.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id, models.Branch.restaurant_id == restaurant.id).first() if restaurant else None
    
    if not branch:
        raise HTTPException(status_code=404, detail="Chi nhánh không tồn tại hoặc không thuộc quyền sở hữu")
        
    update_data = data.model_dump(exclude_unset=True)
    # Nếu frontend gửi available_tables tường minh, dùng trực tiếp
    # Nếu chỉ thay đổi total_tables, tự động điều chỉnh available_tables theo diff
    if 'total_tables' in update_data and 'available_tables' not in update_data:
        diff = update_data['total_tables'] - branch.total_tables
        branch.available_tables = max(0, min(update_data['total_tables'], branch.available_tables + diff))
        
    for key, value in update_data.items():
        setattr(branch, key, value)
    
    # Đảm bảo available_tables không vượt quá total_tables sau khi set
    if branch.available_tables > branch.total_tables:
        branch.available_tables = branch.total_tables
        
    db.commit()
    db.refresh(branch)
    return branch

@router.delete("/me/branches/{branch_id}")
async def delete_branch(
    branch_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Xóa một chi nhánh khỏi hệ thống.

    Args:
        branch_id: ID chi nhánh cần xóa.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Thông báo xóa thành công.
    """
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.owner_id == current_user.id).first()
    branch = db.query(models.Branch).filter(models.Branch.id == branch_id, models.Branch.restaurant_id == restaurant.id).first() if restaurant else None
    
    if not branch:
        raise HTTPException(status_code=404, detail="Chi nhánh không tồn tại")
        
    db.delete(branch)
    db.commit()
    return {"detail": "Xóa chi nhánh thành công"}

@router.get("/me/info")
async def get_restaurant_info(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Lấy thông tin cơ bản nhà hàng (bao gồm restaurant_id) cho frontend.
    Được dùng để khởi tạo WebSocket với đúng restaurant_id.
    """
    restaurant = db.query(models.Restaurant).filter(
        models.Restaurant.owner_id == current_user.id
    ).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Chưa có hồ sơ nhà hàng")
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "address": restaurant.address,
        "description": restaurant.description,
        "owner_id": restaurant.owner_id,
    }


def _build_reservation_dict(r: models.Reservation) -> Dict[str, Any]:
    """
    Chuyển đổi đối tượng Reservation ORM sang dict đầy đủ thông tin,
    bao gồm customer_name, customer_phone, branch_name cho frontend dashboard.
    """
    customer_name = "Khách hàng"
    customer_phone = None
    customer_email = None
    if r.customer:
        customer_name = r.customer.full_name or "Khách hàng"
        customer_phone = r.customer.phone
        # Lấy email từ user gốc qua relationship
        if r.customer.user:
            customer_email = r.customer.user.email

    branch_name = "Chi nhánh"
    if r.branch:
        branch_name = r.branch.name

    return {
        "id": r.id,
        "customer_id": r.customer_id,
        "branch_id": r.branch_id,
        "branch_name": branch_name,
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "customer_email": customer_email,
        "table_number": r.table_number,
        "seating_area": getattr(r, "seating_area", None),
        "checkin_code": models.ensure_checkin_code(r.id, getattr(r, "checkin_code", None)),
        "pre_ordered_dishes": getattr(r, "pre_ordered_dishes", []) or [],
        "voucher_code": getattr(r, "voucher_code", None),
        "discount_amount": int(getattr(r, "discount_amount", 0) or 0),
        "estimated_total": int(getattr(r, "estimated_total", 0) or 0),
        "deposit_amount": int(getattr(r, "deposit_amount", 0) or 0),
        "guest_count": r.guest_count,
        "reservation_time": r.reservation_time.isoformat() if r.reservation_time else None,
        "special_requests": r.special_request,
        "special_request": r.special_request,
        "status": r.status.value if hasattr(r.status, "value") else r.status,
        "rejection_reason": r.rejection_reason,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        # Nested objects cho schema compat
        "customer": {
            "id": r.customer.id if r.customer else r.customer_id,
            "full_name": customer_name,
            "phone": customer_phone,
            "address": r.customer.address if r.customer else None,
        },
        "branch": {
            "id": r.branch.id if r.branch else r.branch_id,
            "restaurant_id": r.branch.restaurant_id if r.branch else None,
            "name": branch_name,
            "address": r.branch.address if r.branch else None,
            "latitude": float(r.branch.latitude) if r.branch and r.branch.latitude else None,
            "longitude": float(r.branch.longitude) if r.branch and r.branch.longitude else None,
            "phone": r.branch.phone if r.branch else None,
            "total_tables": r.branch.total_tables if r.branch else 0,
            "available_tables": r.branch.available_tables if r.branch else 0,
            "is_active": r.branch.is_active if r.branch else True,
            "created_at": r.branch.created_at.isoformat() if r.branch and r.branch.created_at else None,
        }
    }


@router.get("/me/reservations")
async def list_reservations(
    status: Optional[str] = None,
    page: int = 1,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Lấy danh sách các đơn đặt bàn gửi đến nhà hàng, có hỗ trợ phân trang và lọc.

    Args:
        status: (Tùy chọn) Lọc theo trạng thái (PENDING, CONFIRMED, ...).
        page: Số trang.
        limit: Số kết quả mỗi trang.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.

    Returns:
        Danh sách đơn đặt bàn được sắp xếp mới nhất ở trên, kèm thông tin customer & branch.
    """
    restaurant = db.query(models.Restaurant).filter(
        models.Restaurant.owner_id == current_user.id
    ).first()
    if not restaurant:
        return []

    query = (
        db.query(models.Reservation)
        .join(models.Branch)
        .filter(models.Branch.restaurant_id == restaurant.id)
    )
    if status:
        query = query.filter(models.Reservation.status == status)

    reservations = (
        query
        .order_by(models.Reservation.created_at.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return [_build_reservation_dict(r) for r in reservations]


@router.patch("/me/reservations/{reservation_id}/confirm")
async def confirm_res(
    reservation_id: int,
    data: Optional[schemas.ReservationConfirm] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Xác nhận một đơn đặt bàn đang ở trạng thái PENDING.
    Sử dụng reservation_service.confirm_reservation thật.

    Args:
        reservation_id: ID đơn đặt bàn.
        data: (Tùy chọn) số bàn chỉ định.
        db: SQLAlchemy session.
        current_user: Người dùng (chủ nhà hàng).
    """
    # Kiểm tra quyền sở hữu: reservation phải thuộc về chi nhánh của nhà hàng này
    restaurant = db.query(models.Restaurant).filter(
        models.Restaurant.owner_id == current_user.id
    ).first()
    if not restaurant:
        raise HTTPException(status_code=403, detail="Bạn chưa có hồ sơ nhà hàng")

    res_check = (
        db.query(models.Reservation)
        .join(models.Branch)
        .filter(
            models.Reservation.id == reservation_id,
            models.Branch.restaurant_id == restaurant.id
        )
        .first()
    )
    if not res_check:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy đơn đặt bàn hoặc không thuộc nhà hàng của bạn"
        )

    table_no = data.table_number if data is not None else None
    reservation = await reservation_service.confirm_reservation(
        db, reservation_id, table_number=table_no
    )
    return _build_reservation_dict(reservation)


@router.patch("/me/reservations/{reservation_id}/reject")
async def reject_res(
    reservation_id: int,
    data: schemas.ReservationReject,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner)
):
    """
    Từ chối một đơn đặt bàn kèm theo lý do bắt buộc (BR-02).
    Sử dụng reservation_service.reject_reservation thật.

    Args:
        reservation_id: ID đơn đặt bàn.
        data: Request body chứa lý do từ chối.
        db: SQLAlchemy session.
        current_user: Người dùng hiện tại.
    """
    if not data.rejection_reason or not data.rejection_reason.strip():
        raise HTTPException(status_code=422, detail="Lý do từ chối không được để trống")

    # Kiểm tra quyền sở hữu
    restaurant = db.query(models.Restaurant).filter(
        models.Restaurant.owner_id == current_user.id
    ).first()
    if not restaurant:
        raise HTTPException(status_code=403, detail="Bạn chưa có hồ sơ nhà hàng")

    res_check = (
        db.query(models.Reservation)
        .join(models.Branch)
        .filter(
            models.Reservation.id == reservation_id,
            models.Branch.restaurant_id == restaurant.id
        )
        .first()
    )
    if not res_check:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy đơn đặt bàn hoặc không thuộc nhà hàng của bạn"
        )

    reservation = await reservation_service.reject_reservation(
        db, reservation_id, data.rejection_reason.strip()
    )
    return _build_reservation_dict(reservation)


class EmailConfigUpdate(BaseModel):
    gmail_script_url: Optional[str] = None
    gmail_script_token: Optional[str] = None
    clear_script_token: Optional[bool] = False
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    owner_notification_email: Optional[str] = None


class EmailTestRequest(BaseModel):
    target_email: Optional[str] = None


def _upsert_env_keys(updates: Dict[str, str]) -> None:
    """Cập nhật an toàn các khóa cấu hình trong file .env mà không làm mất DATABASE_URL."""
    env_path = Path(".env")
    lines: List[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    load_dotenv(override=True)


@router.get("/me/email-config")
async def get_owner_email_config(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
):
    """Lấy trạng thái cấu hình gửi email Gmail hiện tại của hệ thống & nhà hàng."""
    status_data = email_service.get_email_status()
    restaurant = (
        db.query(models.Restaurant)
        .filter(models.Restaurant.owner_id == current_user.id)
        .first()
    )
    contact_email = ""
    if restaurant and restaurant.description:
        match = re.search(
            r"Email\s*liên\s*hệ\s*:\s*([^\s,;]+@[^\s,;]+)",
            restaurant.description,
            flags=re.IGNORECASE,
        )
        if match:
            contact_email = match.group(1).strip()

    return {
        **status_data,
        "restaurant_contact_email": contact_email or current_user.email,
    }


@router.post("/me/email-config")
async def save_owner_email_config(
    payload: EmailConfigUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_restaurant_owner),
):
    """Lưu cấu hình Gmail (Apps Script / SMTP) vào .env (bảo toàn DATABASE_URL) và cập nhật email liên hệ nhà hàng."""
    updates: Dict[str, str] = {
        "EMAIL_PROVIDER": "auto",
        "SMTP_HOST": (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip(),
        "SMTP_PORT": (os.getenv("SMTP_PORT") or "587").strip(),
    }

    if payload.gmail_script_url is not None:
        script_url = payload.gmail_script_url.strip()
        if script_url and not script_url.lower().startswith("https://"):
            raise HTTPException(
                status_code=400,
                detail="URL Google Apps Script phải bắt đầu bằng https://script.google.com/macros/s/...",
            )
        updates["GMAIL_SCRIPT_URL"] = script_url
        os.environ["GMAIL_SCRIPT_URL"] = script_url

    if payload.clear_script_token:
        updates["GMAIL_SCRIPT_TOKEN"] = ""
    elif payload.gmail_script_token is not None and payload.gmail_script_token.strip():
        script_token = payload.gmail_script_token.strip()
        updates["GMAIL_SCRIPT_TOKEN"] = script_token

    if payload.smtp_user is not None:
        smtp_user = payload.smtp_user.strip()
        if smtp_user and "@" not in smtp_user:
            raise HTTPException(status_code=400, detail="Địa chỉ Gmail gửi đi không hợp lệ.")
        updates["SMTP_USER"] = smtp_user
        os.environ["SMTP_USER"] = smtp_user

    if payload.smtp_password is not None and payload.smtp_password.strip():
        clean_pw = "".join(payload.smtp_password.split())
        updates["SMTP_PASSWORD"] = clean_pw
        os.environ["SMTP_PASSWORD"] = clean_pw

    if payload.owner_notification_email is not None:
        owner_email = payload.owner_notification_email.strip()
        if owner_email and "@" not in owner_email:
            raise HTTPException(status_code=400, detail="Email nhận thông báo quản lý không hợp lệ.")
        updates["OWNER_NOTIFICATION_EMAIL"] = owner_email
        os.environ["OWNER_NOTIFICATION_EMAIL"] = owner_email

        restaurant = (
            db.query(models.Restaurant)
            .filter(models.Restaurant.owner_id == current_user.id)
            .first()
        )
        if restaurant and owner_email:
            desc = restaurant.description or ""
            if re.search(r"Email\s*liên\s*hệ\s*:", desc, flags=re.IGNORECASE):
                restaurant.description = re.sub(
                    r"(Email\s*liên\s*hệ\s*:\s*)[^\s,;]+",
                    rf"\g<1>{owner_email}",
                    desc,
                    flags=re.IGNORECASE,
                )
            else:
                restaurant.description = (desc + f"\nEmail liên hệ: {owner_email}").strip()
            db.commit()

    email_service.save_email_settings_to_db(db, updates)
    if not (os.getenv("RENDER") or "").strip():
        try:
            _upsert_env_keys(updates)
        except OSError:
            pass
    return {
        "detail": "Đã lưu cấu hình Gmail vào Neon Database thành công.",
        **email_service.get_email_status(),
    }


@router.post("/me/email-test")
async def test_owner_email(
    payload: EmailTestRequest,
    current_user: models.User = Depends(get_current_restaurant_owner),
):
    """Gửi email kiểm tra ngay lập tức để xác thực luồng Gmail hoạt động."""
    status_info = email_service.get_email_status()
    target = (
        (payload.target_email or "").strip()
        or status_info.get("owner_notification_email")
        or status_info.get("smtp_user")
        or current_user.email
    )
    try:
        return await email_service.send_test_notification(target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
