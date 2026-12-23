"""
menu_voucher_service.py

Nghiệp vụ cho:
- #1 Sơ đồ bàn SVG trực quan theo chi nhánh và khung giờ.
- #2 Tạo file lịch hẹn chuẩn iCalendar (.ics) kèm mã check-in QR.
- #3 Thực đơn đặt trước (Pre-order Menu) theo phong cách ẩm thực & tính VietQR đặt cọc.
- #9 Bộ kiểm tra mã ưu đãi (Voucher Engine) và hạng thành viên (Loyalty Tiers).
"""

from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from backend import models


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "")
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    return t.replace("đ", "d").replace("Đ", "D").lower()


# =========================================================
# #1 SƠ ĐỒ BÀN SVG TRỰC QUAN
# =========================================================

_FLOOR_LAYOUT_SLOTS: list[dict[str, Any]] = [
    # Hàng 1: Cạnh cửa sổ (5 bàn)
    {"table_number": 1, "label": "Bàn 01", "zone": "Cạnh cửa sổ", "seats": 2, "x": 90, "y": 86, "shape": "round"},
    {"table_number": 2, "label": "Bàn 02", "zone": "Cạnh cửa sổ", "seats": 2, "x": 220, "y": 86, "shape": "round"},
    {"table_number": 3, "label": "Bàn 03", "zone": "Cạnh cửa sổ", "seats": 4, "x": 360, "y": 86, "shape": "rect"},
    {"table_number": 4, "label": "Bàn 04", "zone": "Cạnh cửa sổ", "seats": 4, "x": 500, "y": 86, "shape": "rect"},
    {"table_number": 5, "label": "Bàn 05", "zone": "Cạnh cửa sổ", "seats": 2, "x": 638, "y": 86, "shape": "round"},
    # Hàng 2 & 3: Sảnh chính (6 bàn)
    {"table_number": 6, "label": "Bàn 06", "zone": "Sảnh chính", "seats": 4, "x": 118, "y": 200, "shape": "rect"},
    {"table_number": 7, "label": "Bàn 07", "zone": "Sảnh chính", "seats": 4, "x": 284, "y": 200, "shape": "rect"},
    {"table_number": 8, "label": "Bàn 08", "zone": "Sảnh chính", "seats": 6, "x": 450, "y": 200, "shape": "rect"},
    {"table_number": 9, "label": "Bàn 09", "zone": "Sảnh chính", "seats": 4, "x": 118, "y": 286, "shape": "rect"},
    {"table_number": 10, "label": "Bàn 10", "zone": "Sảnh chính", "seats": 6, "x": 284, "y": 286, "shape": "rect"},
    {"table_number": 11, "label": "Bàn 11", "zone": "Sảnh chính", "seats": 8, "x": 450, "y": 286, "shape": "rect"},
    # Khu VIP & Ban công (5 bàn)
    {"table_number": 12, "label": "VIP 12", "zone": "Phòng VIP / Ban công", "seats": 6, "x": 638, "y": 200, "shape": "vip"},
    {"table_number": 13, "label": "VIP 13", "zone": "Phòng VIP / Ban công", "seats": 8, "x": 638, "y": 286, "shape": "vip"},
    {"table_number": 14, "label": "VIP 14", "zone": "Phòng VIP / Ban công", "seats": 10, "x": 168, "y": 414, "shape": "vip"},
    {"table_number": 15, "label": "Ban công 15", "zone": "Phòng VIP / Ban công", "seats": 6, "x": 380, "y": 414, "shape": "vip"},
    {"table_number": 16, "label": "Tiệc 16", "zone": "Phòng VIP / Ban công", "seats": 12, "x": 592, "y": 414, "shape": "vip"},
]


