import gc
import logging
import os
import sys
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

from backend.database import engine, Base, SessionLocal, ensure_schema_migrations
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
from backend.services.email_service import (
    email_service,
    load_email_settings_from_db,
    log_email_status,
)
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
    # Nạp cấu hình email lưu bền vững trên Neon PostgreSQL (đồng bộ .env local nếu chưa có).
    load_email_settings_from_db(SessionLocal)
    # Nạp cache URL ảnh Google Maps ngoài DB & đồ thị đường bộ nén CSR vào RAM.
    load_photo_cache()
    load_merged_cached_graph()
    gc.collect()
    # Ghi log cách gửi email đang dùng (HTTPS API / SMTP / mock) để dễ chẩn đoán khi deploy.
    log_email_status()
    logging.getLogger(__name__).info("RSS sau khi khởi động: %.1f MB", _get_rss_mb())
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

def _get_rss_mb() -> float:
    """Đọc RSS hiện tại (MB) đa nền tảng để theo dõi RAM trên Render và local."""
    # Linux (/proc/self/status) — chính xác nhất trên Render
    proc_status = Path("/proc/self/status")
    if proc_status.exists():
        try:
            for line in proc_status.read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    kb = float(line.split()[1])
                    return round(kb / 1024.0, 2)
        except Exception:  # noqa: BLE001
            pass
    # Windows (psapi GetProcessMemoryInfo)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(pmc)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return round(pmc.WorkingSetSize / (1024.0 * 1024.0), 2)
        except Exception:  # noqa: BLE001
            pass
    # Fallback POSIX resource
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(rss / (1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0), 2)
    except Exception:  # noqa: BLE001
        return -1.0


@app.get("/api/health")
def read_health():
    return {
        "message": "Welcome to TableReserve API",
        "status": "ok",
        "rss_mb": _get_rss_mb(),
        "shapely_loaded": "shapely" in sys.modules,
        "osmnx_loaded": "osmnx" in sys.modules,
    }

# Mount giao diện tĩnh frontend ở cuối để chạy trọn gói cả Web + API + WebSocket trên 1 cổng
_frontend_dir = Path("frontend")
if _frontend_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")
