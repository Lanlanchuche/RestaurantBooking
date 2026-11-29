"""
seed_articles.py

Seed mục "Tin tức & trải nghiệm":
- 6 bài ẩm thực thật từ RSS VnExpress (title, ảnh trong description, text sạch,
  link gốc) → chuyên mục "ẨM THỰC".
- 6 bài biên soạn tiếng Việt cho "BÍ QUYẾT" và "KINH NGHIỆM" (hẹn hò, cuối tuần,
  săn ưu đãi) với ảnh HD.

Chạy: PYTHONUTF8=1 .venv/Scripts/python scripts/seed_articles.py
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import feedparser
import httpx
from bs4 import BeautifulSoup

DB_PATH = Path(__file__).resolve().parent.parent / "tablereserve.db"
RSS_URL = "https://vnexpress.net/rss/du-lich/am-thuc.rss"
# Feed ẩm thực riêng của VnExpress đã ngừng trả XML (hiện trả về HTML trang chủ),
# nên dùng feed Du lịch và lọc các bài về ăn uống.
FALLBACK_RSS_URL = "https://vnexpress.net/rss/du-lich.rss"
FOOD_KEYWORDS = (
    "ăn", "món", "quán", "ẩm thực", "phở", "bún", "chả", "bánh", "cà phê",
    "nhà hàng", "quán ăn", "vịt", "chao", "hải sản", "đặc sản", "buffet",
    "lẩu", "nướng", "chợ", "thực đơn", "đồ uống", "tráng miệng",
)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

SAMPLE_ARTICLES: list[dict[str, Any]] = [
    {
        "category": "BÍ QUYẾT",
        "title": "Chọn bàn cho buổi hẹn đầu tiên: 5 điều nên lưu ý",
        "summary": "Ánh sáng ấm, khoảng cách bàn hợp lý và một góc yên tĩnh sẽ giúp buổi hẹn đầu tiên dễ chịu hơn rất nhiều.",
        "content": (
            "Bàn góc hoặc bàn cạnh cửa sổ thường là lựa chọn an toàn cho buổi hẹn đầu tiên: vừa riêng tư, "
            "vừa có view đẹp để bắt chuyện.\n\n"
            "Tránh bàn sát lối đi chính hoặc quá gần quầy bar vào giờ cao điểm, vì tiếng ồn có thể khiến "
            "cuộc trò chuyện bị ngắt quãng.\n\n"
            "Nên đặt bàn trước ít nhất một ngày và ghi chú yêu cầu đặc biệt. Nhà hàng sẽ chuẩn bị bàn theo "
            "đúng mong muốn của bạn, từ vị trí ngồi tới cách bày trí nhỏ.\n\n"
            "Chọn khung giờ 18:00 hoặc 20:30 để tránh đông đúc. Đừng quên kiểm tra trước thực đơn để chủ động "
            "gọi món và tránh dị ứng thực phẩm."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=1200&q=80",
    },
    {
        "category": "BÍ QUYẾT",
        "title": "Đặt bàn cuối tuần sao cho không phải chờ?",
        "summary": "Khung 19:00–20:00 thứ Sáu và thứ Bảy kín chỗ nhanh nhất. Đặt sớm và chọn giờ hợp lý giúp bạn giữ được bàn đẹp.",
        "content": (
            "Cuối tuần là thời điểm các nhà hàng đông nhất. Những bàn view đẹp, phòng riêng hoặc bàn cho "
            "nhóm đông thường được giữ trước từ 2–3 ngày.\n\n"
            "Nếu chỉ có thể đặt sát giờ, hãy chọn khung 17:30 hoặc sau 20:30 — lượng khách đã giảm và bạn dễ "
            "được xếp bàn hơn.\n\n"
            "Với nhóm từ 8 khách, nên gọi trước để nhà hàng ghép bàn dài. Kiểm tra số bàn trống ngay trước khi "
            "đi và đến sớm 10 phút để nhận bàn đúng giờ.\n\n"
            "Một mẹo nhỏ: đặt bàn vào thứ Năm cho tối thứ Sáu sẽ có nhiều lựa chọn chỗ ngồi hơn so với đặt "
            "vào sáng thứ Sáu."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=1200&q=80",
    },
    {
        "category": "BÍ QUYẾT",
        "title": "Cách chọn bàn tiệc sinh nhật ấm cúng tại nhà hàng",
        "summary": "Một bàn tiệc sinh nhật trọn vẹn cần đúng không gian, đúng thực đơn và một chút bất ngờ được chuẩn bị trước.",
        "content": (
            "Hãy thông báo trước với nhà hàng về dịp sinh nhật khi đặt bàn. Nhiều nơi sẽ hỗ trợ trang trí bàn, "
            "giữ bánh và tổ chức phần thổi nến đúng thời điểm.\n\n"
            "Chọn bàn ở góc riêng hoặc phòng nhỏ nếu nhóm từ 6 người. Khoảng cách với bàn bên cạnh giúp buổi "
            "tiệc thoải mái và không ảnh hưởng khách khác.\n\n"
            "Về thực đơn, nên chọn set chia sẻ để mọi người cùng thử nhiều món. Đặt trước các món chính giúp "
            "nhà hàng chuẩn bị nguyên liệu và phục vụ đúng giờ.\n\n"
            "Cuối cùng, xác nhận lại số khách và giờ đến trước 24 giờ. Một cuộc gọi ngắn sẽ giúp bàn tiệc diễn "
            "ra suôn sẻ."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=1200&q=80",
    },
    {
        "category": "KINH NGHIỆM",
        "title": "Săn ưu đãi nhà hàng: 4 khung giờ vàng nên nhớ",
        "summary": "Happy Hour, combo trưa và ưu đãi đặt trước là những cách tiết kiệm đáng kể mà nhiều thực khách bỏ qua.",
        "content": (
            "Khung 14:00–17:00 nhiều nhà hàng mở Happy Hour với đồ uống 1+1 hoặc giảm giá món khai vị. Đây là "
            "thời điểm lý tưởng cho một buổi trò chuyện nhẹ nhàng.\n\n"
            "Combo trưa thường có giá tốt hơn thực đơn tối từ 20–30%, phù hợp cho bữa ăn nhanh cùng đồng nghiệp.\n\n"
            "Đặt bàn trước qua ứng dụng/website thường nhận được ưu đãi riêng: giảm phần trăm món chính, tặng "
            "tráng miệng hoặc miễn phí giữ bàn tiệc.\n\n"
            "Theo dõi trang khuyến mãi của nhà hàng và đặt sớm trong tuần. Các ưu đãi cuối tuần thường hết "
            "chỗ rất nhanh."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=1200&q=80",
    },
    {
        "category": "KINH NGHIỆM",
        "title": "Đi ăn nhóm đông: đặt bàn thế nào để không bị ghép bàn?",
        "summary": "Nhóm từ 8 người cần xác nhận trước về bàn dài, thực đơn và thời gian lên món để buổi ăn diễn ra trọn vẹn.",
        "content": (
            "Khi đặt bàn cho nhóm đông, hãy nói rõ số người và nhu cầu ghép bàn. Nhà hàng cần thời gian sắp "
            "xếp bàn dài hoặc phòng riêng, đặc biệt vào cuối tuần.\n\n"
            "Chọn thực đơn chia sẻ hoặc set menu để món ra đều và không ai phải chờ. Ghi chú dị ứng hoặc món "
            "chay cho từng thành viên ngay khi đặt bàn.\n\n"
            "Đến sớm 10–15 phút giúp nhận bàn và ổn định chỗ ngồi trước khi món bắt đầu lên. Nếu có thay đổi "
            "số khách, hãy báo nhà hàng sớm nhất có thể.\n\n"
            "Cuối cùng, thống nhất cách thanh toán trước để tránh mất thời gian sau bữa ăn."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1544148103-0773bf10d330?auto=format&fit=crop&w=1200&q=80",
    },
    {
        "category": "KINH NGHIỆM",
        "title": "Một buổi tối trọn vẹn: từ đặt bàn đến lúc ra về",
        "summary": "Chọn đúng nhịp cho buổi tối — xác nhận bàn, gọi món theo nhịp và giữ chỗ đúng giờ — giúp trải nghiệm nhẹ nhàng hơn.",
        "content": (
            "Trước khi đi, xác nhận lại đơn đặt bàn và kiểm tra giờ mở cửa. Một tin nhắn ngắn với nhà hàng giúp "
            "bạn yên tâm về chỗ ngồi.\n\n"
            "Khi đến, hãy cho nhân viên biết mã đặt chỗ. Nếu muốn đổi bàn, hỏi trước khi gọi món để nhà hàng "
            "kịp sắp xếp.\n\n"
            "Gọi món theo nhịp: khai vị trước, món chính sau. Với nhóm đông, chia sẻ món giúp bữa ăn phong phú "
            "và tránh lãng phí.\n\n"
            "Kết thúc bữa ăn, để lại đánh giá về món ăn và phục vụ. Phản hồi của bạn giúp nhà hàng cải thiện "
            "và giúp thực khách khác chọn đúng nơi."
        ),
        "thumbnail_url": "https://images.unsplash.com/photo-1559339352-11d035aa65de?auto=format&fit=crop&w=1200&q=80",
    },
]


def clean_html(raw: str) -> tuple[str, str | None]:
    """Trả về (text sạch, URL ảnh đầu tiên trong description)."""

    soup = BeautifulSoup(raw or "", "html.parser")
    image = soup.find("img")
    thumbnail = image.get("src") if image and image.get("src") else None
    text = " ".join(soup.get_text(" ", strip=True).split())
    return text, thumbnail


def load_feed(url: str):
    """Tải và parse một feed RSS, trả về feedparser object."""

    try:
        response = httpx.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=20,
            follow_redirects=True,
        )
        response.raise_for_status()
        feed = feedparser.parse(response.content)
        if feed.entries:
            return feed
    except Exception as exc:  # noqa: BLE001
        print(f"  ! Không tải được {url} ({exc})")

    return feedparser.parse(url)


def fetch_article_content(url: str) -> str:
    """Lấy nội dung bài viết từ trang gốc (nếu truy cập được)."""

    try:
        response = httpx.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=15,
            follow_redirects=True,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        paragraphs = soup.select("article p, .fck_detail p, .content-detail p")
        text = "\n\n".join(
            " ".join(item.get_text(" ", strip=True).split())
            for item in paragraphs
            if len(item.get_text(strip=True)) > 40
        )
        return text[:6000]
    except Exception:  # noqa: BLE001
        return ""


def fetch_rss() -> list[dict[str, Any]]:
    """Đọc RSS VnExpress, lọc và trả về tối đa 6 bài ẩm thực."""

    feed = load_feed(RSS_URL)
    if not feed.entries:
        print("  ! Feed ẩm thực không còn XML, chuyển sang feed Du lịch và lọc bài ăn uống…")
        feed = load_feed(FALLBACK_RSS_URL)

    if not feed.entries:
        print("  ! RSS không trả về bài viết nào.")
        return []

    def is_food(entry) -> bool:
        haystack = f"{entry.get('title', '')} {entry.get('summary', '')}".lower()
        return any(keyword in haystack for keyword in FOOD_KEYWORDS)

    food_entries = [entry for entry in feed.entries if is_food(entry)]
    selected = food_entries[:6]
    if len(selected) < 6:
        # Bổ sung bài du lịch còn lại nếu feed không đủ 6 bài ẩm thực.
        selected += [entry for entry in feed.entries if entry not in selected][: 6 - len(selected)]

    articles: list[dict[str, Any]] = []
    for entry in selected:
        description = entry.get("summary") or entry.get("description") or ""
        summary, thumbnail = clean_html(description)
        if not summary:
            summary = entry.get("title", "")
        if not thumbnail:
            media = entry.get("media_content") or []
            if media and isinstance(media, list):
                thumbnail = media[0].get("url")

        published = entry.get("published_parsed") or entry.get("updated_parsed")
        created_at = (
            datetime(*published[:6]) if published else datetime.utcnow() - timedelta(hours=len(articles))
        )

        articles.append(
            {
                "category": "ẨM THỰC",
                "title": (entry.get("title") or "").strip(),
                "summary": summary,
                "content": fetch_article_content(entry.get("link", "")) or summary,
                "thumbnail_url": thumbnail,
                "source_url": entry.get("link"),
                "created_at": created_at,
            }
        )

    return articles


def insert_article(cursor: sqlite3.Cursor, article: dict[str, Any]) -> bool:
    exists = cursor.execute(
        "SELECT 1 FROM articles WHERE title = ? OR (source_url IS NOT NULL AND source_url = ?)",
        (article["title"], article.get("source_url")),
    ).fetchone()
    if exists:
        return False

    cursor.execute(
        """
        INSERT INTO articles
            (category, title, summary, content, thumbnail_url, source_url, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            article["category"],
            article["title"],
            article["summary"],
            article["content"],
            article.get("thumbnail_url"),
            article.get("source_url"),
            article["created_at"].isoformat(sep=" "),
        ),
    )
    return True


def main() -> None:
    connection = sqlite3.connect(DB_PATH)
    cursor = connection.cursor()

    print("Đọc RSS VnExpress ẩm thực…")
    rss_articles = fetch_rss()
    print(f"  • {len(rss_articles)} bài từ RSS")

    inserted = 0
    for article in rss_articles:
        if insert_article(cursor, article):
            inserted += 1

    for index, sample in enumerate(SAMPLE_ARTICLES):
        article = {
            **sample,
            "source_url": None,
            "created_at": datetime.utcnow() - timedelta(hours=index + 1),
        }
        if insert_article(cursor, article):
            inserted += 1

    connection.commit()

    total = cursor.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_category = cursor.execute(
        "SELECT category, COUNT(*) FROM articles GROUP BY category"
    ).fetchall()
    connection.close()

    print(f"Đã thêm {inserted} bài mới. Tổng cộng {total} bài: {by_category}")


if __name__ == "__main__":
    main()