def build_branch_floor_plan(
    db: Session,
    branch: models.Branch,
    reservation_time: datetime | None = None,
) -> dict[str, Any]:
    """Sinh dữ liệu sơ đồ bàn SVG theo trạng thái thực tế của chi nhánh."""
    total_tables = int(branch.total_tables or 12)
    available_tables = int(branch.available_tables or 0)
    visible_count = min(max(total_tables, 6), len(_FLOOR_LAYOUT_SLOTS))

    q = db.query(models.Reservation).filter(
        models.Reservation.branch_id == branch.id,
        models.Reservation.status.in_(
            [models.ReservationStatus.PENDING, models.ReservationStatus.CONFIRMED]
        ),
        models.Reservation.table_number.isnot(None),
    )

    if reservation_time is not None:
        target = (
            reservation_time.astimezone(timezone.utc).replace(tzinfo=None)
            if reservation_time.tzinfo
            else reservation_time
        )
        q = q.filter(
            models.Reservation.reservation_time >= target - timedelta(hours=2),
            models.Reservation.reservation_time <= target + timedelta(hours=2),
        )
    else:
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        q = q.filter(models.Reservation.reservation_time >= now_naive - timedelta(hours=2))

    booked_rows = q.all()
    booked_numbers = {int(r.table_number) for r in booked_rows if r.table_number}

    slots = [dict(slot) for slot in _FLOOR_LAYOUT_SLOTS[:visible_count]]
    booked_set: set[int] = set()

    if available_tables <= 0:
        booked_set = {s["table_number"] for s in slots}
    else:
        for s in slots:
            if s["table_number"] in booked_numbers:
                booked_set.add(s["table_number"])

        if reservation_time is None:
            ratio_occupied = max(0, round((1 - (available_tables / max(total_tables, 1))) * visible_count))
            # Ưu tiên giữ trạng thái trống ít nhất min(available_tables, visible_count) bàn
            max_occupied = min(ratio_occupied, max(0, visible_count - min(available_tables, visible_count)))
            for s in reversed(slots):
                if len(booked_set) >= max_occupied:
                    break
                if s["table_number"] not in booked_set:
                    booked_set.add(s["table_number"])

    tables_out = []
    for s in slots:
        num = s["table_number"]
        tables_out.append(
            {
                **s,
                "status": "booked" if num in booked_set else "free",
            }
        )

    return {
        "branch_id": branch.id,
        "branch_name": branch.name,
        "total_tables": total_tables,
        "available_tables": available_tables,
        "canvas": {"width": 760, "height": 470},
        "zones": ["Cạnh cửa sổ", "Sảnh chính", "Phòng VIP / Ban công"],
        "tables": tables_out,
    }


# =========================================================
# #3 THỰC ĐƠN ĐẶT TRƯỚC & VIETQR ĐẶT CỌC
# =========================================================

