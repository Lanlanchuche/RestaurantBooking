import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv

load_dotenv()

# Cấu hình logging để các log của ứng dụng (bao gồm mock email khi chưa có
# SMTP và lỗi gửi email) hiển thị ra console thay vì bị ẩn ở mức WARNING.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logging.getLogger("backend").setLevel(logging.INFO)

from backend.database import engine, Base, ensure_schema_migrations
from backend.routers import (
    articles_router,
    auth_router,
    customer_router,
    features_router,
    restaurant_router,
    restaurants_router,
    websocket_router,
)
from backend.services.dijkstra_service import load_merged_cached_graph
from backend.services.email_service import email_service, log_email_status
from backend.services.gmaps_photo_service import load_photo_cache

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Khởi tạo DB tables khi app startup
    logging.getLogger(__name__).info(
        "Database đang sử dụng: %s",
        engine.url.render_as_string(hide_password=True),
    )
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()
    # Nạp cache URL ảnh Google Maps ngoài DB & đồ thị đường bộ vào RAM.
    load_photo_cache()
    load_merged_cached_graph()
    # Ghi log cách gửi email đang dùng (HTTPS API / SMTP / mock) để dễ chẩn đoán khi deploy.
    log_email_status()
    yield
    # Đợi các email đang gửi dở hoàn tất rồi dừng thread pool.
    email_service.shutdown()

app = FastAPI(title="TableReserve API", lifespan=lifespan)

# Cấu hình CORS (Cho phép Frontend kết nối)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount thư mục ảnh tĩnh local nếu tồn tại
_static_dir = Path("frontend/static")
if _static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")

# Gắn các router API
app.include_router(auth_router.router)
app.include_router(features_router.router)
app.include_router(customer_router.router)
app.include_router(restaurant_router.router)
app.include_router(restaurants_router.router)
app.include_router(articles_router.router)
app.include_router(websocket_router.router)

@app.get("/api/health")
def read_health():
    return {"message": "Welcome to TableReserve API", "status": "ok"}

# Mount giao diện tĩnh frontend ở cuối để chạy trọn gói cả Web + API + WebSocket trên 1 cổng
_frontend_dir = Path("frontend")
if _frontend_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")
