/**
 * features-book.js — Điều khiển các tính năng #1, #2, #3, #4, #7, #9 trên customer/book.html
 */

(function () {
    const HANOI_PRESETS = [
        { label: "Hồ Hoàn Kiếm", lat: 21.0285, lng: 105.8542 },
        { label: "ĐH Bách Khoa", lat: 21.0048, lng: 105.8432 },
        { label: "Cầu Giấy", lat: 21.0362, lng: 105.7906 },
        { label: "Hồ Tây", lat: 21.0585, lng: 105.8226 },
        { label: "Đống Đa", lat: 21.0124, lng: 105.8278 },
        { label: "Mỹ Đình", lat: 21.0283, lng: 105.7640 },
        { label: "Hà Đông", lat: 20.9718, lng: 105.7794 },
        { label: "Long Biên", lat: 21.0419, lng: 105.8878 },
        { label: "Royal City", lat: 21.0029, lng: 105.8147 },
    ];

    const state = {
        floorPlanData: null,
        floorPlanWs: null,
        floorPlanBranchId: null,
        menuDishes: [],
        qtyByDishId: new Map(),
        vouchers: [],
        loyaltyPoints: 120,
        appliedVoucher: null,
        midpointMembers: [
            { label: "Bạn A", presetIdx: 1, lat: 21.0048, lng: 105.8432, address: "ĐH Bách Khoa" },
            { label: "Bạn B", presetIdx: 2, lat: 21.0362, lng: 105.7906, address: "Cầu Giấy" },
            { label: "Bạn C", presetIdx: 3, lat: 21.0585, lng: 105.8226, address: "Hồ Tây" },
        ],
        midpointCandidates: [],
        groupOverlayLayer: null,
    };

    const MEMBER_COLORS = ["#b83227", "#1565c0", "#2e7d32", "#ef6c00", "#7b1fa2", "#00838f"];

    function esc(v) {
        return typeof window.escapeBookingHtml === "function"
            ? window.escapeBookingHtml(v)
            : String(v || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function fmtVnd(amount) {
        return new Intl.NumberFormat("vi-VN").format(Math.round(Number(amount) || 0)) + "đ";
    }

    function notify(msg, type = "info") {
        if (typeof window.showToast === "function") window.showToast(msg, type);
    }

    /* ===================== #7 WAITLIST ON BOOKING PAGE ===================== */
    function syncWaitlistBanner(branch) {
        const banner = document.getElementById("book-waitlist-banner");
        if (!banner) return;
        const avail = branch ? Number(branch.availableTables) : 1;
        banner.hidden = !(branch && avail <= 0);
    }

    async function handleJoinWaitlistFromBook() {
        const branch = window.bookingState?.selectedBranch;
        if (!branch) return;
        try {
            const prefTime =
                window.bookingState.date && window.bookingState.time
                    ? `${window.bookingState.date}T${window.bookingState.time}:00`
                    : null;
            const res = await api.post("/customer/waitlist", {
                branch_id: Number(branch.id),
                guest_count: Number(window.bookingState.guestCount || 2),
                preferred_time: prefTime,
                customer_phone: document.getElementById("book-cust-phone")?.value.trim() || null,
                note: document.getElementById("book-special-req")?.value.trim() || null,
            });
            notify(res.detail || "Đã tham gia hàng chờ thông minh!", "success");
        } catch (err) {
            notify(err.message || "Không đăng ký được hàng chờ.", "danger");
        }
    }

    /* ===================== #1 INTERACTIVE SVG FLOOR PLAN ===================== */
    let fpZoom = 100;

    const MOBILE_FLOOR_SLOTS = {
        1: { x: 82, y: 88, shape: "round" },
        2: { x: 210, y: 88, shape: "round" },
        3: { x: 338, y: 88, shape: "round" },
        4: { x: 146, y: 168, shape: "rect" },
        5: { x: 274, y: 168, shape: "rect" },
        6: { x: 86, y: 312, shape: "rect" },
        7: { x: 210, y: 312, shape: "rect" },
        8: { x: 334, y: 312, shape: "rect" },
        9: { x: 86, y: 392, shape: "rect" },
        10: { x: 210, y: 392, shape: "rect" },
        11: { x: 334, y: 392, shape: "rect" },
        12: { x: 112, y: 536, shape: "vip" },
        13: { x: 308, y: 536, shape: "vip" },
        14: { x: 86, y: 622, shape: "vip" },
        15: { x: 210, y: 622, shape: "vip" },
        16: { x: 334, y: 622, shape: "vip" },
    };

    const DESKTOP_FLOOR_SLOTS = {
        1: { x: 90, y: 86, shape: "round" },
        2: { x: 220, y: 86, shape: "round" },
        3: { x: 360, y: 86, shape: "rect" },
        4: { x: 500, y: 86, shape: "rect" },
        5: { x: 638, y: 86, shape: "round" },
        6: { x: 118, y: 200, shape: "rect" },
        7: { x: 284, y: 200, shape: "rect" },
        8: { x: 450, y: 200, shape: "rect" },
        9: { x: 118, y: 286, shape: "rect" },
        10: { x: 284, y: 286, shape: "rect" },
        11: { x: 450, y: 286, shape: "rect" },
        12: { x: 638, y: 200, shape: "vip" },
        13: { x: 638, y: 286, shape: "vip" },
        14: { x: 168, y: 414, shape: "vip" },
        15: { x: 380, y: 414, shape: "vip" },
        16: { x: 592, y: 414, shape: "vip" },
    };

    function applyFloorPlanZoom() {
        const svg = document.querySelector("#floor-plan-svg-host svg.fp-svg");
        const label = document.getElementById("fp-zoom-label");
        if (label) label.textContent = `${fpZoom}%`;
        if (svg) {
            svg.style.width = `${fpZoom}%`;
        }
    }

    function renderFloorPlanSvg() {
        const host = document.getElementById("floor-plan-svg-host");
        const selText = document.getElementById("fp-selected-text");
        if (!host) return;
        const data = state.floorPlanData;
        if (!data || !Array.isArray(data.tables)) {
            host.innerHTML = `<p style="margin:8px;font-size:0.86rem;color:var(--muted);">Chọn chi nhánh để xem sơ đồ mặt bằng bàn…</p>`;
            return;
        }

        const isMobile = window.innerWidth <= 640 || (host.clientWidth > 0 && host.clientWidth <= 500);
        const pickedNum = window.bookingState?.tableNumber;
        const guests = Number(window.bookingState?.guestCount || 2);

        const tablesMarkup = data.tables
            .map((t) => {
                const posMap = isMobile ? MOBILE_FLOOR_SLOTS : DESKTOP_FLOOR_SLOTS;
                const mapped = posMap[Number(t.table_number)] || { x: t.x, y: t.y, shape: t.shape };
                const cx = mapped.x;
                const cy = mapped.y;
                const shape = mapped.shape || t.shape;

                const isBooked = t.status === "booked";
                const isSelected = Number(pickedNum) === Number(t.table_number);
                const undersized = Number(t.seats) < guests;
                const cls = [
                    "fp-table",
                    isBooked ? "is-booked" : "is-free",
                    isSelected ? "is-selected" : "",
                    undersized ? "is-undersized" : "",
                ]
                    .filter(Boolean)
                    .join(" ");

                let shapeSvg = "";
                if (shape === "round") {
                    const r = isMobile ? 31 : 28;
                    shapeSvg = `<circle class="fp-shape" cx="${cx}" cy="${cy}" r="${r}"/>`;
                } else if (shape === "vip") {
                    const w = isMobile ? 112 : 122;
                    const h = isMobile ? 54 : 50;
                    shapeSvg = `<rect class="fp-shape" x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="12"/>`;
                } else {
                    const w = isMobile ? 104 : 96;
                    const h = isMobile ? 52 : 48;
                    shapeSvg = `<rect class="fp-shape" x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="10"/>`;
                }

                const titleSize = isMobile ? "13" : "12.5";
                const seatSize = isMobile ? "11" : "10.5";

                return `<g class="${cls}" data-table-num="${t.table_number}" data-table-zone="${esc(t.zone)}"
                    data-table-status="${t.status}" tabindex="${isBooked ? -1 : 0}" role="button"
                    aria-label="${esc(t.label)} (${t.seats} ghế, ${esc(t.zone)})">
                    ${shapeSvg}
                    <text x="${cx}" y="${cy - 3}" text-anchor="middle" font-size="${titleSize}" font-weight="800" fill="#1b1412">${esc(t.label)}</text>
                    <text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="${seatSize}" font-weight="600" fill="#6b5e57">${t.seats} chỗ</text>
                </g>`;
            })
            .join("");

        if (isMobile) {
            host.innerHTML = `<svg class="fp-svg is-mobile-portrait" viewBox="0 0 420 688" role="img" aria-label="Sơ đồ mặt bằng bàn chi nhánh">
                <rect x="8" y="8" width="404" height="672" rx="18" fill="none" stroke="#e4d6c8" stroke-width="1.5"/>
                <rect x="18" y="20" width="384" height="202" rx="14" fill="rgba(255,193,7,0.06)" stroke="#f0d9b5" stroke-dasharray="5 4"/>
                <text x="32" y="42" font-size="12" font-weight="800" fill="#8b653c">CỬA SỔ THOÁNG MÁT</text>
                <rect x="18" y="236" width="384" height="216" rx="14" fill="rgba(184,50,39,0.04)" stroke="#eadbd0"/>
                <text x="32" y="260" font-size="12" font-weight="800" fill="#8b5244">SẢNH CHÍNH TRUNG TÂM</text>
                <rect x="18" y="466" width="384" height="202" rx="14" fill="rgba(123,31,162,0.05)" stroke="#dfd0e6"/>
                <text x="32" y="490" font-size="12" font-weight="800" fill="#6a3b7a">PHÒNG VIP &amp; BAN CÔNG</text>
                ${tablesMarkup}
            </svg>`;
        } else {
            host.innerHTML = `<svg class="fp-svg" viewBox="0 0 760 470" role="img" aria-label="Sơ đồ mặt bằng bàn chi nhánh">
                <rect x="10" y="10" width="740" height="450" rx="18" fill="none" stroke="#e4d6c8" stroke-width="1.5"/>
                <rect x="24" y="22" width="712" height="108" rx="14" fill="rgba(255,193,7,0.06)" stroke="#f0d9b5" stroke-dasharray="5 4"/>
                <text x="40" y="44" font-size="12" font-weight="800" fill="#8b653c">CỬA SỔ THOÁNG MÁT</text>
                <rect x="24" y="144" width="520" height="186" rx="14" fill="rgba(184,50,39,0.03)" stroke="#eadbd0"/>
                <text x="40" y="166" font-size="12" font-weight="800" fill="#8b5244">SẢNH CHÍNH TRUNG TÂM</text>
                <rect x="558" y="144" width="178" height="186" rx="14" fill="rgba(123,31,162,0.05)" stroke="#dfd0e6"/>
                <text x="574" y="166" font-size="12" font-weight="800" fill="#6a3b7a">KHU VIP</text>
                <rect x="24" y="344" width="712" height="106" rx="14" fill="rgba(46,125,50,0.04)" stroke="#cde0ce"/>
                <text x="40" y="368" font-size="12" font-weight="800" fill="#3a6b3d">BAN CÔNG &amp; BÀN TIỆC LỚN</text>
                ${tablesMarkup}
            </svg>`;
        }
        applyFloorPlanZoom();

        host.querySelectorAll(".fp-table[data-table-num]").forEach((node) => {
            const pick = () => {
                if (node.dataset.tableStatus === "booked") {
                    notify("Bàn này đã có khách đặt trong khung giờ này.", "warning");
                    return;
                }
                const num = Number(node.dataset.tableNum);
                const zone = node.dataset.tableZone || "";
                if (Number(window.bookingState.tableNumber) === num) {
                    window.bookingState.tableNumber = null;
                    window.bookingState.seatingArea = "";
                } else {
                    window.bookingState.tableNumber = num;
                    window.bookingState.seatingArea = zone;
                }
                renderFloorPlanSvg();
            };
            node.addEventListener("click", pick);
            node.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    pick();
                }
            });
        });

        if (selText) {
            if (window.bookingState?.tableNumber) {
                selText.textContent = `Đã chọn: Bàn số ${window.bookingState.tableNumber} (${window.bookingState.seatingArea || "Sảnh chính"})`;
            } else {
                selText.textContent = `Còn ${data.available_tables}/${data.total_tables} bàn trống (Chưa chọn vị trí cụ thể)`;
            }
        }
    }

    async function loadFloorPlan(branchId) {
        if (!branchId) return;
        try {
            const date = window.bookingState?.date;
            const time = window.bookingState?.time;
            const qs = date && time ? `?reservation_time=${encodeURIComponent(`${date}T${time}:00`)}` : "";
            state.floorPlanData = await api.get(`/customer/branches/${branchId}/floor-plan${qs}`);
            renderFloorPlanSvg();
        } catch {
            // keep existing
        }
    }

    function connectFloorPlanWs(branchId) {
        if (!branchId || state.floorPlanBranchId === branchId || typeof api?.wsUrl !== "function") return;
        if (state.floorPlanWs) {
            try {
                state.floorPlanWs.close();
            } catch {
                // ignore
            }
            state.floorPlanWs = null;
        }
        state.floorPlanBranchId = branchId;
        try {
            state.floorPlanWs = new WebSocket(api.wsUrl(`/ws/branch/${branchId}`));
            state.floorPlanWs.onmessage = (evt) => {
                try {
                    const msg = JSON.parse(evt.data);
                    if (msg.event === "floor_plan_updated") {
                        void loadFloorPlan(branchId);
                    }
                } catch {
                    // ignore
                }
            };
        } catch {
            // ignore
        }
    }

    /* ===================== #3 PRE-ORDER MENU & VIETQR ===================== */
    function computeSubtotal() {
        let subtotal = 0;
        const picked = [];
        state.menuDishes.forEach((d) => {
            const qty = Number(state.qtyByDishId.get(d.id) || 0);
            if (qty > 0) {
                subtotal += qty * Number(d.price || 0);
                picked.push({ id: d.id, name: d.name, price: Number(d.price || 0), quantity: qty, category: d.category });
            }
        });
        if (window.bookingState) {
            window.bookingState.preOrderedDishes = picked;
        }
        return { picked, subtotal };
    }

    function renderPreorderMenu() {
        const grid = document.getElementById("preorder-menu-grid");
        const badge = document.getElementById("preorder-subtotal-badge");
        if (!grid) return;
        if (!state.menuDishes.length) {
            grid.innerHTML = `<p style="font-size:0.85rem;color:var(--muted);">Chọn chi nhánh để xem thực đơn gợi ý…</p>`;
            return;
        }
        grid.innerHTML = state.menuDishes
            .map((d) => {
                const qty = Number(state.qtyByDishId.get(d.id) || 0);
                return `<div class="dish-order-card${qty > 0 ? " is-picked" : ""}">
                    <div class="dish-order-info">
                        <strong>${esc(d.name)}</strong>
                        <span class="dish-order-price">${fmtVnd(d.price)} · <small style="color:var(--muted);">${esc(d.category || "")}</small></span>
                    </div>
                    <div class="dish-qty-ctrl">
                        <button type="button" class="dish-qty-btn" data-dish-dec="${esc(d.id)}" aria-label="Giảm ${esc(d.name)}">-</button>
                        <span style="min-width:18px;text-align:center;font-weight:700;">${qty}</span>
                        <button type="button" class="dish-qty-btn" data-dish-inc="${esc(d.id)}" aria-label="Tăng ${esc(d.name)}">+</button>
                    </div>
                </div>`;
            })
            .join("");

        grid.querySelectorAll("[data-dish-inc]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const id = btn.dataset.dishInc;
                state.qtyByDishId.set(id, (state.qtyByDishId.get(id) || 0) + 1);
                renderPreorderMenu();
                updateCostAndDeposit();
            });
        });
        grid.querySelectorAll("[data-dish-dec]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const id = btn.dataset.dishDec;
                const cur = state.qtyByDishId.get(id) || 0;
                if (cur > 0) state.qtyByDishId.set(id, cur - 1);
                renderPreorderMenu();
                updateCostAndDeposit();
            });
        });

        const { subtotal } = computeSubtotal();
        if (badge) badge.textContent = fmtVnd(subtotal);
    }

    async function loadBranchMenu(branchId) {
        if (!branchId) return;
        try {
            const data = await api.get(`/restaurants/branch/${branchId}/menu`);
            state.menuDishes = Array.isArray(data.dishes) ? data.dishes : [];
            state.qtyByDishId.clear();
            renderPreorderMenu();
            updateCostAndDeposit();
        } catch {
            // ignore
        }
    }

    /* ===================== #9 VOUCHER & PRICE SUMMARY ===================== */
    function updateCostAndDeposit() {
        const { picked, subtotal } = computeSubtotal();
        const guests = Number(window.bookingState?.guestCount || 2);
        const discount = state.appliedVoucher?.valid ? Number(state.appliedVoucher.discount_amount || 0) : 0;
        const netTotal = Math.max(0, subtotal - discount);
        const deposit = guests >= 8 || subtotal >= 1_000_000
            ? Math.max(200_000, Math.round((subtotal * 0.2) / 1000) * 1000)
            : 0;

        const subBadge = document.getElementById("preorder-subtotal-badge");
        if (subBadge) subBadge.textContent = fmtVnd(subtotal);

        const qrBox = document.getElementById("vietqr-deposit-box");
        if (qrBox) {
            if (deposit > 0) {
                const memo = encodeURIComponent(`DATCOC ${window.bookingState?.selectedBranch?.name || "TR"} ${guests}KHACH`);
                qrBox.hidden = false;
                qrBox.innerHTML = `
                    <img src="https://img.vietqr.io/image/MB-0988888888-compact2.png?amount=${deposit}&addInfo=${memo}" alt="Mã VietQR đặt cọc" loading="lazy">
                    <div>
                        <strong style="color:var(--brand-deep);">💳 Đặt cọc giữ bàn đoàn đông / đơn lớn: ${fmtVnd(deposit)}</strong>
                        <p style="margin:4px 0 0;font-size:0.82rem;color:var(--muted);">Áp dụng khi đặt từ 8 khách trở lên hoặc tổng món đặt trước ≥ 1.000.000đ. Bạn có thể quét VietQR sau khi xác nhận giữ chỗ.</p>
                    </div>
                `;
            } else {
                qrBox.hidden = true;
                qrBox.innerHTML = "";
            }
        }

        const summaryBox = document.getElementById("booking-price-summary");
        if (summaryBox) {
            if (picked.length > 0 || discount > 0 || deposit > 0) {
                summaryBox.hidden = false;
                summaryBox.innerHTML = `
                    <div class="booking-price-row"><span>Tạm tính món đặt trước (${picked.length} món):</span><strong>${fmtVnd(subtotal)}</strong></div>
                    ${discount > 0 ? `<div class="booking-price-row" style="color:#2e7d32;"><span>Ưu đãi (${esc(state.appliedVoucher.code)}):</span><strong>-${fmtVnd(discount)}</strong></div>` : ""}
                    <div class="booking-price-row" style="border-top:1px dashed var(--line);padding-top:6px;margin-top:6px;">
                        <span>Dự kiến thanh toán:</span><strong style="color:var(--brand-deep);font-size:1rem;">${fmtVnd(netTotal)}</strong>
                    </div>
                    ${deposit > 0 ? `<div class="booking-price-row" style="color:var(--muted);font-size:0.82rem;"><span>Đặt cọc dự kiến (20% / tối thiểu 200k):</span><strong>${fmtVnd(deposit)}</strong></div>` : ""}
                `;
            } else {
                summaryBox.hidden = true;
            }
        }
    }

    async function applyVoucherCode(code) {
        const clean = (code || "").trim().toUpperCase();
        const msgEl = document.getElementById("voucher-status-msg");
        const clearBtn = document.getElementById("btn-clear-voucher");
        if (!clean) {
            if (msgEl) msgEl.textContent = "Vui lòng nhập hoặc chọn một mã ưu đãi.";
            return;
        }
        const { subtotal } = computeSubtotal();
        const resTime =
            window.bookingState?.date && window.bookingState?.time
                ? `${window.bookingState.date}T${window.bookingState.time}:00`
                : null;
        try {
            const check = await api.post("/customer/vouchers/validate", {
                code: clean,
                guest_count: Number(window.bookingState?.guestCount || 2),
                reservation_time: resTime,
                subtotal,
            });
            if (check.valid) {
                state.appliedVoucher = check;
                if (window.bookingState) window.bookingState.voucherCode = check.code;
                localStorage.setItem("tr-pending-voucher", check.code);
                if (clearBtn) clearBtn.hidden = false;
                if (msgEl) {
                    msgEl.style.color = "#2e7d32";
                    msgEl.textContent = `✓ ${check.reason}`;
                }
            } else {
                state.appliedVoucher = null;
                if (window.bookingState) window.bookingState.voucherCode = "";
                if (clearBtn) clearBtn.hidden = true;
                if (msgEl) {
                    msgEl.style.color = "#c62828";
                    msgEl.textContent = `✕ ${check.reason}`;
                }
            }
            document.querySelectorAll(".voucher-chip-btn[data-vcode]").forEach((btn) => {
                btn.classList.toggle("active", Boolean(state.appliedVoucher?.valid && btn.dataset.vcode === state.appliedVoucher.code));
            });
            updateCostAndDeposit();
        } catch (err) {
            if (msgEl) msgEl.textContent = err.message || "Không kiểm tra được mã.";
        }
    }

    async function loadVouchersAndLoyalty() {
        try {
            const data = await api.get("/customer/vouchers");
            state.vouchers = data.vouchers || [];
            state.loyaltyPoints = data.loyalty?.loyalty_points ?? 120;

            const pill = document.getElementById("voucher-loyalty-pill");
            if (pill && data.loyalty) {
                pill.textContent = `${data.loyalty.tier_badge} · ${state.loyaltyPoints} điểm`;
            }

            const chipsRow = document.getElementById("voucher-chips-row");
            if (chipsRow) {
                chipsRow.innerHTML = state.vouchers
                    .map(
                        (v) => `<button type="button" class="voucher-chip-btn" data-vcode="${esc(v.code)}" title="${esc(v.description)}">
                            <strong>${esc(v.code)}</strong> · ${esc(v.title)} <small>(${esc(v.badge)})</small>
                        </button>`
                    )
                    .join("");
                chipsRow.querySelectorAll("[data-vcode]").forEach((btn) => {
                    btn.addEventListener("click", () => {
                        const input = document.getElementById("voucher-code-input");
                        if (input) input.value = btn.dataset.vcode;
                        void applyVoucherCode(btn.dataset.vcode);
                    });
                });
            }

            const pending = localStorage.getItem("tr-pending-voucher");
            if (pending) {
                const input = document.getElementById("voucher-code-input");
                if (input) input.value = pending;
                void applyVoucherCode(pending);
            }
        } catch {
            // ignore
        }
    }

    /* ===================== #4 GROUP MIDPOINT DIJKSTRA ===================== */
    function renderMidpointMembers() {
        const host = document.getElementById("midpoint-members");
        if (!host) return;
        const optionsHtml = HANOI_PRESETS.map(
            (p, idx) => `<option value="${idx}">${esc(p.label)}</option>`
        ).join("");

        host.innerHTML = state.midpointMembers
            .map(
                (m, idx) => `<div class="midpoint-member-row" data-m-idx="${idx}">
                    <input type="text" class="branch-search-input m-label" value="${esc(m.label)}" placeholder="Tên bạn">
                    <select class="branch-search-input m-preset">
                        <option value="-1">Tự nhập địa chỉ…</option>
                        ${optionsHtml}
                    </select>
                    <input type="text" class="branch-search-input m-address" value="${esc(m.address)}" placeholder="Hoặc nhập địa chỉ cụ thể ở Hà Nội">
                    <button type="button" class="btn-ghost m-remove" ${state.midpointMembers.length <= 2 ? "disabled" : ""}>✕</button>
                </div>`
            )
            .join("");

        host.querySelectorAll(".midpoint-member-row").forEach((row) => {
            const idx = Number(row.dataset.mIdx);
            const presetSel = row.querySelector(".m-preset");
            const addrInput = row.querySelector(".m-address");
            const labelInput = row.querySelector(".m-label");
            if (presetSel && state.midpointMembers[idx].presetIdx >= 0) {
                presetSel.value = String(state.midpointMembers[idx].presetIdx);
            }
            labelInput?.addEventListener("input", () => {
                state.midpointMembers[idx].label = labelInput.value;
            });
            presetSel?.addEventListener("change", () => {
                const pIdx = Number(presetSel.value);
                state.midpointMembers[idx].presetIdx = pIdx;
                if (pIdx >= 0 && HANOI_PRESETS[pIdx]) {
                    state.midpointMembers[idx].lat = HANOI_PRESETS[pIdx].lat;
                    state.midpointMembers[idx].lng = HANOI_PRESETS[pIdx].lng;
                    state.midpointMembers[idx].address = HANOI_PRESETS[pIdx].label;
                    if (addrInput) addrInput.value = HANOI_PRESETS[pIdx].label;
                }
            });
            addrInput?.addEventListener("change", () => {
                state.midpointMembers[idx].address = addrInput.value.trim();
                const hit = HANOI_PRESETS.find((p) => addrInput.value.toLowerCase().includes(p.label.toLowerCase()));
                if (!hit) state.midpointMembers[idx].presetIdx = -1;
            });
            row.querySelector(".m-remove")?.addEventListener("click", () => {
                if (state.midpointMembers.length <= 2) return;
                state.midpointMembers.splice(idx, 1);
                renderMidpointMembers();
            });
        });
    }

    function drawGroupRoutesOnMap(routes, branch) {
        const ctx = typeof window.trGetBookingMap === "function" ? window.trGetBookingMap() : null;
        if (!ctx?.map || typeof L === "undefined") return;
        if (state.groupOverlayLayer) {
            state.groupOverlayLayer.clearLayers();
        } else {
            state.groupOverlayLayer = L.layerGroup().addTo(ctx.map);
        }
        ctx.routeLayer?.clearLayers();

        const bounds = [[Number(branch.latitude), Number(branch.longitude)]];
        (routes || []).forEach((r, idx) => {
            const color = MEMBER_COLORS[idx % MEMBER_COLORS.length];
            const pts = (r.geometry || []).map(([lat, lng]) => [Number(lat), Number(lng)]);
            if (pts.length >= 2) {
                L.polyline(pts, { color, weight: 4.5, opacity: 0.9 }).addTo(state.groupOverlayLayer);
                pts.forEach((p) => bounds.push(p));
            }
            if (r.origin) {
                L.circleMarker([r.origin.lat, r.origin.lng], {
                    radius: 8,
                    color: "#fff",
                    weight: 2,
                    fillColor: color,
                    fillOpacity: 1,
                })
                    .bindTooltip(`${r.label}: ${r.distance_km} km (~${r.duration_minutes}p)`, { permanent: false })
                    .addTo(state.groupOverlayLayer);
                bounds.push([r.origin.lat, r.origin.lng]);
            }
        });
        if (bounds.length >= 2) {
            ctx.map.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 15 });
        }
    }

    async function runGroupMidpointSearch() {
        const btn = document.getElementById("btn-find-midpoint");
        const resultsEl = document.getElementById("midpoint-results");
        if (btn) btn.disabled = true;
        if (resultsEl) {
            resultsEl.hidden = false;
            resultsEl.innerHTML = `<p style="font-size:0.86rem;">⏳ Đang chạy Multi-source Dijkstra từ ${state.midpointMembers.length} điểm xuất phát…</p>`;
        }
        try {
            const membersPayload = [];
            for (const m of state.midpointMembers) {
                let lat = m.lat;
                let lng = m.lng;
                if (m.presetIdx < 0 && m.address && typeof window._resolveBookingAddress === "function") {
                    try {
                        const pt = await window._resolveBookingAddress(m.address);
                        if (pt) {
                            lat = pt.lat;
                            lng = pt.lng;
                        }
                    } catch {
                        // fallback to existing lat/lng
                    }
                }
                membersPayload.push({ label: m.label || "Thành viên", lat, lng });
            }

            const mode = document.getElementById("midpoint-mode")?.value || "min_max";
            const res = await api.post("/customer/branches/group-midpoint", {
                members: membersPayload,
                mode,
                limit: 5,
                include_routes: true,
            });

            state.midpointCandidates = res.candidates || [];
            if (!state.midpointCandidates.length) {
                resultsEl.innerHTML = `<p>Không tìm thấy điểm hẹn phù hợp.</p>`;
                return;
            }

            resultsEl.innerHTML = state.midpointCandidates
                .map((c, idx) => {
                    const legs = membersPayload
                        .map((m, mi) => {
                            const col = MEMBER_COLORS[mi % MEMBER_COLORS.length];
                            return `<span class="member-leg-pill" style="border-color:${col};"><span style="color:${col};font-weight:800;">●</span> ${esc(m.label)}: ${c.member_distances_km[mi]} km (~${c.member_times_min[mi]}p)</span>`;
                        })
                        .join("");
                    return `<div class="midpoint-result-item${idx === 0 ? " active" : ""}" data-mid-idx="${idx}">
                        <strong>#${idx + 1} ${esc(c.branch.name)}</strong>
                        <div style="font-size:0.78rem;color:var(--muted);margin:3px 0;">${esc(c.branch.address)}</div>
                        <div style="font-size:0.78rem;font-weight:700;color:var(--brand-deep);">Tổng ${c.total_distance_km} km · Chênh lệch tối đa ${c.spread_minutes} phút</div>
                        <div style="margin-top:4px;">${legs}</div>
                    </div>`;
                })
                .join("");

            const pickCandidate = async (idx) => {
                const cand = state.midpointCandidates[idx];
                if (!cand) return;
                resultsEl.querySelectorAll(".midpoint-result-item").forEach((el, i) => el.classList.toggle("active", i === idx));
                const ctx = typeof window.trGetBookingMap === "function" ? window.trGetBookingMap() : null;
                const branchObj = ctx?.currentBranches?.find((b) => Number(b.id) === Number(cand.branch.id));
                if (branchObj && typeof window.selectBranch === "function") {
                    window.selectBranch(branchObj, { silent: true, fitRoute: false });
                }
                if (idx === 0 && Array.isArray(res.top_routes) && res.top_routes.length) {
                    drawGroupRoutesOnMap(res.top_routes, cand.branch);
                } else {
                    try {
                        const routeRes = await api.post(`/customer/branches/${cand.branch.id}/group-routes`, membersPayload);
                        drawGroupRoutesOnMap(routeRes.routes, cand.branch);
                    } catch {
                        // ignore
                    }
                }
            };

            resultsEl.querySelectorAll("[data-mid-idx]").forEach((card) => {
                card.addEventListener("click", () => {
                    void pickCandidate(Number(card.dataset.midIdx));
                });
            });
            await pickCandidate(0);
            notify(`Đã tìm thấy điểm hẹn cân bằng nhất: ${state.midpointCandidates[0].branch.name}!`, "success");
        } catch (err) {
            if (resultsEl) resultsEl.innerHTML = `<p>${esc(err.message || "Lỗi tìm điểm hẹn nhóm.")}</p>`;
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    /* ===================== #2 TICKET QR & CALENDAR ===================== */
    function renderTicketQrSection(resData) {
        const sec = document.getElementById("ticket-qr-section");
        const box = document.getElementById("ticket-qr-box");
        const gcal = document.getElementById("ticket-gcal-link");
        const ics = document.getElementById("ticket-ics-link");
        if (!sec || !box) return;

        const code = resData.checkin_code || `TR-${String(resData.id || "").padStart(6, "0")}`;
        sec.hidden = false;
        if (window.TRQr) {
            window.TRQr.renderQrBox(
                box,
                JSON.stringify({ code, id: resData.id, branch: resData.branch_name || "" }),
                `Mã check-in: ${code}`
            );
            if (gcal) {
                gcal.href = window.TRQr.googleCalendarUrl({
                    title: `Đặt bàn tại ${resData.restaurant_name || resData.branch_name || "TableReserve"} (${code})`,
                    startIso: resData.raw_time,
                    location: resData.branch_address || "",
                    details: `Mã Check-in: ${code} • ${resData.guest_count || 2} khách`,
                });
            }
            if (ics && typeof resData.id === "number") {
                ics.hidden = false;
                ics.href = window.TRQr.icsDownloadUrl(resData.id, code);
            } else if (ics) {
                ics.hidden = true;
            }
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        void loadVouchersAndLoyalty();
        if (document.getElementById("group-midpoint-section")) {
            renderMidpointMembers();
        }

        document.getElementById("fp-zoom-in")?.addEventListener("click", () => {
            fpZoom = Math.min(200, fpZoom + 20);
            applyFloorPlanZoom();
        });
        document.getElementById("fp-zoom-out")?.addEventListener("click", () => {
            fpZoom = Math.max(80, fpZoom - 20);
            applyFloorPlanZoom();
        });
        let fpResizeTimer = null;
        window.addEventListener("resize", () => {
            clearTimeout(fpResizeTimer);
            fpResizeTimer = setTimeout(() => {
                if (state.floorPlanData) renderFloorPlanSvg();
            }, 160);
        });

        document.getElementById("btn-toggle-midpoint")?.addEventListener("click", (e) => {
            const body = document.getElementById("midpoint-body");
            if (!body) return;
            body.hidden = !body.hidden;
            e.currentTarget.textContent = body.hidden ? "Mở công cụ nhóm" : "Thu gọn";
        });
        document.getElementById("btn-add-member")?.addEventListener("click", () => {
            if (state.midpointMembers.length >= 6) {
                notify("Tối đa 6 điểm xuất phát.", "warning");
                return;
            }
            const nextPreset = state.midpointMembers.length % HANOI_PRESETS.length;
            state.midpointMembers.push({
                label: `Bạn ${String.fromCharCode(65 + state.midpointMembers.length)}`,
                presetIdx: nextPreset,
                lat: HANOI_PRESETS[nextPreset].lat,
                lng: HANOI_PRESETS[nextPreset].lng,
                address: HANOI_PRESETS[nextPreset].label,
            });
            renderMidpointMembers();
        });
        document.getElementById("btn-find-midpoint")?.addEventListener("click", runGroupMidpointSearch);

        document.getElementById("btn-book-join-waitlist")?.addEventListener("click", handleJoinWaitlistFromBook);
        document.getElementById("btn-apply-voucher")?.addEventListener("click", () => {
            void applyVoucherCode(document.getElementById("voucher-code-input")?.value);
        });
        document.getElementById("btn-clear-voucher")?.addEventListener("click", () => {
            state.appliedVoucher = null;
            if (window.bookingState) window.bookingState.voucherCode = "";
            localStorage.removeItem("tr-pending-voucher");
            const input = document.getElementById("voucher-code-input");
            if (input) input.value = "";
            document.getElementById("btn-clear-voucher").hidden = true;
            document.getElementById("voucher-status-msg").textContent = "";
            document.querySelectorAll(".voucher-chip-btn.active").forEach((b) => b.classList.remove("active"));
            updateCostAndDeposit();
        });

        window.addEventListener("tr:branch-selected", (e) => {
            const branch = e.detail;
            if (!branch) return;
            syncWaitlistBanner(branch);
            void loadFloorPlan(branch.id);
            connectFloorPlanWs(branch.id);
            if (document.getElementById("preorder-menu-grid")) {
                void loadBranchMenu(branch.id);
            }
        });

        window.addEventListener("tr:booking-state-changed", () => {
            renderFloorPlanSvg();
            updateCostAndDeposit();
        });

        window.addEventListener("tr:ticket-opened", (e) => {
            if (e.detail) renderTicketQrSection(e.detail);
        });

        const initGuests = Number(new URLSearchParams(location.search).get("guests"));
        if (initGuests > 0 && window.bookingState) {
            window.bookingState.guestCount = Math.min(20, initGuests);
            const gVal = document.getElementById("guest-counter-val");
            if (gVal) gVal.textContent = String(window.bookingState.guestCount);
        }

        if (window.bookingState?.selectedBranch) {
            syncWaitlistBanner(window.bookingState.selectedBranch);
            void loadFloorPlan(window.bookingState.selectedBranch.id);
            connectFloorPlanWs(window.bookingState.selectedBranch.id);
            if (document.getElementById("preorder-menu-grid")) {
                void loadBranchMenu(window.bookingState.selectedBranch.id);
            }
        }
    });
})();
