"""
scrape_gmaps_urls.py

Cào URL ảnh thật của từng nhà hàng từ Google Maps và lưu trực tiếp URL
vào SQLite để frontend hiển thị trực tiếp (không cần tải về local):
- `restaurants.image_url`  = URL ảnh Google Maps đầu tiên (hoặc None).
- `restaurant_photos`      = tối đa 5 URL ảnh Google Maps.
- `restaurants.fallback_image_url` giữ nguyên ảnh dự phòng.

Chạy:
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --force
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --limit 2 --force
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --download   # (tùy chọn tải local)
"""

from __future__ import annotations

import argparse
import asyncio
import random
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "tablereserve.db"
IMG_DIR = ROOT / "frontend" / "static" / "images" / "restaurants"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
MAX_PHOTOS = 5

# Patterns that indicate actual place photos (not UI chrome)
PLACE_PHOTO_RE = re.compile(
    r"https://lh\d+\.googleusercontent\.com/(?:p/AF1Qip[A-Za-z0-9_-]+|AF1Qip[A-Za-z0-9_-]+|gps-cs-s/[A-Za-z0-9_-]+)"
    r"(?:=[^\s\"'\\<>]+)?",
    re.IGNORECASE,
)
# Any googleusercontent url for fallback extraction
ANY_GUC_RE = re.compile(
    r"https://(?:lh\d+\.)?googleusercontent\.com/[^\s\"'\\<>]+",
    re.IGNORECASE,
)

BAD_URL_PARTS = (
    "ogw/",
    "default-user",
    "grass-cs/",
    "/a-/AOh",  # tiny profile
    "=s32",
    "=s44",
    "=s64",
    "=s80",
    "/photo.jpg",  # generic
)


def is_bad_photo_url(url: str) -> bool:
    u = (url or "").lower()
    if not u or "googleusercontent.com" not in u:
        return True
    return any(part.lower() in u for part in BAD_URL_PARTS)


def normalize_google_url(url: str) -> str:
    """Chuẩn hóa URL googleusercontent về kích thước w800-h600-k-no."""
    cleaned = url.split("\\")[0].split('"')[0].split("'")[0].strip()
    if not cleaned.startswith("http"):
        return ""
    if is_bad_photo_url(cleaned):
        return ""
    # bỏ params size cũ ở cuối
    base = re.sub(r"=[^/=]+$", "", cleaned)
    if "googleusercontent.com" not in base:
        return ""
    return f"{base}=w800-h600-k-no"


def extract_place_photo_urls(html: str) -> list[str]:
    """Trích URL ảnh thật từ HTML, ưu tiên AF1Qip/gps-cs-s."""
    results: list[str] = []
    seen: set[str] = set()

    # Pass 1: strong place-photo patterns
    for m in PLACE_PHOTO_RE.finditer(html):
        n = normalize_google_url(m.group(0))
        if n and n not in seen:
            seen.add(n)
            results.append(n)
        if len(results) >= MAX_PHOTOS:
            return results

    # Pass 2: any googleusercontent not in bad list
    for m in ANY_GUC_RE.finditer(html):
        n = normalize_google_url(m.group(0))
        if n and n not in seen:
            seen.add(n)
            results.append(n)
        if len(results) >= MAX_PHOTOS:
            break
    return results


def url_candidates(url: str) -> list[str]:
    """Sinh các biến thể URL để thử tải."""
    cleaned = url.split("\\")[0].split('"')[0].split("'")[0].strip()
    base = re.sub(r"=[^/=]+$", "", cleaned)
    cands: list[str] = []
    if "googleusercontent.com" in base:
        cands.extend([
            f"{base}=w800-h600-k-no",
            f"{base}=s1200-k-no",
            f"{base}=s1600",
            f"{base}=w1200-h900-k-no",
            cleaned,
        ])
    else:
        cands.append(cleaned)
    out: list[str] = []
    seen: set[str] = set()
    for c in cands:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


async def download_image_pw(context, url: str, dest: Path) -> bool:
    """Tải ảnh qua Playwright request context (có cookies browser)."""
    for candidate in url_candidates(url):
        try:
            resp = await context.request.get(
                candidate,
                headers={
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
                    "Referer": "https://www.google.com/maps/",
                },
                timeout=20000,
            )
            if resp.status != 200:
                continue
            content_type = (resp.headers.get("content-type") or "").lower()
            if "image" not in content_type and "octet-stream" not in content_type:
                continue
            data = await resp.body()
            if len(data) < 5_000:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return True
        except Exception:  # noqa: BLE001
            continue
    for candidate in url_candidates(url):
        try:
            resp = requests.get(
                candidate,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                    "Referer": "https://www.google.com/maps/",
                },
                timeout=20,
            )
            if resp.status_code == 200 and len(resp.content) >= 5_000:
                ct = (resp.headers.get("content-type") or "").lower()
                if "image" in ct or "octet-stream" in ct:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(resp.content)
                    return True
        except Exception:  # noqa: BLE001
            pass
    return False


