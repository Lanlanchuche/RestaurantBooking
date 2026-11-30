import hashlib
import importlib.util
import logging
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

load_dotenv()

logger = logging.getLogger(__name__)


def _normalize_database_url(raw_url: str) -> str:
    """Chuẩn hóa DATABASE_URL cho Render/Neon và tự chọn driver psycopg v3 khi sẵn sàng."""
    url = (raw_url or "").strip().strip('"').strip("'")
    if not url:
        return "sqlite:///./tablereserve.db"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if (
        url.startswith("postgresql://")
        and importlib.util.find_spec("psycopg") is not None
        and importlib.util.find_spec("psycopg2") is None
    ):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


# Lấy DATABASE_URL từ biến môi trường (.env / Render), nếu không có thì dùng SQLite local
DATABASE_URL: str = _normalize_database_url(
    os.getenv("DATABASE_URL", "sqlite:///./tablereserve.db")
)

# Kiểm tra xem đang dùng SQLite hay PostgreSQL để cấu hình engine phù hợp
if DATABASE_URL.startswith("sqlite"):
    # SQLite yêu cầu check_same_thread=False để FastAPI xử lý đa luồng
    engine: Engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
    )
else:
    # PostgreSQL (Neon.tech / Render) — tắt prepare_threshold với PgBouncer pooler
    pg_connect_args = {"prepare_threshold": None} if "+psycopg" in DATABASE_URL else {}
    engine: Engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
        connect_args=pg_connect_args,
    )


# Chỉ áp dụng PRAGMA WAL và foreign_keys khi chạy SQLite local
if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _configure_sqlite_connection(dbapi_connection, connection_record) -> None:
        """
        Thiết lập PRAGMA cho SQLite:
        - journal_mode=WAL: hạn chế lỗi khóa database khi đọc/ghi đồng thời.
        - foreign_keys=ON: kích hoạt ràng buộc khóa ngoại cho SQLite.
        """
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
        except Exception as exc:
            logger.warning("Không thể thiết lập PRAGMA cho SQLite: %s", exc)
        finally:
            cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db() -> Session:
    """
    FastAPI dependency cung cấp một DB session dùng riêng cho mỗi request.

    Yields:
        Session: SQLAlchemy session, luôn được đóng lại ở khối `finally`
        dù request xử lý thành công hay phát sinh lỗi.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_migrations() -> None:
    """
    Bổ sung các cột mới vào SQLite/DB hiện có một cách idempotent
    (không làm mất dữ liệu cũ).
    """
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    with engine.begin() as conn:
        if "branches" in table_names:
            branch_cols = {col["name"] for col in inspector.get_columns("branches")}
            if "image_url" not in branch_cols:
                conn.execute(text("ALTER TABLE branches ADD COLUMN image_url VARCHAR(1000)"))
            if "fallback_image_url" not in branch_cols:
                conn.execute(text("ALTER TABLE branches ADD COLUMN fallback_image_url VARCHAR(1000)"))
            if "gmaps_rating" not in branch_cols:
                conn.execute(text("ALTER TABLE branches ADD COLUMN gmaps_rating FLOAT"))
            if "gmaps_reviews_count" not in branch_cols:
                conn.execute(text("ALTER TABLE branches ADD COLUMN gmaps_reviews_count INTEGER"))

        if "restaurant_photos" in table_names:
            photo_cols = {col["name"] for col in inspector.get_columns("restaurant_photos")}
            if "branch_id" not in photo_cols:
                conn.execute(
                    text(
                        "ALTER TABLE restaurant_photos ADD COLUMN branch_id INTEGER "
                        "REFERENCES branches(id) ON DELETE CASCADE"
                    )
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_restaurant_photos_branch_id "
                    "ON restaurant_photos (branch_id)"
                )
            )

        if "reviews" in table_names:
            review_cols = {col["name"] for col in inspector.get_columns("reviews")}
            if "branch_id" not in review_cols:
                conn.execute(
                    text(
                        "ALTER TABLE reviews ADD COLUMN branch_id INTEGER "
                        "REFERENCES branches(id) ON DELETE CASCADE"
                    )
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_reviews_branch_id "
                    "ON reviews (branch_id)"
                )
            )

        if "customers" in table_names:
            cust_cols = {col["name"] for col in inspector.get_columns("customers")}
            if "loyalty_points" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN loyalty_points INTEGER DEFAULT 120 NOT NULL"
                    )
                )

        if "reservations" in table_names:
            res_cols = {col["name"] for col in inspector.get_columns("reservations")}
            if "seating_area" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN seating_area VARCHAR(60)"))
            if "checkin_code" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN checkin_code VARCHAR(32)"))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_reservations_checkin_code "
                    "ON reservations (checkin_code)"
                )
            )
            if "pre_ordered_dishes_json" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN pre_ordered_dishes_json TEXT"))
            if "voucher_code" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN voucher_code VARCHAR(40)"))
            if "discount_amount" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN discount_amount INTEGER DEFAULT 0"))
            if "estimated_total" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN estimated_total INTEGER DEFAULT 0"))
            if "deposit_amount" not in res_cols:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN deposit_amount INTEGER DEFAULT 0"))

            missing_rows = conn.execute(
                text("SELECT id FROM reservations WHERE checkin_code IS NULL")
            ).fetchall()
            for (rid,) in missing_rows:
                digest = hashlib.sha1(f"tr-{rid}".encode()).hexdigest()[:4].upper()
                code = f"TR-{int(rid):06d}-{digest}"
                conn.execute(
                    text("UPDATE reservations SET checkin_code = :code WHERE id = :id"),
                    {"code": code, "id": int(rid)},
                )
