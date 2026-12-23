from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.database import get_db
from backend import models, schemas, auth
from backend.dependencies import get_current_user

router = APIRouter(prefix="/api/auth", tags=["Auth"])

# Schema dành cho đăng nhập bằng JSON
class UserLogin(BaseModel):
    email: str
    password: str

class UserUpdateMe(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None

class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    role: str
    restaurant_name: str | None = None
    restaurant_email: str | None = None
    restaurant_phone: str | None = None
    customer_phone: str | None = None
    customer_address: str | None = None

@router.post("/register", response_model=schemas.UserResponse, status_code=201)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    """Đăng ký tài khoản mới."""
    email = user_in.email.strip()
    full_name = user_in.name.strip()

    if not full_name:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng nhập họ và tên.",
        )

    try:
        role = models.UserRole(user_in.role)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Vai trò tài khoản không hợp lệ.",
        )

    if role == models.UserRole.RESTAURANT_OWNER:
        restaurant_name = (user_in.restaurant_name or "").strip()

        if not restaurant_name:
            raise HTTPException(
                status_code=400,
                detail="Vui lòng nhập tên nhà hàng.",
            )
    else:
        restaurant_name = ""

    password = user_in.password or ""
    if len(password) < 6 or not any(ch.isalpha() for ch in password):
        raise HTTPException(
            status_code=400,
            detail="Mật khẩu phải có tối thiểu 6 ký tự và chứa ít nhất 1 chữ cái.",
        )

    existing_user = (
        db.query(models.User)
        .filter(models.User.email == email)
        .first()
    )

    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="Email này đã được đăng ký.",
        )

    hashed_pwd = auth.get_password_hash(user_in.password)
    new_user = models.User(
        email=email,
        hashed_password=hashed_pwd,
        role=role,
    )

    try:
        db.add(new_user)
        db.flush()  # Lấy new_user.id nhưng chưa commit.

        # Tạo profile dựa trên role trong cùng transaction để tránh
        # trường hợp tài khoản được tạo nhưng thiếu hồ sơ.
        if role == models.UserRole.RESTAURANT_OWNER:
            db.add(
                models.Restaurant(
                    owner_id=new_user.id,
                    name=restaurant_name,
                    description=(
                        f"Email liên hệ: "
                        f"{user_in.restaurant_email or email}"
                    ),
                )
            )
        else:
            db.add(
                models.Customer(
                    user_id=new_user.id,
                    full_name=full_name,
                    phone=user_in.customer_phone,
                    address=user_in.customer_address,
                )
            )

        db.commit()
        db.refresh(new_user)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email này đã được đăng ký.",
        )
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Lỗi hệ thống khi đăng ký tài khoản.",
        )

    return new_user

@router.post("/login")
def login(user_credentials: UserLogin, db: Session = Depends(get_db)):
    """Đăng nhập và nhận JWT access token.

    Chỉ tài khoản đã đăng ký trong hệ thống mới được đăng nhập. Nếu email
    chưa tồn tại, trả về thông báo rõ ràng để người dùng biết cần đăng ký.
    """
    email = user_credentials.email.strip()

    user = (
        db.query(models.User)
        .filter(models.User.email == email)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Tài khoản chưa được đăng ký. "
                "Vui lòng đăng ký tài khoản trước khi đăng nhập."
            ),
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản đã bị vô hiệu hóa.",
        )

    if not auth.verify_password(
        user_credentials.password,
        user.hashed_password,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mật khẩu không chính xác.",
        )

    # Tài khoản chủ nhà hàng phải có hồ sơ nhà hàng thì mới dùng được
    # dashboard nhà hàng; ngược lại báo lỗi rõ ràng thay vì đăng nhập
    # vào một tài khoản không có dữ liệu.
    if (
        user.role == models.UserRole.RESTAURANT_OWNER
        and user.restaurant_profile is None
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Tài khoản chủ nhà hàng chưa có hồ sơ nhà hàng. "
                "Vui lòng đăng ký lại hoặc liên hệ quản trị viên."
            ),
        )

    if (
        user.role == models.UserRole.CUSTOMER
        and user.customer_profile is None
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Tài khoản khách hàng chưa có hồ sơ. "
                "Vui lòng đăng ký lại hoặc liên hệ quản trị viên."
            ),
        )

    access_token = auth.create_access_token(data={"sub": user.email, "role": user.role.value if hasattr(user.role, 'value') else user.role})
    # Lấy tên từ profile tương ứng
    user_name = "Khách"
    user_phone = None
    user_address = None
    if user.role == models.UserRole.CUSTOMER and user.customer_profile:
        user_name = user.customer_profile.full_name
        user_phone = user.customer_profile.phone
        user_address = user.customer_profile.address
    elif user.role == models.UserRole.RESTAURANT_OWNER and user.restaurant_profile:
        user_name = user.restaurant_profile.name
        user_phone = user.restaurant_profile.phone if hasattr(user.restaurant_profile, 'phone') else None
        user_address = user.restaurant_profile.address

    return {
        "access_token": access_token, 
        "token_type": "bearer", 
        "user": {
            "id": user.id, 
            "email": user.email, 
            "role": user.role.value if hasattr(user.role, 'value') else user.role, 
            "name": user_name,
            "phone": user_phone,
            "address": user_address
        }
    }