async def accept_consent(page) -> None:
    labels = [
        "Chấp nhận tất cả",
        "Accept all",
        "Tôi đồng ý",
        "I agree",
        "Đồng ý",
        "Reject all",
        "Từ chối tất cả",
    ]
    for label in labels:
        try:
            button = page.get_by_role("button", name=label, exact=False).first
            if await button.is_visible(timeout=1200):
                await button.click(timeout=2500)
                await page.wait_for_timeout(1500)
                return
        except Exception:  # noqa: BLE001
            continue
    # Sometimes consent is in an iframe
    try:
        for frame in page.frames:
            for label in labels[:4]:
                try:
                    btn = frame.get_by_role("button", name=label, exact=False).first
                    if await btn.is_visible(timeout=800):
                        await btn.click(timeout=2000)
                        await page.wait_for_timeout(1500)
                        return
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001
        pass


async def open_photo_gallery(page) -> None:
    candidates = [
        'button[aria-label*="Ảnh"]',
        'button[aria-label*="ảnh"]',
        'button[aria-label*="Photo"]',
        'button[aria-label*="photo"]',
        'button[jsaction*="photo"]',
        'div[role="tab"]:has-text("Ảnh")',
        'button:has-text("Ảnh")',
    ]
    for selector in candidates:
        try:
            element = page.locator(selector).first
            if await element.is_visible(timeout=1500):
                await element.click(timeout=3000)
                await page.wait_for_timeout(2500)
                return
        except Exception:  # noqa: BLE001
            continue
    # Try clicking the main hero image
    try:
        hero = page.locator('button[jsaction*="heroHeaderImage"]').first
        if await hero.is_visible(timeout=1500):
            await hero.click(timeout=3000)
            await page.wait_for_timeout(2500)
    except Exception:  # noqa: BLE001
        pass


async def scroll_photo_panel(page) -> None:
    """Cuộn panel ảnh để load thêm ảnh."""
    try:
        # Try scrolling the photo gallery panel
        for _ in range(3):
            await page.mouse.wheel(0, 800)
            await page.wait_for_timeout(800)
        # Also try scrolling a specific scrollable div
        await page.evaluate(
            """() => {
            const els = document.querySelectorAll('div[role="main"] div');
            for (const el of els) {
                if (el.scrollHeight > el.clientHeight + 100) {
                    el.scrollTop += 1200;
                }
            }
        }"""
        )
        await page.wait_for_timeout(1200)
    except Exception:  # noqa: BLE001
        pass


async def scrape_restaurant(page, name: str, address: str) -> list[str]:
    query = quote(f"{name} {address} Hà Nội")
    url = f"https://www.google.com/maps/search/{query}?hl=vi&gl=vn"

    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(3500)
    await accept_consent(page)

    # If on search results, click first place
    if "/maps/search/" in page.url:
        try:
            first_result = page.locator('a[href*="/maps/place/"]').first
            if await first_result.is_visible(timeout=5000):
                await first_result.click(timeout=5000)
                await page.wait_for_timeout(3500)
        except Exception:  # noqa: BLE001
            pass

    await accept_consent(page)
    await open_photo_gallery(page)
    await scroll_photo_panel(page)

    html = await page.content()
    photos = extract_place_photo_urls(html)

    # Also grab og:image as a candidate (sometimes it's a real place photo)
    if len(photos) < MAX_PHOTOS:
        try:
            og = await page.locator('meta[property="og:image"]').first.get_attribute("content")
            n = normalize_google_url(og or "")
            if n and n not in photos:
                # og:image for places is often a real photo
                photos.insert(0, n)
        except Exception:  # noqa: BLE001
            pass

    # Deduplicate while preserving order
    deduped: list[str] = []
    seen: set[str] = set()
    for p in photos:
        if p not in seen:
            seen.add(p)
            deduped.append(p)
    return deduped[:MAX_PHOTOS]


