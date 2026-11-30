"""
seed_foody_reviews.py

Thu thập đánh giá THẬT từ Foody.vn theo từng chi nhánh/địa điểm (branch_id)
và lưu vào SQLite (`reviews`). KHÔNG dùng dữ liệu soạn sẵn / fallback giả lập.

- Kiểm tra danh sách URL Foody ứng viên cho từng trong 30 chi nhánh Hà Nội
  và tự động tìm thêm qua tìm kiếm nếu slug mặc định không khớp.
- Guard chống anti-bot / CAPTCHA: nếu gặp CAPTCHA, Cloudflare Turnstile hoặc
  "verify you are human", dừng ngay request đó và báo rõ, không tìm cách vượt.
- Trích đánh giá qua Pass 1 (HTTP + JSON nhúng / HTML) và Pass 2 (Playwright DOM
  khi cần render JS). Quy đổi điểm thang 10 của Foody sang thang 5 sao.
- Chống trùng theo `(branch_id, author_name, substr(comment, 1, 50))`.

Chạy:
    PYTHONUTF8=1 .venv/Scripts/python scripts/seed_foody_reviews.py
    PYTHONUTF8=1 .venv/Scripts/python scripts/seed_foody_reviews.py --limit 5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote, urljoin

import requests

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "tablereserve.db"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

KNOWN_FOODY_SLUGS: dict[int, list[str]] = {
    1: ["pho-thin-13-lo-duc", "pho-thin-lo-duc"],
    2: ["bun-cha-huong-lien-le-van-huu", "bun-cha-huong-lien"],
    3: ["cha-ca-la-vong-14-cha-ca", "cha-ca-la-vong"],
    4: ["quan-an-ngon-phan-boi-chau", "quan-an-ngon"],
    5: ["bun-oc-ba-giao-bach-mai", "bun-oc-ba-giao"],
    6: ["pho-gia-truyen-bat-dan", "pho-bat-dan"],
    7: ["kem-thuy-ta-ly-thai-to", "kem-thuy-ta"],
    8: ["pizza-4p-s-trang-tien", "pizza-4ps-trang-tien"],
    9: ["maison-sen-buffet-tran-hung-dao", "maison-sen-tran-hung-dao"],
    10: ["khu-van-hoa-am-thuc-sen-tay-ho", "sen-tay-ho", "nha-hang-sen-tay-ho"],
    11: ["bun-bo-hue-o-xuan-quang-trung", "bun-bo-hue-o-xuan"],
    12: ["sushi-hokkaido-sachi-vincom-metropolis", "sushi-hokkaido-sachi-lieu-giai"],
    13: ["haidilao-hot-pot-vincom-pham-ngoc-thach", "haidilao-vincom-pham-ngoc-thach"],
    14: ["king-bbq-buffet-lotte-center", "king-bbq-lotte-center"],
    15: ["kichi-kichi-lau-bang-chuyen-pham-ngoc-thach", "kichi-kichi-pham-ngoc-thach"],
    16: ["manwah-taiwanese-hotpot-thai-ha", "manwah-thai-ha"],
    17: ["ngon-garden-nguyen-du", "nha-hang-ngon-garden"],
    18: ["nha-hang-chay-truc-lam-trai", "truc-lam-trai-le-ngoc-han"],
    19: ["kfc-cau-giay", "kfc-292-cau-giay"],
    20: ["highlands-coffee-cot-co-ha-noi", "highlands-coffee-cot-co"],
    21: ["cong-caphe-truc-bach", "cong-ca-phe-truc-bach"],
    22: ["gogi-house-quan-thit-nuong-han-quoc-pham-ngoc-thach", "gogi-house-pham-ngoc-thach"],
    23: ["sumo-yakiniku-hoang-quoc-viet", "sumo-bbq-hoang-quoc-viet"],
    24: ["lau-phan-giai-phong", "lau-phan"],
    25: ["bia-hoi-hai-xom-hoang-quoc-viet", "bia-hoi-hai-xom"],
    26: ["dookki-vietnam-vincom-tran-duy-hung", "dookki-tran-duy-hung"],
    27: ["mcdonald-s-ho-guom", "mcdonalds-hang-bai"],
    28: ["starbucks-coffee-lan-vien", "starbucks-lan-vien"],
    29: ["banh-cuon-gia-truyen-hang-ga", "banh-cuon-gia-truyen-14-hang-ga"],
    30: ["xoi-yen-nguyen-huu-huan", "xoi-yen"],
}

NON_PLACE_SEGMENTS = {
    "dia-diem",
    "bo-suu-tap",
    "bai-viet",
    "khuyen-mai",
    "giao-hang",
    "album",
    "video",
    "thanh-vien",
    "tai-khoan",
    "tim-kiem",
    "tin-tuc",
    "foody",
}

CAPTCHA_MARKERS = (
    "cf-turnstile",
    "challenges.cloudflare.com",
    "verify you are human",
    "g-recaptcha",
    "hcaptcha",
    "captcha",
)


def load_foody_url_map() -> dict[int, str]:
    mapping: dict[int, str] = {}
    raw = os.getenv("FOODY_URL_MAP", "").strip()
    if raw:
        try:
            mapping.update({int(k): str(v) for k, v in json.loads(raw).items()})
        except Exception as exc:  # noqa: BLE001
            print(f"  ! FOODY_URL_MAP không hợp lệ ({exc}), bỏ qua.")

    config_file = Path(__file__).resolve().parent / "foody_urls.json"
    if config_file.exists():
        try:
            mapping.update(
                {
                    int(k): str(v)
                    for k, v in json.loads(config_file.read_text(encoding="utf-8")).items()
                }
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  ! foody_urls.json không hợp lệ ({exc}), bỏ qua.")
    return mapping


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFD", value or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.replace("đ", "d").replace("Đ", "D").lower()


def is_captcha_blocked(html: str, url: str = "") -> bool:
    haystack = (html or "").lower()
    if any(marker in haystack for marker in CAPTCHA_MARKERS):
        # Lưu ý: tránh dương tính giả nếu chỉ nhắc chuỗi 'captcha' trong script config nhỏ, kiểm tra cụ thể hơn
        if (
            "cf-turnstile" in haystack
            or "challenges.cloudflare.com" in haystack
            or "verify you are human" in haystack
            or "g-recaptcha" in haystack
            or "hcaptcha" in haystack
        ):
            return True
    if "challenge" in (url or "").lower():
        return True
    return False


def to_five_star(raw_score: Any) -> float:
    if raw_score is None:
        return 4.0
    if isinstance(raw_score, (int, float)):
        val = float(raw_score)
    else:
        match = re.search(r"(\d+(?:[.,]\d+)?)", str(raw_score))
        if not match:
            return 4.0
        val = float(match.group(1).replace(",", "."))
    if val > 5.0:
        val = val / 2.0
    return round(max(1.0, min(5.0, val)), 1)


def parse_created_on(raw: Any) -> str:
    if isinstance(raw, str):
        ms_match = re.search(r"/Date\((\d+)\)/", raw)
        if ms_match:
            ts = int(ms_match.group(1)) / 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
        cleaned = raw.strip()
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
            try:
                return datetime.strptime(cleaned[:19], fmt).isoformat(sep=" ")
            except ValueError:
                continue
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def clean_comment(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()
    return cleaned


def is_valid_review_text(text: str) -> bool:
    if len(text) < 12:
        return False
    low = normalize(text)
    if "dang nhap" in low and "binh luan" in low:
        return False
    return True


def extract_json_reviews_from_html(html: str) -> list[dict[str, Any]]:
    """Tìm object JSON nhúng như initDataReviews / initData trong HTML Foody."""
    results: list[dict[str, Any]] = []
    if not html:
        return results

    patterns = [
        r"(?:var|let|const)?\s*initDataReviews\s*=\s*(\{.*?\});",
        r"(?:var|let|const)?\s*initData\s*=\s*(\{.*?\});",
        r"\"Reviews\"\s*:\s*(\[\s*\{.*?\}\s*\])",
    ]
    decoder = json.JSONDecoder()
    for pat in patterns:
        for match in re.finditer(pat, html, flags=re.DOTALL):
            snippet = match.group(1)
            try:
                parsed, _ = decoder.raw_decode(snippet)
            except Exception:
                continue
            items = []
            if isinstance(parsed, dict):
                for key in ("Items", "items", "Reviews", "reviews", "Data"):
                    if isinstance(parsed.get(key), list):
                        items = parsed[key]
                        break
            elif isinstance(parsed, list):
                items = parsed

            for item in items:
                if not isinstance(item, dict):
                    continue
                owner = item.get("Owner") or item.get("User") or {}
                author = (
                    (owner.get("DisplayName") if isinstance(owner, dict) else None)
                    or (owner.get("Username") if isinstance(owner, dict) else None)
                    or item.get("OwnerName")
                    or item.get("AuthorName")
                    or "Thực khách Foody"
                )
                title = clean_comment(str(item.get("Title") or ""))
                desc = clean_comment(
                    str(
                        item.get("Description")
                        or item.get("Comment")
                        or item.get("Content")
                        or ""
                    )
                )
                comment = f"{title}: {desc}" if title and desc and title.lower() not in desc.lower() else (desc or title)
                comment = clean_comment(comment)
                if not is_valid_review_text(comment):
                    continue
                score = to_five_star(
                    item.get("AvgRating")
                    or item.get("Rating")
                    or item.get("Score")
                )
                created = parse_created_on(
                    item.get("CreatedOn") or item.get("CreatedDate")
                )
                results.append(
                    {
                        "author_name": str(author).strip()[:120] or "Thực khách Foody",
                        "rating": score,
                        "comment": comment[:2000],
                        "created_at": created,
                        "source": "foody",
                    }
                )
            if results:
                return results
    return results


def extract_dom_reviews_with_bs4(html: str) -> list[dict[str, Any]]:
    """Phân tích HTML tĩnh nếu review đã render sẵn trong DOM."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, Any]] = []
    containers = soup.select(
        "li.review-item, div.review-item, [itemprop='review'], .rd-review-item"
    )
    for node in containers[:25]:
        author_el = node.select_one(
            ".ru-username, .ru-name, [itemprop='author'], .review-name, .rd-user-name"
        )
        body_el = node.select_one(
            ".rd-des, .review-des, [itemprop='reviewBody'], .review-content, .rd-description"
        )
        rating_el = node.select_one(
            ".review-points span, .review-points, meta[itemprop='ratingValue'], .review-rating, .rd-star"
        )
        if not body_el:
            continue
        comment = clean_comment(body_el.get_text(" ", strip=True))
        if not is_valid_review_text(comment):
            continue
        author_name = (
            clean_comment(author_el.get_text(" ", strip=True)) if author_el else ""
        ) or "Thực khách Foody"
        raw_rating = None
        if rating_el:
            raw_rating = rating_el.get("content") or rating_el.get_text(" ", strip=True)
        results.append(
            {
                "author_name": author_name[:120],
                "rating": to_five_star(raw_rating),
                "comment": comment[:2000],
                "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" "),
                "source": "foody",
            }
        )
    return results


