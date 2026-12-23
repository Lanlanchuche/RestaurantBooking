/**
 * home.js — Trang chủ khách hàng.
 * - Danh sách nhà hàng dạng thẻ: ảnh, tên, điểm đánh giá, khuyến mãi.
 * - Bộ lọc theo loại món, tìm kiếm, phân trang.
 * - Mở chi tiết ngay dưới danh sách: ảnh Mapillary + đánh giá Foody.
 * - Chỉ đường bằng thuật toán Dijkstra nội bộ (không dùng Google Maps).
 * - Gợi ý cá nhân hoá dựa trên lịch sử đặt bàn (thuật toán tính điểm).
 * - FAQ (accordion sẵn trong HTML) + tin tức mở bằng modal.
 */

const HOME_PAGE_SIZE = 12;

const HOME_FALLBACK_IMG =
    "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80";

const HOME_CUISINES = [
    { id: "all", label: "Tất cả", words: [] },
    {
        id: "viet",
        label: "Món Việt",
        words: ["pho", "bun", "cha ca", "quan an ngon", "banh cuon", "xoi", "com", "mien", "nem", "oc", "vit", "banh mi", "ga ta", "la vong", "gia truyen", "mon viet"],
    },
    {
        id: "hotpot",
        label: "Lẩu & nướng",
        words: ["lau", "haidilao", "manwah", "gogi", "sumo", "king bbq", "dookki", "bia hoi", "nuong", "bbq", "yakiniku", "hai san", "hotpot", "dimsum", "han quoc", "trung hoa"],
    },
    {
        id: "sushi",
        label: "Sushi & Nhật",
        words: ["sushi", "hokkaido", "kichi", "ramen", "udon", "nhat", "izakaya", "sashimi", "omakase", "isushi", "wa japanese"],
    },
    {
        id: "western",
        label: "Pizza & Âu",
        words: ["pizza", "4p", "maison sen", "ngon garden", "steak", "pasta", "bistro", "au", "italian", "french", "wine", "le monde", "moo beef", "el gaucho"],
    },
    {
        id: "buffet",
        label: "Buffet",
        words: ["buffet", "sen tay ho", "poseidon", "cuu van long", "bay seafood"],
    },
    {
        id: "cafe",
        label: "Cà phê & tráng miệng",
        words: ["coffee", "ca phe", "highlands", "starbucks", "cong", "kem", "thuy ta", "cafe", "tra", "bakery", "che", "banh ngot", "tea", "katinat", "phe la"],
    },
    {
        id: "fastfood",
        label: "Gà rán & Burger",
        words: ["kfc", "mcdonald", "burger", "jollibee", "lotteria", "popeyes", "texas chicken"],
    },
    {
        id: "chay",
        label: "Món chay",
        words: ["chay", "truc lam", "vegan", "uu dam", "sadhu", "vi lai", "tinh thuc", "zen"],
    },
];

const HOME_PHOTOS = {
    viet: [
        "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1503764654157-72d979d9af2f?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1582878826629-29b7ad1cdc43?auto=format&fit=crop&w=900&q=80",
    ],
    hotpot: [
        "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1558030006-450675393462?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1563245372-f21724e3856d?auto=format&fit=crop&w=900&q=80",
    ],
    sushi: [
        "https://images.unsplash.com/photo-1579871494447-9811cf80d66c?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1553621042-f6e147245754?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1611143669185-af224c5e3252?auto=format&fit=crop&w=900&q=80",
    ],
    western: [
        "https://images.unsplash.com/photo-1565299624946-b28f40a0ae38?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1579684947550-22e945225d9a?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1551183053-bf91a1d81141?auto=format&fit=crop&w=900&q=80",
    ],
    buffet: [
        "https://images.unsplash.com/photo-1555244162-803834f70033?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1512058564366-18510be2db19?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
    ],
    cafe: [
        "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1509042239860-f550ce710b93?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1445116572660-236099ec97a0?auto=format&fit=crop&w=900&q=80",
    ],
    fastfood: [
        "https://images.unsplash.com/photo-1550547660-d9450f859349?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1571091718767-18b5b1457add?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=900&q=80",
    ],
    chay: [
        "https://images.unsplash.com/photo-1512621776951-a57141f2eefd?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1540189549336-e6e99c3679fe?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=80",
    ],
    other: [
        "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
        "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
    ],
};

const HOME_PROMOS = [
    "Giảm 15% món chính",
    "Tặng tráng miệng",
    "Happy Hour 1+1",
    "Giảm 10% nhóm 4+",
    "Miễn phí giữ bàn tiệc",
];

const HOME_NEWS = [
    {
        id: "pho",
        tag: "Ẩm thực",
        title: "5 quán phở gia truyền đáng thử một lần trong đời",
        excerpt: "Nước dùng trong, bánh phở mềm và thịt bò tái hồng — đó là lý do những quán này luôn kín bàn.",
        image: "https://images.unsplash.com/photo-1555126634-323283e090fa?auto=format&fit=crop&w=900&q=80",
        body: [
            "Hà Nội có hàng trăm quán phở, nhưng chỉ vài nơi giữ được hương vị gia truyền qua nhiều thế hệ. Điểm chung của họ là nồi nước dùng ninh xương bò suốt đêm, hớt bọt kỹ để nước trong veo mà vẫn đậm đà.",
            "Khi đặt bàn trước, bạn sẽ không phải xếp hàng vào giờ cao điểm 7–8h sáng. Nhiều quán đối tác của chúng tôi còn giữ bàn cạnh cửa sổ cho khách đặt trực tuyến.",
            "Mẹo nhỏ: gọi thêm một đĩa quẩy nóng và chút giấm ớt để cân bằng vị béo của nước dùng.",
        ],
    },
    {
        id: "date",
        tag: "Bí quyết",
        title: "Chọn bàn cho buổi hẹn đầu tiên: 4 điều nên lưu ý",
        excerpt: "Ánh sáng ấm, khoảng cách bàn hợp lý và một góc yên tĩnh sẽ giúp cuộc trò chuyện dễ chịu hơn.",
        image: "https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=900&q=80",
        body: [
            "Bàn góc hoặc bàn cạnh cửa sổ thường là lựa chọn an toàn cho buổi hẹn đầu tiên: vừa riêng tư, vừa có view đẹp để bắt chuyện.",
            "Tránh bàn sát lối đi chính hoặc gần quầy bar vào giờ cao điểm vì tiếng ồn có thể khiến cuộc trò chuyện bị ngắt quãng.",
            "Đừng quên ghi chú yêu cầu đặc biệt khi đặt bàn — nhà hàng sẽ chuẩn bị bàn theo đúng mong muốn của bạn.",
        ],
    },
    {
        id: "weekend",
        tag: "Kinh nghiệm",
        title: "Ăn tối cuối tuần: vì sao nên đặt bàn từ thứ Năm?",
        excerpt: "Các khung giờ 19:00–20:00 thứ Sáu, thứ Bảy thường kín chỗ nhất. Đặt sớm giúp bạn giữ được bàn đẹp.",
        image: "https://images.unsplash.com/photo-1552566626-52f8b828add9?auto=format&fit=crop&w=900&q=80",
        body: [
            "Cuối tuần là thời điểm các nhà hàng đông nhất. Những bàn view đẹp, phòng riêng hoặc bàn cho nhóm đông thường được giữ trước từ 2–3 ngày.",
            "Nếu chỉ có thể đặt sát giờ, hãy chọn khung 17:30 hoặc sau 20:30 — lượng khách đã giảm và bạn dễ được xếp bàn hơn.",
            "Hệ thống của chúng tôi cập nhật số bàn trống theo thời gian thực, nên bạn có thể kiểm tra lại ngay trước khi đi.",
        ],
    },
];

