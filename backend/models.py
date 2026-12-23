"""
models.py

Định nghĩa toàn bộ SQLAlchemy model và enum dùng trong TableReserve.
Bao gồm: User (Tài khoản chung), Customer (Hồ sơ khách hàng), 
Restaurant (Hồ sơ nhà hàng), Branch (Chi nhánh), Reservation (Đặt bàn).
"""

import enum
import hashlib
import json
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.database import Base

COORDINATE_PRECISION: int = 10
COORDINATE_SCALE: int = 6


class UserRole(str, enum.Enum):
    """Vai trò tài khoản"""
    CUSTOMER = "CUSTOMER"
    RESTAURANT_OWNER = "RESTAURANT_OWNER"


class ReservationStatus(str, enum.Enum):
    """Trạng thái đặt bàn"""
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


class User(Base):
    """
    Tài khoản người dùng chung, quản lý thông tin đăng nhập và phân quyền.
    Có quan hệ 1:1 với Customer hoặc Restaurant tùy theo role.
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    # Bỏ default=UserRole.CUSTOMER theo góp ý để tránh lỗi ẩn
    role = Column(Enum(UserRole), nullable=False) 
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Quan hệ 1:1 với hồ sơ khách hàng
    customer_profile = relationship(
        "Customer",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    # Quan hệ 1:1 với hồ sơ nhà hàng
    restaurant_profile = relationship(
        "Restaurant",
        back_populates="owner",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Customer(Base):
    """
    Hồ sơ khách hàng. Tách biệt khỏi bảng User, chứa các thông tin cá nhân.
    """
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    full_name = Column(String(100), nullable=False)
    phone = Column(String(15), nullable=True)
    address = Column(String(255), nullable=True) # Đã thêm address cho khách hàng
    loyalty_points = Column(Integer, nullable=False, default=120)

    user = relationship("User", back_populates="customer_profile")

    reservations = relationship(
        "Reservation",
        back_populates="customer",
        cascade="all, delete-orphan",
    )


class Restaurant(Base):
    """Hồ sơ nhà hàng, thuộc về một User (RESTAURANT_OWNER)."""
    __tablename__ = "restaurants"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    name = Column(String(150), nullable=False)
    address = Column(String(255), nullable=True) # Đã thêm address cho nhà hàng
    description = Column(Text, nullable=True)
    # Toạ độ dùng cho ảnh Mapillary và thuật toán chỉ đường nội bộ.
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    # Ảnh thật cào từ Google Maps (ưu tiên hiển thị).
    image_url = Column(String(500), nullable=True)
    # Ảnh dự phòng khi ảnh thật không tải được.
    fallback_image_url = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    owner = relationship("User", back_populates="restaurant_profile")

    branches = relationship(
        "Branch",
        back_populates="restaurant",
        cascade="all, delete-orphan",
    )

    reviews = relationship(
        "Review",
        back_populates="restaurant",
        cascade="all, delete-orphan",
    )

    photos = relationship(
        "RestaurantPhoto",
        back_populates="restaurant",
        cascade="all, delete-orphan",
        order_by="RestaurantPhoto.position",
    )


class Branch(Base):
    """Chi nhánh nhà hàng"""
    __tablename__ = "branches"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(
        Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(150), nullable=False)
    address = Column(String(255), nullable=False)
    latitude = Column(
        Numeric(COORDINATE_PRECISION, COORDINATE_SCALE), nullable=False
    )
    longitude = Column(
        Numeric(COORDINATE_PRECISION, COORDINATE_SCALE), nullable=False
    )
    phone = Column(String(15), nullable=True)
    total_tables = Column(Integer, nullable=False)
    available_tables = Column(Integer, nullable=False)
    image_url = Column(String(1000), nullable=True)
    fallback_image_url = Column(String(1000), nullable=True)
    gmaps_rating = Column(Float, nullable=True)
    gmaps_reviews_count = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="branches")

    reservations = relationship(
        "Reservation",
        back_populates="branch",
        cascade="all, delete-orphan",
    )

    photo_records = relationship(
        "RestaurantPhoto",
        back_populates="branch",
        cascade="all, delete-orphan",
        order_by="RestaurantPhoto.position",
    )

    reviews = relationship(
        "Review",
        back_populates="branch",
        cascade="all, delete-orphan",
    )

    @property
    def photos(self) -> list[str]:
        """Danh sách URL ảnh trực tuyến (tránh N+1 lazy load trên Neon)."""
        online = getattr(self, "_online_photos", None)
        if online is not None:
            return list(online)
        loaded_records = self.__dict__.get("photo_records")
        if loaded_records:
            urls = [p.url for p in loaded_records if getattr(p, "url", None)]
            if urls:
                return urls
        if self.image_url:
            return [self.image_url]
        return []


class Reservation(Base):
    """Đơn đặt bàn của khách hàng"""
    __tablename__ = "reservations"

    id = Column(Integer, primary_key=True, index=True)
    # Khóa ngoại trỏ về customers.id thay vì users.id
    customer_id = Column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    branch_id = Column(
        Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False
    )
    table_number = Column(Integer, nullable=True)
    guest_count = Column(Integer, nullable=False)
    reservation_time = Column(DateTime, nullable=False)
    special_request = Column(Text, nullable=True)
    status = Column(
        Enum(ReservationStatus), nullable=False, default=ReservationStatus.PENDING
    )
    rejection_reason = Column(String(255), nullable=True)
    seating_area = Column(String(60), nullable=True)
    checkin_code = Column(String(32), nullable=True, index=True)
    pre_ordered_dishes_json = Column(Text, nullable=True)
    voucher_code = Column(String(40), nullable=True)
    discount_amount = Column(Integer, nullable=True, default=0)
    estimated_total = Column(Integer, nullable=True, default=0)
    deposit_amount = Column(Integer, nullable=True, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    customer = relationship("Customer", back_populates="reservations")
    branch = relationship("Branch", back_populates="reservations")

    @property
    def pre_ordered_dishes(self) -> list[dict]:
        """Giải mã danh sách món ăn đặt trước từ JSON."""
        raw = self.pre_ordered_dishes_json
        if not raw:
            return []
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except Exception:
            return []


def ensure_checkin_code(res_id: int, existing: str | None = None) -> str:
    """Sinh mã Check-in định danh ổn định cho vé QR."""
    if existing:
        return existing
    digest = hashlib.sha1(f"tr-{res_id}".encode()).hexdigest()[:4].upper()
    return f"TR-{int(res_id):06d}-{digest}"


class Review(Base):
    """Đánh giá nhà hàng (nhập từ Foody.vn hoặc do khách đặt bàn gửi)."""

    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(
        Integer,
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    branch_id = Column(
        Integer,
        ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    author_name = Column(String(120), nullable=False)
    rating = Column(Float, nullable=False)
    comment = Column(Text, nullable=False)
    source = Column(String(20), nullable=False, default="foody")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="reviews")
    branch = relationship("Branch", back_populates="reviews")


class RestaurantPhoto(Base):
    """Ảnh thật của nhà hàng (cào từ Google Maps)."""

    __tablename__ = "restaurant_photos"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(
        Integer,
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    branch_id = Column(
        Integer,
        ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    url = Column(String(1000), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="photos")
    branch = relationship("Branch", back_populates="photo_records")


class Article(Base):
    """Bài viết mục Tin tức & trải nghiệm (RSS VnExpress hoặc biên soạn)."""

    __tablename__ = "articles"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(40), nullable=False, index=True)
    title = Column(String(300), nullable=False)
    summary = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    thumbnail_url = Column(String(1000), nullable=True)
    source_url = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class WaitlistEntry(Base):
    """Hàng chờ thông minh khi chi nhánh tạm hết bàn."""

    __tablename__ = "waitlist_entries"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id = Column(
        Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    guest_count = Column(Integer, nullable=False, default=2)
    preferred_time = Column(DateTime, nullable=True)
    customer_phone = Column(String(20), nullable=True)
    note = Column(String(255), nullable=True)
    status = Column(String(20), nullable=False, default="WAITING", index=True)
    notified_at = Column(DateTime, nullable=True)
    hold_expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    customer = relationship("Customer")
    branch = relationship("Branch")


class FavoriteBranch(Base):
    """Danh sách nhà hàng yêu thích và bộ sưu tập theo dịp của khách hàng."""

    __tablename__ = "favorite_branches"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id = Column(
        Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    collection_name = Column(String(80), nullable=False, default="Yêu thích")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("customer_id", "branch_id", name="uq_fav_customer_branch"),
    )

    branch = relationship("Branch")


class GroupPoll(Base):
    """Bình chọn quán ăn cho nhóm bạn bè."""

    __tablename__ = "group_polls"

    id = Column(Integer, primary_key=True, index=True)
    share_code = Column(String(16), unique=True, index=True, nullable=False)
    creator_customer_id = Column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    creator_name = Column(String(100), nullable=False, default="Bạn bè")
    title = Column(String(160), nullable=False)
    event_time_text = Column(String(80), nullable=True)
    branch_ids_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    votes = relationship(
        "GroupPollVote",
        back_populates="poll",
        cascade="all, delete-orphan",
    )


class GroupPollVote(Base):
    """Phiếu bình chọn cho một chi nhánh trong GroupPoll."""

    __tablename__ = "group_poll_votes"

    id = Column(Integer, primary_key=True, index=True)
    poll_id = Column(
        Integer, ForeignKey("group_polls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id = Column(
        Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    voter_name = Column(String(80), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("poll_id", "branch_id", "voter_name", name="uq_poll_branch_voter"),
    )

    poll = relationship("GroupPoll", back_populates="votes")


class OsmGraphCache(Base):
    """Lưu trữ đồ thị đường bộ OpenStreetMap (nén zlib) trực tiếp trên Neon PostgreSQL."""

    __tablename__ = "osm_graph_caches"

    id = Column(Integer, primary_key=True, index=True)
    cache_key = Column(String(120), unique=True, index=True, nullable=False)
    center_lat = Column(Float, nullable=False)
    center_lon = Column(Float, nullable=False)
    radius_m = Column(Integer, nullable=False)
    nodes_count = Column(Integer, nullable=False, default=0)
    edges_count = Column(Integer, nullable=False, default=0)
    raw_size_bytes = Column(Integer, nullable=False, default=0)
    compressed_size_bytes = Column(Integer, nullable=False, default=0)
    graph_zlib = Column(LargeBinary, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class SystemSetting(Base):
    """Cấu hình hệ thống lưu bền vững trên database (VD: cấu hình Gmail Apps Script)."""

    __tablename__ = "system_settings"

    key = Column(String(80), primary_key=True)
    value = Column(Text, nullable=False, default="")
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