def is_valid_foody_place_url(url: str) -> bool:
    match = re.match(r"^https?://(?:www\.)?foody\.vn/ha-noi/([a-z0-9-]+)(?:/binh-luan)?/?$", url, re.I)
    if not match:
        return False
    slug = match.group(1).lower()
    return slug not in NON_PLACE_SEGMENTS


def score_place_candidate(url: str, label: str, name: str) -> int:
    words = [w for w in re.split(r"[^a-z0-9]+", normalize(name)) if len(w) >= 2]
    haystack = normalize(url + " " + label)
    return sum(1 for w in words if w in haystack)


def discover_foody_urls_http(session: requests.Session, name: str, address: str) -> list[str]:
    """Tìm URL quán thật trên Foody Hà Nội qua trang tìm kiếm Foody / DuckDuckGo HTML."""
    candidates: list[tuple[int, str]] = []
    queries = [
        f"https://www.foody.vn/ha-noi/dia-diem?q={quote(name)}",
        f"https://html.duckduckgo.com/html/?q={quote('site:foody.vn/ha-noi ' + name)}",
    ]
    for q_url in queries:
        try:
            resp = session.get(q_url, timeout=15)
            if resp.status_code != 200 or is_captcha_blocked(resp.text, resp.url):
                continue
            for m in re.finditer(r"https?://(?:www\.)?foody\.vn/ha-noi/[a-z0-9-]+", resp.text, re.I):
                found = m.group(0).rstrip("/")
                if is_valid_foody_place_url(found):
                    candidates.append((score_place_candidate(found, "", name), found))
            for m in re.finditer(r'href="(/ha-noi/[a-z0-9-]+)"', resp.text, re.I):
                found = urljoin("https://www.foody.vn", m.group(1)).rstrip("/")
                if is_valid_foody_place_url(found):
                    candidates.append((score_place_candidate(found, "", name), found))
        except Exception:  # noqa: BLE001
            continue

    candidates.sort(key=lambda item: item[0], reverse=True)
    out: list[str] = []
    seen: set[str] = set()
    for score, url in candidates:
        if score <= 0:
            continue
        base_url = re.sub(r"/binh-luan$", "", url)
        if base_url not in seen:
            seen.add(base_url)
            out.append(base_url)
        if len(out) >= 3:
            break
    return out


