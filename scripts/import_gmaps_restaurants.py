"""
import_gmaps_restaurants.py

1. Xóa sạch toàn bộ ảnh/URL ảnh đang lưu trong Neon PostgreSQL (`restaurant_photos`,
   `branches.image_url`, `branches.fallback_image_url`, `restaurants.image_url`,
   `restaurants.fallback_image_url`) để DB KHÔNG lưu trữ ảnh.
2. Cào thêm ~200 nhà hàng/quán ăn thật tại Hà Nội từ Google Maps (`20.94..21.12`,
   `105.68..105.94`) theo nhiều quận và loại hình ẩm thực, chèn vào Neon `branches`.
3. Lưu URL ảnh trực tuyến từ Google Maps vào cache ngoài DB
   (`backend/cache/gmaps_photos_cache.json`) và pre-warm bằng httpx.

Chạy:
    .\\.venv\\Scripts\\python.exe -X utf8 scripts/import_gmaps_restaurants.py
"""

from __future__ import annotations

import asyncio
import math
import random
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from playwright.async_api import async_playwright
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import models  # noqa: E402
from backend.database import SessionLocal, engine, ensure_schema_migrations  # noqa: E402
from backend.services import gmaps_photo_service  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TARGET_NEW_BRANCHES = 205
LAT_MIN, LAT_MAX = 20.94, 21.12
LNG_MIN, LNG_MAX = 105.68, 105.94

SEARCH_QUERIES: list[tuple[str, str]] = [
    ("Nhà hàng ngon Hoàn Kiếm Hà Nội", "Hoàn Kiếm"),
    ("Quán phở bún ngon Hoàn Kiếm Hà Nội", "Hoàn Kiếm"),
    ("Nhà hàng Tây Âu Pizza Steak Hoàn Kiếm Hà Nội", "Hoàn Kiếm"),
    ("Nhà hàng ngon Ba Đình Hà Nội", "Ba Đình"),
    ("Nhà hàng Nhật Sushi Ramen Ba Đình Hà Nội", "Ba Đình"),
    ("Nhà hàng ngon Hai Bà Trưng Hà Nội", "Hai Bà Trưng"),
    ("Lẩu nướng BBQ ngon Hai Bà Trưng Hà Nội", "Hai Bà Trưng"),
    ("Nhà hàng ngon Đống Đa Hà Nội", "Đống Đa"),
    ("Quán ăn Hàn Quốc Đống Đa Hà Nội", "Đống Đa"),
    ("Nhà hàng ngon Cầu Giấy Hà Nội", "Cầu Giấy"),
    ("Buffet hải sản ngon Cầu Giấy Hà Nội", "Cầu Giấy"),
    ("Nhà hàng view đẹp Tây Hồ Hà Nội", "Tây Hồ"),
    ("Quán cà phê bánh ngọt Tây Hồ Hà Nội", "Tây Hồ"),
    ("Nhà hàng ngon Thanh Xuân Hà Nội", "Thanh Xuân"),
    ("Nhà hàng ngon Hoàng Mai Hà Nội", "Hoàng Mai"),
    ("Nhà hàng ngon Bắc Từ Liêm Hà Nội", "Bắc Từ Liêm"),
    ("Nhà hàng ngon Nam Từ Liêm Mỹ Đình Hà Nội", "Nam Từ Liêm"),
    ("Nhà hàng ngon Long Biên Hà Nội", "Long Biên"),
    ("Nhà hàng ngon Hà Đông Hà Nội", "Hà Đông"),
    ("Nhà hàng cơm Việt chay ngon Hà Nội", "Hà Nội"),
    ("Quán lẩu dimsum Trung Hoa ngon Hà Nội", "Hà Nội"),
    ("Quán bít tết burger ngon Hà Nội", "Hà Nội"),
]


def strip_accents(value: str) -> str:
    text_val = unicodedata.normalize("NFD", value or "")
    text_val = "".join(ch for ch in text_val if unicodedata.category(ch) != "Mn")
    return text_val.replace("đ", "d").replace("Đ", "D").lower().strip()