const homeState = {
    branches: [],
    filtered: [],
    page: 1,
    cuisine: "all",
    query: "",
    selectedId: null,
    history: [],
    reviewFilter: null,
    detailReviews: null,
    restaurantImages: {},
    articles: [],
};
window.homeState = homeState;

/* ------------------------------ Tiện ích ------------------------------ */

function homeEscape(value) {
    return String(value == null ? "" : value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function homeNormalize(value) {
    return String(value || "")
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/đ/g, "d")
        .replace(/Đ/g, "D")
        .toLowerCase();
}

function homeHash(value) {
    let hash = 2166136261;
    const text = String(value || "");
    for (let i = 0; i < text.length; i += 1) {
        hash ^= text.charCodeAt(i);
        hash = Math.imul(hash, 16777619);
    }
    return hash >>> 0;
}

function homeCuisineOf(branch) {
    const haystack = homeNormalize(`${branch.name} ${branch.address}`);
    for (const cuisine of HOME_CUISINES) {
        if (cuisine.id === "all") continue;
        if (cuisine.words.some((word) => haystack.includes(word))) return cuisine;
    }
    return { id: "other", label: "Nhà hàng", words: [] };
}

function homeRating(branch) {
    if (branch && Number(branch.reviews_count) > 0 && branch.average_rating != null) {
        return Number(branch.average_rating).toFixed(1);
    }
    return null;
}

function homeReviewCount(branch) {
    return Number(branch && branch.reviews_count) || 0;
}

function homePromo(branch) {
    const hash = homeHash(`${branch.name}-promo`);
    if (hash % 10 >= 7) return null;
    return HOME_PROMOS[hash % HOME_PROMOS.length];
}

function homePhotos(branch) {
    return HOME_PHOTOS[homeCuisineOf(branch).id] || HOME_PHOTOS.other;
}

function homePhoto(branch) {
    const photos = homePhotos(branch);
    return photos[homeHash(branch.name) % photos.length];
}

/** Ảnh thật theo từng chi nhánh/địa điểm + ảnh dự phòng riêng. */
function homeRestaurantImage(branch) {
    const branchPhotos = branch && Array.isArray(branch.photos) ? branch.photos.filter(Boolean) : [];
    if (branchPhotos.length || (branch && branch.image_url)) {
        return {
            src: branchPhotos[0] || branch.image_url,
            fallback: (branch && branch.fallback_image_url) || HOME_FALLBACK_IMG,
        };
    }
    const restaurantId = homeRestaurantId(branch);
    const info = restaurantId ? homeState.restaurantImages[restaurantId] : null;
    const real = info && ((info.photos && info.photos[0]) || info.image_url);
    return {
        src: real || (branch && branch.fallback_image_url) || homePhoto(branch),
        fallback: (branch && branch.fallback_image_url) || (info && info.fallback_image_url) || HOME_FALLBACK_IMG,
    };
}

function homeRestaurantGallery(branch) {
    const branchPhotos = branch && Array.isArray(branch.photos) ? branch.photos.filter(Boolean) : [];
    if (branchPhotos.length) {
        return {
            photos: branchPhotos.slice(0, 6),
            fallback: (branch && branch.fallback_image_url) || HOME_FALLBACK_IMG,
            real: true,
        };
    }
    const restaurantId = homeRestaurantId(branch);
    const info = restaurantId ? homeState.restaurantImages[restaurantId] : null;
    const photos = info && Array.isArray(info.photos) ? info.photos.filter(Boolean) : [];
    return {
        photos: photos.length ? photos.slice(0, 6) : homePhotos(branch),
        fallback: (branch && branch.fallback_image_url) || (info && info.fallback_image_url) || HOME_FALLBACK_IMG,
        real: photos.length > 0,
    };
}

function homeResolveImageSrc(src) {
    const value = String(src || "").trim();
    if (value.startsWith("/static/")) {
        const base = typeof API_BASE !== "undefined" ? API_BASE : "..";
        return `${base}${value}`;
    }
    return value;
}

function homeImgTag(src, fallback, alt, className) {
    const safeSrc = homeResolveImageSrc(src);
    const safeFallback = homeResolveImageSrc(fallback || HOME_FALLBACK_IMG).replace(/'/g, "%27");
    return `<img${className ? ` class="${className}"` : ""} src="${homeEscape(safeSrc)}"
        alt="${homeEscape(alt)}" loading="lazy" referrerpolicy="no-referrer"
        onerror="this.onerror=null;this.src='${safeFallback}'">`;
}

function homeFormatNumber(value) {
    return new Intl.NumberFormat("vi-VN").format(value);
}

function homeStars(rating) {
    const rounded = Math.round(Number(rating));
    return "★".repeat(Math.max(1, Math.min(5, rounded))) + "☆".repeat(Math.max(0, 5 - Math.max(1, Math.min(5, rounded))));
}

function homeAvatarInitials(name) {
    const parts = String(name || "K").trim().split(/\s+/);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function homeReviewsFor(branch) {
    const source = typeof reviewsData !== "undefined" && Array.isArray(reviewsData) ? reviewsData : [];
    if (!source.length) return [];
    const start = homeHash(branch.name) % source.length;
    const picked = [];
    for (let i = 0; i < 6; i += 1) {
        picked.push(source[(start + i * 7) % source.length]);
    }
    return picked;
}

/* ------------------------------ Render ------------------------------ */

function renderHomeUser() {
    const user = typeof getUser === "function" ? getUser() : null;
    const name = typeof displayName === "function" ? displayName(user) : "Khách";
    const nameEl = document.getElementById("home-user-name");
    const avatarEl = document.getElementById("home-avatar");
    if (nameEl) nameEl.textContent = name;
    if (avatarEl) avatarEl.textContent = homeAvatarInitials(name);
}

const HOME_CUISINE_ICONS = {
    all: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="7.5" stroke="currentColor" stroke-width="1.8"/><circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.5" opacity="0.65"/><path d="M3 7v5m0 0v5m18-10v10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`,
    viet: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path class="steam-wisp w1" d="M9 6c-.8-1.5.8-2.5 0-4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path class="steam-wisp w2" d="M14 5.5c-.8-1.5.8-2.5 0-4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M5 10l14-2.5M4.5 11.5h15c0 4.8-3.4 8-7.5 8s-7.5-3.2-7.5-8z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    hotpot: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path class="steam-wisp w1" d="M9 7c-.8-1.3.8-2.2 0-3.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path class="steam-wisp w2" d="M15 7c-.8-1.3.8-2.2 0-3.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M4 11h16c0 4.5-3.4 7.5-8 7.5S4 15.5 4 11z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M9 21h6M2.5 11H4m16 0h1.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`,
    sushi: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="4" y="10" width="16" height="8" rx="4" stroke="currentColor" stroke-width="1.8"/><path d="M5 10.5c2-3.5 12-3.5 14 0M10 10v8m4-8v8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`,
    western: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3L4 19a15 15 0 0 0 16 0L12 3z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="11" cy="12" r="1.3" fill="currentColor"/><circle cx="14.5" cy="15.5" r="1.3" fill="currentColor"/><path d="M5.5 16.5c4.2 1.8 8.8 1.8 13 0" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`,
    buffet: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="6" r="1.4" fill="currentColor"/><path d="M5 16c0-4.4 3.1-8 7-8s7 3.6 7 8H5z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M3 19h18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`,
    cafe: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path class="steam-wisp w1" d="M9 7c-.6-1.2.6-2 0-3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path class="steam-wisp w2" d="M13 6.5c-.6-1.2.6-2 0-3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M5 10h11v4.5A4.5 4.5 0 0 1 11.5 19h-2A4.5 4.5 0 0 1 5 14.5V10z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M16 11h1.5a2.5 2.5 0 0 1 0 5H16" stroke="currentColor" stroke-width="1.8"/></svg>`,
    fastfood: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 11c0-3.5 3.6-6 8-6s8 2.5 8 6H4z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M3 14h18M5 17h14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`,
    chay: `<svg class="chip-food-svg" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 19C5 10.5 11.5 5 19 5c0 7.5-5.5 14-14 14z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M5 19l9.5-9.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>`,
};

function renderHomeFilters() {
    const host = document.getElementById("home-filters");
    if (!host) return;
    host.innerHTML = HOME_CUISINES.map(
        (cuisine) => `
        <button type="button" class="chip-btn${cuisine.id === homeState.cuisine ? " active" : ""}"
            data-cuisine="${cuisine.id}" role="tab" aria-selected="${cuisine.id === homeState.cuisine}">
            ${HOME_CUISINE_ICONS[cuisine.id] || ""}
            <span>${homeEscape(cuisine.label)}</span>
        </button>`
    ).join("");
}

function homeCardTemplate(branch, index) {
    const promo = homePromo(branch);
    const rating = homeRating(branch);
    const reviews = homeReviewCount(branch);
    const cuisine = homeCuisineOf(branch);
    const image = homeRestaurantImage(branch);
    const available = Number(branch.available_tables) || 0;
    const tablesClass = available > 0 ? "table-left" : "table-left is-full";
    const tablesText = available > 0 ? `Còn ${available} bàn trống` : "Tạm hết bàn";
    const ratingBadgeText = rating ? rating : "Mới";
    const metaRatingHtml =
        reviews > 0 && rating
            ? `<span><strong>★ ${rating}</strong> (${homeFormatNumber(reviews)} đánh giá)</span>`
            : `<span>Chưa có đánh giá</span>`;
    const thumbExtraHtml =
        typeof window.trHomeCardThumbExtra === "function" ? window.trHomeCardThumbExtra(branch) : "";
    const driveBadgeHtml =
        typeof window.trHomeCardDriveBadge === "function" ? window.trHomeCardDriveBadge(branch) : "";
    const footCtaHtml =
        available > 0
            ? `<a class="restaurant-cta" href="book.html?branch=${branch.id}">Đặt bàn</a>`
            : `<button type="button" class="restaurant-cta is-waitlist" data-waitlist-branch="${branch.id}">🔔 Báo khi có bàn</button>`;

    return `
    <article class="restaurant-card" data-branch-id="${branch.id}" tabindex="0" role="button"
        aria-label="Xem chi tiết ${homeEscape(branch.name)}" style="--i:${index}">
        <div class="restaurant-thumb">
            ${homeImgTag(image.src, image.fallback, branch.name)}
            ${thumbExtraHtml}
            ${promo ? `<span class="promo-badge">🎁 ${homeEscape(promo)}</span>` : ""}
            <span class="rating-badge"><span class="gmaps-g">★</span> ${ratingBadgeText}</span>
        </div>
        <div class="restaurant-body">
            <h3 class="restaurant-name">${homeEscape(branch.name)}</h3>
            <div class="restaurant-meta">
                ${metaRatingHtml}
                <span aria-hidden="true">•</span>
                <span>${homeEscape(cuisine.label)}</span>
                ${driveBadgeHtml}
            </div>
            <p class="restaurant-address">📍 ${homeEscape(branch.address)}</p>
            <div class="restaurant-foot">
                <span class="${tablesClass}">${tablesText}</span>
                ${footCtaHtml}
            </div>
        </div>
    </article>`;
}

function renderHomeGrid() {
    const grid = document.getElementById("restaurant-grid");
    const empty = document.getElementById("grid-empty");
    if (!grid) return;

    const query = homeNormalize(homeState.query);
    homeState.filtered = homeState.branches.filter((branch) => {
        if (homeState.cuisine !== "all" && homeCuisineOf(branch).id !== homeState.cuisine) return false;
        if (typeof window.trHomeExtraFilter === "function" && !window.trHomeExtraFilter(branch)) return false;
        if (!query) return true;
        return homeNormalize(`${branch.name} ${branch.address}`).includes(query);
    });

    const totalPages = Math.max(1, Math.ceil(homeState.filtered.length / HOME_PAGE_SIZE));
    if (homeState.page > totalPages) homeState.page = totalPages;
    const start = (homeState.page - 1) * HOME_PAGE_SIZE;
    const pageItems = homeState.filtered.slice(start, start + HOME_PAGE_SIZE);

    grid.innerHTML = pageItems.map(homeCardTemplate).join("");
    if (empty) empty.hidden = pageItems.length > 0;
    renderHomePagination(totalPages);
    void hydrateVisibleCardPhotos(pageItems);
    window.dispatchEvent(new CustomEvent("tr:home-grid-rendered", { detail: pageItems }));
}
window.renderHomeGrid = renderHomeGrid;

function renderHomePagination(totalPages) {
    const host = document.getElementById("pagination");
    if (!host) return;
    if (totalPages <= 1) {
        host.innerHTML = "";
        return;
    }

    const pagesToShow = [];
    if (totalPages <= 7) {
        for (let p = 1; p <= totalPages; p += 1) pagesToShow.push(p);
    } else {
        const set = new Set([
            1,
            2,
            homeState.page - 1,
            homeState.page,
            homeState.page + 1,
            totalPages - 1,
            totalPages,
        ]);
        const sorted = Array.from(set)
            .filter((p) => p >= 1 && p <= totalPages)
            .sort((a, b) => a - b);
        for (let i = 0; i < sorted.length; i += 1) {
            if (i > 0 && sorted[i] - sorted[i - 1] > 1) {
                pagesToShow.push("...");
            }
            pagesToShow.push(sorted[i]);
        }
    }

    const buttons = [];
    buttons.push(
        `<button type="button" class="page-btn" data-page="${homeState.page - 1}" ${
            homeState.page === 1 ? "disabled" : ""
        } aria-label="Trang trước">‹</button>`
    );
    pagesToShow.forEach((item) => {
        if (item === "...") {
            buttons.push(`<span class="page-ellipsis" aria-hidden="true">…</span>`);
        } else {
            buttons.push(
                `<button type="button" class="page-btn${item === homeState.page ? " active" : ""}" data-page="${item}"
                    aria-current="${item === homeState.page ? "page" : "false"}" aria-label="Trang ${item}">${item}</button>`
            );
        }
    });
    buttons.push(
        `<button type="button" class="page-btn" data-page="${homeState.page + 1}" ${
            homeState.page === totalPages ? "disabled" : ""
        } aria-label="Trang sau">›</button>`
    );
    host.innerHTML = buttons.join("");
}

function renderHomeDetail(branchId) {
    const host = document.getElementById("restaurant-detail");
    if (!host) return;
    const branch = homeState.branches.find((item) => item.id === Number(branchId));
    if (!branch) return;

    homeState.selectedId = branch.id;
    const gallery = homeRestaurantGallery(branch);
    const rating = homeRating(branch);
    const reviewsCount = homeReviewCount(branch);
    const cuisine = homeCuisineOf(branch);

    const galleryMarkup = homeGalleryMarkup(
        gallery.photos,
        branch.name,
        gallery.real ? "google_maps" : "fallback",
        gallery.fallback
    );

    const detailRatingHtml =
        reviewsCount > 0 && rating
            ? `<strong>${rating}</strong>
               <span class="stars" aria-hidden="true">${homeStars(rating)}</span>
               <span>· ${homeFormatNumber(reviewsCount)} đánh giá thực tế từ Foody &amp; Google Maps</span>`
            : `<strong>Mới</strong>
               <span>· Chưa có đánh giá — hãy là người đầu tiên chia sẻ trải nghiệm</span>`;

    host.innerHTML = `
    <div class="detail-card">
        <button type="button" class="detail-close" data-detail-close aria-label="Đóng chi tiết">✕</button>
        <div class="detail-top">
            ${galleryMarkup}
            <div class="detail-info">
                ${homePromo(branch) ? `<span class="detail-promo">🎁 ${homeEscape(homePromo(branch))}</span>` : ""}
                <h2>${homeEscape(branch.name)}</h2>
                <div class="detail-rating">
                    ${detailRatingHtml}
                </div>
                <p class="detail-address">📍 ${homeEscape(branch.address)}</p>
                <div class="detail-facts">
                    <div class="detail-fact">
                        <span>Loại hình</span>
                        <strong>${homeEscape(cuisine.label)}</strong>
                    </div>
                    <div class="detail-fact">
                        <span>Giờ mở cửa</span>
                        <strong>10:00 – 22:30</strong>
                    </div>
                    <div class="detail-fact">
                        <span>Bàn còn trống</span>
                        <strong>${Number(branch.available_tables) || 0} / ${Number(branch.total_tables) || 0} bàn</strong>
                    </div>
                    <div class="detail-fact">
                        <span>Hotline</span>
                        <strong>${homeEscape(branch.phone || "Đang cập nhật")}</strong>
                    </div>
                </div>
                <div class="detail-actions">
                    <a class="btn-primary" href="book.html?branch=${branch.id}">Đặt bàn ngay</a>
                    <a class="btn-ghost"
                        href="book.html?branch=${branch.id}&restaurant=${homeRestaurantId(branch) || ""}&route=1">
                        Chỉ đường &amp; đặt bàn
                    </a>
                </div>
            </div>
        </div>

        <div class="reviews-block" id="detail-reviews">
            <div class="reviews-head">
                <h3>Khách hàng nói gì về ${homeEscape(branch.name)}</h3>
                <span id="reviews-count">Đang tải đánh giá…</span>
            </div>
            <div id="reviews-body">
                <div class="reviews-empty">Đang tải đánh giá…</div>
            </div>
        </div>
    </div>`;

    host.hidden = false;
    host.scrollTop = 0;
    const cardEl = host.querySelector(".detail-card");
    if (cardEl) cardEl.scrollTop = 0;
    document.body.classList.add("has-modal-open");
    homeState.reviewFilter = null;
    homeState.detailReviews = null;
    void hydrateHomeDetail(branch);
}

function closeHomeDetail() {
    const host = document.getElementById("restaurant-detail");
    if (!host) return;
    host.hidden = true;
    host.innerHTML = "";
    document.body.classList.remove("has-modal-open");
    homeState.selectedId = null;
    homeState.reviewFilter = null;
    homeState.detailReviews = null;
}

/* ---------------------- Ảnh Mapillary + đánh giá Foody ---------------------- */

function homeRestaurantId(branch) {
    const id = Number(branch && branch.restaurant_id);
    return Number.isFinite(id) && id > 0 ? id : null;
}

function homeFormatDate(value) {
    if (!value) return "";
    const date = new Date(String(value).replace(" ", "T"));
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
}

function homeGalleryMarkup(photos, name, source, fallback) {
    const list = (Array.isArray(photos) ? photos : []).filter(Boolean).slice(0, 6);
    if (!list.length) return "";
    const note =
        source === "google_maps" || source === "mapillary"
            ? "Ảnh thật từ Google Maps"
            : list.length > 1
              ? "Ảnh minh hoạ nhà hàng"
              : "Ảnh đại diện";

    const hasMultiple = list.length > 1;
    const prevBtn = `<button type="button" class="gallery-nav prev" aria-label="Ảnh trước"${hasMultiple ? "" : " hidden disabled"}>
        <span aria-hidden="true">&#10094;</span>
    </button>`;
    const nextBtn = `<button type="button" class="gallery-nav next" aria-label="Ảnh sau"${hasMultiple ? "" : " hidden disabled"}>
        <span aria-hidden="true">&#10095;</span>
    </button>`;
    const indicator = hasMultiple
        ? `<span class="gallery-indicator" aria-live="polite">1 / ${list.length}</span>`
        : "";

    return `<div class="detail-gallery-wrap" id="detail-gallery-wrap">
        <div class="detail-gallery is-carousel" id="detail-gallery" data-index="0" data-total="${list.length}">
            ${list
                .map(
                    (src, index) =>
                        `<div class="gallery-slide${index === 0 ? " is-active" : ""}" data-slide="${index}">${homeImgTag(
                            src,
                            fallback || HOME_FALLBACK_IMG,
                            `${name} — ảnh ${index + 1}`
                        )}</div>`
                )
                .join("")}
        </div>
        ${prevBtn}
        ${nextBtn}
        ${indicator}
        <span class="detail-gallery-note" id="detail-gallery-note">${note}</span>
    </div>`;
}

async function loadHomeDetailPhotos(branch, restaurantId) {
    try {
        const data = await api.get(`/restaurants/${restaurantId}/photos?branch_id=${branch.id}&limit=6`);
        if (homeState.selectedId !== branch.id) return;
        const photos = data && Array.isArray(data.photos) ? data.photos : [];
        if (!photos.length) return;
        const current = document.getElementById("detail-gallery-wrap") || document.getElementById("detail-gallery");
        if (!current) return;
        const holder = document.createElement("div");
        holder.innerHTML = homeGalleryMarkup(
            photos,
            branch.name,
            data.source,
            data.fallback_image_url || HOME_FALLBACK_IMG
        );
        if (holder.firstElementChild) current.replaceWith(holder.firstElementChild);
    } catch {
        const note = document.getElementById("detail-gallery-note");
        if (note) note.textContent = "Ảnh minh hoạ";
    }
}

function homeReviewItem(review) {
    const source = review.source === "user" ? "user" : "foody";
    const label = source === "user" ? "Khách đặt bàn" : "Foody";
    const rating = Number(review.rating) || 0;
    return `
    <article class="review-item">
        <div class="review-head">
            <span class="review-avatar" aria-hidden="true">${homeAvatarInitials(review.author_name)}</span>
            <div>
                <span class="review-name">${homeEscape(review.author_name)}</span>
                <span class="review-occasion"><span class="review-source is-${source}">${label}</span></span>
            </div>
            <span class="review-stars" aria-label="${rating} trên 5 sao">★ ${rating.toFixed(1)}</span>
        </div>
        <p class="review-text">${homeEscape(review.comment)}</p>
        ${homeFormatDate(review.created_at) ? `<span class="review-date">${homeFormatDate(review.created_at)}</span>` : ""}
    </article>`;
}

function renderHomeReviews(branch, data) {
    const body = document.getElementById("reviews-body");
    const count = document.getElementById("reviews-count");
    if (!body) return;

    const reviews = Array.isArray(data.reviews) ? data.reviews : [];
    const total = Number(data.total_reviews) || 0;
    const average = Number(data.average_rating) || 0;
    const distribution = data.distribution || {};

    if (count) {
        count.textContent = total
            ? `${homeFormatNumber(total)} đánh giá · ${average.toFixed(1)}/5 sao`
            : "Chưa có đánh giá nào";
    }

    const bars = [5, 4, 3, 2, 1]
        .map((star) => {
            const value = Number(distribution[String(star)]) || 0;
            const percent = total ? Math.round((value / total) * 100) : 0;
            return `<div class="reviews-bar">
                <span>${star} ★</span>
                <span class="reviews-bar-track"><span class="reviews-bar-fill" style="width:${percent}%"></span></span>
                <span>${value}</span>
            </div>`;
        })
        .join("");

    const filters = [null, 5, 4, 3, 2, 1]
        .map((star) => {
            const active = homeState.reviewFilter === star ? " active" : "";
            return `<button type="button" class="chip-btn${active}" data-review-filter="${star === null ? "" : star}">
                ${star === null ? "Tất cả" : `${star} sao`}
            </button>`;
        })
        .join("");

    const user = typeof getUser === "function" ? getUser() : null;
    const defaultName =
        (user && typeof displayName === "function" ? displayName(user) : "") || "";

    body.innerHTML = `
        <div class="reviews-summary">
            <div class="reviews-score">
                <strong>${average ? average.toFixed(1) : "—"}</strong>
                <span>${homeStars(average || 0)} · ${homeFormatNumber(total)} đánh giá</span>
            </div>
            <div class="reviews-bars">${bars}</div>
        </div>
        <div class="reviews-filters" role="group" aria-label="Lọc đánh giá theo số sao">${filters}</div>
        <div class="review-list">
            ${
                reviews.length
                    ? reviews.map(homeReviewItem).join("")
                    : `<div class="reviews-empty">Chưa có đánh giá phù hợp. Hãy là người đầu tiên chia sẻ trải nghiệm!</div>`
            }
        </div>
        <form class="review-form" id="detail-review-form" data-restaurant-id="${homeRestaurantId(branch) || ""}" data-branch-id="${branch.id}">
            <h4>Chia sẻ trải nghiệm của bạn</h4>
            <div class="review-form-row">
                <input name="author_name" type="text" maxlength="120" placeholder="Tên của bạn" value="${homeEscape(defaultName)}">
                <select name="rating" aria-label="Số sao">
                    <option value="5">5 sao — Tuyệt vời</option>
                    <option value="4">4 sao — Rất tốt</option>
                    <option value="3">3 sao — Ổn</option>
                    <option value="2">2 sao — Cần cải thiện</option>
                    <option value="1">1 sao — Chưa hài lòng</option>
                </select>
            </div>
            <textarea name="comment" required minlength="5" maxlength="2000"
                placeholder="Món ăn, không gian, phục vụ… bạn thấy thế nào?"></textarea>
            <div style="margin-top:10px">
                <button type="submit" class="btn-primary">Gửi đánh giá</button>
            </div>
        </form>`;
}

async function loadHomeDetailReviews(branch, restaurantId, rating) {
    const body = document.getElementById("reviews-body");
    if (!body) return;
    body.innerHTML = `<div class="reviews-empty">Đang tải đánh giá…</div>`;
    try {
        const suffix = rating ? `&rating=${rating}` : "";
        const data = await api.get(`/restaurants/${restaurantId}/reviews?branch_id=${branch.id}&limit=10${suffix}`);
        if (homeState.selectedId !== branch.id) return;
        homeState.detailReviews = data;
        if (!rating && data && typeof data.total_reviews === "number") {
            branch.reviews_count = data.total_reviews;
            branch.average_rating = data.total_reviews > 0 ? data.average_rating : null;
        }
        renderHomeReviews(branch, data);
    } catch {
        if (homeState.selectedId !== branch.id) return;
        body.innerHTML = `<div class="reviews-empty">Chưa tải được đánh giá. Vui lòng thử lại sau.</div>`;
    }
}

async function hydrateHomeDetail(branch) {
    const restaurantId = homeRestaurantId(branch);
    if (!restaurantId) {
        const body = document.getElementById("reviews-body");
        if (body) body.innerHTML = `<div class="reviews-empty">Nhà hàng chưa có hồ sơ đánh giá.</div>`;
        return;
    }
    void loadHomeDetailPhotos(branch, restaurantId);
    await loadHomeDetailReviews(branch, restaurantId, homeState.reviewFilter);
}

async function submitHomeReview(event) {
    const form = event.target.closest("#detail-review-form");
    if (!form) return;
    event.preventDefault();

    const restaurantId = Number(form.dataset.restaurantId);
    const branchId = Number(form.dataset.branchId) || null;
    const author = form.querySelector("[name=author_name]").value.trim();
    const rating = Number(form.querySelector("[name=rating]").value);
    const comment = form.querySelector("[name=comment]").value.trim();
    if (!restaurantId || !comment || comment.length < 5) {
        if (typeof showToast === "function") showToast("Vui lòng nhập nhận xét ít nhất 5 ký tự.", "warning");
        return;
    }

    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    button.textContent = "Đang gửi…";

    try {
        await api.post(`/restaurants/${restaurantId}/reviews`, {
            branch_id: branchId,
            author_name: author || "Khách đặt bàn",
            rating,
            comment,
        });
        if (typeof showToast === "function") showToast("Cảm ơn bạn đã gửi đánh giá!", "success");
        const branch = homeState.branches.find((item) => item.id === homeState.selectedId);
        if (branch) {
            await loadHomeDetailReviews(branch, restaurantId, homeState.reviewFilter);
            renderHomeGrid();
            renderHomeRecommendations();
        }
    } catch (error) {
        if (typeof showToast === "function") showToast(error.message || "Không gửi được đánh giá.", "danger");
        button.disabled = false;
        button.textContent = "Gửi đánh giá";
    }
}

/* ---------------------- Chỉ đường bằng thuật toán nội bộ ---------------------- */

function homeGeolocation() {
    return new Promise((resolve) => {
        if (!navigator.geolocation) {
            resolve(null);
            return;
        }
        navigator.geolocation.getCurrentPosition(
            (position) => resolve({ lat: position.coords.latitude, lng: position.coords.longitude, manual: false }),
            () => resolve(null),
            { enableHighAccuracy: false, timeout: 6000, maximumAge: 300000 }
        );
    });
}

function homeRouteSvg(geometry) {
    const points = (Array.isArray(geometry) ? geometry : []).filter(
        (point) => Array.isArray(point) && point.length === 2
    );
    if (points.length < 2) return "";

    const width = 640;
    const height = 240;
    const padding = 30;
    const lats = points.map((point) => Number(point[0]));
    const lngs = points.map((point) => Number(point[1]));
    const minLat = Math.min(...lats);
    const maxLat = Math.max(...lats);
    const minLng = Math.min(...lngs);
    const maxLng = Math.max(...lngs);
    const cosLat = Math.cos((((minLat + maxLat) / 2) * Math.PI) / 180) || 1;
    const spanLat = maxLat - minLat || 0.0005;
    const spanLng = (maxLng - minLng) * cosLat || 0.0005;
    const scale = Math.min((width - padding * 2) / spanLng, (height - padding * 2) / spanLat);
    const offsetX = (width - spanLng * scale) / 2 - minLng * cosLat * scale;
    const offsetY = (height - spanLat * scale) / 2 + maxLat * scale;

    const project = (lat, lng) => [lng * cosLat * scale + offsetX, offsetY - lat * scale];
    const projected = points.map((point) => project(Number(point[0]), Number(point[1])));
    const path = projected
        .map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`)
        .join(" ");
    const [startX, startY] = projected[0];
    const [endX, endY] = projected[projected.length - 1];

    return `<svg class="route-map" viewBox="0 0 ${width} ${height}" role="img"
        aria-label="Sơ đồ lộ trình từ vị trí của bạn tới nhà hàng">
        <path class="route-line" d="${path}"></path>
        <circle class="route-point-start" cx="${startX.toFixed(1)}" cy="${startY.toFixed(1)}" r="6"></circle>
        <circle class="route-point-end" cx="${endX.toFixed(1)}" cy="${endY.toFixed(1)}" r="7"></circle>
        <text x="${startX.toFixed(1)}" y="${(startY - 12).toFixed(1)}" text-anchor="middle"
            fill="#8a1c16" font-size="11" font-weight="600">Bạn</text>
        <text x="${endX.toFixed(1)}" y="${(endY - 14).toFixed(1)}" text-anchor="middle"
            fill="#8a1c16" font-size="11" font-weight="600">Nhà hàng</text>
    </svg>`;
}

function homeDirectionsMarkup(branch, route, origin) {
    const distance = Number(route.distance_km) || 0;
    const duration = Number(route.duration_minutes) || 1;
    const steps = Array.isArray(route.steps) ? route.steps : [];
    const note =
        route.source === "osmnx-dijkstra"
            ? "Lộ trình do thuật toán Dijkstra trên dữ liệu OpenStreetMap của chúng tôi tính toán, không dùng Google Maps."
            : "Lộ trình ước lượng theo khoảng cách và hướng di chuyển (chưa tải được đồ thị đường bộ), không dùng Google Maps.";

    return `
    <div class="directions-panel">
        <div class="directions-head">
            <h4>Chỉ đường tới ${homeEscape(branch.name)}</h4>
            <span>${origin.manual ? "Từ trung tâm Hồ Hoàn Kiếm" : "Từ vị trí hiện tại của bạn"}</span>
        </div>
        <div class="route-stats">
            <span class="route-stat">Quãng đường <strong>${distance.toFixed(2)} km</strong></span>
            <span class="route-stat">Thời gian <strong>~${duration} phút</strong></span>
            <span class="route-stat">Điểm đến <strong>${homeEscape(branch.address)}</strong></span>
        </div>
        ${homeRouteSvg(route.geometry)}
        <ol class="route-steps">
            ${steps
                .map(
                    (step) =>
                        `<li><span aria-hidden="true">➜</span><span>${homeEscape(step.instruction)}</span><strong>${
                            Math.round(Number(step.distance_m) || 0)
                        } m</strong></li>`
                )
                .join("")}
        </ol>
        <p class="directions-note">${note}${
            origin.manual ? " Bạn chưa bật định vị nên lộ trình bắt đầu từ trung tâm Hà Nội." : ""
        }</p>
    </div>`;
}

async function openHomeDirections(branch) {
    const slot = document.getElementById("directions-slot");
    if (!slot) return;
    const restaurantId = homeRestaurantId(branch);
    if (!restaurantId) {
        slot.innerHTML = `<div class="directions-panel"><p class="directions-note">Nhà hàng chưa có dữ liệu toạ độ để chỉ đường.</p></div>`;
        return;
    }

    slot.innerHTML = `<div class="directions-panel"><div class="directions-head"><h4>Đang tính lộ trình…</h4></div></div>`;
    const position = await homeGeolocation();
    const origin = position || { lat: 21.0285, lng: 105.8542, manual: true };

    try {
        const route = await api.get(
            `/restaurants/directions/route?from_lat=${origin.lat}&from_lng=${origin.lng}&to_lat=${branch.latitude}&to_lng=${branch.longitude}&branch_id=${branch.id}`
        );
        if (homeState.selectedId !== branch.id) return;
        slot.innerHTML = homeDirectionsMarkup(branch, route, origin);
        slot.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) {
        if (homeState.selectedId !== branch.id) return;
        slot.innerHTML = `<div class="directions-panel"><p class="directions-note">${
            error.message || "Không tính được lộ trình."
        }</p></div>`;
    }
}

/* ------------------- Chữ mờ gợi ý nhà hàng gần bạn ------------------- */

function startHomeSearchPlaceholder() {
    const input = document.getElementById("home-search-input");
    if (!input) return;

    const fallback = [
        "Phở Thìn Lò Đúc",
        "Bún Chả Hương Liên",
        "Chả Cá Lã Vọng",
        "Pizza 4P's Tràng Tiền",
        "Cộng Cà Phê",
    ];
    let index = 0;

    const update = () => {
        const names = homeState.branches.slice(0, 8).map((branch) => branch.name).filter(Boolean);
        const pool = names.length ? names : fallback;
        const name = pool[index % pool.length];
        input.placeholder = `Thử tìm: ${name} — nhà hàng gần bạn…`;
        index += 1;
    };

    update();
    window.setInterval(update, 3400);
}

/* -------------------------- Gợi ý theo lịch sử -------------------------- */

function computeHomeRecommendations(limit = 4) {
    const byId = new Map(homeState.branches.map((branch) => [branch.id, branch]));
    const visits = new Map();
    const cuisineWeights = new Map();

    homeState.history.forEach((reservation) => {
        const branch = byId.get(Number(reservation.branch_id)) || reservation.branch;
        if (!branch) return;
        const weight = reservation.status === "CANCELLED" || reservation.status === "REJECTED" ? 0.4 : 1;
        visits.set(branch.id, (visits.get(branch.id) || 0) + weight);
        const cuisineId = homeCuisineOf(branch).id;
        cuisineWeights.set(cuisineId, (cuisineWeights.get(cuisineId) || 0) + weight);
    });

    let favoriteCuisine = null;
    let favoriteWeight = 0;
    cuisineWeights.forEach((weight, id) => {
        if (weight > favoriteWeight) {
            favoriteWeight = weight;
            favoriteCuisine = HOME_CUISINES.find((cuisine) => cuisine.id === id) || null;
        }
    });

    const scored = homeState.branches.map((branch) => {
        const rating = Number(homeRating(branch)) || 4.0;
        const visitsCount = visits.get(branch.id) || 0;
        const cuisine = homeCuisineOf(branch);
        let score = rating * 0.8;
        let reason = "";

        if (visitsCount > 0) {
            score += visitsCount * 7;
            reason = `Bạn đã đặt ${Math.round(visitsCount)} lần`;
        } else if (favoriteCuisine && cuisine.id === favoriteCuisine.id) {
            score += 4.5;
            reason = `Hợp khẩu vị ${favoriteCuisine.label.toLowerCase()}`;
        } else {
            reason = "Được khách đánh giá cao";
        }

        if ((Number(branch.available_tables) || 0) > 0) {
            score += 2;
        } else {
            score -= 4;
        }

        score += (homeHash(`${branch.name}-rank`) % 100) / 100;
        return { branch, reason, score };
    });

    return scored.sort((a, b) => b.score - a.score).slice(0, limit);
}

function renderHomeRecommendations() {
    const host = document.getElementById("reco-grid");
    const sub = document.getElementById("reco-sub");
    if (!host) return;

    if (!homeState.branches.length) {
        host.innerHTML = `<div class="reco-empty">Chưa tải được danh sách nhà hàng.</div>`;
        return;
    }

    const items = computeHomeRecommendations(4);
    host.innerHTML = items
        .map(
            (item, index) => {
                const img = homeRestaurantImage(item.branch);
                const rScore = homeRating(item.branch);
                const rText = rScore ? `★ ${rScore}` : "★ Mới";
                return `
        <button type="button" class="reco-card" data-branch-id="${item.branch.id}" style="--i:${index}">
            <span class="reco-thumb">
                ${homeImgTag(img.src, img.fallback, item.branch.name)}
            </span>
            <span class="reco-info">
                <strong>${homeEscape(item.branch.name)}</strong>
                <span class="reco-why">${homeEscape(item.reason)}</span>
                <span class="reco-meta">
                    <span class="star">${rText}</span>
                    <span>${Number(item.branch.available_tables) || 0} bàn trống</span>
                </span>
            </span>
        </button>`;
            }
        )
        .join("");

    if (sub) {
        sub.textContent = homeState.history.length
            ? `Dựa trên ${homeState.history.length} lượt đặt bàn gần đây của bạn cùng tình trạng bàn trống thực tế.`
            : "Bạn chưa có lịch sử đặt bàn — đây là những nhà hàng được đánh giá cao và còn bàn trống.";
    }
    void hydrateVisibleCardPhotos(items.map((it) => it.branch));
}

async function loadHomeHistory() {
    if (typeof getToken === "function" && !getToken()) return;
    try {
        const data = await api.get("/customer/reservations?limit=50");
        homeState.history = Array.isArray(data) ? data : [];
    } catch {
        homeState.history = [];
    }
}

/* ------------------------------ Tin tức ------------------------------ */

function renderHomeNews() {
    const host = document.getElementById("news-grid");
    if (!host) return;
    const items = homeState.articles.length ? homeState.articles : HOME_NEWS;
    host.innerHTML = items
        .map((item) => {
            const image = item.thumbnail_url || item.image;
            return `
        <button type="button" class="news-card" data-news-id="${homeEscape(item.id)}">
            <span class="news-thumb">
                ${homeImgTag(image, HOME_FALLBACK_IMG, item.title)}
            </span>
            <span class="news-info">
                <span class="news-tag">${homeEscape(item.category || item.tag)}</span>
                <strong>${homeEscape(item.title)}</strong>
                <span>${homeEscape(item.summary || item.excerpt)}</span>
            </span>
        </button>`;
        })
        .join("");
}

async function loadHomeNews() {
    try {
        const data = await api.get("/articles?limit=6");
        if (Array.isArray(data) && data.length) {
            homeState.articles = data;
            renderHomeNews();
        }
    } catch {
        renderHomeNews();
    }
}

function openHomeNews(newsId) {
    const id = String(newsId);
    const article =
        homeState.articles.find((item) => String(item.id) === id) ||
        HOME_NEWS.find((item) => String(item.id) === id);
    if (!article) return;

    // Bài lấy từ RSS VnExpress: mở bài gốc ở tab mới.
    if (article.source_url) {
        window.open(article.source_url, "_blank", "noopener");
        return;
    }

    const modal = document.getElementById("news-modal");
    const content = document.getElementById("news-modal-content");
    const title = document.getElementById("news-modal-title");
    if (!modal || !content) return;

    const paragraphs = String(article.content || article.summary || "")
        .split(/\n{2,}/)
        .map((paragraph) => paragraph.trim())
        .filter(Boolean);
    const body = paragraphs.length
        ? paragraphs.map((paragraph) => `<p>${homeEscape(paragraph)}</p>`).join("")
        : (article.body || []).map((paragraph) => `<p>${homeEscape(paragraph)}</p>`).join("");

    if (title) title.textContent = `${" "}${article.title}`.trim();
    content.innerHTML = `
        ${homeImgTag(article.thumbnail_url || article.image, HOME_FALLBACK_IMG, article.title, "news-modal-img")}
        <span class="news-tag">${homeEscape(article.category || article.tag || "")}</span>
        <p><strong>${homeEscape(article.summary || article.excerpt || "")}</strong></p>
        ${body}
        <h4>Gợi ý cho bạn</h4>
        <p>Mở mục <em>Đặt bàn</em> để chọn chi nhánh phù hợp và giữ bàn trước khi khung giờ đẹp kín chỗ.</p>`;

    modal.hidden = false;
    document.body.style.overflow = "hidden";
}

function closeHomeNews() {
    const modal = document.getElementById("news-modal");
    if (!modal) return;
    modal.hidden = true;
    document.body.style.overflow = "";
}

/* ------------------------------ Sự kiện ------------------------------ */

function bindHomeEvents() {
    const filters = document.getElementById("home-filters");
    if (filters) {
        filters.addEventListener("click", (event) => {
            const button = event.target.closest("[data-cuisine]");
            if (!button) return;
            homeState.cuisine = button.dataset.cuisine;
            homeState.page = 1;
            renderHomeFilters();
            renderHomeGrid();
        });
    }

    const grid = document.getElementById("restaurant-grid");
    if (grid) {
        const openCard = (target) => {
            const card = target.closest("[data-branch-id]");
            if (!card) return;
            renderHomeDetail(card.dataset.branchId);
        };
        grid.addEventListener("click", (event) => {
            if (event.target.closest(".restaurant-cta, .thumb-action-btn, [data-waitlist-branch]")) return;
            openCard(event.target);
        });
        grid.addEventListener("keydown", (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            if (event.target.closest(".restaurant-cta")) return;
            event.preventDefault();
            openCard(event.target);
        });
    }

    const detail = document.getElementById("restaurant-detail");
    if (detail) {
        const stepGallery = (delta) => {
            const gallery = document.getElementById("detail-gallery");
            if (!gallery) return;
            const slides = gallery.querySelectorAll(".gallery-slide");
            const count = slides.length || gallery.querySelectorAll("img").length;
            if (count <= 1) return;
            const currentIndex = Number(gallery.dataset.index || 0);
            const newIndex = (currentIndex + delta + count) % count;
            gallery.dataset.index = String(newIndex);

            if (slides.length) {
                slides.forEach((slide, i) => slide.classList.toggle("is-active", i === newIndex));
            } else {
                // fallback for old markup: scroll strip
                const imgs = gallery.querySelectorAll("img");
                const targetImg = imgs[newIndex];
                if (targetImg && gallery.classList.contains("is-strip")) {
                    gallery.scrollTo({ left: Math.max(0, targetImg.offsetLeft - gallery.offsetLeft), behavior: "smooth" });
                }
            }
            const indicator = detail.querySelector(".gallery-indicator");
            if (indicator) indicator.textContent = `${newIndex + 1} / ${count}`;
        };

        detail.addEventListener("click", (event) => {
            if (event.target.closest("[data-detail-close]")) {
                closeHomeDetail();
                return;
            }

            const prevBtn = event.target.closest(".gallery-nav.prev");
            const nextBtn = event.target.closest(".gallery-nav.next");
            if (prevBtn || nextBtn) {
                event.preventDefault();
                stepGallery(prevBtn ? -1 : 1);
                return;
            }

            const filter = event.target.closest("[data-review-filter]");
            if (filter) {
                const raw = filter.dataset.reviewFilter;
                homeState.reviewFilter = raw ? Number(raw) : null;
                const activeBranch = homeState.branches.find(
                    (item) => item.id === homeState.selectedId
                );
                const activeRestaurant = homeRestaurantId(activeBranch);
                if (activeBranch && activeRestaurant) {
                    void loadHomeDetailReviews(
                        activeBranch,
                        activeRestaurant,
                        homeState.reviewFilter
                    );
                }
            }
        });

        // Arrow key navigation when detail is open
        document.addEventListener("keydown", (event) => {
            const detailOpen = !detail.hidden && detail.querySelector("#detail-gallery");
            if (!detailOpen) return;
            const tag = (event.target.tagName || "").toLowerCase();
            if (tag === "input" || tag === "textarea" || tag === "select" || event.target.isContentEditable) return;
            if (event.key === "ArrowLeft") {
                event.preventDefault();
                stepGallery(-1);
            } else if (event.key === "ArrowRight") {
                event.preventDefault();
                stepGallery(1);
            }
        });
        detail.addEventListener("submit", submitHomeReview);
        detail.addEventListener("click", (event) => {
            if (event.target === detail) closeHomeDetail();
        });
    }

    const pagination = document.getElementById("pagination");
    if (pagination) {
        pagination.addEventListener("click", (event) => {
            const button = event.target.closest("[data-page]");
            if (!button || button.disabled) return;
            const page = Number(button.dataset.page);
            if (Number.isNaN(page) || page < 1) return;
            homeState.page = page;
            renderHomeGrid();
            document.getElementById("restaurants")?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
    }

    const searchForm = document.getElementById("home-search-form");
    if (searchForm) {
        searchForm.addEventListener("submit", (event) => {
            event.preventDefault();
            homeState.query = document.getElementById("home-search-input")?.value || "";
            homeState.page = 1;
            renderHomeGrid();
            document.getElementById("restaurants")?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
    }

    const searchInput = document.getElementById("home-search-input");
    if (searchInput) {
        let timer = null;
        searchInput.addEventListener("input", () => {
            window.clearTimeout(timer);
            timer = window.setTimeout(() => {
                homeState.query = searchInput.value;
                homeState.page = 1;
                renderHomeGrid();
            }, 220);
        });
    }

    const reco = document.getElementById("reco-grid");
    if (reco) {
        reco.addEventListener("click", (event) => {
            const card = event.target.closest("[data-branch-id]");
            if (!card) return;
            renderHomeDetail(card.dataset.branchId);
        });
    }

    const news = document.getElementById("news-grid");
    if (news) {
        news.addEventListener("click", (event) => {
            const card = event.target.closest("[data-news-id]");
            if (!card) return;
            openHomeNews(card.dataset.newsId);
        });
    }

    ["news-modal-close", "news-modal-ok"].forEach((id) => {
        document.getElementById(id)?.addEventListener("click", closeHomeNews);
    });

    const newsModal = document.getElementById("news-modal");
    if (newsModal) {
        newsModal.addEventListener("click", (event) => {
            if (event.target === newsModal) closeHomeNews();
        });
    }

    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        closeHomeNews();
        if (homeState.selectedId) closeHomeDetail();
    });
}

/* ------------------------------ Khởi tạo ------------------------------ */

async function loadHomeRestaurantImages() {
    try {
        const data = await api.get("/restaurants");
        if (Array.isArray(data)) {
            homeState.restaurantImages = Object.fromEntries(
                data.map((restaurant) => [restaurant.id, restaurant])
            );
        }
    } catch {
        homeState.restaurantImages = {};
    }
}

const _hydratedBranchPhotoIds = new Set();

async function hydrateVisibleCardPhotos(branchesList) {
    const missing = (Array.isArray(branchesList) ? branchesList : []).filter(
        (b) =>
            b &&
            b.id &&
            !(Array.isArray(b.photos) && b.photos.length) &&
            !_hydratedBranchPhotoIds.has(Number(b.id))
    );
    if (!missing.length) return;

    await Promise.allSettled(
        missing.map(async (branch) => {
            const bid = Number(branch.id);
            _hydratedBranchPhotoIds.add(bid);
            try {
                const data = await api.get(`/restaurants/branch/${bid}/photos?limit=5`);
                const photos = data && Array.isArray(data.photos) ? data.photos.filter(Boolean) : [];
                if (!photos.length) return;
                branch.photos = photos;
                branch.image_url = photos[0];
                if (data.fallback_image_url) branch.fallback_image_url = data.fallback_image_url;
                document
                    .querySelectorAll(`[data-branch-id="${bid}"] img`)
                    .forEach((imgEl) => {
                        imgEl.src = homeResolveImageSrc(photos[0]);
                    });
            } catch {
                // Giữ ảnh fallback hiện tại
            }
        })
    );
}

function updateHomeBranchCounts(total) {
    if (!Number.isFinite(total) || total <= 0) return;
    const eyebrow = document.querySelector(".home-eyebrow");
    if (eyebrow) {
        eyebrow.textContent = `${total}+ chi nhánh tại Hà Nội`;
    }
    const statCount = document.querySelector(".home-hero-stats [data-count][data-suffix='+']");
    if (statCount) {
        statCount.dataset.count = String(total);
        statCount.textContent = `${total}+`;
    }
}

function hydrateHomeHeroPhotos() {
    const imgs = Array.from(document.querySelectorAll(".home-hero-visual .hero-photo img"));
    if (!imgs.length) return;
    const chosen = [];
    const seen = new Set();
    for (const branch of homeState.branches) {
        const photos = Array.isArray(branch.photos) ? branch.photos.filter(Boolean) : [];
        const url = photos[0] || branch.image_url || "";
        if (!url.startsWith("https://lh3.googleusercontent.com/")) continue;
        if (seen.has(url)) continue;
        seen.add(url);
        chosen.push({ url, name: branch.name || "Nhà hàng Hà Nội" });
        if (chosen.length >= imgs.length) break;
    }
    chosen.forEach((item, idx) => {
        const img = imgs[idx];
        const fallbackSrc = img.getAttribute("src") || HOME_FALLBACK_IMG;
        img.referrerPolicy = "no-referrer";
        img.onerror = () => {
            img.onerror = null;
            img.src = fallbackSrc;
        };
        img.src = homeResolveImageSrc(item.url);
        if (!img.alt) img.alt = item.name;
    });
}

async function loadHomeBranches() {
    const grid = document.getElementById("restaurant-grid");
    if (grid) {
        grid.innerHTML = `
        <div class="grid-empty" style="grid-column:1/-1">Đang tải danh sách nhà hàng…</div>`;
    }
    if (typeof setLoading === "function") {
        setLoading(true, "Đang tải dữ liệu nhà hàng...");
    }
    try {
        const data = await api.get("/customer/branches");
        homeState.branches = Array.isArray(data) ? data.filter((branch) => branch.is_active !== false) : [];
    } catch (error) {
        homeState.branches = [];
        if (typeof showToast === "function") {
            showToast(error.message || "Không tải được danh sách nhà hàng.", "danger");
        }
    } finally {
        if (typeof setLoading === "function") {
            setLoading(false);
        }
    }

    updateHomeBranchCounts(homeState.branches.length);
    hydrateHomeHeroPhotos();
    await loadHomeRestaurantImages();
    renderHomeGrid();
    renderHomeRecommendations();
    window.dispatchEvent(new CustomEvent("tr:home-branches-loaded", { detail: homeState.branches }));
}

document.addEventListener("DOMContentLoaded", async () => {
    renderHomeUser();
    renderHomeFilters();
    renderHomeNews();
    void loadHomeNews();
    bindHomeEvents();
    startHomeSearchPlaceholder();
    await loadHomeBranches();
    startHomeSearchPlaceholder();
    await loadHomeHistory();
    renderHomeRecommendations();
});