@router.get("/me", response_model=schemas.UserResponse)
def read_users_me(current_user: models.User = Depends(get_current_user)):
    """Lấy thông tin profile của user đang đăng nhập."""
    user_name = "Khách"
    user_phone = None
    user_address = None
    loyalty_points = 120
    if current_user.role == models.UserRole.CUSTOMER and current_user.customer_profile:
        user_name = current_user.customer_profile.full_name
        user_phone = current_user.customer_profile.phone
        user_address = current_user.customer_profile.address
        loyalty_points = int(getattr(current_user.customer_profile, "loyalty_points", 120) or 120)
    elif current_user.role == models.UserRole.RESTAURANT_OWNER and current_user.restaurant_profile:
        user_name = current_user.restaurant_profile.name
        user_phone = current_user.restaurant_profile.phone if hasattr(current_user.restaurant_profile, 'phone') else None
        user_address = current_user.restaurant_profile.address

    return {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role.value if hasattr(current_user.role, 'value') else current_user.role,
        "is_active": current_user.is_active,
        "created_at": current_user.created_at,
        "name": user_name,
        "phone": user_phone,
        "address": user_address,
        "loyalty_points": loyalty_points,
    }

@router.put("/me")
def update_users_me(
    payload: UserUpdateMe,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    """Cập nhật thông tin profile của user đang đăng nhập."""
    if payload.email:
        existing_user = db.query(models.User).filter(models.User.email == payload.email, models.User.id != current_user.id).first()
        if existing_user:
            raise HTTPException(status_code=400, detail="Email này đã được sử dụng.")
        current_user.email = payload.email

    if current_user.role == models.UserRole.CUSTOMER and current_user.customer_profile:
        if payload.name is not None:
            current_user.customer_profile.full_name = payload.name
        if payload.phone is not None:
            current_user.customer_profile.phone = payload.phone
        if payload.address is not None:
            current_user.customer_profile.address = payload.address
            
    elif current_user.role == models.UserRole.RESTAURANT_OWNER and current_user.restaurant_profile:
        if payload.name is not None:
            current_user.restaurant_profile.name = payload.name
        if payload.address is not None:
            current_user.restaurant_profile.address = payload.address

    db.commit()
    db.refresh(current_user)
    
    user_name = "Khách"
    user_phone = None
    user_address = None
    if current_user.role == models.UserRole.CUSTOMER and current_user.customer_profile:
        user_name = current_user.customer_profile.full_name
        user_phone = current_user.customer_profile.phone
        user_address = current_user.customer_profile.address
    elif current_user.role == models.UserRole.RESTAURANT_OWNER and current_user.restaurant_profile:
        user_name = current_user.restaurant_profile.name
        user_phone = current_user.restaurant_profile.phone if hasattr(current_user.restaurant_profile, 'phone') else None
        user_address = current_user.restaurant_profile.address

    return {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role.value if hasattr(current_user.role, 'value') else current_user.role,
        "name": user_name,
        "phone": user_phone,
        "address": user_address
    }

@router.delete("/me")
def delete_users_me(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    """Xóa tài khoản của user đang đăng nhập."""
    db.delete(current_user)
    db.commit()
    return {"detail": "Tài khoản đã được xóa thành công"}