CUISINE_MENUS: dict[str, list[dict[str, Any]]] = {
    "viet": [
        {"id": "v1", "name": "Set Đặc Sản Hà Thành (2 người)", "price": 245000, "category": "Combo"},
        {"id": "v2", "name": "Nem Cua Bể Hải Phòng Giòn Rụm", "price": 115000, "category": "Khai vị"},
        {"id": "v3", "name": "Gà Nướng Mật Ong Lá Chanh", "price": 220000, "category": "Món chính"},
        {"id": "v4", "name": "Gỏi Xoài Tôm Thịt Thanh Mát", "price": 95000, "category": "Khai vị"},
        {"id": "v5", "name": "Chè Sen Long Nhãn Phố Cổ", "price": 45000, "category": "Tráng miệng"},
        {"id": "v6", "name": "Trà Quất Mật Ong Bình 1L", "price": 65000, "category": "Đồ uống"},
    ],
    "hotpot": [
        {"id": "h1", "name": "Set Lẩu Tứ Xuyên 2 Ngăn & Bò Mỹ", "price": 429000, "category": "Lẩu & Nướng"},
        {"id": "h2", "name": "Ba Chỉ Bò Wagyu Cuộn Nấm", "price": 215000, "category": "Thịt nướng"},
        {"id": "h3", "name": "Đĩa Hải Sản Tổng Hợp Tươi Sống", "price": 285000, "category": "Hải sản"},
        {"id": "h4", "name": "Khoai Tây Nghiền Phô Mai Bỏ Lò", "price": 85000, "category": "Khai vị"},
        {"id": "h5", "name": "Panna Cotta Dâu Tây", "price": 55000, "category": "Tráng miệng"},
        {"id": "h6", "name": "Tháp Nước Ép Dưa Hấu Bạc Hà", "price": 110000, "category": "Đồ uống"},
    ],
    "sushi": [
        {"id": "s1", "name": "Thuyền Sashimi Cá Hồi & Cá Ngừ 18 Miếng", "price": 495000, "category": "Sashimi"},
        {"id": "s2", "name": "Set Sushi Tổng Hợp Tokyo 12 Viên", "price": 320000, "category": "Sushi"},
        {"id": "s3", "name": "Ramen Tonkotsu Xá Xíu Trứng Lòng Đào", "price": 165000, "category": "Mì Nhật"},
        {"id": "s4", "name": "Salad Rong Biển Trứng Tôm", "price": 98000, "category": "Khai vị"},
        {"id": "s5", "name": "Bánh Mochi Trà Xanh Matcha", "price": 60000, "category": "Tráng miệng"},
        {"id": "s6", "name": "Rượu Mơ Nhật Umeshu / Trà Xanh Nóng", "price": 140000, "category": "Đồ uống"},
    ],
    "western": [
        {"id": "w1", "name": "Pizza Burrata Parma Ham Thủ Công", "price": 295000, "category": "Pizza"},
        {"id": "w2", "name": "Mì Ý Cua Sốt Kem Cà Chua Đặc Biệt", "price": 245000, "category": "Pasta"},
        {"id": "w3", "name": "Bò Bít Tết Thăn Nội Úc Sốt Tiêu Đen (250g)", "price": 450000, "category": "Steak"},
        {"id": "w4", "name": "Salad Caesar Gà Nướng Phô Mai Parmesan", "price": 135000, "category": "Khai vị"},
        {"id": "w5", "name": "Tiramisu Cổ Điển Ý", "price": 85000, "category": "Tráng miệng"},
        {"id": "w6", "name": "Soda Đào Cam Sả / Vang Đỏ Ly", "price": 120000, "category": "Đồ uống"},
    ],
    "buffet": [
        {"id": "b1", "name": "Vé Buffet Hải Sản Cao Cấp (Người lớn)", "price": 450000, "category": "Buffet"},
        {"id": "b2", "name": "Nâng Cấp Quầy Tôm Hùm & Cua Cà Mau", "price": 220000, "category": "Nâng cấp"},
        {"id": "b3", "name": "Vé Buffet Trẻ Em (1m – 1m3)", "price": 225000, "category": "Buffet"},
        {"id": "b4", "name": "Gói Đồ Uống Free Flow Bia & Nước Ngọt", "price": 79000, "category": "Đồ uống"},
        {"id": "b5", "name": "Bánh Kem Sinh Nhật Mini Bàn Tiệc", "price": 180000, "category": "Tiệc"},
    ],
    "cafe": [
        {"id": "c1", "name": "Set Trà Chiều & Bánh Ngọt 2 Tầng", "price": 265000, "category": "Combo"},
        {"id": "c2", "name": "Cà Phê Cốt Dừa / Bạc Xỉu Hà Nội", "price": 59000, "category": "Cà phê"},
        {"id": "c3", "name": "Bánh Croissant Bơ Pháp Hạt Hạnh Nhân", "price": 68000, "category": "Bánh ngọt"},
        {"id": "c4", "name": "Trà Sen Vàng Kem Phô Mai", "price": 62000, "category": "Trà"},
        {"id": "c5", "name": "Kem Tươi Tràng Tiền / Gelato Ý", "price": 55000, "category": "Tráng miệng"},
    ],
    "fastfood": [
        {"id": "f1", "name": "Combo Gà Giòn Cay 4 Miếng + Khoai + Nước", "price": 199000, "category": "Combo"},
        {"id": "f2", "name": "Burger Bò Phô Mai 2 Tầng Nướng Lửa", "price": 115000, "category": "Burger"},
        {"id": "f3", "name": "Gà Rán Sốt Phô Mai Tuyết", "price": 129000, "category": "Món chính"},
        {"id": "f4", "name": "Khoai Tây Chiên Lắc Phô Mai Cỡ Lớn", "price": 52000, "category": "Ăn kèm"},
        {"id": "f5", "name": "Kem Sundae Socola", "price": 32000, "category": "Tráng miệng"},
    ],
    "chay": [
        {"id": "y1", "name": "Set Cơm Chay An Lạc (6 món)", "price": 260000, "category": "Combo"},
        {"id": "y2", "name": "Lẩu Nấm Trường Thọ Thiên Nhiên", "price": 340000, "category": "Món chính"},
        {"id": "y3", "name": "Cuốn Ngũ Sắc Sốt Bơ Đậu Phộng", "price": 85000, "category": "Khai vị"},
        {"id": "y4", "name": "Đậu Hũ Non Sốt Nấm Đông Cô", "price": 98000, "category": "Món chính"},
        {"id": "y5", "name": "Chè Dưỡng Nhan Đông Trùng", "price": 55000, "category": "Tráng miệng"},
    ],
}

