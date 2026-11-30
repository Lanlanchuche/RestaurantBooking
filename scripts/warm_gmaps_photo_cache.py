"""
warm_gmaps_photo_cache.py

Cào URL ảnh thật trực tuyến từ Google Maps cho toàn bộ ~235 chi nhánh đang có
trong Neon PostgreSQL và CHỈ lưu vào `backend/cache/gmaps_photos_cache.json`
(KHÔNG lưu vào database).

Chạy:
    .\\.venv\\Scripts\\python.exe -X utf8 scripts/warm_gmaps_photo_cache.py
"""

from __future__ import annotations

import asyncio
import math
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import models  # noqa: E402
from backend.database import SessionLocal  # noqa: E402
from backend.services import gmaps_photo_service  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

SEARCH_QUERIES = [
    "Nhà hàng ngon Hoàn Kiếm Hà Nội",
    "Quán phở bún ngon Hoàn Kiếm Hà Nội",
    "Nhà hàng Tây Âu Pizza Steak Hoàn Kiếm Hà Nội",
    "Nhà hàng ngon Ba Đình Hà Nội",
    "Nhà hàng Nhật Sushi Ramen Ba Đình Hà Nội",
    "Nhà hàng ngon Hai Bà Trưng Hà Nội",
    "Lẩu nướng BBQ ngon Hai Bà Trưng Hà Nội",
    "Nhà hàng ngon Đống Đa Hà Nội",
    "Quán ăn Hàn Quốc Đống Đa Hà Nội",
    "Nhà hàng ngon Cầu Giấy Hà Nội",
    "Buffet hải sản ngon Cầu Giấy Hà Nội",
    "Nhà hàng view đẹp Tây Hồ Hà Nội",
    "Quán cà phê bánh ngọt Tây Hồ Hà Nội",
    "Nhà hàng ngon Thanh Xuân Hà Nội",
    "Nhà hàng ngon Hoàng Mai Hà Nội",
    "Nhà hàng ngon Bắc Từ Liêm Hà Nội",
    "Nhà hàng ngon Nam Từ Liêm Mỹ Đình Hà Nội",
    "Nhà hàng ngon Long Biên Hà Nội",
    "Nhà hàng ngon Hà Đông Hà Nội",
    "Nhà hàng cơm Việt chay ngon Hà Nội",
    "Quán lẩu dimsum Trung Hoa ngon Hà Nội",
    "Quán bít tết burger ngon Hà Nội",
]


def norm_name(value: str) -> str:
    t = unicodedata.normalize("NFD", value or "")
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    t = t.replace("đ", "d").replace("Đ", "D").lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def is_captcha(url: str, html: str) -> bool:
    u = (url or "").lower()
    if "/sorry/" in u or "challenges.cloudflare.com" in u:
        return True
    low = (html or "").lower()
    return "g-recaptcha" in low or "cf-turnstile" in low or "verify you are human" in low


async def accept_consent(page) -> None:
    for label in ("Chấp nhận tất cả", "Accept all", "Tôi đồng ý", "I agree"):
        try:
            btn = page.get_by_role("button", name=label, exact=False).first
            if await btn.is_visible(timeout=600):
                await btn.click(timeout=1500)
                await page.wait_for_timeout(800)
                return
        except Exception:  # noqa: BLE001
            continue