def save_restaurant_photos(
    connection: sqlite3.Connection, restaurant_id: int, photo_urls: list[str]
) -> None:
    cursor = connection.cursor()
    cursor.execute("DELETE FROM restaurant_photos WHERE restaurant_id = ?", (restaurant_id,))
    for position, url in enumerate(photo_urls):
        cursor.execute(
            """
            INSERT INTO restaurant_photos (restaurant_id, url, position, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (restaurant_id, url, position, datetime.utcnow().isoformat(sep=" ")),
        )
    cursor.execute(
        "UPDATE restaurants SET image_url = ? WHERE id = ?",
        (photo_urls[0] if photo_urls else None, restaurant_id),
    )
    connection.commit()


def clear_bad_photos(connection: sqlite3.Connection) -> None:
    """Xóa các URL rác (ogw, grass-cs, default-user) khỏi DB."""
    cursor = connection.cursor()
    cursor.execute(
        """
        DELETE FROM restaurant_photos
        WHERE lower(url) LIKE '%ogw/%'
           OR lower(url) LIKE '%default-user%'
           OR lower(url) LIKE '%grass-cs/%'
           OR (lower(url) LIKE '%googleusercontent.com%' AND lower(url) NOT LIKE '%af1qip%' AND lower(url) NOT LIKE '%gps-cs-s%' AND lower(url) NOT LIKE '/static/%')
        """
    )
    # Reset image_url nếu nó là rác
    cursor.execute(
        """
        UPDATE restaurants SET image_url = NULL
        WHERE image_url IS NOT NULL AND (
            lower(image_url) LIKE '%ogw/%'
            OR lower(image_url) LIKE '%default-user%'
            OR lower(image_url) LIKE '%grass-cs/%'
            OR (lower(image_url) LIKE '%googleusercontent.com%' AND lower(image_url) NOT LIKE '%af1qip%' AND lower(image_url) NOT LIKE '%gps-cs-s%' AND lower(image_url) NOT LIKE '/static/%')
        )
        """
    )
    connection.commit()


async def main(
    limit: int | None = None,
    download: bool = False,
    force: bool = False,
) -> None:
    if download:
        IMG_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    clear_bad_photos(connection)
    print("Đã dọn URL rác trong DB.")

    restaurants = connection.execute(
        """
        SELECT r.id, r.name, r.address,
               (SELECT b.name FROM branches b WHERE b.restaurant_id = r.id ORDER BY b.id LIMIT 1),
               (SELECT b.address FROM branches b WHERE b.restaurant_id = r.id ORDER BY b.id LIMIT 1)
        FROM restaurants r
        ORDER BY r.id
        """
    ).fetchall()
    if limit:
        restaurants = restaurants[:limit]

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            args=["--lang=vi-VN", "--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            locale="vi-VN",
            user_agent=USER_AGENT,
            viewport={"width": 1400, "height": 900},
            geolocation={"latitude": 21.0285, "longitude": 105.8542},
            permissions=["geolocation"],
        )
        page = await context.new_page()

        for restaurant_id, name, address, branch_name, branch_address in restaurants:
            venue_name = branch_name or name
            venue_address = branch_address or address or ""
            print(f"→ #{restaurant_id} {venue_name}")

            if not force and not download:
                existing_remote = connection.execute(
                    """
                    SELECT COUNT(*) FROM restaurant_photos
                    WHERE restaurant_id = ? AND lower(url) LIKE 'https://%'
                    """,
                    (restaurant_id,),
                ).fetchone()[0]
                if existing_remote >= 3:
                    print(f"  • đã có {existing_remote} URL ảnh Google Maps, bỏ qua scrape")
                    continue

            try:
                photo_urls = await scrape_restaurant(page, venue_name, venue_address)
            except Exception as exc:  # noqa: BLE001
                print(f"  ! lỗi scrape: {type(exc).__name__}: {exc}")
                photo_urls = []

            print(f"  • tìm được {len(photo_urls)} URL ảnh Google Maps")

            if not download:
                saved_urls = photo_urls[:MAX_PHOTOS]
                save_restaurant_photos(connection, restaurant_id, saved_urls)
                print(f"  • lưu trực tiếp {len(saved_urls)} URL cho nhà hàng #{restaurant_id}")
            else:
                local_paths: list[str] = []
                out_dir = IMG_DIR / str(restaurant_id)
                out_dir.mkdir(parents=True, exist_ok=True)
                for old in out_dir.glob("photo_*.*"):
                    try:
                        old.unlink()
                    except Exception:
                        pass

                for idx, purl in enumerate(photo_urls):
                    dest = out_dir / f"photo_{idx + 1}.jpg"
                    if await download_image_pw(context, purl, dest):
                        local_paths.append(
                            f"/static/images/restaurants/{restaurant_id}/photo_{idx + 1}.jpg"
                        )
                        print(f"    ✓ tải {dest.name}")
                    else:
                        print(f"    ✗ tải thất bại: {purl[:80]}...")
                    if len(local_paths) >= MAX_PHOTOS:
                        break

                save_restaurant_photos(connection, restaurant_id, local_paths)
                print(f"  • lưu {len(local_paths)} ảnh local cho nhà hàng #{restaurant_id}")

            await page.wait_for_timeout(random.randint(1200, 2200))

        await context.close()
        await browser.close()

    connection.close()
    print("Hoàn tất.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cào URL ảnh thật từ Google Maps")
    parser.add_argument("--limit", type=int, default=None, help="Chỉ cào N nhà hàng đầu")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Tải ảnh về local thay vì lưu trực tiếp URL Google Maps",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Cào lại kể cả khi DB đã có URL ảnh từ Google Maps",
    )
    args = parser.parse_args()
    asyncio.run(main(limit=args.limit, download=args.download, force=args.force))