_BRAND_SPECIALS: list[tuple[tuple[str, ...], list[dict[str, Any]]]] = [
    (
        ("pho thin", "pho bat dan", "pho"),
        [
            {"id": "sp_pho1", "name": "Phở Bò Tái Lăn Gia Truyền (Đặc biệt)", "price": 75000, "category": "Đặc sản"},
            {"id": "sp_pho2", "name": "Quẩy Nóng Giòn Đĩa Lớn", "price": 20000, "category": "Ăn kèm"},
            {"id": "sp_pho3", "name": "Trứng Chần Nước Béo & Hành Trần", "price": 18000, "category": "Ăn kèm"},
        ],
    ),
    (
        ("bun cha", "huong lien"),
        [
            {"id": "sp_bc1", "name": "Combo Bún Chả Obama + Nem Hải Sản + Bia", "price": 115000, "category": "Đặc sản"},
            {"id": "sp_bc2", "name": "Chả Miếng & Chả Băm Nướng Than Hoa (Thêm)", "price": 65000, "category": "Món thêm"},
        ],
    ),
    (
        ("cha ca", "la vong"),
        [
            {"id": "sp_cc1", "name": "Suất Chả Cá Lăng Nướng Thì Là Đặc Biệt", "price": 195000, "category": "Đặc sản"},
            {"id": "sp_cc2", "name": "Lòng Cá Lăng Xào Dọc Mùng", "price": 165000, "category": "Đặc sản"},
        ],
    ),
]


def detect_cuisine_id(name: str, address: str = "") -> str:
    haystack = _norm(f"{name} {address}")
    rules = [
        ("chay", ("chay", "truc lam", "vegan", "uu dam", "sadhu", "vi lai", "tinh thuc", "zen")),
        ("sushi", ("sushi", "hokkaido", "kichi", "ramen", "udon", "nhat", "izakaya", "sashimi", "omakase", "isushi", "wa japanese")),
        ("western", ("pizza", "4p", "maison sen", "ngon garden", "steak", "pasta", "bistro", "italian", "french", "wine", "le monde", "moo beef", "el gaucho")),
        ("buffet", ("buffet", "sen tay ho", "poseidon", "cuu van long", "bay seafood")),
        ("hotpot", ("lau", "haidilao", "manwah", "gogi", "sumo", "king bbq", "dookki", "bia hoi", "nuong", "bbq", "yakiniku", "hai san", "hotpot", "dimsum", "han quoc")),
        ("cafe", ("coffee", "ca phe", "highlands", "starbucks", "cong", "kem", "thuy ta", "cafe", "tra", "bakery", "banh ngot", "tea", "katinat", "phe la")),
        ("fastfood", ("kfc", "mcdonald", "burger", "jollibee", "lotteria", "popeyes", "texas chicken")),
    ]
    for cid, words in rules:
        if any(w in haystack for w in words):
            return cid
    return "viet"