async def scrape_place_photos_direct(context, name: str, address: str) -> tuple[list[str], bool]:
    page = await context.new_page()
    try:
        url = f"https://www.google.com/maps/search/{quote(f'{name} {address}')}?hl=vi&gl=vn"
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)
        await accept_consent(page)

        if is_captcha(page.url, await page.content()):
            return [], True

        if "/maps/search/" in page.url:
            try:
                first_res = page.locator('a[href*="/maps/place/"]').first
                if await first_res.is_visible(timeout=2500):
                    await first_res.click(timeout=3500)
                    await page.wait_for_timeout(2200)
            except Exception:  # noqa: BLE001
                pass

        # Thu thập ảnh trong div[role=main] (hero + gallery preview)
        urls = await page.evaluate(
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
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in urls or []:
            u = gmaps_photo_service.normalize_gmaps_photo_url(raw)
            if u and u not in seen:
                seen.add(u)
                normalized.append(u)
        if len(normalized) < 3:
            html = await page.content()
            for u in gmaps_photo_service.extract_gmaps_photos_from_text(html, limit=5):
                if u not in seen:
                    seen.add(u)
                    normalized.append(u)
        return normalized[:5], False
    finally:
        await page.close()


async def main() -> None:
    gmaps_photo_service.load_photo_cache()
    db = SessionLocal()
    try:
        branches = [
            {
                "id": int(b.id),
                "name": b.name,
                "address": b.address,
                "lat": float(b.latitude),
                "lng": float(b.longitude),
            }
            for b in db.query(models.Branch).order_by(models.Branch.id).all()
        ]
    finally:
        db.close()

    by_norm = {norm_name(b["name"]): b for b in branches}
    print(f"Tổng chi nhánh trong Neon: {len(branches)}")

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

        # Pass 1: Quét nhanh các feed tìm kiếm để khớp ảnh Google Maps cho ~200 quán
        matched_feed = 0
        hit_captcha = False
        for query in SEARCH_QUERIES:
            url = f"https://www.google.com/maps/search/{quote(query)}?hl=vi&gl=vn"
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                await page.wait_for_timeout(2000)
                await accept_consent(page)
                if is_captcha(page.url, await page.content()):
                    hit_captcha = True
                    print("! Gặp CAPTCHA ở feed Google Maps, dừng quét.")
                    break
                for _ in range(7):
                    await page.evaluate(
                        """() => {
                            const feed = document.querySelector('div[role="feed"]');
                            if (feed) feed.scrollTop += 1600;
                        }"""
                    )
                    await page.wait_for_timeout(650)

                cards = await page.evaluate(
                    """() => {
                        const out = [];
                        document.querySelectorAll('div[role="feed"] > div, div.Nv2PK').forEach((card) => {
                            const link = card.querySelector('a[href*="/maps/place/"]');
                            const img = card.querySelector('img[src*="googleusercontent.com"]');
                            if (!link || !img) return;
                            out.push({
                                name: (link.getAttribute('aria-label') || '').trim(),
                                href: link.getAttribute('href') || '',
                                img: img.getAttribute('src') || ''
                            });
                        });
                        return out;
                    }"""
                )
                for c in cards or []:
                    norm_img = gmaps_photo_service.normalize_gmaps_photo_url(c.get("img") or "")
                    if not norm_img:
                        continue
                    target = by_norm.get(norm_name(c.get("name") or ""))
                    if not target:
                        m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", c.get("href") or "")
                        if m:
                            clat, clng = float(m.group(1)), float(m.group(2))
                            for b in branches:
                                if haversine_m(clat, clng, b["lat"], b["lng"]) < 35.0:
                                    target = b
                                    break
                    if target:
                        gmaps_photo_service.set_cached_photos(target["id"], [norm_img], persist=False)
                        matched_feed += 1
            except Exception as exc:  # noqa: BLE001
                print(f"! Lỗi feed {query}: {exc}")

        await page.close()
        gmaps_photo_service.save_photo_cache()
        print(f"Pass 1 feed khớp được ảnh cho {len(gmaps_photo_service.load_photo_cache())} chi nhánh (hits={matched_feed}).")

        # Pass 2: Các chi nhánh còn thiếu ảnh (gồm cả 30 chi nhánh đầu tiên) -> lấy trực tiếp 3-5 ảnh Google Maps
        if not hit_captcha:
            missing = [
                b for b in branches
                if len(gmaps_photo_service.get_cached_branch_media(b["id"])[2]) == 0
                or (b["id"] <= 30 and len(gmaps_photo_service.get_cached_branch_media(b["id"])[2]) < 3)
            ]
            print(f"Pass 2: Lấy thêm ảnh Google Maps cho {len(missing)} chi nhánh...")
            sem = asyncio.Semaphore(3)

            async def worker(b: dict[str, Any]) -> None:
                nonlocal hit_captcha
                if hit_captcha:
                    return
                async with sem:
                    if hit_captcha:
                        return
                    try:
                        photos, cap = await scrape_place_photos_direct(context, b["name"], b["address"])
                        if cap:
                            hit_captcha = True
                            return
                        if photos:
                            existing = gmaps_photo_service.get_cached_branch_media(b["id"])[2]
                            merged = []
                            for u in photos + existing:
                                if u not in merged:
                                    merged.append(u)
                            gmaps_photo_service.set_cached_photos(b["id"], merged[:5], persist=False)
                    except Exception:  # noqa: BLE001
                        pass

            for i in range(0, len(missing), 15):
                if hit_captcha:
                    break
                await asyncio.gather(*(worker(b) for b in missing[i : i + 15]))
                gmaps_photo_service.save_photo_cache()
                print(f"  ✓ Đã cache tổng cộng {len(gmaps_photo_service.load_photo_cache())}/{len(branches)} chi nhánh")

        await context.close()
        await browser.close()

    gmaps_photo_service.save_photo_cache()
    total_cached = len(gmaps_photo_service.load_photo_cache())
    print(f"Hoàn tất! Đã lưu cache ảnh Google Maps trực tuyến cho {total_cached}/{len(branches)} chi nhánh (0 ảnh trong DB).")


if __name__ == "__main__":
    asyncio.run(main())
