"""
gmaps_photo_service.py

Lấy và cache URL ảnh nhà hàng trực tuyến từ Google Maps (KHÔNG lưu ảnh vào database).
- Cache giữ trong RAM (`_PHOTO_CACHE`, TTL 12 giờ) và file cache tạm ngoài DB
  (`backend/cache/gmaps_photos_cache.json`).
- Guard chống CAPTCHA/anti-bot: nếu Google trả về trang `/sorry/` hoặc dấu hiệu
  CAPTCHA (`g-recaptcha`, `cf-turnstile`, `verify you are human`), dừng ngay
  không thử vượt.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

CACHE_FILE = Path("backend/cache/gmaps_photos_cache.json")
CACHE_TTL_SECONDS = 12 * 3600
MAX_PHOTOS = 5
REQUEST_TIMEOUT = 6.5

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_PLACE_PHOTO_RE = re.compile(
    r"https://lh\d+\.googleusercontent\.com/"
    r"(?:p/AF1Qip[A-Za-z0-9_-]+|AF1Qip[A-Za-z0-9_-]+|gps-cs-s/[A-Za-z0-9_-]+|grass-cs/[A-Za-z0-9_-]+|gps-proxy/[A-Za-z0-9_-]+)",
    re.IGNORECASE,
)

_BAD_PARTS = ("ogw/", "default-user", "/a/", "/a-/", "aabkmle5fiwquxu16")

# Danh sách ảnh Unsplash dự phòng chạy thuần trong code (không lưu vào DB)
FALLBACK_POOL: list[str] = [
    "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1503764654157-72d979d9af2f?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1582878826629-29b7ad1cdc43?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1504674900247-0877df9cc836?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1579871494447-9811cf80d66c?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1553621042-f6e147245754?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1547592166-23ac45744acd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1558030006-450675393462?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1603048588665-791ca8aea617?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1611143669185-af224c5e3252?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1563245372-f21724e3856d?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1512621776951-a57141f2eefd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1540189549336-e6e99c3679fe?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1550547660-d9450f859349?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1571091718767-18b5b1457add?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1509042239860-f550ce710b93?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1445116572660-236099ec97a0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1556742393-d75f468bfcb0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555244162-803834f70033?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=80",
]

# branch_id -> {"photos": list[str], "updated_at": float}
_PHOTO_CACHE: OrderedDict[int, dict[str, Any]] = OrderedDict()
_MAX_PHOTO_CACHE_ENTRIES = 2500
_CACHE_LOADED = False
_CACHE_MTIME: float = 0.0
_FETCH_SEMAPHORE = asyncio.Semaphore(2)


def _put_photo_cache(branch_id: int, entry: dict[str, Any]) -> None:
    bid = int(branch_id)
    _PHOTO_CACHE[bid] = entry
    _PHOTO_CACHE.move_to_end(bid)
    while len(_PHOTO_CACHE) > _MAX_PHOTO_CACHE_ENTRIES:
        _PHOTO_CACHE.popitem(last=False)


def fallback_photo_for_branch(branch_id: int) -> str:
    idx = abs(int(branch_id)) % len(FALLBACK_POOL)
    return FALLBACK_POOL[idx]


def normalize_gmaps_photo_url(raw_url: str) -> str:
    cleaned = (
        (raw_url or "")
        .replace("\\u003d", "=")
        .replace("\\x3d", "=")
        .replace("\\/", "/")
        .split("\\")[0]
        .split('"')[0]
        .split("'")[0]
        .strip()
    )
    low = cleaned.lower()
    if not low.startswith("http") or "googleusercontent.com" not in low:
        return ""
    if any(part in low for part in _BAD_PARTS):
        return ""
    base = re.sub(r"=[^/=]+$", "", cleaned)
    if not _PLACE_PHOTO_RE.match(base):
        return ""
    return f"{base}=w800-h600-k-no"


def extract_gmaps_photos_from_text(raw_text: str, limit: int = MAX_PHOTOS) -> list[str]:
    if not raw_text:
        return []
    decoded = (
        raw_text.replace("\\\\u003d", "=")
        .replace("\\u003d", "=")
        .replace("\\x3d", "=")
        .replace("\\/", "/")
    )
    results: list[str] = []
    seen: set[str] = set()
    for match in _PLACE_PHOTO_RE.finditer(decoded):
        normalized = normalize_gmaps_photo_url(match.group(0))
        if normalized and normalized not in seen:
            seen.add(normalized)
            results.append(normalized)
        if len(results) >= limit:
            break
    return results


def load_photo_cache() -> dict[int, dict[str, Any]]:
    """Nạp toàn bộ link ảnh Google Maps từ Neon PostgreSQL (1 SQL query) và bổ sung từ cache local nếu thiếu."""
    global _CACHE_LOADED, _CACHE_MTIME
    _PHOTO_CACHE.clear()
    now_ts = time.time()

    # 1. Nạp trực tiếp từ bảng restaurant_photos trên Neon PostgreSQL
    try:
        from sqlalchemy import text
        from backend.database import SessionLocal

        db = SessionLocal()
        try:
            rows = db.execute(
                text(
                    "SELECT branch_id, url FROM restaurant_photos "
                    "WHERE branch_id IS NOT NULL "
                    "ORDER BY branch_id ASC, position ASC, id ASC"
                )
            ).fetchall()
            grouped: dict[int, list[str]] = {}
            for bid_raw, url_raw in rows:
                if bid_raw is None or not isinstance(url_raw, str):
                    continue
                bid = int(bid_raw)
                norm = normalize_gmaps_photo_url(url_raw)
                if not norm:
                    continue
                bucket = grouped.setdefault(bid, [])
                if norm not in bucket and len(bucket) < MAX_PHOTOS:
                    bucket.append(norm)
            for bid, urls in grouped.items():
                if urls:
                    _put_photo_cache(bid, {"photos": urls, "updated_at": now_ts})
            if grouped:
                logger.info(
                    "Đã nạp %d chi nhánh (%d ảnh) từ Neon PostgreSQL restaurant_photos.",
                    len(grouped),
                    sum(len(v) for v in grouped.values()),
                )
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được bảng restaurant_photos từ Neon (%s).", exc)

    # 2. Bổ sung dự phòng từ file cache local nếu Neon chưa có đủ
    if CACHE_FILE.exists():
        try:
            mtime = CACHE_FILE.stat().st_mtime
            raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, entry in raw.items():
                    if not isinstance(entry, dict):
                        continue
                    try:
                        bid = int(k)
                    except ValueError:
                        continue
                    if bid in _PHOTO_CACHE and _PHOTO_CACHE[bid].get("photos"):
                        continue
                    photos: list[str] = []
                    seen: set[str] = set()
                    for u in entry.get("photos") or []:
                        if not isinstance(u, str):
                            continue
                        norm = normalize_gmaps_photo_url(u)
                        if norm and norm not in seen:
                            seen.add(norm)
                            photos.append(norm)
                    if photos:
                        _put_photo_cache(
                            bid,
                            {
                                "photos": photos[:MAX_PHOTOS],
                                "updated_at": float(entry.get("updated_at") or now_ts),
                            },
                        )
            _CACHE_MTIME = mtime
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không đọc được cache ảnh Google Maps (%s): %s", CACHE_FILE, exc)

    _CACHE_LOADED = True
    return _PHOTO_CACHE


def persist_branch_photos_to_db(branch_id: int, photos: list[str]) -> None:
    """Lưu danh sách URL ảnh Google Maps của 1 chi nhánh trực tiếp vào Neon PostgreSQL."""
    clean: list[str] = []
    seen: set[str] = set()
    for u in photos or []:
        norm = normalize_gmaps_photo_url(u)
        if norm and norm not in seen:
            seen.add(norm)
            clean.append(norm)
        if len(clean) >= MAX_PHOTOS:
            break
    if not clean:
        return

    try:
        from backend import models
        from backend.database import SessionLocal

        db = SessionLocal()
        try:
            branch = db.query(models.Branch).filter(models.Branch.id == int(branch_id)).first()
            if branch is None:
                return
            db.query(models.RestaurantPhoto).filter(
                models.RestaurantPhoto.branch_id == branch.id
            ).delete(synchronize_session=False)
            for idx, url in enumerate(clean):
                db.add(
                    models.RestaurantPhoto(
                        restaurant_id=branch.restaurant_id,
                        branch_id=branch.id,
                        url=url,
                        position=idx,
                    )
                )
            branch.image_url = clean[0]
            branch.fallback_image_url = fallback_photo_for_branch(branch.id)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("Không lưu được ảnh chi nhánh %s lên Neon: %s", branch_id, exc)
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi kết nối Neon khi lưu ảnh chi nhánh %s: %s", branch_id, exc)


def save_photo_cache() -> None:
    global _CACHE_MTIME
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        serializable = {str(bid): entry for bid, entry in _PHOTO_CACHE.items()}
        CACHE_FILE.write_text(
            json.dumps(serializable, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if CACHE_FILE.exists():
            _CACHE_MTIME = CACHE_FILE.stat().st_mtime
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không lưu được cache ảnh Google Maps: %s", exc)


def _ensure_loaded() -> None:
    if not _CACHE_LOADED:
        load_photo_cache()
        return
    try:
        if CACHE_FILE.exists() and CACHE_FILE.stat().st_mtime > _CACHE_MTIME:
            load_photo_cache()
    except OSError:
        pass


def set_cached_photos(branch_id: int, photos: list[str], persist: bool = False) -> None:
    _ensure_loaded()
    clean = []
    seen: set[str] = set()
    for u in photos:
        norm = normalize_gmaps_photo_url(u)
        if norm and norm not in seen:
            seen.add(norm)
            clean.append(norm)
    if not clean:
        return
    _put_photo_cache(
        int(branch_id),
        {
            "photos": clean[:MAX_PHOTOS],
            "updated_at": time.time(),
        },
    )
    if persist:
        persist_branch_photos_to_db(int(branch_id), clean[:MAX_PHOTOS])
        save_photo_cache()


def get_cached_branch_media(branch_id: int) -> tuple[str | None, str, list[str]]:
    """Trả về (primary_online_url_or_None, fallback_url, cached_online_photos) từ RAM."""
    _ensure_loaded()
    bid = int(branch_id)
    entry = _PHOTO_CACHE.get(bid)
    photos = list(entry["photos"]) if entry and entry.get("photos") else []
    fallback = fallback_photo_for_branch(bid)
    return (photos[0] if photos else None), fallback, photos


def _is_captcha_response(text: str, final_url: str) -> bool:
    low_url = (final_url or "").lower()
    if "/sorry/" in low_url or "challenges.cloudflare.com" in low_url:
        return True
    low = (text or "").lower()
    return (
        "g-recaptcha" in low
        or "cf-turnstile" in low
        or "verify you are human" in low
    )


async def _fetch_photos_playwright(name: str, address: str, limit: int = MAX_PHOTOS) -> list[str]:
    """Lấy ảnh địa điểm trực tuyến qua Playwright khi Google Maps chỉ render ảnh bằng JS."""
    try:
        from playwright.async_api import async_playwright
    except Exception:  # noqa: BLE001
        return []

    search_url = f"https://www.google.com/maps/search/{quote(f'{name}, {address}')}?hl=vi&gl=vn"
    results: list[str] = []
    seen: set[str] = set()

    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                headless=True,
                args=["--lang=vi-VN", "--disable-blink-features=AutomationControlled"],
            )
            try:
                context = await browser.new_context(
                    locale="vi-VN",
                    user_agent=_USER_AGENT,
                    viewport={"width": 1280, "height": 840},
                )
                page = await context.new_page()
                await page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_timeout(1800)

                html = await page.content()
                if _is_captcha_response(html, page.url):
                    logger.warning("Google Maps trả về CAPTCHA khi tải ảnh %s, dừng.", name)
                    return []

                if "/maps/search/" in page.url:
                    try:
                        first_place = page.locator('a[href*="/maps/place/"]').first
                        if await first_place.is_visible(timeout=2000):
                            await first_place.click(timeout=3000)
                            await page.wait_for_timeout(2000)
                    except Exception:  # noqa: BLE001
                        pass

                html_after = await page.content()
                if _is_captcha_response(html_after, page.url):
                    logger.warning("Google Maps trả về CAPTCHA sau khi mở địa điểm %s, dừng.", name)
                    return []

                img_urls = await page.evaluate(
                    """() => {
                        const out = [];
                        const root = document.querySelector('div[role="main"]') || document.body;
                        if (!root) return out;
                        root.querySelectorAll('img').forEach((img) => {
                            const s = img.getAttribute('src') || img.currentSrc || '';
                            if (s.includes('googleusercontent.com')) out.push(s);
                        });
                        return out;
                    }"""
                )
                for raw in img_urls or []:
                    norm = normalize_gmaps_photo_url(raw)
                    if norm and norm not in seen:
                        seen.add(norm)
                        results.append(norm)
                    if len(results) >= limit:
                        break
            finally:
                await browser.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Playwright fallback không lấy được ảnh cho %s: %s", name, exc)

    return results[:limit]


async def get_or_fetch_branch_photos(
    branch_id: int,
    name: str,
    address: str,
    limit: int = MAX_PHOTOS,
    persist_cache: bool = True,
) -> list[str]:
    """Lấy ảnh thật trực tuyến từ cache RAM/Neon; tắt scrape/Playwright trong web server để tránh OOM."""
    _ensure_loaded()
    bid = int(branch_id)
    now = time.time()
    entry = _PHOTO_CACHE.get(bid)
    if entry and (now - float(entry.get("updated_at") or 0)) < CACHE_TTL_SECONDS:
        _PHOTO_CACHE.move_to_end(bid)
        return list(entry.get("photos") or [])[:limit]

    existing = list(entry.get("photos") or []) if entry else []
    live_scrape_enabled = os.getenv("ENABLE_LIVE_GMAPS_SCRAPE") == "1"
    playwright_enabled = os.getenv("ENABLE_PLAYWRIGHT_SCRAPER") == "1"

    if not live_scrape_enabled:
        # Không gọi Google Maps HTML hay mở Chromium trong tiến trình web (chống OOM trên Render 512MB).
        _put_photo_cache(bid, {"photos": existing[:MAX_PHOTOS], "updated_at": now})
        return existing[:limit]

    queries = [
        f"https://www.google.com/maps/search/{quote(f'{name}, {address}')}?hl=vi&gl=vn",
        f"https://www.google.com/search?tbm=map&hl=vi&gl=vn&q={quote(f'{name} {address}')}",
    ]

    fetched: list[str] = list(existing)
    seen = set(fetched)

    async with _FETCH_SEMAPHORE:
        headers = {
            "User-Agent": _USER_AGENT,
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        captcha_hit = False
        try:
            async with httpx.AsyncClient(
                timeout=REQUEST_TIMEOUT,
                follow_redirects=True,
                headers=headers,
            ) as client:
                for q_url in queries:
                    if len(fetched) >= limit:
                        break
                    resp = await client.get(q_url)
                    if _is_captcha_response(resp.text, str(resp.url)):
                        captcha_hit = True
                        logger.warning(
                            "Google Maps trả về trang kiểm tra CAPTCHA cho branch %s, dừng fetch.",
                            bid,
                        )
                        break
                    if resp.status_code != 200:
                        continue
                    for u in extract_gmaps_photos_from_text(resp.text, limit=limit):
                        if u not in seen:
                            seen.add(u)
                            fetched.append(u)
                        if len(fetched) >= limit:
                            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("Không lấy được ảnh Google Maps online cho branch %s: %s", bid, exc)

        if len(fetched) < 1 and not captcha_hit and playwright_enabled:
            for u in await _fetch_photos_playwright(name, address, limit=limit):
                if u not in seen:
                    seen.add(u)
                    fetched.append(u)
                if len(fetched) >= limit:
                    break

    # Luôn cache cả kết quả rỗng để không scrape lặp lại vô hạn.
    _put_photo_cache(
        bid,
        {
            "photos": fetched[:MAX_PHOTOS],
            "updated_at": time.time(),
        },
    )
    if fetched and persist_cache:
        persist_branch_photos_to_db(bid, fetched[:MAX_PHOTOS])
        save_photo_cache()

    return fetched[:limit]