def norm_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_accents(value)).strip()


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def is_captcha_page(url: str, html: str) -> bool:
    low_u = (url or "").lower()
    if "/sorry/" in low_u or "challenges.cloudflare.com" in low_u:
        return True
    low = (html or "").lower()
    return "g-recaptcha" in low or "cf-turnstile" in low or "verify you are human" in low


def purge_all_db_photos() -> None:
    """Xóa sạch dữ liệu ảnh trong Neon PostgreSQL."""
    with engine.begin() as conn:
        deleted = conn.execute(text("DELETE FROM restaurant_photos")).rowcount
        conn.execute(text("UPDATE branches SET image_url = NULL, fallback_image_url = NULL"))
        conn.execute(text("UPDATE restaurants SET image_url = NULL, fallback_image_url = NULL"))
    print(f"✓ Đã xóa {deleted} dòng khỏi restaurant_photos và đặt NULL toàn bộ cột ảnh trong DB.")


async def accept_consent(page) -> None:
    for label in ("Chấp nhận tất cả", "Accept all", "Tôi đồng ý", "I agree", "Từ chối tất cả"):
        try:
            btn = page.get_by_role("button", name=label, exact=False).first
            if await btn.is_visible(timeout=800):
                await btn.click(timeout=1800)
                await page.wait_for_timeout(1000)
                return
        except Exception:  # noqa: BLE001
            continue


