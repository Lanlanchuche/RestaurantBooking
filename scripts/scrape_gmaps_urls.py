"""
scrape_gmaps_urls.py

Cào URL ảnh thật của từng địa điểm/chi nhánh (branches) từ Google Maps và lưu trực tiếp
URL vào SQLite để frontend hiển thị trực tiếp (không cần tải về local, không trùng lặp
giữa các địa điểm):
- `branches.image_url`          = URL ảnh Google Maps đầu tiên của chi nhánh (hoặc None).
- `branches.fallback_image_url` = URL ảnh dự phòng riêng cho từng chi nhánh.
- `restaurant_photos`           = tối đa 5 URL ảnh Google Maps gắn theo `branch_id` & `restaurant_id`.
- `restaurants.image_url`       = đồng bộ theo chi nhánh đại diện (branch.id <= 10).

Chạy:
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --force
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --limit 3 --force
    PYTHONUTF8=1 .venv/Scripts/python scripts/scrape_gmaps_urls.py --download   # (tùy chọn tải local)
"""

from __future__ import annotations

import argparse
import asyncio
import random
import re
import sqlite3
import unicodedata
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

# 30 ảnh Unsplash ẩm thực/nhà hàng hoàn toàn khác nhau làm fallback dự phòng cho 30 địa điểm
CURATED_FALLBACK_IMAGES: list[str] = [
    "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1503764654157-72d979d9af2f?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1582878826629-29b7ad1cdc43?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1565299624946-b28f40a0ae38?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1579871494447-9811cf80d66c?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1558030006-450675393462?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1563245372-f21724e3856d?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1553621042-f6e147245754?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1611143669185-af224c5e3252?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1579684947550-22e945225d9a?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1512621776951-a57141f2eefd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1550547660-d9450f859349?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1509042239860-f550ce710b93?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1551183053-bf91a1d81141?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1555244162-803834f70033?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1512058564366-18510be2db19?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1445116572660-236099ec97a0?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1571091718767-18b5b1457add?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1540189549336-e6e99c3679fe?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=80",
    "https://images.unsplash.com/photo-1504674900247-0877df9cc836?auto=format&fit=crop&w=900&q=80",
]

# Patterns that indicate actual place photos (not UI chrome)
PLACE_PHOTO_RE = re.compile(
    r"https://lh\d+\.googleusercontent\.com/(?:p/AF1Qip[A-Za-z0-9_-]+|AF1Qip[A-Za-z0-9_-]+|gps-cs-s/[A-Za-z0-9_-]+)"
    r"(?:=[^\s\"'\\<>]+)?",
    re.IGNORECASE,
)
ANY_GUC_RE = re.compile(
    r"https://(?:lh\d+\.)?googleusercontent\.com/[^\s\"'\\<>]+",
    re.IGNORECASE,
)

BAD_URL_PARTS = (
    "ogw/",
    "default-user",
    "grass-cs/",
    "/a-/AOh",
    "/a/",
    "=s32",
    "=s44",
    "=s64",
    "=s80",
    "/photo.jpg",
)


