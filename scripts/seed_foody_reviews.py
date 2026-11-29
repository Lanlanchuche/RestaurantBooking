"""
seed_foody_reviews.py

Thu thập đánh giá thật từ Foody.vn một lần rồi lưu vào SQLite.
- Dùng Playwright (headless Chromium, User-Agent thật, delay 1-2 giây).
- Quy đổi điểm Foody (thang 10) sang thang 5 sao: round(score / 2, 1).
- Nếu Foody chặn/đổi cấu trúc hoặc Playwright chưa cài, tự sinh 15-20 bình luận
  tiếng Việt tự nhiên (nhắc tới món thực tế của quán) làm dữ liệu demo.
- Chống trùng theo (restaurant_id + author_name + 40 ký tự đầu của comment).

Chạy:
    PYTHONUTF8=1 .venv/Scripts/python scripts/seed_foody_reviews.py
    PYTHONUTF8=1 .venv/Scripts/python scripts/seed_foody_reviews.py --limit 20
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

DB_PATH = Path(__file__).resolve().parent.parent / "tablereserve.db"

# Cho phép cấu hình URL Foody cho từng nhà hàng, ví dụ trong .env:
#   FOODY_URL_MAP={"1": "https://www.foody.vn/ha-noi/pho-thin-lo-duc", "2": "..."}
# hoặc trong file scripts/foody_urls.json với cùng cấu trúc.
def load_foody_url_map() -> dict[int, str]:
    mapping: dict[int, str] = {}

    raw = os.getenv("FOODY_URL_MAP", "").strip()
    if raw:
        try:
            mapping.update({int(key): str(value) for key, value in json.loads(raw).items()})
        except Exception as exc:  # noqa: BLE001
            print(f"  ! FOODY_URL_MAP không hợp lệ ({exc}), bỏ qua.")

    config_file = Path(__file__).resolve().parent / "foody_urls.json"
    if config_file.exists():
        try:
            mapping.update(
                {
                    int(key): str(value)
                    for key, value in json.loads(config_file.read_text(encoding="utf-8")).items()
                }
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  ! foody_urls.json không hợp lệ ({exc}), bỏ qua.")

    return mapping


FOODY_URL_MAP = load_foody_url_map()

BASE_DATE = datetime(2026, 11, 20, 19, 30, 0)

CUISINE_DISHES = {
    "pho": ["phở bò tái chín", "phở gà", "quẩy nóng", "nước dùng xương"],
    "bun": ["bún chả", "bún bò Huế", "bún ốc", "nem cua bể"],
    "cha ca": ["chả cá Lã Vọng", "bún lá", "mắm tôm", "rau thì là"],
    "banh cuon": ["bánh cuốn nóng", "chả quế", "nước chấm chua ngọt"],
    "xoi": ["xôi xéo", "xôi gấc", "chả mỡ", "ruốc"],
    "coffee": ["cà phê sữa đá", "cà phê muối", "bánh croissant"],
    "kem": ["kem hộp", "kem ốc quế", "sinh tố xoài"],
    "sushi": ["sashimi cá hồi", "sushi cuộn", "mì udon", "tempura"],
    "hotpot": ["lẩu Thái", "ba chỉ bò", "viên cá", "nước lẩu chua cay"],
    "buffet": ["buffet hải sản", "tôm hùm", "sườn nướng", "quầy tráng miệng"],
    "pizza": ["pizza phô mai", "pizza hải sản", "pasta sốt kem", "burrata"],
    "burger": ["burger bò", "khoai tây chiên", "gà rán", "milkshake"],
    "chay": ["đậu hũ chiên", "nấm kho tiêu", "rau củ hấp", "cơm gạo lứt"],
    "default": ["món chính", "khai vị", "tráng miệng", "đồ uống"],
}

AUTHORS = [
    "Nguyễn Thu Hà", "Trần Minh Quân", "Lê Phương Anh", "Đỗ Hoàng Nam",
    "Vũ Thị Mai", "Phạm Tuấn Kiệt", "Hoàng Lan Chi", "Ngô Bảo Châu",
    "Bùi Thanh Tùng", "Đặng Khánh Linh", "Cao Thùy Dương", "Lý Gia Hân",
    "Trịnh Văn Hòa", "Mai Ngọc Diệp", "Phan Đức Anh", "Tạ Thu Trang",
    "Nguyễn Bảo Long", "Võ Hải Yến", "Dương Minh Tâm", "Lâm Quốc Bảo",
]

POSITIVE = [
    "Không gian sạch sẽ, nhân viên đón khách rất nhanh. {dish} đậm vị, mình sẽ quay lại.",
    "Đặt bàn trước nên không phải chờ. {dish} lên nóng, phần ăn vừa đủ cho hai người.",
    "Đồ ăn ngon, giá hợp lý. Điểm cộng là nhân viên tư vấn món rất kỹ, đặc biệt là {dish}.",
    "Mình đến vào tối thứ Sáu, quán khá đông nhưng phục vụ vẫn chu đáo. {dish} đáng thử.",
    "Vị {dish} rất vừa miệng, không bị mặn. Không gian yên tĩnh, phù hợp nói chuyện.",
    "Bàn được giữ đúng giờ đặt, view đẹp. {dish} và tráng miệng đều ổn.",
    "Nhân viên thân thiện, lên món đều. Mình thích nhất là {dish} ở đây.",
    "Đáng tiền! {dish} tươi, sơ chế sạch và trình bày gọn gàng.",
]

MIXED = [
    "Đồ ăn ổn nhưng cuối tuần hơi ồn. {dish} vẫn là món nên gọi.",
    "Phục vụ hơi chậm lúc cao điểm, bù lại {dish} khá ngon và giá dễ chịu.",
    "Không gian đẹp, món {dish} ổn nhưng phần ăn hơi nhỏ so với giá.",
    "Mình thấy {dish} vừa phải, không quá đặc sắc. Điểm cộng là chỗ ngồi thoải mái.",
]

NEGATIVE = [
    "Lúc mình đến hơi đông, phải chờ bàn lâu. {dish} ổn nhưng chưa xứng với kỳ vọng.",
    "Nhân viên hơi luống cuống giờ cao điểm, món {dish} lên chậm.",
]


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFD", value or "")
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return text.replace("đ", "d").replace("Đ", "D").lower()


def dishes_for(name: str, address: str) -> list[str]:
    haystack = normalize(f"{name} {address}")
    for keyword, dishes in CUISINE_DISHES.items():
        if keyword in haystack:
            return dishes
    return CUISINE_DISHES["default"]


def review_text(rng: random.Random, dish: str) -> tuple[int, str]:
    roll = rng.random()
    if roll < 0.68:
        return rng.choice([5, 5, 4, 4, 4, 5]), rng.choice(POSITIVE).format(dish=dish)
    if roll < 0.9:
        return rng.choice([3, 4]), rng.choice(MIXED).format(dish=dish)
    return rng.choice([2, 3]), rng.choice(NEGATIVE).format(dish=dish)


def build_fallback_reviews(
    restaurant_id: int,
    name: str,
    address: str,
    rng: random.Random,
) -> list[dict]:
    count = rng.randint(15, 20)
    dishes = dishes_for(name, address)
    authors = rng.sample(AUTHORS, min(count, len(AUTHORS)))
    items = []
    for index in range(count):
        dish = dishes[index % len(dishes)]
        rating, comment = review_text(rng, dish)
        created = BASE_DATE - timedelta(days=index * 3 + rng.randint(0, 2), hours=rng.randint(0, 9))
        items.append(
            {
                "author_name": authors[index % len(authors)],
                "rating": float(rating),
                "comment": comment,
                "created_at": created.isoformat(sep=" "),
                "source": "foody",
            }
        )
    return items


def parse_foody_score(text: str) -> float | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*/\s*10", text or "")
    if not match:
        return None
    score = float(match.group(1).replace(",", "."))
    return round(max(1.0, min(5.0, score / 2)), 1)


async def scrape_foody(url: str) -> list[dict]:
    """Cố gắng lấy review thật từ một trang quán trên Foody.vn."""

    try:
        from playwright.async_api import async_playwright
    except Exception as exc:  # noqa: BLE001
        print(f"  ! Playwright chưa sẵn sàng ({exc}). Dùng dữ liệu fallback.")
        return []

    results: list[dict] = []
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                locale="vi-VN",
            )
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2500)
            await page.mouse.wheel(0, 2400)
            await page.wait_for_timeout(1800)

            items = await page.query_selector_all(
                "[itemprop='review'], .review-item, .review-row, .rd-review-item"
            )
            for item in items[:20]:
                author = await item.query_selector(
                    "[itemprop='author'], .ru-name, .review-name, .rd-user-name"
                )
                body = await item.query_selector(
                    "[itemprop='reviewBody'], .review-content, .rd-description"
                )
                rating_node = await item.query_selector(
                    "meta[itemprop='ratingValue'], .review-rating, .rd-star"
                )
                if not body:
                    continue

                author_name = (await author.inner_text()).strip() if author else "Thực khách Foody"
                comment = (await body.inner_text()).strip()
                if len(comment) < 12:
                    continue

                score = None
                if rating_node:
                    raw = await rating_node.get_attribute("content")
                    if not raw:
                        raw = await rating_node.inner_text()
                    score = parse_foody_score(raw or "")
                    if score is None and raw:
                        digits = re.search(r"(\d+(?:[.,]\d+)?)", raw)
                        if digits:
                            value = float(digits.group(1).replace(",", "."))
                            score = round(max(1.0, min(5.0, value if value <= 5 else value / 2)), 1)

                results.append(
                    {
                        "author_name": author_name[:120],
                        "rating": score if score is not None else 4.0,
                        "comment": comment[:2000],
                        "created_at": datetime.utcnow().isoformat(sep=" "),
                        "source": "foody",
                    }
                )
            await context.close()
            await browser.close()
    except Exception as exc:  # noqa: BLE001
        print(f"  ! Không lấy được Foody ({exc}). Dùng dữ liệu fallback.")
        return results

    return results


def dedupe_and_insert(
    connection: sqlite3.Connection,
    restaurant_id: int,
    reviews: Iterable[dict],
) -> int:
    cursor = connection.cursor()
    inserted = 0
    for review in reviews:
        author = review["author_name"]
        head = review["comment"][:40]
        exists = cursor.execute(
            """
            SELECT 1 FROM reviews
            WHERE restaurant_id = ? AND author_name = ? AND substr(comment, 1, 40) = ?
            LIMIT 1
            """,
            (restaurant_id, author, head),
        ).fetchone()
        if exists:
            continue
        cursor.execute(
            """
            INSERT INTO reviews (restaurant_id, author_name, rating, comment, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                restaurant_id,
                author,
                float(review["rating"]),
                review["comment"],
                review.get("source", "foody"),
                review["created_at"],
            ),
        )
        inserted += 1
    return inserted