def get_branch_menu(branch: models.Branch) -> dict[str, Any]:
    cid = detect_cuisine_id(branch.name, branch.address)
    base_items = [dict(item) for item in CUISINE_MENUS.get(cid, CUISINE_MENUS["viet"])]
    haystack = _norm(branch.name)
    specials: list[dict[str, Any]] = []
    for keywords, extra in _BRAND_SPECIALS:
        if any(kw in haystack for kw in keywords):
            specials.extend(dict(item) for item in extra)
    dishes = specials + base_items
    seen_names: set[str] = set()
    unique_dishes = []
    for d in dishes:
        if d["name"] not in seen_names:
            seen_names.add(d["name"])
            unique_dishes.append(d)
    return {
        "branch_id": branch.id,
        "branch_name": branch.name,
        "cuisine_id": cid,
        "dishes": unique_dishes[:8],
    }


def compute_preorder_totals(
    items: list[dict[str, Any]] | list[Any],
    guest_count: int,
) -> tuple[list[dict[str, Any]], int, int]:
    """Chuẩn hóa danh sách món đặt trước, trả về (clean_items, subtotal, deposit_amount)."""
    clean: list[dict[str, Any]] = []
    subtotal = 0
    for item in items or []:
        if hasattr(item, "model_dump"):
            d = item.model_dump()
        elif isinstance(item, dict):
            d = dict(item)
        else:
            continue
        name = str(d.get("name") or "").strip()
        if not name:
            continue
        qty = max(1, min(50, int(d.get("quantity") or 1)))
        price = max(0, int(d.get("price") or 0))
        subtotal += qty * price
        clean.append(
            {
                "id": d.get("id") or name.lower().replace(" ", "_")[:24],
                "name": name,
                "price": price,
                "quantity": qty,
                "category": d.get("category") or "Món chọn",
            }
        )

    deposit = 0
    if int(guest_count or 1) >= 8 or subtotal >= 1_000_000:
        deposit = max(200_000, round(subtotal * 0.2 / 1000) * 1000)
    return clean, subtotal, deposit


def build_vietqr_url(deposit_amount: int, memo: str) -> str | None:
    if deposit_amount <= 0:
        return None
    return (
        f"https://img.vietqr.io/image/MB-0988888888-compact2.png"
        f"?amount={int(deposit_amount)}&addInfo={quote(memo)}"
    )


# =========================================================
# #9 VOUCHER ENGINE & LOYALTY TIERS
# =========================================================

VOUCHERS: list[dict[str, Any]] = [
    {
        "code": "DINNER15",
        "title": "Ưu đãi 15% đặt bàn sớm",
        "description": "Áp dụng cho khung giờ nhận bàn trước 18:00 (tối đa 150.000đ, hoặc ưu đãi 45.000đ hóa đơn tại quán).",
        "badge": "Trước 18:00",
        "min_guests": 1,
        "before_hour": 18,
    },
    {
        "code": "DESSERT4",
        "title": "Tặng set tráng miệng",
        "description": "Miễn phí set tráng miệng trị giá 65.000đ cho nhóm từ 4 khách trở lên.",
        "badge": "Nhóm 4+",
        "min_guests": 4,
    },
    {
        "code": "HAPPYHOUR",
        "title": "Happy Hour 17–19h",
        "description": "Ưu đãi đồ uống 1+1 trị giá 80.000đ khi đặt bàn trong khung 17:00 – 19:00.",
        "badge": "17:00–19:00",
        "min_guests": 1,
        "window_hours": (17, 19),
    },
    {
        "code": "PARTYFREE",
        "title": "Miễn phí trang trí tiệc",
        "description": "Gói trang trí bàn tiệc / sinh nhật trị giá 120.000đ cho đoàn từ 6 khách.",
        "badge": "Nhóm 6+",
        "min_guests": 6,
    },
    {
        "code": "VIP100K",
        "title": "Đổi 100 điểm giảm 100.000đ",
        "description": "Sử dụng 100 điểm thành viên TableReserve để giảm trực tiếp 100.000đ.",
        "badge": "100 điểm",
        "min_guests": 1,
        "points_cost": 100,
    },
    {
        "code": "LUNCH20",
        "title": "Ưu đãi bữa trưa -20%",
        "description": "Giảm tới 60.000đ khi đặt bàn khung trưa 11:00 – 14:00.",
        "badge": "11:00–14:00",
        "min_guests": 1,
        "window_hours": (11, 14),
    },
    {
        "code": "HOTPOT60K",
        "title": "Lẩu & Nướng giảm 60K",
        "description": "Tặng ngay 60.000đ cho nhóm từ 3 khách dùng lẩu hoặc nướng.",
        "badge": "Nhóm 3+",
        "min_guests": 3,
    },
    {
        "code": "COUPLE99",
        "title": "Hẹn hò tặng Mocktail",
        "description": "Tặng cặp đồ uống chào mừng trị giá 75.000đ cho bàn từ 2 khách.",
        "badge": "Bàn 2+",
        "min_guests": 2,
    },
]