def strip_accents(value: str) -> str:
    text = unicodedata.normalize("NFD", value or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.replace("đ", "d").replace("Đ", "D").lower()


def photo_key(url: str) -> str:
    """Trả về gốc URL (bỏ phần tham số =w... ở cuối) để chống trùng ảnh."""
    cleaned = url.split("\\")[0].split('"')[0].split("'")[0].strip()
    return re.sub(r"=[^/=]+$", "", cleaned)


def is_bad_photo_url(url: str) -> bool:
    u = (url or "").lower()
    if not u or "googleusercontent.com" not in u:
        return True
    if any(part.lower() in u for part in BAD_URL_PARTS):
        return True
    # Chỉ lấy URL thật của địa điểm
    return not ("af1qip" in u or "/p/" in u or "gps-cs-s" in u)


def normalize_google_url(url: str) -> str:
    """Chuẩn hóa URL googleusercontent về kích thước w800-h600-k-no."""
    cleaned = url.split("\\")[0].split('"')[0].split("'")[0].strip()
    if not cleaned.startswith("http"):
        return ""
    if is_bad_photo_url(cleaned):
        return ""
    base = photo_key(cleaned)
    if "googleusercontent.com" not in base:
        return ""
    return f"{base}=w800-h600-k-no"


def extract_place_photo_urls(candidates: list[str], html: str) -> list[str]:
    """Trích URL ảnh thật ưu tiên DOM `div[role=main]` rồi mới tới HTML."""
    results: list[str] = []
    seen_keys: set[str] = set()

    def _add(raw_url: str) -> None:
        normalized = normalize_google_url(raw_url)
        if not normalized:
            return
        key = photo_key(normalized)
        if key in seen_keys:
            return
        seen_keys.add(key)
        results.append(normalized)

    for raw in candidates:
        _add(raw)

    for m in PLACE_PHOTO_RE.finditer(html):
        _add(m.group(0))

    for m in ANY_GUC_RE.finditer(html):
        _add(m.group(0))

    return results


def url_candidates(url: str) -> list[str]:
    cleaned = url.split("\\")[0].split('"')[0].split("'")[0].strip()
    base = photo_key(cleaned)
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
            if await button.is_visible(timeout=1000):
                await button.click(timeout=2000)
                await page.wait_for_timeout(1200)
                return
        except Exception:  # noqa: BLE001
            continue
    try:
        for frame in page.frames:
            for label in labels[:4]:
                try:
                    btn = frame.get_by_role("button", name=label, exact=False).first
                    if await btn.is_visible(timeout=700):
                        await btn.click(timeout=1800)
                        await page.wait_for_timeout(1200)
                        return
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001
        pass


async def select_matching_place(page, venue_name: str) -> None:
    """Nếu đang ở danh sách kết quả tìm kiếm, chọn đúng địa điểm khớp tên nhất."""
    if "/maps/place/" in page.url:
        return
    try:
        links = page.locator('a[href*="/maps/place/"]')
        count = await links.count()
        if count == 0:
            return
        name_words = [
            w for w in re.split(r"\s+", strip_accents(venue_name)) if len(w) >= 2
        ]
        chosen_idx = 0
        best_score = -1
        for i in range(min(count, 6)):
            a = links.nth(i)
            label = (
                (await a.get_attribute("aria-label") or "")
                + " "
                + (await a.inner_text() or "")
            )
            norm = strip_accents(label)
            score = sum(1 for w in name_words if w in norm)
            if score > best_score:
                best_score = score
                chosen_idx = i
        target = links.nth(chosen_idx)
        if await target.is_visible(timeout=3000):
            await target.click(timeout=5000)
            try:
                await page.wait_for_url("**/maps/place/**", timeout=8000)
            except Exception:
                await page.wait_for_timeout(3000)
    except Exception:  # noqa: BLE001
        pass


async def open_photo_gallery(page) -> None:
    candidates = [
        'button[jsaction*="heroHeaderImage"]',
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
                await page.wait_for_timeout(2200)
                return
        except Exception:  # noqa: BLE001
            continue


async def scroll_photo_panel(page) -> None:
    try:
        for _ in range(3):
            await page.mouse.wheel(0, 700)
            await page.wait_for_timeout(600)
        await page.evaluate(
            """() => {
            const els = document.querySelectorAll('div[role="main"] div');
            for (const el of els) {
                if (el.scrollHeight > el.clientHeight + 100) {
                    el.scrollTop += 1000;
                }
            }
        }"""
        )
        await page.wait_for_timeout(1000)
    except Exception:  # noqa: BLE001
        pass


async def collect_dom_photo_candidates(page) -> list[str]:
    """Lấy trực tiếp src và background-image bên trong div[role=main]."""
    try:
        urls = await page.evaluate(
            """() => {
                const out = [];
                const root = document.querySelector('div[role="main"]') || document.body;
                if (!root) return out;
                root.querySelectorAll('img').forEach((img) => {
                    const src = img.getAttribute('src') || img.currentSrc || '';
                    if (src.includes('googleusercontent.com')) out.push(src);
                });
                root.querySelectorAll('[style*="googleusercontent.com"]').forEach((el) => {
                    const style = el.getAttribute('style') || '';
                    const m = style.match(/https:\\/\\/[^"')\\s]+googleusercontent\\.com[^"')\\s]*/gi);
                    if (m) out.push(...m);
                });
                return out;
            }"""
        )
        return list(urls) if isinstance(urls, list) else []
    except Exception:  # noqa: BLE001
        return []


async def scrape_single_query(page, search_query: str, venue_name: str) -> list[str]:
    url = f"https://www.google.com/maps/search/{quote(search_query)}?hl=vi&gl=vn"
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(2800)
    await accept_consent(page)
    await select_matching_place(page, venue_name)
    await accept_consent(page)
    await open_photo_gallery(page)
    await scroll_photo_panel(page)

    dom_candidates = await collect_dom_photo_candidates(page)
    html = await page.content()
    return extract_place_photo_urls(dom_candidates, html)


async def scrape_branch_photos(
    context,
    name: str,
    address: str,
) -> list[str]:
    page = await context.new_page()
    try:
        urls = await scrape_single_query(page, f"{name}, {address}", name)
        if len(urls) < 2:
            retry_urls = await scrape_single_query(page, f"{name} Hà Nội", name)
            existing_keys = {photo_key(u) for u in urls}
            for u in retry_urls:
                k = photo_key(u)
                if k not in existing_keys:
                    existing_keys.add(k)
                    urls.append(u)
        return urls
    finally:
        await page.close()


def ensure_branch_schema(connection: sqlite3.Connection) -> None:
    """Đảm bảo cột `branches.image_url`, `branches.fallback_image_url`, `restaurant_photos.branch_id` tồn tại."""
    cursor = connection.cursor()
    branch_cols = {row[1] for row in cursor.execute("PRAGMA table_info(branches)")}
    if "image_url" not in branch_cols:
        cursor.execute("ALTER TABLE branches ADD COLUMN image_url VARCHAR(1000)")
    if "fallback_image_url" not in branch_cols:
        cursor.execute("ALTER TABLE branches ADD COLUMN fallback_image_url VARCHAR(1000)")

    photo_cols = {row[1] for row in cursor.execute("PRAGMA table_info(restaurant_photos)")}
    if "branch_id" not in photo_cols:
        cursor.execute(
            "ALTER TABLE restaurant_photos ADD COLUMN branch_id INTEGER REFERENCES branches(id) ON DELETE CASCADE"
        )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS ix_restaurant_photos_branch_id ON restaurant_photos (branch_id)"
    )
    connection.commit()


def assign_distinct_fallbacks(connection: sqlite3.Connection) -> None:
    """Gán ảnh fallback riêng biệt cho từng chi nhánh để không bị lặp."""
    cursor = connection.cursor()
    branch_ids = [
        row[0] for row in cursor.execute("SELECT id FROM branches ORDER BY id").fetchall()
    ]
    for idx, branch_id in enumerate(branch_ids):
        fb = CURATED_FALLBACK_IMAGES[idx % len(CURATED_FALLBACK_IMAGES)]
        cursor.execute(
            "UPDATE branches SET fallback_image_url = ? WHERE id = ?",
            (fb, branch_id),
        )
    connection.commit()


def clear_old_photos(connection: sqlite3.Connection, force: bool) -> None:
    """Dọn URL rác hoặc xóa ảnh local `/static/` cũ khi chạy với `--force`."""
    cursor = connection.cursor()
    cursor.execute(
        """
        DELETE FROM restaurant_photos
        WHERE lower(url) LIKE '%ogw/%'
           OR lower(url) LIKE '%default-user%'
           OR lower(url) LIKE '%grass-cs/%'
           OR (lower(url) LIKE '%googleusercontent.com%' AND lower(url) NOT LIKE '%af1qip%' AND lower(url) NOT LIKE '%gps-cs-s%')
        """
    )
    if force:
        cursor.execute("DELETE FROM restaurant_photos WHERE lower(url) LIKE '/static/%' OR branch_id IS NULL")
        cursor.execute("UPDATE restaurants SET image_url = NULL WHERE lower(coalesce(image_url, '')) LIKE '/static/%'")
        cursor.execute("UPDATE branches SET image_url = NULL")
    connection.commit()


def save_branch_photos(
    connection: sqlite3.Connection,
    branch_id: int,
    restaurant_id: int,
    photo_urls: list[str],
) -> None:
    cursor = connection.cursor()
    cursor.execute("DELETE FROM restaurant_photos WHERE branch_id = ?", (branch_id,))
    now_str = datetime.utcnow().isoformat(sep=" ")
    for position, url in enumerate(photo_urls):
        cursor.execute(
            """
            INSERT INTO restaurant_photos (restaurant_id, branch_id, url, position, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (restaurant_id, branch_id, url, position, now_str),
        )
    primary = photo_urls[0] if photo_urls else None
    cursor.execute(
        "UPDATE branches SET image_url = ? WHERE id = ?",
        (primary, branch_id),
    )
    if branch_id <= 10 and primary:
        cursor.execute(
            "UPDATE restaurants SET image_url = ? WHERE id = ?",
            (primary, restaurant_id),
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
    ensure_branch_schema(connection)
    assign_distinct_fallbacks(connection)
    clear_old_photos(connection, force=force)
    print("Đã kiểm tra schema và gán fallback riêng cho từng chi nhánh.")

    branches = connection.execute(
        """
        SELECT b.id, b.restaurant_id, b.name, b.address
        FROM branches b
        ORDER BY b.id
        """
    ).fetchall()
    if limit:
        branches = branches[:limit]

    # Khởi tạo tập khóa ảnh đã dùng (từ các chi nhánh giữ lại nếu không force)
    seen_photo_keys: set[str] = set()
    existing_rows = connection.execute(
        "SELECT branch_id, url FROM restaurant_photos WHERE lower(url) LIKE 'https://%'"
    ).fetchall()
    for _, url in existing_rows:
        seen_photo_keys.add(photo_key(url))

    db_lock = asyncio.Lock()
    sem = asyncio.Semaphore(2)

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

        async def process_branch(branch_id: int, restaurant_id: int, name: str, address: str) -> None:
            async with sem:
                async with db_lock:
                    existing_count = connection.execute(
                        """
                        SELECT COUNT(*) FROM restaurant_photos
                        WHERE branch_id = ? AND lower(url) LIKE 'https://%'
                        """,
                        (branch_id,),
                    ).fetchone()[0]
                if not force and not download and existing_count >= 2:
                    print(f"→ Branch #{branch_id} {name}: đã có {existing_count} URL Google Maps, bỏ qua.")
                    return

                print(f"→ Đang cào Branch #{branch_id} ({name})...")
                try:
                    raw_urls = await scrape_branch_photos(context, name, address)
                except Exception as exc:  # noqa: BLE001
                    print(f"  ! Branch #{branch_id} lỗi scrape: {type(exc).__name__}: {exc}")
                    raw_urls = []

                async with db_lock:
                    unique_urls: list[str] = []
                    for u in raw_urls:
                        k = photo_key(u)
                        if k in seen_photo_keys:
                            continue
                        seen_photo_keys.add(k)
                        unique_urls.append(u)
                        if len(unique_urls) >= MAX_PHOTOS:
                            break

                    if not download:
                        save_branch_photos(connection, branch_id, restaurant_id, unique_urls)
                        print(
                            f"  ✓ Branch #{branch_id} {name}: lưu trực tiếp {len(unique_urls)} URL duy nhất"
                        )
                    else:
                        local_paths: list[str] = []
                        out_dir = IMG_DIR / f"branch_{branch_id}"
                        out_dir.mkdir(parents=True, exist_ok=True)
                        for idx, purl in enumerate(unique_urls):
                            dest = out_dir / f"photo_{idx + 1}.jpg"
                            if await download_image_pw(context, purl, dest):
                                local_paths.append(
                                    f"/static/images/restaurants/branch_{branch_id}/photo_{idx + 1}.jpg"
                                )
                            if len(local_paths) >= MAX_PHOTOS:
                                break
                        save_branch_photos(connection, branch_id, restaurant_id, local_paths)
                        print(
                            f"  ✓ Branch #{branch_id} {name}: tải {len(local_paths)} ảnh local"
                        )

                await asyncio.sleep(random.uniform(0.8, 1.5))

        await asyncio.gather(
            *(process_branch(b_id, r_id, b_name, b_addr) for b_id, r_id, b_name, b_addr in branches)
        )

        await context.close()
        await browser.close()

    connection.close()
    print("Hoàn tất cào ảnh theo từng chi nhánh.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cào URL ảnh thật từ Google Maps theo từng chi nhánh")
    parser.add_argument("--limit", type=int, default=None, help="Chỉ cào N chi nhánh đầu")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Tải ảnh về local thay vì lưu trực tiếp URL Google Maps",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Cào lại tất cả chi nhánh kể cả khi DB đã có URL ảnh",
    )
    args = parser.parse_args()
    asyncio.run(main(limit=args.limit, download=args.download, force=args.force))