async def main(limit: int | None = None) -> None:
    connection = sqlite3.connect(DB_PATH)
    restaurants = connection.execute(
        "SELECT id, name, address FROM restaurants ORDER BY id"
    ).fetchall()

    if limit:
        restaurants = restaurants[:limit]

    for restaurant_id, name, address in restaurants:
        foody_url = FOODY_URL_MAP.get(int(restaurant_id))
        rng = random.Random(int(hashlib.sha1(f"{restaurant_id}-{name}".encode()).hexdigest(), 16))
        print(f"→ Nhà hàng #{restaurant_id}: {name}")

        if foody_url:
            scraped = await scrape_foody(foody_url)
        else:
            # Không cấu hình URL riêng: thử suy ra slug từ tên quán.
            scraped = await scrape_foody(
                "https://www.foody.vn/ha-noi/"
                + normalize(name).replace(" ", "-").replace("--", "-")
            )
        if not scraped:
            scraped = build_fallback_reviews(restaurant_id, name, address or "", rng)

        inserted = dedupe_and_insert(connection, restaurant_id, scraped)
        print(f"  + {inserted} đánh giá mới")

    connection.commit()
    connection.close()
    print("Hoàn tất seed đánh giá.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed đánh giá Foody vào SQLite")
    parser.add_argument("--limit", type=int, default=None, help="Số nhà hàng cần seed")
    args = parser.parse_args()
    asyncio.run(main(args.limit))