def fetch_reviews_http(
    session: requests.Session,
    place_url: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Trả về (reviews, blocked_by_captcha)."""
    for target in (f"{place_url.rstrip('/')}/binh-luan", place_url.rstrip("/")):
        try:
            resp = session.get(target, timeout=18, allow_redirects=True)
        except Exception:
            continue
        if is_captcha_blocked(resp.text, resp.url):
            return [], True
        if resp.status_code != 200 or "/ha-noi/" not in resp.url:
            continue
        reviews = extract_json_reviews_from_html(resp.text)
        if not reviews:
            reviews = extract_dom_reviews_with_bs4(resp.text)
        if reviews:
            return reviews, False
    return [], False


async def fetch_reviews_playwright(
    context,
    candidate_urls: list[str],
    name: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Mở URL Foody bằng Playwright nếu HTTP tĩnh chưa lấy được JS reviews."""
    page = await context.new_page()
    try:
        for base_url in candidate_urls:
            for target in (f"{base_url.rstrip('/')}/binh-luan", base_url.rstrip("/")):
                try:
                    resp = await page.goto(target, wait_until="domcontentloaded", timeout=30000)
                except Exception:
                    continue
                if resp and resp.status >= 400:
                    continue
                await page.wait_for_timeout(1800)
                html = await page.content()
                if is_captcha_blocked(html, page.url):
                    return [], True

                # Scroll để kích hoạt render bình luận
                await page.mouse.wheel(0, 2200)
                await page.wait_for_timeout(1400)

                js_reviews = await page.evaluate(
                    """() => {
                        const out = [];
                        const dataObj = window.initDataReviews || window.initData || null;
                        const items = dataObj && (dataObj.Items || dataObj.items || dataObj.Reviews) || [];
                        if (Array.isArray(items) && items.length) {
                            for (const it of items) {
                                const owner = it.Owner || it.User || {};
                                out.push({
                                    author: owner.DisplayName || owner.Username || it.OwnerName || 'Thực khách Foody',
                                    title: it.Title || '',
                                    body: it.Description || it.Comment || it.Content || '',
                                    rating: it.AvgRating || it.Rating || it.Score || null,
                                    created: it.CreatedOn || it.CreatedDate || ''
                                });
                            }
                            return out;
                        }
                        const nodes = document.querySelectorAll(
                            "li.review-item, div.review-item, [itemprop='review'], .rd-review-item"
                        );
                        nodes.forEach((el) => {
                            const authorEl = el.querySelector(".ru-username, .ru-name, [itemprop='author'], .review-name, .rd-user-name");
                            const bodyEl = el.querySelector(".rd-des, .review-des, [itemprop='reviewBody'], .review-content, .rd-description");
                            const ratingEl = el.querySelector(".review-points span, .review-points, meta[itemprop='ratingValue'], .review-rating, .rd-star");
                            if (!bodyEl) return;
                            out.push({
                                author: authorEl ? authorEl.innerText : 'Thực khách Foody',
                                title: '',
                                body: bodyEl.innerText || '',
                                rating: ratingEl ? (ratingEl.getAttribute('content') || ratingEl.innerText) : null,
                                created: ''
                            });
                        });
                        return out;
                    }"""
                )
                parsed: list[dict[str, Any]] = []
                for row in js_reviews or []:
                    title = clean_comment(str(row.get("title") or ""))
                    body = clean_comment(str(row.get("body") or ""))
                    comment = f"{title}: {body}" if title and body and title.lower() not in body.lower() else (body or title)
                    comment = clean_comment(comment)
                    if not is_valid_review_text(comment):
                        continue
                    parsed.append(
                        {
                            "author_name": clean_comment(str(row.get("author") or "Thực khách Foody"))[:120] or "Thực khách Foody",
                            "rating": to_five_star(row.get("rating")),
                            "comment": comment[:2000],
                            "created_at": parse_created_on(row.get("created")),
                            "source": "foody",
                        }
                    )
                if parsed:
                    return parsed, False
        return [], False
    finally:
        await page.close()


def dedupe_and_insert(
    connection: sqlite3.Connection,
    restaurant_id: int,
    branch_id: int,
    reviews: Iterable[dict[str, Any]],
) -> int:
    cursor = connection.cursor()
    inserted = 0
    for review in reviews:
        author = review["author_name"]
        head = review["comment"][:50]
        exists = cursor.execute(
            """
            SELECT 1 FROM reviews
            WHERE branch_id = ? AND author_name = ? AND substr(comment, 1, 50) = ?
            LIMIT 1
            """,
            (branch_id, author, head),
        ).fetchone()
        if exists:
            continue
        cursor.execute(
            """
            INSERT INTO reviews (restaurant_id, branch_id, author_name, rating, comment, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                restaurant_id,
                branch_id,
                author,
                float(review["rating"]),
                review["comment"],
                "foody",
                review["created_at"],
            ),
        )
        inserted += 1
    return inserted


async def main(limit: int | None = None, purge_canned: bool = True) -> None:
    url_map = load_foody_url_map()
    connection = sqlite3.connect(DB_PATH)

    if purge_canned:
        deleted = connection.execute("DELETE FROM reviews WHERE source = 'foody'").rowcount
        connection.commit()
        print(f"Đã xóa {deleted} review cũ có source='foody'.")

    branches = connection.execute(
        "SELECT id, restaurant_id, name, address FROM branches ORDER BY id"
    ).fetchall()
    if limit:
        branches = branches[:limit]

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    )

    pending_pw: list[tuple[int, int, str, list[str]]] = []
    captcha_hits = 0

    for branch_id, restaurant_id, name, address in branches:
        candidates: list[str] = []
        if branch_id in url_map:
            candidates.append(url_map[branch_id])
        for slug in KNOWN_FOODY_SLUGS.get(branch_id, []):
            candidates.append(f"https://www.foody.vn/ha-noi/{slug}")
        auto_slug = re.sub(r"[^a-z0-9]+", "-", normalize(name)).strip("-")
        if auto_slug:
            candidates.append(f"https://www.foody.vn/ha-noi/{auto_slug}")

        # Khử trùng nhưng giữ thứ tự ưu tiên
        dedup_candidates: list[str] = []
        seen_c: set[str] = set()
        for c in candidates:
            clean_c = c.rstrip("/")
            if clean_c not in seen_c:
                seen_c.add(clean_c)
                dedup_candidates.append(clean_c)

        print(f"→ Branch #{branch_id}: {name}")
        found_reviews: list[dict[str, Any]] = []
        blocked = False

        for url in dedup_candidates:
            reviews, hit_captcha = fetch_reviews_http(session, url)
            if hit_captcha:
                blocked = True
                captcha_hits += 1
                print(f"  ! Bị chặn CAPTCHA/anti-bot tại {url}, dừng truy vấn URL này.")
                break
            if reviews:
                found_reviews = reviews
                break

        if not found_reviews and not blocked:
            discovered = discover_foody_urls_http(session, name, address or "")
            for url in discovered:
                if url not in seen_c:
                    dedup_candidates.append(url)
                reviews, hit_captcha = fetch_reviews_http(session, url)
                if hit_captcha:
                    blocked = True
                    captcha_hits += 1
                    print(f"  ! Bị chặn CAPTCHA/anti-bot tại {url}, dừng truy vấn URL này.")
                    break
                if reviews:
                    found_reviews = reviews
                    break

        if found_reviews:
            inserted = dedupe_and_insert(connection, restaurant_id, branch_id, found_reviews[:20])
            connection.commit()
            print(f"  ✓ Lưu {inserted} review thật từ Foody.vn (HTTP)")
        elif not blocked:
            pending_pw.append((branch_id, restaurant_id, name, dedup_candidates[:4]))

    # Pass 2: Playwright dùng chung 1 browser cho các chi nhánh chưa trích được qua HTTP
    if pending_pw:
        try:
            from playwright.async_api import async_playwright

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                context = await browser.new_context(
                    user_agent=USER_AGENT,
                    locale="vi-VN",
                )
                for branch_id, restaurant_id, name, candidates in pending_pw:
                    print(f"→ [Playwright] Branch #{branch_id}: {name}")
                    reviews, hit_captcha = await fetch_reviews_playwright(context, candidates, name)
                    if hit_captcha:
                        captcha_hits += 1
                        print("  ! Gặp CAPTCHA/Cloudflare trên Foody, dừng chi nhánh này.")
                        continue
                    if reviews:
                        inserted = dedupe_and_insert(connection, restaurant_id, branch_id, reviews[:20])
                        connection.commit()
                        print(f"  ✓ Lưu {inserted} review thật từ Foody.vn (Playwright)")
                    else:
                        print("  • Không tìm thấy review công khai từ Foody cho chi nhánh này.")
                    await asyncio.sleep(1.0)
                await context.close()
                await browser.close()
        except Exception as exc:  # noqa: BLE001
            print(f"  ! Lỗi Playwright: {exc}")

    connection.close()
    print(f"Hoàn tất. Số lần gặp CAPTCHA: {captcha_hits}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cào đánh giá thật từ Foody.vn theo từng chi nhánh")
    parser.add_argument("--limit", type=int, default=None, help="Chỉ chạy N chi nhánh đầu")
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="Không xóa review source='foody' đang có trước khi cào",
    )
    args = parser.parse_args()
    asyncio.run(main(limit=args.limit, purge_canned=not args.keep_existing))