_VOUCHER_MAP = {v["code"]: v for v in VOUCHERS}


def validate_voucher(
    code: str | None,
    guest_count: int = 2,
    reservation_time: datetime | None = None,
    subtotal: int = 0,
    customer_points: int = 120,
) -> dict[str, Any]:
    normalized = (code or "").strip().upper()
    if not normalized:
        return {"valid": False, "code": "", "discount_amount": 0, "reason": "Vui lòng nhập mã ưu đãi."}

    v = _VOUCHER_MAP.get(normalized)
    if not v:
        return {"valid": False, "code": normalized, "discount_amount": 0, "reason": f"Mã ưu đãi '{normalized}' không tồn tại."}

    min_guests = int(v.get("min_guests") or 1)
    if int(guest_count or 1) < min_guests:
        return {
            "valid": False,
            "code": normalized,
            "discount_amount": 0,
            "reason": f"Mã {normalized} chỉ áp dụng cho nhóm từ {min_guests} khách trở lên.",
        }

    hour = reservation_time.hour if reservation_time is not None else None
    if "before_hour" in v:
        if hour is None:
            return {
                "valid": False,
                "code": normalized,
                "discount_amount": 0,
                "reason": f"Vui lòng chọn giờ nhận bàn trước {v['before_hour']}:00 để áp dụng {normalized}.",
            }
        if hour >= int(v["before_hour"]):
            return {
                "valid": False,
                "code": normalized,
                "discount_amount": 0,
                "reason": f"Mã {normalized} chỉ áp dụng cho khung giờ nhận bàn trước {v['before_hour']}:00.",
            }

    if "window_hours" in v:
        start_h, end_h = v["window_hours"]
        if hour is None:
            return {
                "valid": False,
                "code": normalized,
                "discount_amount": 0,
                "reason": f"Vui lòng chọn khung giờ {start_h}:00 – {end_h}:00 để áp dụng {normalized}.",
            }
        if not (start_h <= hour <= end_h):
            return {
                "valid": False,
                "code": normalized,
                "discount_amount": 0,
                "reason": f"Mã {normalized} chỉ áp dụng trong khung giờ Happy Hour {start_h}:00 – {end_h}:00.",
            }

    points_cost = int(v.get("points_cost") or 0)
    if points_cost > 0 and int(customer_points or 0) < points_cost:
        return {
            "valid": False,
            "code": normalized,
            "discount_amount": 0,
            "reason": f"Bạn cần ít nhất {points_cost} điểm thành viên (hiện có {customer_points} điểm) để dùng {normalized}.",
        }

    if normalized == "DINNER15":
        discount = min(150_000, max(45_000, round(subtotal * 0.15 / 1000) * 1000)) if subtotal > 0 else 45_000
    elif normalized == "DESSERT4":
        discount = 65_000
    elif normalized == "HAPPYHOUR":
        discount = 80_000
    elif normalized == "PARTYFREE":
        discount = 120_000
    elif normalized == "VIP100K":
        discount = 100_000
    elif normalized == "LUNCH20":
        discount = 60_000
    elif normalized == "HOTPOT60K":
        discount = 60_000
    elif normalized == "COUPLE99":
        discount = 75_000
    else:
        discount = 0

    return {
        "valid": True,
        "code": normalized,
        "title": v["title"],
        "discount_amount": int(discount),
        "points_cost": points_cost,
        "reason": f"Áp dụng thành công {normalized}: giảm/tặng trị giá {discount:,}đ.".replace(",", "."),
    }


