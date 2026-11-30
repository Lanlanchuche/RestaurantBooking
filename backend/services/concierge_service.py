"""
concierge_service.py

#5 Trợ lý tìm quán bằng ngôn ngữ tự nhiên (Smart Concierge):
- Bóc tách món ăn / loại ẩm thực, số khách, bán kính km hoặc số phút di chuyển,
  mức điểm đánh giá tối thiểu, khung giờ và địa danh nổi bật ở Hà Nội.
- Chạy Dijkstra từ tọa độ neo thực tế qua dijkstra_service để xếp hạng chi nhánh
  còn bàn phù hợp nhất.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlalchemy.orm import Session

from backend import models
from backend.routers.customer_router import _attach_branch_online_media, _attach_branch_review_stats
from backend.services import dijkstra_service
from backend.services.menu_voucher_service import detect_cuisine_id

HANOI_LANDMARKS: list[tuple[tuple[str, ...], float, float, str]] = [
    (("bach khoa", "dai co viet", "le thanh nghi", "ta quang buu"), 21.0048, 105.8432, "Đại học Bách Khoa Hà Nội"),
    (("ho guom", "hoan kiem", "bo ho", "pho co", "hang bai", "trang tien"), 21.0285, 105.8542, "Hồ Hoàn Kiếm"),
    (("nha hat lon",), 21.0242, 105.8576, "Nhà hát Lớn Hà Nội"),
    (("ho tay", "tay ho", "lac long quan", "quang an", "trich sai", "truc bach"), 21.0585, 105.8226, "Hồ Tây"),
    (("cau giay", "xuan thuy", "tran thai tong", "dich vong", "nghia tan"), 21.0362, 105.7906, "Cầu Giấy"),
    (("my dinh", "nam tu liem", "keangnam", "the manor"), 21.0283, 105.7640, "Mỹ Đình"),
    (("bac tu liem", "co nhue", "pham van dong", "hoang quoc viet"), 21.0640, 105.7740, "Bắc Từ Liêm"),
    (("dong da", "pham ngoc thach", "thai ha", "chua boc", "o cho dua", "xa dan"), 21.0124, 105.8278, "Đống Đa"),
    (("chua lang", "nguyen chi thanh", "huynh thuc khang"), 21.0226, 105.8058, "Chùa Láng / Láng Hạ"),
    (("ba dinh", "lang bac", "lieu giai", "doi can", "kim ma", "giang vo", "lotte"), 21.0338, 105.8143, "Ba Đình / Lotte Liễu Giai"),
    (("hai ba trung", "lo duc", "ba trieu", "vincom ba trieu", "pho hue", "bach mai"), 21.0114, 105.8509, "Hai Bà Trưng"),
    (("times city", "minh khai", "vinh tuy"), 20.9949, 105.8682, "Times City"),
    (("royal city", "thanh xuan", "nguyen trai", "le van luong", "nguy nhu kon tum"), 21.0029, 105.8147, "Thanh Xuân / Royal City"),
    (("trung hoa", "nhan chinh", "tran duy hung", "hoang dao thuy"), 21.0085, 105.8004, "Trung Hòa Nhân Chính"),
    (("ha dong", "mo lao", "van quan", "nguyen khuyen ha dong"), 20.9718, 105.7794, "Hà Đông"),
    (("long bien", "aeon long bien", "nguyen van cu", "ngoc lam"), 21.0419, 105.8878, "Long Biên"),
    (("hoang mai", "giai phong", "linh dam", "tan mai"), 20.9752, 105.8407, "Hoàng Mai"),
]

_CUISINE_LABELS = {
    "all": "Tất cả món",
    "viet": "Món Việt",
    "hotpot": "Lẩu & nướng",
    "sushi": "Sushi & Nhật",
    "western": "Pizza & Âu",
    "buffet": "Buffet",
    "cafe": "Cà phê & tráng miệng",
    "fastfood": "Gà rán & Burger",
    "chay": "Món chay",
}

_CUISINE_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("hotpot", ("lau", "nuong", "bbq", "hai san", "yakiniku", "dimsum", "han quoc", "haidilao", "manwah", "gogi")),
    ("sushi", ("sushi", "sashimi", "ramen", "udon", "nhat", "omakase", "izakaya", "kichi")),
    ("western", ("pizza", "steak", "bit tet", "pasta", "mi y", "au", "phap", "bistro", "4p", "wine")),
    ("buffet", ("buffet", "sen tay ho", "poseidon", "cuu van long")),
    ("chay", ("chay", "vegan", "uu dam", "sadhu", "truc lam")),
    ("cafe", ("cafe", "ca phe", "coffee", "tra", "banh ngot", "kem", "trang mieng", "starbucks", "highlands")),
    ("fastfood", ("ga ran", "burger", "kfc", "mcdonald", "jollibee", "lotteria")),
    ("viet", ("pho", "bun cha", "bun bo", "bun oc", "cha ca", "com", "banh cuon", "banh mi", "xoi", "mon viet", "nhau", "bia hoi")),
]


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "")
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    return t.replace("đ", "d").replace("Đ", "D").lower()


def parse_concierge_query(
    query: str,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> dict[str, Any]:
    norm_q = _norm(query)

    # 1. Cuisine & specific dish tokens
    cuisine_id = "all"
    matched_terms: list[str] = []
    for cid, words in _CUISINE_ALIASES:
        hits = [w for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", norm_q)]
        if hits:
            cuisine_id = cid
            matched_terms.extend(hits)
            break

    # 2. Guests
    guest_count = None
    m_guest = re.search(r"(\d{1,2})\s*(?:nguoi|khach|pax|ban)\b", norm_q)
    if m_guest:
        guest_count = int(m_guest.group(1))
    elif any(k in norm_q for k in ("hen ho", "cap doi", "2 nguoi", "ban doi")):
        guest_count = 2
    elif any(k in norm_q for k in ("gia dinh", "nhom ban")):
        guest_count = 4
    elif any(k in norm_q for k in ("lien hoan", "cong ty", "dong nguoi")):
        guest_count = 8

    # 3. Distance km / drive minutes
    max_km = None
    m_km = re.search(r"(?:duoi|cach|trong vong|ban kinh|khong qua|<|<=)?\s*(\d+(?:[.,]\d+)?)\s*km\b", norm_q)
    if m_km:
        max_km = float(m_km.group(1).replace(",", "."))

    max_minutes = None
    m_min = re.search(r"(?:duoi|trong vong|khong qua|<|<=)?\s*(\d{1,2})\s*(?:phut|p\b)", norm_q)
    if m_min and not re.search(r"\b\d{1,2}h\d{1,2}\b", norm_q):
        max_minutes = int(m_min.group(1))

    # 4. Rating
    min_rating = None
    m_rate = re.search(r"(?:tren|tu|>=|>)?\s*(\d(?:[.,]\d)?)\s*(?:sao|\*)", norm_q)
    if m_rate:
        min_rating = float(m_rate.group(1).replace(",", "."))
    elif any(k in norm_q for k in ("ngon nhat", "danh gia cao", "chat luong cao", "noi tieng")):
        min_rating = 4.2

    # 5. Time hint
    time_hint = None
    m_time = re.search(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})?\b", norm_q)
    if m_time:
        hh = int(m_time.group(1))
        mm = int(m_time.group(2) or 0)
        if 6 <= hh <= 23 and 0 <= mm <= 59:
            time_hint = f"{hh:02d}:{mm:02d}"

    # 6. Landmark / origin anchor
    anchor_lat = float(user_lat) if user_lat is not None else 21.0285
    anchor_lng = float(user_lng) if user_lng is not None else 105.8542
    anchor_label = "vị trí hiện tại của bạn" if user_lat is not None and user_lng is not None else "trung tâm Hoàn Kiếm"
    anchor_from_text = False

    for aliases, lat, lng, label in HANOI_LANDMARKS:
        if any(a in norm_q for a in aliases):
            anchor_lat, anchor_lng, anchor_label = lat, lng, label
            anchor_from_text = True
            break

    only_available = any(k in norm_q for k in ("con ban", "con cho", "dat ngay", "trong")) or True

    return {
        "cuisine_id": cuisine_id,
        "cuisine_label": _CUISINE_LABELS.get(cuisine_id, "Tất cả món"),
        "matched_terms": matched_terms,
        "guest_count": guest_count,
        "max_km": max_km,
        "max_minutes": max_minutes,
        "min_rating": min_rating,
        "time_hint": time_hint,
        "only_available": only_available,
        "anchor": {
            "lat": anchor_lat,
            "lng": anchor_lng,
            "label": anchor_label,
            "from_query": anchor_from_text,
        },
    }


async def search_concierge(
    db: Session,
    query: str,
    user_lat: float | None = None,
    user_lng: float | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    parsed = parse_concierge_query(query, user_lat=user_lat, user_lng=user_lng)
    anchor = parsed["anchor"]

    branches = (
        db.query(models.Branch)
        .filter(models.Branch.is_active.is_(True))
        .order_by(models.Branch.id)
        .all()
    )
    _attach_branch_review_stats(db, branches)
    _attach_branch_online_media(db, branches)

    nearby = await dijkstra_service.find_nearest_branches(
        customer_lat=float(anchor["lat"]),
        customer_lon=float(anchor["lng"]),
        branches=branches,
        limit=max(1, min(len(branches), 1500)),
    )

    def _matches(item: dict[str, Any], strict: bool = True) -> tuple[bool, float]:
        b: models.Branch = item["branch"]
        dist_km = float(item["distance_m"]) / 1000.0
        eta_min = max(1, round(dist_km / 30.0 * 60))
        b_cuisine = detect_cuisine_id(b.name, b.address)
        b_norm = _norm(f"{b.name} {b.address}")
        rating = float(b.average_rating) if b.average_rating is not None else 4.0
        avail = int(b.available_tables or 0)

        if strict and avail <= 0:
            return False, -1.0

        if parsed["cuisine_id"] != "all":
            term_hit = any(t in b_norm for t in parsed["matched_terms"])
            if strict and not term_hit and b_cuisine != parsed["cuisine_id"]:
                return False, -1.0

        if strict and parsed["max_km"] is not None and dist_km > float(parsed["max_km"]):
            return False, -1.0

        if strict and parsed["max_minutes"] is not None and eta_min > int(parsed["max_minutes"]):
            return False, -1.0

        if strict and parsed["min_rating"] is not None and rating < float(parsed["min_rating"]):
            return False, -1.0

        score = 100.0 - dist_km * 4.5 + rating * 6.0
        if any(t in b_norm for t in parsed["matched_terms"]):
            score += 25.0
        elif b_cuisine == parsed["cuisine_id"]:
            score += 14.0
        if avail > 0:
            score += min(10.0, avail * 0.5)
        if parsed["max_km"] is not None and dist_km <= float(parsed["max_km"]):
            score += 10.0
        return True, score

    candidates: list[tuple[float, dict[str, Any]]] = []
    for item in nearby:
        ok, score = _matches(item, strict=True)
        if ok:
            candidates.append((score, item))

    relaxed = False
    if not candidates:
        relaxed = True
        for item in nearby:
            _, score = _matches(item, strict=False)
            candidates.append((score, item))

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    top_items = [pair[1] for pair in candidates[:limit]]

    results = []
    for item in top_items:
        b = item["branch"]
        dist_km = round(float(item["distance_m"]) / 1000.0, 2)
        eta_min = max(1, round(dist_km / 30.0 * 60))
        results.append(
            {
                "id": b.id,
                "restaurant_id": b.restaurant_id,
                "name": b.name,
                "address": b.address,
                "latitude": float(b.latitude),
                "longitude": float(b.longitude),
                "phone": b.phone,
                "total_tables": b.total_tables,
                "available_tables": b.available_tables,
                "image_url": getattr(b, "image_url", None),
                "fallback_image_url": getattr(b, "fallback_image_url", None),
                "photos": getattr(b, "photos", []),
                "average_rating": getattr(b, "average_rating", None),
                "reviews_count": getattr(b, "reviews_count", 0),
                "distance_km": dist_km,
                "estimated_time_minutes": eta_min,
                "cuisine_id": detect_cuisine_id(b.name, b.address),
            }
        )

    parts = [f"Tìm thấy **{len(results)} quán**"]
    if parsed["cuisine_id"] != "all":
        parts.append(f"phong cách **{parsed['cuisine_label']}**")
    parts.append(f"tính lộ trình đường bộ từ **{anchor['label']}**")
    if parsed["max_km"] is not None:
        parts.append(f"trong bán kính ≤ **{parsed['max_km']} km**")
    if parsed["max_minutes"] is not None:
        parts.append(f"đi xe ≤ **{parsed['max_minutes']} phút**")
    if parsed["min_rating"] is not None:
        parts.append(f"đánh giá ≥ **{parsed['min_rating']}★**")
    if parsed["guest_count"]:
        parts.append(f"cho **{parsed['guest_count']} khách**")
    if parsed["time_hint"]:
        parts.append(f"khung giờ **{parsed['time_hint']}**")
    reply = " · ".join(parts) + "."
    if relaxed and results:
        reply += " (Đã mở rộng nhẹ bán kính để chọn những quán phù hợp gần nhất)."

    return {
        "reply": reply,
        "parsed_filters": parsed,
        "anchor": anchor,
        "relaxed": relaxed,
        "results": results,
    }
