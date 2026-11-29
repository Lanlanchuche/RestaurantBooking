"""
schemas.py


"""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from backend.models import ReservationStatus, UserRole

# ==========================================
# 1. AUTHENTICATION SCHEMAS
# ==========================================


class UserLogin(BaseModel):
    """Schema cho input đăng nhập."""
    email: EmailStr
    password: str


class Token(BaseModel):
    """Schema cho response trả về JWT."""
    access_token: str
    token_type: str


class TokenData(BaseModel):
    """Schema chứa dữ liệu giải mã từ JWT."""
    id: Optional[int] = None
    role: Optional[UserRole] = None


# ==========================================
# 2. USER SCHEMAS (Chung)
# ==========================================


class UserBase(BaseModel):
    email: EmailStr
    role: UserRole
    is_active: bool = True


class UserResponse(UserBase):
    """Schema chung cho User, trả về từ API /auth/me."""
    id: int
    created_at: datetime
    name: str = "Khách"
    phone: Optional[str] = None
    address: Optional[str] = None
    
    
    # Cấu hình Pydantic v2 thay thế cho orm_mode=True
    model_config = ConfigDict(from_attributes=True)


# ==========================================
# 3. CUSTOMER SCHEMAS
# ==========================================


class CustomerCreate(BaseModel):
    """Schema input cho đăng ký Khách hàng."""
    email: EmailStr
    password: str = Field(..., min_length=6)
    full_name: str
    phone: Optional[str] = None
    address: Optional[str] = None


class CustomerProfileResponse(BaseModel):
    """Schema trả về thông tin hồ sơ Khách hàng."""
    id: int
    full_name: str
    phone: Optional[str]
    address: Optional[str]
    
    model_config = ConfigDict(from_attributes=True)


class CustomerResponse(UserResponse):
    """Schema trả về Khách hàng bao gồm cả thông tin User và Profile."""
    customer_profile: Optional[CustomerProfileResponse]


# ==========================================
# 4. RESTAURANT SCHEMAS
# ==========================================


class RestaurantOwnerCreate(BaseModel):
    """Schema input cho đăng ký Chủ nhà hàng (chưa có thông tin quán)."""
    email: EmailStr
    password: str = Field(..., min_length=6)


class RestaurantCreate(BaseModel):
    """Schema input cho việc tạo/cập nhật hồ sơ nhà hàng."""
    name: str = Field(..., min_length=2, max_length=150)
    address: Optional[str] = None
    description: Optional[str] = None


class RestaurantProfileResponse(RestaurantCreate):
    """Schema trả về thông tin hồ sơ nhà hàng."""
    id: int
    owner_id: int
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class RestaurantResponse(UserResponse):
    """Schema trả về Chủ nhà hàng bao gồm cả thông tin User và Profile quán."""
    restaurant_profile: Optional[RestaurantProfileResponse]


# ==========================================
# 5. BRANCH SCHEMAS
# ==========================================


class BranchBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    address: str
    latitude: float
    longitude: float
    phone: Optional[str] = None
    total_tables: int = Field(..., gt=0)
    is_active: bool = True


class BranchCreate(BranchBase):
    """Schema input để tạo chi nhánh."""
    pass


class BranchUpdate(BaseModel):
    """Schema input để cập nhật chi nhánh (các trường đều optional)."""
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    phone: Optional[str] = None
    total_tables: Optional[int] = Field(None, gt=0)
    available_tables: Optional[int] = Field(None, ge=0)
    is_active: Optional[bool] = None


class BranchResponse(BranchBase):
    """Schema trả về thông tin chi nhánh."""
    id: int
    restaurant_id: int
    available_tables: int
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class NearbyBranchResponse(BranchResponse):
    """Schema mở rộng cho chi nhánh, thêm kết quả tính toán Dijkstra."""
    distance_km: float
    estimated_time_minutes: int


# ==========================================
# 6. RESERVATION SCHEMAS
# ==========================================


class ReservationCreate(BaseModel):
    """Schema input để đặt bàn."""
    branch_id: int
    guest_count: int = Field(..., gt=0)
    reservation_time: datetime
    special_request: Optional[str] = None
    # Thông tin liên hệ khách hàng nhập ở form đặt bàn. Nếu có, backend sẽ
    # cập nhật vào hồ sơ Customer để email thông báo và dashboard nhà hàng
    # hiển thị đúng tên/số điện thoại người nhận bàn.
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None


class ReservationReject(BaseModel):
    """Schema input khi chủ quán từ chối (bắt buộc có lý do)."""
    rejection_reason: str = Field(..., min_length=5)


class ReservationResponse(BaseModel):
    """Schema trả về thông tin đặt bàn."""
    id: int
    customer_id: int
    branch_id: int
    table_number: Optional[int]
    guest_count: int
    reservation_time: datetime
    special_request: Optional[str]
    status: ReservationStatus
    rejection_reason: Optional[str]
    created_at: datetime
    updated_at: datetime
    
    # Nested schemas để trả về thông tin chi tiết
    customer: CustomerProfileResponse
    branch: BranchResponse
    
    model_config = ConfigDict(from_attributes=True)


# ==========================================
# 7. REVIEW & MEDIA SCHEMAS
# ==========================================


class ReviewCreate(BaseModel):
    """Đánh giá mới do khách gửi từ giao diện web."""

    author_name: Optional[str] = Field(None, max_length=120)
    rating: float = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=5, max_length=2000)


class ReviewResponse(BaseModel):
    """Một đánh giá của nhà hàng."""

    id: int
    restaurant_id: int
    author_name: str
    rating: float
    comment: str
    source: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReviewListResponse(BaseModel):
    """Danh sách đánh giá kèm thống kê điểm."""

    reviews: List[ReviewResponse]
    average_rating: float
    total_reviews: int
    distribution: dict[str, int]
    skip: int
    limit: int


class PhotoListResponse(BaseModel):
    """Ảnh thật của nhà hàng (Google Maps) + ảnh dự phòng."""

    restaurant_id: int
    photos: List[str]
    fallback_image_url: Optional[str] = None
    source: str


class RestaurantImageResponse(BaseModel):
    """Thông tin ảnh của nhà hàng cho thẻ/carousel phía frontend."""

    id: int
    name: str
    address: Optional[str] = None
    image_url: Optional[str] = None
    fallback_image_url: Optional[str] = None
    photos: List[str] = []


class ArticleResponse(BaseModel):
    """Bài viết Tin tức & trải nghiệm."""

    id: int
    category: str
    title: str
    summary: str
    content: str
    thumbnail_url: Optional[str] = None
    source_url: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==========================================
# 8. GENERIC SCHEMAS
# ==========================================


class MessageResponse(BaseModel):
    """Schema trả về message thông báo tiêu chuẩn."""
    detail: str