def compute_loyalty_tier(points: int) -> dict[str, Any]:
    pts = max(0, int(points or 0))
    if pts >= 1000:
        return {
            "loyalty_points": pts,
            "tier": "Kim Cương",
            "tier_badge": "💎 Kim Cương",
            "next_tier": None,
            "next_tier_points": 1000,
            "points_to_next": 0,
            "progress_pct": 100,
        }
    if pts >= 500:
        return {
            "loyalty_points": pts,
            "tier": "Vàng",
            "tier_badge": "🥇 Hạng Vàng",
            "next_tier": "Kim Cương",
            "next_tier_points": 1000,
            "points_to_next": 1000 - pts,
            "progress_pct": round(((pts - 500) / 500) * 100),
        }
    if pts >= 200:
        return {
            "loyalty_points": pts,
            "tier": "Bạc",
            "tier_badge": "🥈 Hạng Bạc",
            "next_tier": "Vàng",
            "next_tier_points": 500,
            "points_to_next": 500 - pts,
            "progress_pct": round(((pts - 200) / 300) * 100),
        }
    return {
        "loyalty_points": pts,
        "tier": "Đồng",
        "tier_badge": "🥉 Thành viên Mới",
        "next_tier": "Bạc",
        "next_tier_points": 200,
        "points_to_next": 200 - pts,
        "progress_pct": round((pts / 200) * 100),
    }


# =========================================================
# #2 ICALENDAR (.ICS) GENERATOR
# =========================================================

def _ics_escape(val: str) -> str:
    return (
        (val or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def generate_reservation_ics(
    reservation: models.Reservation,
    branch: models.Branch,
) -> str:
    start_dt = reservation.reservation_time
    if start_dt.tzinfo is not None:
        start_dt = start_dt.astimezone(timezone(timedelta(hours=7))).replace(tzinfo=None)
    end_dt = start_dt + timedelta(hours=2)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    checkin_code = models.ensure_checkin_code(reservation.id, reservation.checkin_code)
    table_text = f"Bàn số {reservation.table_number}" if reservation.table_number else "Sắp xếp khi đến"
    area_text = f" ({reservation.seating_area})" if reservation.seating_area else ""
    dishes = reservation.pre_ordered_dishes
    dishes_text = ", ".join(f"{d.get('name')} x{d.get('quantity', 1)}" for d in dishes) if dishes else "Gọi tại quán"

    desc = (
        f"Mã Check-in QR: {checkin_code}\\n"
        f"Số khách: {reservation.guest_count} khách\\n"
        f"Vị trí bàn: {table_text}{area_text}\\n"
        f"Món đặt trước: {dishes_text}\\n"
        f"Chi nhánh: {branch.address}"
    )

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TableReserve//RestaurantBooking//VI",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:tablereserve-{reservation.id}@tablereserve.vn",
        f"DTSTAMP:{stamp}",
        f"DTSTART;TZID=Asia/Ho_Chi_Minh:{start_dt.strftime('%Y%m%dT%H%M%S')}",
        f"DTEND;TZID=Asia/Ho_Chi_Minh:{end_dt.strftime('%Y%m%dT%H%M%S')}",
        f"SUMMARY:{_ics_escape(f'Đặt bàn tại {branch.name} ({checkin_code})')}",
        f"LOCATION:{_ics_escape(branch.address)}",
        f"DESCRIPTION:{desc}",
        "STATUS:CONFIRMED",
        "BEGIN:VALARM",
        "TRIGGER:-PT60M",
        "ACTION:DISPLAY",
        "DESCRIPTION:Nhắc hẹn dùng bữa tại TableReserve sau 1 giờ nữa",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"