async def scrape_query_places(
    page,
    query: str,
    district: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Trả về (danh_sach_quan, hit_captcha)."""
    url = f"https://www.google.com/maps/search/{quote(query)}?hl=vi&gl=vn"
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(2400)
    await accept_consent(page)

    html_check = await page.content()
    if is_captcha_page(page.url, html_check):
        return [], True

    # Cuộn danh sách kết quả bên trái 7 lần để lấy 20-35 địa điểm mỗi truy vấn
    for _ in range(7):
        await page.evaluate(
            """() => {
                const feed = document.querySelector('div[role="feed"]');
                if (feed) feed.scrollTop += 1800;
            }"""
        )
        await page.wait_for_timeout(850)

    raw_cards = await page.evaluate(
        """() => {
            const out = [];
            const cards = document.querySelectorAll('div[role="feed"] > div, div.Nv2PK');
            cards.forEach((card) => {
                const link = card.querySelector('a[href*="/maps/place/"]');
                if (!link) return;
                const href = link.getAttribute('href') || '';
                const name = (link.getAttribute('aria-label') || '').trim();
                if (!name) return;

                const ratingEl = card.querySelector('span.MW4etd');
                const reviewsEl = card.querySelector('span.UY7F9');
                const imgEl = card.querySelector('img[src*="googleusercontent.com"]');
                const spans = Array.from(card.querySelectorAll('.W4Efsd span'))
                    .map((s) => (s.innerText || '').trim())
                    .filter((t) => t && t !== '·' && t.length > 2);

                out.push({
                    name,
                    href,
                    rating: ratingEl ? ratingEl.innerText.trim() : '',
                    reviews: reviewsEl ? reviewsEl.innerText.trim() : '',
                    img: imgEl ? (imgEl.getAttribute('src') || '') : '',
                    meta: spans.slice(0, 10)
                });
            });
            return out;
        }"""
    )

    places: list[dict[str, Any]] = []
    for item in raw_cards or []:
        name = (item.get("name") or "").strip()
        href = item.get("href") or ""
        if not name or len(name) < 2:
            continue
        low_n = name.lower()
        if any(skip in low_n for skip in ("được tài trợ", "sponsored", "kết quả tìm kiếm")):
            continue

        coord_match = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", href)
        if not coord_match:
            continue
        lat = float(coord_match.group(1))
        lng = float(coord_match.group(2))
        if not (LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX):
            continue

        # Trích số sao & số đánh giá
        rating_val = None
        if item.get("rating"):
            m_r = re.search(r"(\d+(?:[.,]\d+)?)", item["rating"])
            if m_r:
                val = float(m_r.group(1).replace(",", "."))
                if 1.0 <= val <= 5.0:
                    rating_val = round(val, 1)

        reviews_val = None
        if item.get("reviews"):
            digits = re.sub(r"[^\d]", "", item["reviews"])
            if digits:
                reviews_val = int(digits)

        # Trích địa chỉ & số điện thoại từ các cụm W4Efsd
        address_parts: list[str] = []
        phone_val = None
        for seg in item.get("meta") or []:
            s = seg.strip()
            if not s or s.startswith("Mở cửa") or s.startswith("Đóng cửa") or "₫" in s:
                continue
            if re.fullmatch(r"[\d\s.+()-]{8,16}", s) and re.search(r"\d{8,}", re.sub(r"\D", "", s)):
                clean_p = re.sub(r"[^\d+]", "", s)[:15]
                if len(clean_p) >= 8:
                    phone_val = clean_p
                continue
            # Chọn cụm có chứa số nhà / đường / phường / quận
            if (
                re.search(r"\d+", s)
                or any(k in s.lower() for k in ("phố", "đường", "ngõ", "quận", "phường", "hà nội", "vincom", "lotte", "tràng tiền"))
            ):
                if len(s) > 4 and s not in address_parts:
                    address_parts.append(s)

        address = ", ".join(address_parts[:2]).strip(", ")
        if not address:
            address = f"{district}, Hà Nội"
        elif "hà nội" not in strip_accents(address).replace("ha noi", "hà nội"):
            if district != "Hà Nội" and strip_accents(district) not in strip_accents(address):
                address = f"{address}, {district}, Hà Nội"
            else:
                address = f"{address}, Hà Nội"

        img_url = gmaps_photo_service.normalize_gmaps_photo_url(item.get("img") or "")

        places.append(
            {
                "name": name[:150],
                "address": address[:255],
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "phone": phone_val,
                "gmaps_rating": rating_val,
                "gmaps_reviews_count": reviews_val,
                "photo": img_url,
            }
        )

    return places, False


async def main() -> None:
    ensure_schema_migrations()
    purge_all_db_photos()

    db = SessionLocal()
    try:
        restaurants = db.query(models.Restaurant).order_by(models.Restaurant.id).all()
        if not restaurants:
            raise RuntimeError("Không tìm thấy restaurant owner nào trong DB.")
        existing_branches = db.query(models.Branch).all()
        seen_names = {norm_name(b.name) for b in existing_branches}
        seen_coords = [(float(b.latitude), float(b.longitude)) for b in existing_branches]
        print(f"Hiện có {len(existing_branches)} chi nhánh trong DB. Mục tiêu thêm ~{TARGET_NEW_BRANCHES} nhà hàng mới.")
    finally:
        db.close()

    collected: list[dict[str, Any]] = []
    hit_captcha = False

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

        for query, district in SEARCH_QUERIES:
            if len(collected) >= TARGET_NEW_BRANCHES:
                break
            print(f"→ Truy vấn Google Maps: {query}")
            try:
                batch, captcha = await scrape_query_places(page, query, district)
            except Exception as exc:  # noqa: BLE001
                print(f"  ! Lỗi truy vấn ({type(exc).__name__}): {exc}")
                continue
            if captcha:
                hit_captcha = True
                print("  ! Gặp CAPTCHA từ Google Maps, dừng thu thập ngay.")
                break

            added_this = 0
            for item in batch:
                nn = norm_name(item["name"])
                if not nn or nn in seen_names:
                    continue
                if any(haversine_m(item["lat"], item["lng"], clat, clng) < 30.0 for clat, clng in seen_coords):
                    continue
                seen_names.add(nn)
                seen_coords.append((item["lat"], item["lng"]))
                collected.append(item)
                added_this += 1
                if len(collected) >= TARGET_NEW_BRANCHES:
                    break
            print(f"  ✓ Thu thập thêm {added_this} nhà hàng duy nhất (tổng mới: {len(collected)})")
            await page.wait_for_timeout(random.randint(700, 1200))

        await context.close()
        await browser.close()

    # Lưu vào Neon PostgreSQL (KHÔNG lưu ảnh vào DB)
    db = SessionLocal()
    inserted_branches: list[tuple[int, str, str, str]] = []
    try:
        restaurants = db.query(models.Restaurant).order_by(models.Restaurant.id).all()
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        rng = random.Random(20261129)

        for idx, item in enumerate(collected):
            rest = restaurants[idx % len(restaurants)]
            total_tables = rng.randint(16, 55)
            avail_tables = rng.randint(4, total_tables)
            phone = item["phone"] or f"024{rng.randint(3200000, 3999999)}"
            branch = models.Branch(
                restaurant_id=rest.id,
                name=item["name"],
                address=item["address"],
                latitude=item["lat"],
                longitude=item["lng"],
                phone=phone[:15],
                total_tables=total_tables,
                available_tables=avail_tables,
                image_url=None,
                fallback_image_url=None,
                gmaps_rating=item["gmaps_rating"],
                gmaps_reviews_count=item["gmaps_reviews_count"],
                is_active=True,
                created_at=now_dt,
            )
            db.add(branch)
            db.flush()
            inserted_branches.append((branch.id, branch.name, branch.address, item["photo"]))

        db.commit()

        all_branches = db.query(models.Branch).order_by(models.Branch.id).all()
        total_branches = len(all_branches)
    finally:
        db.close()

    # Đồng bộ sequence PostgreSQL
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                SELECT setval(
                    pg_get_serial_sequence('branches', 'id'),
                    COALESCE((SELECT MAX(id) FROM branches), 1),
                    (SELECT MAX(id) IS NOT NULL FROM branches)
                )
                """
            )
        )

    # Nạp cache ảnh Google Maps trực tuyến ngoài DB (`gmaps_photos_cache.json`)
    gmaps_photo_service.load_photo_cache()
    for bid, _, _, card_photo in inserted_branches:
        if card_photo:
            gmaps_photo_service.set_cached_photos(bid, [card_photo], persist=False)
    gmaps_photo_service.save_photo_cache()

    # Pre-warm online Google Maps photos cho các chi nhánh chưa có đủ 2 ảnh trong cache
    if not hit_captcha:
        db = SessionLocal()
        try:
            targets = [
                (b.id, b.name, b.address)
                for b in db.query(models.Branch).order_by(models.Branch.id).all()
                if len(gmaps_photo_service.get_cached_branch_media(b.id)[2]) < 1
            ]
        finally:
            db.close()

        print(f"Đang pre-warm ảnh Google Maps trực tuyến ngoài DB cho {len(targets)} chi nhánh...")
        sem = asyncio.Semaphore(6)

        async def warm_one(bid: int, bname: str, baddr: str) -> None:
            async with sem:
                await gmaps_photo_service.get_or_fetch_branch_photos(
                    bid, bname, baddr, limit=3, persist_cache=False
                )

        # Chạy theo lô 30 để lưu cache đều đặn
        for i in range(0, len(targets), 30):
            chunk = targets[i : i + 30]
            await asyncio.gather(*(warm_one(*t) for t in chunk))
            gmaps_photo_service.save_photo_cache()

    # Kiểm chứng chắc chắn 0 ảnh trong PostgreSQL
    with engine.begin() as conn:
        rp_cnt = conn.execute(text("SELECT COUNT(*) FROM restaurant_photos")).scalar_one()
        b_img_cnt = conn.execute(text("SELECT COUNT(*) FROM branches WHERE image_url IS NOT NULL OR fallback_image_url IS NOT NULL")).scalar_one()
        r_img_cnt = conn.execute(text("SELECT COUNT(*) FROM restaurants WHERE image_url IS NOT NULL OR fallback_image_url IS NOT NULL")).scalar_one()

    cached_count = len(gmaps_photo_service.load_photo_cache())
    print(f"=== KẾT QUẢ ===")
    print(f"Tổng chi nhánh trong Neon: {total_branches} (mới thêm: {len(inserted_branches)})")
    print(f"Số dòng trong restaurant_photos (DB): {rp_cnt}")
    print(f"Số image_url/fallback trong DB (branches/restaurants): {b_img_cnt} / {r_img_cnt}")
    print(f"Số chi nhánh đã có URL Google Maps online trong cache ngoài DB: {cached_count}")


if __name__ == "__main__":
    asyncio.run(main())
