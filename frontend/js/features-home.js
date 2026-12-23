/**
 * features-home.js — Tính năng #5 (Trợ lý tìm quán), #6 (Lọc thời gian đi & Bản đồ xu hướng),
 * #7 (Hàng chờ thông minh), #8 (Yêu thích & Bình chọn nhóm) và #9 (Mã ưu đãi) trên customer/home.html
 */

(function () {
    const state = {
        driveMaxMinutes: 0,
        driveOrigin: { lat: 21.0285, lng: 105.8542 },
        driveMatches: new Map(), // branch_id -> { distance_km, estimated_time_minutes }
        favoritesByBranch: new Map(), // branch_id -> collection_name
        onlyFavorites: false,
        activeCollection: "ALL",
        pollPickedIds: [],
        pollTab: "create", // 'create' | 'mine'
        heatmapVisible: false,
        heatmapMap: null,
        heatmapLayer: null,
        trendRedrawTimer: null,
        waitlistTargetBranch: null,
        favTargetBranch: null,
    };

    function notify(msg, type = "info") {
        if (typeof window.showToast === "function") {
            window.showToast(msg, type);
        } else {
            alert(msg);
        }
    }

    function refreshHomeGridIfReady() {
        if (typeof window.renderHomeGrid === "function") {
            window.renderHomeGrid();
        }
    }

    function getAllBranches() {
        return window.homeState && Array.isArray(window.homeState.branches) ? window.homeState.branches : [];
    }

    function computeAverageRating(branches) {
        const rated = branches
            .map((b) => Number(b.average_rating))
            .filter((r) => Number.isFinite(r) && r > 0);
        if (!rated.length) return 4.1;
        return rated.reduce((s, r) => s + r, 0) / rated.length;
    }

    /* ===================== CARD HOOKS (#6, #8) ===================== */
    window.trHomeCardThumbExtra = function (branch) {
        const bid = Number(branch.id);
        const isFav = state.favoritesByBranch.has(bid);
        return `<div class="card-thumb-actions">
            <button type="button" class="thumb-action-btn${isFav ? " is-fav" : ""}" data-fav-branch="${bid}"
                title="${isFav ? "Đã lưu trong bộ sưu tập" : "Lưu quán yêu thích"}">♥</button>
        </div>`;
    };

    window.trHomeCardDriveBadge = function (branch) {
        const hit = state.driveMatches.get(Number(branch.id));
        if (!hit) return "";
        return `<span aria-hidden="true">•</span><span class="drive-meta-chip">🛵 ${Number(hit.distance_km).toFixed(1)} km (~${hit.estimated_time_minutes}p)</span>`;
    };

    window.trHomeExtraFilter = function (branch) {
        const bid = Number(branch.id);
        if (state.driveMaxMinutes > 0 && !state.driveMatches.has(bid)) {
            return false;
        }
        if (state.onlyFavorites) {
            if (!state.favoritesByBranch.has(bid)) return false;
            if (state.activeCollection !== "ALL" && state.favoritesByBranch.get(bid) !== state.activeCollection) {
                return false;
            }
        }
        return true;
    };

    /* ===================== #9 PROMO VOUCHER CARDS (UPRIGHT PHOTO CAROUSEL) ===================== */
    function initPromoVoucherCards() {
        const track = document.getElementById("promo-carousel-track");
        const prevBtn = document.getElementById("promo-prev");
        const nextBtn = document.getElementById("promo-next");
        const progressFill = document.getElementById("promo-progress-fill");

        document.querySelectorAll(".promo-vcard[data-voucher], .promo-card[data-voucher]").forEach((card) => {
            const pick = () => {
                if (card.dataset.justDragged === "1") {
                    card.dataset.justDragged = "0";
                    return;
                }
                const code = card.dataset.voucher;
                if (!code) return;
                localStorage.setItem("tr-pending-voucher", code);
                if (navigator.clipboard?.writeText) {
                    navigator.clipboard.writeText(code).catch(() => {});
                }
                notify(`Đã lưu mã ưu đãi ${code}! Mã sẽ tự động điền sẵn khi bạn Đặt bàn.`, "success");
            };
            card.addEventListener("click", pick);
            card.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    pick();
                }
            });
        });

        if (!track) return;

        const updateCarouselUI = () => {
            const maxScroll = Math.max(0, track.scrollWidth - track.clientWidth);
            if (prevBtn) prevBtn.disabled = track.scrollLeft <= 4;
            if (nextBtn) nextBtn.disabled = maxScroll <= 4 || track.scrollLeft >= maxScroll - 4;
            if (progressFill) {
                const ratio = maxScroll <= 4 ? 1 : 0.25 + 0.75 * (track.scrollLeft / maxScroll);
                progressFill.style.width = `${Math.min(100, Math.round(ratio * 100))}%`;
            }
        };

        prevBtn?.addEventListener("click", () => {
            track.scrollBy({ left: -272, behavior: "smooth" });
        });
        nextBtn?.addEventListener("click", () => {
            track.scrollBy({ left: 272, behavior: "smooth" });
        });
        track.addEventListener("scroll", updateCarouselUI, { passive: true });
        window.addEventListener("resize", updateCarouselUI);

        // Hỗ trợ kéo chuột qua lại trên máy tính
        let isDown = false;
        let startX = 0;
        let startScroll = 0;
        let dragged = false;
        track.addEventListener("pointerdown", (e) => {
            if (e.pointerType !== "mouse") return;
            isDown = true;
            dragged = false;
            startX = e.clientX;
            startScroll = track.scrollLeft;
        });
        window.addEventListener("pointermove", (e) => {
            if (!isDown) return;
            const dx = e.clientX - startX;
            if (Math.abs(dx) > 6) {
                dragged = true;
                track.classList.add("is-dragging");
            }
            if (dragged) {
                track.scrollLeft = startScroll - dx;
            }
        });
        window.addEventListener("pointerup", () => {
            if (!isDown) return;
            isDown = false;
            track.classList.remove("is-dragging");
            if (dragged) {
                track.querySelectorAll(".promo-vcard").forEach((c) => {
                    c.dataset.justDragged = "1";
                });
                window.setTimeout(() => {
                    track.querySelectorAll(".promo-vcard").forEach((c) => {
                        c.dataset.justDragged = "0";
                    });
                }, 60);
            }
        });

        updateCarouselUI();
    }

    function hydratePromoCardPhotos(branches) {
        const cards = Array.from(document.querySelectorAll(".promo-vcard[data-voucher]"));
        if (!cards.length || !Array.isArray(branches) || !branches.length) return;

        const used = new Set();
        const photoBranches = branches
            .filter((b) => {
                const url = (Array.isArray(b.photos) && b.photos[0]) || b.image_url || "";
                return typeof url === "string" && url.startsWith("http");
            })
            .sort((a, b) => (Number(b.average_rating) || 0) - (Number(a.average_rating) || 0));

        cards.forEach((card) => {
            const pick = photoBranches.find((b) => {
                const url = (Array.isArray(b.photos) && b.photos[0]) || b.image_url || "";
                return !used.has(url);
            });
            if (!pick) return;
            const url = (Array.isArray(pick.photos) && pick.photos[0]) || pick.image_url;
            used.add(url);
            const img = card.querySelector(".promo-vcard-bg");
            const place = card.querySelector(".promo-vcard-place");
            if (img && url) {
                const fallback = img.getAttribute("src");
                img.referrerPolicy = "no-referrer";
                img.onerror = () => {
                    img.onerror = null;
                    if (fallback) img.src = fallback;
                };
                img.src = url;
                img.alt = pick.name || img.alt;
            }
            if (place && pick.name) {
                place.textContent = `📍 ${pick.name}`;
            }
        });
    }

    /* ===================== #5 SMART CONCIERGE ===================== */
    async function runConcierge(queryText) {
        const out = document.getElementById("concierge-output");
        if (!out) return;
        const q = (queryText || "").trim();
        if (q.length < 2) {
            notify("Hãy nhập nhu cầu tìm quán của bạn.", "warning");
            return;
        }
        out.hidden = false;
        out.innerHTML = `<div class="concierge-reply">⏳ Đang phân tích yêu cầu và tìm quán phù hợp…</div>`;
        try {
            const res = await api.post("/customer/concierge", {
                query: q,
                user_lat: state.driveOrigin.lat,
                user_lng: state.driveOrigin.lng,
                limit: 6,
            });
            const guestHint = res.parsed_filters?.guest_count ? `&guests=${res.parsed_filters.guest_count}` : "";
            const cardsHtml = (res.results || [])
                .map((b) => {
                    const img = (b.photos && b.photos[0]) || b.image_url || b.fallback_image_url || HOME_FALLBACK_IMG;
                    const rating = b.average_rating ? `★ ${Number(b.average_rating).toFixed(1)}` : "★ Mới";
                    return `<a class="concierge-mini-card" href="book.html?branch=${b.id}${guestHint}" style="text-decoration:none;">
                        <img src="${homeEscape(img)}" alt="${homeEscape(b.name)}" referrerpolicy="no-referrer"
                            onerror="this.onerror=null;this.src='${homeEscape(b.fallback_image_url || HOME_FALLBACK_IMG)}'">
                        <span class="concierge-mini-info">
                            <strong>${homeEscape(b.name)}</strong>
                            <span class="concierge-mini-meta">${rating} · 🛵 ${b.distance_km} km (~${b.estimated_time_minutes}p)</span>
                            <span class="concierge-mini-meta">Còn ${b.available_tables} bàn · ${homeEscape(b.address)}</span>
                        </span>
                    </a>`;
                })
                .join("");

            const replyHtml = homeEscape(res.reply || "").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
            out.innerHTML = `
                <div class="concierge-reply">${replyHtml}</div>
                <div class="concierge-results-grid">${cardsHtml}</div>
            `;
        } catch (err) {
            out.innerHTML = `<div class="concierge-reply">Không tìm được gợi ý: ${homeEscape(err.message || "Lỗi kết nối")}</div>`;
        }
    }

    function initConcierge() {
        const form = document.getElementById("concierge-form");
        const input = document.getElementById("concierge-input");
        if (form && input) {
            form.addEventListener("submit", (e) => {
                e.preventDefault();
                void runConcierge(input.value);
            });
        }
        document.querySelectorAll(".concierge-prompt-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (input) input.value = btn.dataset.prompt || "";
                void runConcierge(btn.dataset.prompt || "");
            });
        });
    }

    /* ===================== #6 DRIVE-TIME RADIUS & BẢN ĐỒ XU HƯỚNG ===================== */
    async function applyDriveTimeFilter(maxMinutes) {
        state.driveMaxMinutes = maxMinutes;
        document.querySelectorAll("[data-drive-min]").forEach((btn) => {
            btn.classList.toggle("active", Number(btn.dataset.driveMin) === maxMinutes);
        });
        if (maxMinutes <= 0) {
            state.driveMatches.clear();
            if (window.homeState) window.homeState.page = 1;
            refreshHomeGridIfReady();
            return;
        }
        try {
            const data = await api.get(
                `/customer/branches/within-drive?lat=${state.driveOrigin.lat}&lng=${state.driveOrigin.lng}&max_minutes=${maxMinutes}`
            );
            state.driveMatches.clear();
            (data.matches || []).forEach((m) => {
                state.driveMatches.set(Number(m.branch_id), m);
            });
            if (window.homeState) window.homeState.page = 1;
            refreshHomeGridIfReady();
            notify(`Tìm thấy ${state.driveMatches.size} nhà hàng đi xe ≤ ${maxMinutes} phút.`, "info");
        } catch (err) {
            notify(err.message || "Không lọc được theo thời gian di chuyển.", "danger");
        }
    }

    let _heatPalette = null;
    function getHeatPalette() {
        if (_heatPalette) return _heatPalette;
        const c = document.createElement("canvas");
        c.width = 256;
        c.height = 1;
        const g = c.getContext("2d");
        const grad = g.createLinearGradient(0, 0, 256, 0);
        grad.addColorStop(0.0, "rgba(34, 197, 94, 0)");
        grad.addColorStop(0.22, "rgba(34, 197, 94, 0.45)");
        grad.addColorStop(0.48, "rgba(234, 179, 8, 0.68)");
        grad.addColorStop(0.74, "rgba(249, 115, 22, 0.82)");
        grad.addColorStop(1.0, "rgba(220, 38, 38, 0.92)");
        g.fillStyle = grad;
        g.fillRect(0, 0, 256, 1);
        _heatPalette = g.getImageData(0, 0, 256, 1).data;
        return _heatPalette;
    }

    function createMiniRedPinIcon(isFeatured = true) {
        const fill = isFeatured ? "#d32f2f" : "#e65100";
        return L.divIcon({
            className: "mini-red-pin-marker",
            html: `<svg width="18" height="24" viewBox="0 0 24 32" aria-hidden="true"><path d="M12 1.5C6.5 1.5 2 6 2 11.5c0 7.4 10 18.8 10 18.8s10-11.4 10-18.8C22 6 17.5 1.5 12 1.5z" fill="${fill}" stroke="#ffffff" stroke-width="2"/><circle cx="12" cy="11.5" r="3.6" fill="#ffffff"/></svg>`,
            iconSize: [18, 24],
            iconAnchor: [9, 23],
            popupAnchor: [0, -20],
        });
    }

    function renderThermalHeatmapLayer(branches, avgRating) {
        if (!state.heatmapMap || typeof L === "undefined") return;
        const map = state.heatmapMap;
        const pane = map.getPanes().overlayPane;
        if (!pane) return;

        let canvas = state.heatCanvas;
        if (!canvas) {
            canvas = document.createElement("canvas");
            canvas.className = "tr-heat-canvas leaflet-zoom-hide";
            pane.appendChild(canvas);
            state.heatCanvas = canvas;
        }

        const size = map.getSize();
        if (!size || size.x <= 0 || size.y <= 0) return;
        canvas.width = size.x;
        canvas.height = size.y;
        const topLeft = map.containerPointToLayerPoint([0, 0]);
        L.DomUtil.setPosition(canvas, topLeft);

        const off = document.createElement("canvas");
        off.width = size.x;
        off.height = size.y;
        const octx = off.getContext("2d");

        const zoom = map.getZoom();
        const radius = zoom <= 11 ? 18 : zoom <= 13 ? 25 : zoom <= 15 ? 34 : 42;
        const bounds = map.getBounds().pad(0.15);

        for (let i = 0; i < branches.length; i += 1) {
            const b = branches[i];
            const lat = Number(b.latitude);
            const lng = Number(b.longitude);
            if (!Number.isFinite(lat) || !Number.isFinite(lng) || !bounds.contains([lat, lng])) continue;
            const pt = map.latLngToContainerPoint([lat, lng]);
            const rating = Number(b.average_rating) || avgRating;
            const rev = Number(b.reviews_count) || 20;
            const weight = Math.min(
                0.85,
                Math.max(0.24, ((rating - 3.0) / 2.0) * 0.45 + Math.log10(rev + 10) * 0.14)
            );
            const grad = octx.createRadialGradient(pt.x, pt.y, 0, pt.x, pt.y, radius);
            grad.addColorStop(0, `rgba(0,0,0,${weight.toFixed(3)})`);
            grad.addColorStop(0.55, `rgba(0,0,0,${(weight * 0.4).toFixed(3)})`);
            grad.addColorStop(1, "rgba(0,0,0,0)");
            octx.fillStyle = grad;
            octx.beginPath();
            octx.arc(pt.x, pt.y, radius, 0, Math.PI * 2);
            octx.fill();
        }

        const imgData = octx.getImageData(0, 0, size.x, size.y);
        const pixels = imgData.data;
        const pal = getHeatPalette();
        for (let p = 0; p < pixels.length; p += 4) {
            const alpha = pixels[p + 3];
            if (alpha > 0) {
                const idx = alpha * 4;
                pixels[p] = pal[idx];
                pixels[p + 1] = pal[idx + 1];
                pixels[p + 2] = pal[idx + 2];
                pixels[p + 3] = Math.round(pal[idx + 3] * 0.85);
            }
        }
        const ctx = canvas.getContext("2d");
        ctx.clearRect(0, 0, size.x, size.y);
        ctx.putImageData(imgData, 0, 0);
    }

    function drawTrendMap() {
        if (!state.heatmapMap || typeof L === "undefined") return;
        if (!state.heatmapLayer) {
            state.heatmapLayer = L.layerGroup().addTo(state.heatmapMap);
        }
        state.heatmapLayer.clearLayers();

        const branches = getAllBranches();
        const statusEl = document.getElementById("trend-map-status");
        if (!branches.length) {
            if (statusEl) statusEl.textContent = "Đang tải dữ liệu nhà hàng…";
            return;
        }

        const avgRating = computeAverageRating(branches);
        renderThermalHeatmapLayer(branches, avgRating);

        const zoom = state.heatmapMap.getZoom();
        const bounds = state.heatmapMap.getBounds().pad(0.08);
        const zoomedOut = zoom < 14;

        let visible = branches.filter((b) => {
            const lat = Number(b.latitude);
            const lng = Number(b.longitude);
            if (!Number.isFinite(lat) || !Number.isFinite(lng)) return false;
            if (!bounds.contains([lat, lng])) return false;
            if (zoomedOut) {
                const r = Number(b.average_rating);
                return Number.isFinite(r) && r > avgRating;
            }
            return true;
        });

        // Khi thu nhỏ chỉ giữ các quán nổi bật đánh giá cao hơn trung bình để bản đồ nhẹ, mượt
        if (zoomedOut) {
            visible.sort((a, b) => {
                const rd = (Number(b.average_rating) || 0) - (Number(a.average_rating) || 0);
                if (rd !== 0) return rd;
                return (Number(b.reviews_count) || 0) - (Number(a.reviews_count) || 0);
            });
            if (visible.length > 120) visible = visible.slice(0, 120);
        } else if (visible.length > 220) {
            visible = visible.slice(0, 220);
        }

        visible.forEach((b) => {
            const lat = Number(b.latitude);
            const lng = Number(b.longitude);
            const rating = Number(b.average_rating) || avgRating;
            const isTop = rating > avgRating;

            const pin = L.marker([lat, lng], {
                icon: createMiniRedPinIcon(isTop),
            }).addTo(state.heatmapLayer);

            const thumb = (Array.isArray(b.photos) && b.photos[0]) || b.image_url || b.fallback_image_url || HOME_FALLBACK_IMG;
            pin.bindPopup(
                `<div style="min-width:190px;font-family:inherit;">
                    <img src="${homeEscape(thumb)}" referrerpolicy="no-referrer" alt=""
                        style="width:100%;height:88px;object-fit:cover;border-radius:8px;margin-bottom:6px;">
                    <strong style="display:block;font-size:0.9rem;">${homeEscape(b.name)}</strong>
                    <div style="font-size:0.78rem;color:#6b5e57;margin:2px 0 4px;">${homeEscape(b.address)}</div>
                    <div style="font-size:0.8rem;margin-bottom:6px;"><strong>★ ${rating.toFixed(1)}</strong> · Còn ${b.available_tables} bàn</div>
                    <a href="book.html?branch=${b.id}" style="color:#b83227;font-weight:700;text-decoration:none;">Đặt bàn ngay →</a>
                </div>`
            );
        });

        if (statusEl) {
            statusEl.textContent = zoomedOut
                ? `Bản đồ nhiệt ${branches.length} quán · Hiện ${visible.length} ghim nổi bật (> ${avgRating.toFixed(1)}★) · Phóng to để xem thêm`
                : `Bản đồ nhiệt & ${visible.length} ghim trong khu vực`;
        }
    }

    function scheduleTrendRedraw() {
        if (!state.heatmapVisible) return;
        clearTimeout(state.trendRedrawTimer);
        state.trendRedrawTimer = setTimeout(drawTrendMap, 70);
    }

    function initHeatmapAndDriveBar() {
        const originSelect = document.getElementById("drive-origin-select");
        if (originSelect) {
            originSelect.addEventListener("change", () => {
                const val = originSelect.value;
                if (val === "geo") {
                    if (!navigator.geolocation) {
                        notify("Trình duyệt không hỗ trợ định vị.", "warning");
                        return;
                    }
                    navigator.geolocation.getCurrentPosition(
                        (pos) => {
                            state.driveOrigin = { lat: pos.coords.latitude, lng: pos.coords.longitude };
                            if (state.driveMaxMinutes > 0) void applyDriveTimeFilter(state.driveMaxMinutes);
                        },
                        () => notify("Không lấy được vị trí GPS, giữ nguyên điểm xuất phát.", "warning")
                    );
                    return;
                }
                const [lat, lng] = val.split(",").map(Number);
                if (Number.isFinite(lat) && Number.isFinite(lng)) {
                    state.driveOrigin = { lat, lng };
                    if (state.driveMaxMinutes > 0) void applyDriveTimeFilter(state.driveMaxMinutes);
                }
            });
        }

        document.querySelectorAll("[data-drive-min]").forEach((btn) => {
            btn.addEventListener("click", () => {
                void applyDriveTimeFilter(Number(btn.dataset.driveMin || 0));
            });
        });

        const toggleTrendBtn = document.getElementById("btn-toggle-heatmap");
        const trendWrap = document.getElementById("home-heatmap-wrap");
        if (toggleTrendBtn && trendWrap) {
            toggleTrendBtn.addEventListener("click", () => {
                state.heatmapVisible = !state.heatmapVisible;
                trendWrap.hidden = !state.heatmapVisible;
                toggleTrendBtn.classList.toggle("active", state.heatmapVisible);
                if (state.heatmapVisible) {
                    if (typeof L === "undefined") {
                        notify("Chưa nạp được thư viện bản đồ Leaflet.", "danger");
                        return;
                    }
                    if (!state.heatmapMap) {
                        state.heatmapMap = L.map("home-heatmap-canvas-map", {
                            preferCanvas: true,
                        }).setView([21.0285, 105.8442], 12);
                        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
                            maxZoom: 19,
                            attribution: "&copy; OpenStreetMap",
                        }).addTo(state.heatmapMap);
                        state.heatmapMap.on("zoomend moveend", scheduleTrendRedraw);
                    }
                    setTimeout(() => {
                        state.heatmapMap?.invalidateSize();
                        drawTrendMap();
                    }, 90);
                }
            });
        }
    }

    /* ===================== #8 FAVORITES & GROUP POLL STUDIO ===================== */
    async function loadFavorites() {
        if (typeof getToken !== "function" || !getToken()) return;
        try {
            const data = await api.get("/customer/favorites");
            state.favoritesByBranch.clear();
            (data.items || []).forEach((it) => {
                state.favoritesByBranch.set(Number(it.branch_id), it.collection_name);
            });
            const countPill = document.getElementById("fav-count-pill");
            if (countPill) countPill.textContent = String(state.favoritesByBranch.size);

            const colSel = document.getElementById("fav-collection-select");
            if (colSel) {
                const cols = (data.collections || []).map((c) => c.name);
                colSel.innerHTML = `<option value="ALL">Tất cả bộ sưu tập</option>` +
                    cols.map((c) => `<option value="${homeEscape(c)}">${homeEscape(c)}</option>`).join("");
                colSel.hidden = !state.onlyFavorites;
            }
            refreshHomeGridIfReady();
        } catch {
            // ignore when guest
        }
    }

    function openFavoriteModal(branchId) {
        if (typeof getToken !== "function" || !getToken()) {
            notify("Vui lòng đăng nhập để lưu quán yêu thích.", "warning");
            return;
        }
        const branch = getAllBranches().find((b) => Number(b.id) === Number(branchId));
        if (!branch) return;
        state.favTargetBranch = branch;

        const modal = document.getElementById("fav-modal");
        const title = document.getElementById("fav-branch-title");
        const input = document.getElementById("fav-custom-col");
        const remBtn = document.getElementById("fav-remove-btn");
        if (title) title.textContent = branch.name;
        const currentCol = state.favoritesByBranch.get(Number(branch.id));
        if (input) input.value = currentCol || "Quán ruột Hà Nội";
        if (remBtn) remBtn.hidden = !currentCol;
        if (modal) modal.hidden = false;
    }

    async function saveFavorite() {
        if (!state.favTargetBranch) return;
        const col = document.getElementById("fav-custom-col")?.value.trim() || "Yêu thích";
        try {
            await api.post("/customer/favorites", {
                branch_id: Number(state.favTargetBranch.id),
                collection_name: col,
            });
            document.getElementById("fav-modal").hidden = true;
            await loadFavorites();
            notify(`Đã lưu "${state.favTargetBranch.name}" vào bộ sưu tập "${col}".`, "success");
        } catch (err) {
            notify(err.message || "Không lưu được yêu thích.", "danger");
        }
    }

    async function removeFavorite() {
        if (!state.favTargetBranch) return;
        try {
            await api.delete(`/customer/favorites/${state.favTargetBranch.id}`);
            document.getElementById("fav-modal").hidden = true;
            await loadFavorites();
            notify(`Đã bỏ lưu "${state.favTargetBranch.name}".`, "info");
        } catch (err) {
            notify(err.message || "Không bỏ lưu được.", "danger");
        }
    }

    function updatePollCountPill() {
        const el = document.getElementById("poll-pick-count");
        if (el) el.textContent = String(state.pollPickedIds.length);
    }

    function togglePollPick(branchId) {
        const bid = Number(branchId);
        const idx = state.pollPickedIds.indexOf(bid);
        if (idx >= 0) {
            state.pollPickedIds.splice(idx, 1);
        } else {
            if (state.pollPickedIds.length >= 6) {
                notify("Mỗi bảng bình chọn tối đa 6 quán.", "warning");
                return;
            }
            state.pollPickedIds.push(bid);
        }
        updatePollCountPill();
        refreshHomeGridIfReady();
    }

    async function renderPollVoteView(shareCode) {
        const modal = document.getElementById("poll-modal");
        const body = document.getElementById("poll-modal-body");
        if (!modal || !body) return;
        modal.hidden = false;
        body.innerHTML = `<p style="padding:12px 0;">⏳ Đang tải bảng bình chọn nhóm <strong>${homeEscape(shareCode)}</strong>…</p>`;
        try {
            const poll = await api.get(`/restaurants/polls/${encodeURIComponent(shareCode)}`);
            const user = typeof getUser === "function" ? getUser() : null;
            const defaultVoter = (user && typeof displayName === "function" ? displayName(user) : "") || localStorage.getItem("tr-poll-voter") || "Bạn";
            const shareUrl = `${location.origin}${location.pathname}?poll=${poll.share_code}`;
            const totalVotes = Math.max(0, Number(poll.total_votes) || 0);
            const maxVotes = Math.max(1, ...(poll.options || []).map((o) => Number(o.vote_count) || 0));

            const optionsHtml = (poll.options || [])
                .map((opt) => {
                    const b = opt.branch;
                    const img = (b.photos && b.photos[0]) || b.image_url || b.fallback_image_url || HOME_FALLBACK_IMG;
                    const vCount = Number(opt.vote_count) || 0;
                    const pct = totalVotes > 0 ? Math.round((vCount / totalVotes) * 100) : 0;
                    const isLeader = vCount > 0 && vCount === maxVotes;
                    const votersText = opt.voters?.length ? `Người chọn: ${opt.voters.join(", ")}` : "Chưa có ai bình chọn";
                    const rating = b.average_rating ? `★ ${Number(b.average_rating).toFixed(1)}` : "★ Mới";
                    return `<div class="poll-vote-card${isLeader ? " is-leader" : ""}">
                        <div class="poll-vote-row">
                            <img src="${homeEscape(img)}" alt="${homeEscape(b.name)}" referrerpolicy="no-referrer"
                                onerror="this.onerror=null;this.src='${homeEscape(b.fallback_image_url || HOME_FALLBACK_IMG)}'">
                            <div class="poll-vote-info">
                                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                                    <strong>${homeEscape(b.name)}</strong>
                                    ${isLeader ? `<span class="poll-leader-badge">👑 Dẫn đầu</span>` : ""}
                                </div>
                                <div class="concierge-mini-meta">${rating} · ${homeEscape(b.address)}</div>
                                <div class="concierge-mini-meta">${homeEscape(votersText)}</div>
                            </div>
                            <div class="poll-vote-actions">
                                <strong style="color:var(--brand-deep);font-size:0.95rem;">${vCount} phiếu (${pct}%)</strong>
                                <div style="display:flex;gap:6px;">
                                    <button type="button" class="btn-primary btn-vote-opt" data-vote-branch="${b.id}" style="padding:6px 12px;font-size:0.8rem;">👍 Bình chọn</button>
                                    <a class="btn-mini-outline" href="book.html?branch=${b.id}">Đặt bàn</a>
                                </div>
                            </div>
                        </div>
                        <div class="poll-vote-bar-track"><div class="poll-vote-bar-fill" style="width:${pct}%"></div></div>
                    </div>`;
                })
                .join("");

            body.innerHTML = `
                <div class="poll-studio-tabs">
                    <button type="button" class="pro-pill-btn" id="poll-back-builder">← Tạo bình chọn khác</button>
                    <span style="margin-left:auto;font-size:0.82rem;color:var(--muted);">Tổng cộng <strong>${totalVotes}</strong> lượt bình chọn</span>
                </div>
                <div class="poll-hero-summary">
                    <h4 style="margin:0 0 4px;font-size:1.08rem;">${homeEscape(poll.title)}</h4>
                    <span style="font-size:0.84rem;color:var(--muted);">Tạo bởi <strong>${homeEscape(poll.creator_name)}</strong>${poll.event_time_text ? ` · 🕒 ${homeEscape(poll.event_time_text)}` : ""} · Mã phòng: <strong>${poll.share_code}</strong></span>
                </div>
                <div class="poll-share-box">
                    <input id="poll-share-url-input" type="text" readonly class="branch-search-input" value="${homeEscape(shareUrl)}" style="flex:1 1 240px;font-size:0.84rem;">
                    <button type="button" id="poll-copy-link-btn" class="btn-primary" style="padding:8px 14px;font-size:0.84rem;">📋 Sao chép link</button>
                    <a href="${homeEscape(shareUrl)}" target="_blank" rel="noopener" class="btn-mini-outline">🔗 Mở tab mới</a>
                </div>
                <div style="display:flex;gap:8px;align-items:center;margin:10px 0 12px;flex-wrap:wrap;">
                    <label for="poll-voter-name" style="font-size:0.84rem;font-weight:700;">Tên của bạn:</label>
                    <input id="poll-voter-name" type="text" class="branch-search-input" value="${homeEscape(defaultVoter)}" placeholder="Nhập tên để bấm bình chọn" style="max-width:240px;">
                </div>
                <div style="display:flex;flex-direction:column;gap:10px;">${optionsHtml}</div>
            `;

            body.querySelector("#poll-back-builder")?.addEventListener("click", () => {
                openPollBuilderModal();
            });
            body.querySelector("#poll-share-url-input")?.addEventListener("click", (e) => {
                e.currentTarget.select();
            });
            body.querySelector("#poll-copy-link-btn")?.addEventListener("click", () => {
                if (navigator.clipboard?.writeText) {
                    navigator.clipboard.writeText(shareUrl).catch(() => {});
                } else {
                    body.querySelector("#poll-share-url-input")?.select();
                    document.execCommand?.("copy");
                }
                notify("Đã sao chép link bình chọn! Gửi link này cho nhóm bạn cùng vote.", "success");
            });
            body.querySelectorAll("[data-vote-branch]").forEach((btn) => {
                btn.addEventListener("click", async () => {
                    const voter = body.querySelector("#poll-voter-name")?.value.trim() || "Bạn";
                    localStorage.setItem("tr-poll-voter", voter);
                    btn.disabled = true;
                    try {
                        await api.post(`/restaurants/polls/${poll.share_code}/vote`, {
                            branch_id: Number(btn.dataset.voteBranch),
                            voter_name: voter,
                        });
                        await renderPollVoteView(poll.share_code);
                    } catch (err) {
                        notify(err.message || "Không gửi được phiếu bình chọn.", "danger");
                        btn.disabled = false;
                    }
                });
            });
        } catch (err) {
            body.innerHTML = `
                <p style="color:#c62828;">${homeEscape(err.message || "Không tìm thấy bảng bình chọn.")}</p>
                <button type="button" class="btn-primary" id="poll-err-back">Tạo bảng bình chọn mới</button>
            `;
            body.querySelector("#poll-err-back")?.addEventListener("click", openPollBuilderModal);
        }
    }

    async function renderMyPollsTab(body) {
        if (typeof getToken !== "function" || !getToken()) {
            body.innerHTML = `<p style="color:var(--muted);">Vui lòng đăng nhập để xem các bình chọn bạn đã tạo.</p>`;
            return;
        }
        body.innerHTML = `<p style="color:var(--muted);">⏳ Đang tải bình chọn đã tạo…</p>`;
        try {
            const polls = await api.get("/customer/polls/mine");
            const listHtml = Array.isArray(polls) && polls.length
                ? polls
                    .map(
                        (p) => `<div class="poll-mine-item">
                            <div>
                                <strong>${homeEscape(p.title)}</strong>
                                <div style="font-size:0.8rem;color:var(--muted);">Mã ${p.share_code} · ${p.options?.length || 0} quán · ${p.total_votes || 0} phiếu</div>
                            </div>
                            <div style="display:flex;gap:6px;">
                                <button type="button" class="btn-primary btn-open-existing-poll" data-code="${homeEscape(p.share_code)}" style="padding:6px 12px;font-size:0.82rem;">Mở &amp; Chia sẻ</button>
                            </div>
                        </div>`
                    )
                    .join("")
                : `<p style="color:var(--muted);">Bạn chưa tạo bảng bình chọn nào. Hãy chuyển sang tab "Tạo bình chọn mới".</p>`;

            body.innerHTML = `
                <div class="poll-studio-tabs">
                    <button type="button" class="pro-pill-btn" data-ptab="create">➕ Tạo bình chọn mới (${state.pollPickedIds.length})</button>
                    <button type="button" class="pro-pill-btn active" data-ptab="mine">📋 Bình chọn đã tạo</button>
                </div>
                <div style="display:flex;flex-direction:column;gap:8px;">${listHtml}</div>
            `;
            body.querySelector("[data-ptab='create']")?.addEventListener("click", () => openPollBuilderModal("create"));
            body.querySelectorAll(".btn-open-existing-poll").forEach((btn) => {
                btn.addEventListener("click", () => void renderPollVoteView(btn.dataset.code));
            });
        } catch (err) {
            body.innerHTML = `<p style="color:#c62828;">${homeEscape(err.message || "Không tải được danh sách bình chọn.")}</p>`;
        }
    }

    function openPollBuilderModal(tab = "create") {
        const modal = document.getElementById("poll-modal");
        const body = document.getElementById("poll-modal-body");
        if (!modal || !body) return;
        modal.hidden = false;
        state.pollTab = tab;

        if (tab === "mine") {
            void renderMyPollsTab(body);
            return;
        }

        const all = getAllBranches();
        if (!all.length) {
            body.innerHTML = `<p style="color:var(--muted);">Đang tải danh sách nhà hàng, vui lòng thử lại sau giây lát…</p>`;
            return;
        }

        // Mặc định chọn sẵn 3 quán nổi bật nếu người dùng chưa tích quán nào
        if (state.pollPickedIds.length === 0) {
            state.pollPickedIds = all.slice(0, 3).map((b) => Number(b.id));
            updatePollCountPill();
            refreshHomeGridIfReady();
        }

        const renderBuilder = () => {
            const pickedBranches = state.pollPickedIds
                .map((id) => all.find((b) => Number(b.id) === Number(id)))
                .filter(Boolean);

            const pickedHtml = pickedBranches.length
                ? pickedBranches
                    .map((b) => `<div class="poll-picked-chip">
                        <span><strong>${homeEscape(b.name)}</strong> <small style="color:var(--muted);">(${homeEscape(b.address)})</small></span>
                        <button type="button" class="btn-mini-outline" data-poll-remove="${b.id}">✕</button>
                    </div>`)
                    .join("")
                : `<p style="font-size:0.84rem;color:var(--muted);margin:4px 0;">Chưa có quán nào. Tìm và bấm "+ Thêm" bên dưới.</p>`;

            const curTitle = body.querySelector("#poll-title-input")?.value || "Tối cuối tuần tụ tập ở đâu?";
            const curTime = body.querySelector("#poll-time-input")?.value || "19:30 Thứ Bảy";
            const curSearch = body.querySelector("#poll-search-input")?.value || "";

            body.innerHTML = `
                <div class="poll-studio-tabs">
                    <button type="button" class="pro-pill-btn active" data-ptab="create">➕ Tạo bình chọn mới (${pickedBranches.length}/6)</button>
                    <button type="button" class="pro-pill-btn" data-ptab="mine">📋 Bình chọn đã tạo</button>
                </div>
                <div class="form-grid-2" style="margin-bottom:10px;">
                    <div class="form-group" style="margin:0;">
                        <label for="poll-title-input">Tên kèo ăn uống</label>
                        <input id="poll-title-input" type="text" class="branch-search-input" value="${homeEscape(curTitle)}">
                    </div>
                    <div class="form-group" style="margin:0;">
                        <label for="poll-time-input">Thời gian dự kiến</label>
                        <input id="poll-time-input" type="text" class="branch-search-input" value="${homeEscape(curTime)}">
                    </div>
                </div>
                <div class="form-group">
                    <label>Các quán tham gia bình chọn (${pickedBranches.length}/6)</label>
                    <div style="display:flex;flex-direction:column;gap:6px;">${pickedHtml}</div>
                </div>
                <div class="form-group">
                    <label for="poll-search-input">Tìm &amp; thêm quán từ ${all.length} chi nhánh</label>
                    <input id="poll-search-input" type="search" class="branch-search-input" value="${homeEscape(curSearch)}" placeholder="Gõ tên quán, món ăn hoặc quận để thêm nhanh...">
                    <div id="poll-search-results" class="poll-search-results"></div>
                </div>
                <div id="poll-builder-error" class="form-alert" hidden style="margin-bottom:10px;"></div>
                <div class="modal-foot" style="padding:8px 0 0;">
                    <button type="button" id="poll-create-submit" class="btn-primary">🔗 Tạo link bình chọn nhóm</button>
                </div>
            `;

            const renderSearchHits = (qText) => {
                const qNorm = typeof homeNormalize === "function" ? homeNormalize(qText) : (qText || "").toLowerCase();
                const listEl = body.querySelector("#poll-search-results");
                if (!listEl) return;
                const candidates = all
                    .filter((b) => {
                        if (state.pollPickedIds.includes(Number(b.id))) return false;
                        if (!qNorm) return true;
                        const hay = typeof homeNormalize === "function" ? homeNormalize(`${b.name} ${b.address}`) : `${b.name} ${b.address}`.toLowerCase();
                        return hay.includes(qNorm);
                    })
                    .slice(0, 8);
                listEl.innerHTML = candidates
                    .map((b) => `<div class="poll-search-hit">
                        <span><strong>${homeEscape(b.name)}</strong> · <small style="color:var(--muted);">${homeEscape(b.address)}</small></span>
                        <button type="button" class="btn-mini-outline" data-poll-add="${b.id}">+ Thêm</button>
                    </div>`)
                    .join("");
                listEl.querySelectorAll("[data-poll-add]").forEach((btn) => {
                    btn.addEventListener("click", () => {
                        const bid = Number(btn.dataset.pollAdd);
                        if (state.pollPickedIds.length >= 6) {
                            notify("Mỗi bảng bình chọn tối đa 6 quán.", "warning");
                            return;
                        }
                        if (!state.pollPickedIds.includes(bid)) {
                            state.pollPickedIds.push(bid);
                            updatePollCountPill();
                            refreshHomeGridIfReady();
                            renderBuilder();
                        }
                    });
                });
            };

            renderSearchHits(curSearch);
            body.querySelector("#poll-search-input")?.addEventListener("input", (e) => {
                renderSearchHits(e.target.value);
            });
            body.querySelector("[data-ptab='mine']")?.addEventListener("click", () => {
                void renderMyPollsTab(body);
            });
            body.querySelectorAll("[data-poll-remove]").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const bid = Number(btn.dataset.pollRemove);
                    state.pollPickedIds = state.pollPickedIds.filter((id) => id !== bid);
                    updatePollCountPill();
                    refreshHomeGridIfReady();
                    renderBuilder();
                });
            });

            body.querySelector("#poll-create-submit")?.addEventListener("click", async () => {
                const errBox = body.querySelector("#poll-builder-error");
                if (typeof getToken !== "function" || !getToken()) {
                    if (errBox) {
                        errBox.hidden = false;
                        errBox.textContent = "Bạn cần đăng nhập tài khoản khách hàng để tạo bình chọn nhóm.";
                    }
                    return;
                }
                if (state.pollPickedIds.length < 2) {
                    if (errBox) {
                        errBox.hidden = false;
                        errBox.textContent = "Vui lòng chọn ít nhất 2 quán để tạo bảng bình chọn.";
                    }
                    return;
                }
                if (errBox) errBox.hidden = true;
                const submitBtn = body.querySelector("#poll-create-submit");
                const title = body.querySelector("#poll-title-input")?.value.trim() || "Bình chọn quán ăn nhóm";
                const timeText = body.querySelector("#poll-time-input")?.value.trim() || "";
                if (submitBtn) {
                    submitBtn.disabled = true;
                    submitBtn.textContent = "Đang tạo link…";
                }
                try {
                    const poll = await api.post("/customer/polls", {
                        title,
                        event_time_text: timeText,
                        branch_ids: state.pollPickedIds,
                    });
                    notify("Đã tạo bảng bình chọn nhóm thành công!", "success");
                    await renderPollVoteView(poll.share_code);
                } catch (err) {
                    if (errBox) {
                        errBox.hidden = false;
                        errBox.textContent = err.message || "Không tạo được bảng bình chọn.";
                    }
                    if (submitBtn) {
                        submitBtn.disabled = false;
                        submitBtn.textContent = "🔗 Tạo link bình chọn nhóm";
                    }
                }
            });
        };

        renderBuilder();
    }

    /* ===================== #7 SMART WAITLIST MODAL & WS ===================== */
    function openWaitlistModal(branchId) {
        if (typeof getToken !== "function" || !getToken()) {
            notify("Vui lòng đăng nhập để đăng ký Hàng chờ thông minh.", "warning");
            return;
        }
        const branch = getAllBranches().find((b) => Number(b.id) === Number(branchId));
        if (!branch) return;
        state.waitlistTargetBranch = branch;

        const modal = document.getElementById("waitlist-modal");
        const label = document.getElementById("waitlist-branch-label");
        const timeEl = document.getElementById("wl-time");
        const phoneEl = document.getElementById("wl-phone");
        const user = typeof getUser === "function" ? getUser() : null;

        if (label) label.textContent = `${branch.name} — ${branch.address}`;
        if (timeEl && !timeEl.value) {
            const d = new Date(Date.now() + 3 * 3600 * 1000);
            timeEl.value = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        }
        if (phoneEl && user?.phone && !phoneEl.value) phoneEl.value = user.phone;
        if (modal) modal.hidden = false;
    }

    function connectCustomerWaitlistWs() {
        const user = typeof getUser === "function" ? getUser() : null;
        const token = typeof getToken === "function" ? getToken() : null;
        if (!user?.id || !token || token === "demo-session-token" || typeof api?.wsUrl !== "function") return;
        try {
            const ws = new WebSocket(api.wsUrl(`/ws/customer/${user.id}`));
            ws.onmessage = (evt) => {
                try {
                    const msg = JSON.parse(evt.data);
                    if (msg.event === "waitlist_table_ready") {
                        notify(`🔔 ${msg.branch_name} vừa có bàn trống! Giữ chỗ ưu tiên ${msg.hold_minutes || 10} phút — vào Lịch sử để nhận bàn ngay.`, "success", 7000);
                    }
                } catch {
                    // ignore
                }
            };
        } catch {
            // ignore
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        initPromoVoucherCards();
        initConcierge();
        initHeatmapAndDriveBar();
        void loadFavorites();
        connectCustomerWaitlistWs();

        const urlPoll = new URLSearchParams(location.search).get("poll");
        if (urlPoll) {
            window.location.href = `group.html?poll=${encodeURIComponent(urlPoll)}`;
            return;
        }

        document.getElementById("restaurant-grid")?.addEventListener("click", (e) => {
            const favBtn = e.target.closest("[data-fav-branch]");
            if (favBtn) {
                e.stopPropagation();
                openFavoriteModal(Number(favBtn.dataset.favBranch));
                return;
            }
            const pollBtn = e.target.closest("[data-poll-pick]");
            if (pollBtn) {
                e.stopPropagation();
                togglePollPick(Number(pollBtn.dataset.pollPick));
                return;
            }
            const wlBtn = e.target.closest("[data-waitlist-branch]");
            if (wlBtn) {
                e.stopPropagation();
                openWaitlistModal(Number(wlBtn.dataset.waitlistBranch));
            }
        });

        const favBtn = document.getElementById("btn-filter-favorites");
        const colSel = document.getElementById("fav-collection-select");
        if (favBtn) {
            favBtn.addEventListener("click", () => {
                state.onlyFavorites = !state.onlyFavorites;
                favBtn.classList.toggle("active", state.onlyFavorites);
                if (colSel) colSel.hidden = !state.onlyFavorites;
                if (window.homeState) window.homeState.page = 1;
                refreshHomeGridIfReady();
            });
        }
        if (colSel) {
            colSel.addEventListener("change", () => {
                state.activeCollection = colSel.value || "ALL";
                if (window.homeState) window.homeState.page = 1;
                refreshHomeGridIfReady();
            });
        }

        document.querySelectorAll("#fav-collection-chips [data-col]").forEach((chip) => {
            chip.addEventListener("click", () => {
                const input = document.getElementById("fav-custom-col");
                if (input) input.value = chip.dataset.col;
            });
        });
        document.getElementById("fav-save-btn")?.addEventListener("click", saveFavorite);
        document.getElementById("fav-remove-btn")?.addEventListener("click", removeFavorite);
        document.getElementById("fav-modal-close")?.addEventListener("click", () => {
            document.getElementById("fav-modal").hidden = true;
        });

        document.getElementById("btn-open-poll-builder")?.addEventListener("click", () => openPollBuilderModal("create"));
        document.getElementById("poll-modal-close")?.addEventListener("click", () => {
            document.getElementById("poll-modal").hidden = true;
        });
        document.getElementById("poll-modal")?.addEventListener("click", (e) => {
            if (e.target.id === "poll-modal") document.getElementById("poll-modal").hidden = true;
        });

        document.getElementById("waitlist-modal-close")?.addEventListener("click", () => {
            document.getElementById("waitlist-modal").hidden = true;
        });
        document.getElementById("waitlist-cancel-btn")?.addEventListener("click", () => {
            document.getElementById("waitlist-modal").hidden = true;
        });
        document.getElementById("waitlist-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            if (!state.waitlistTargetBranch) return;
            try {
                const res = await api.post("/customer/waitlist", {
                    branch_id: Number(state.waitlistTargetBranch.id),
                    guest_count: Number(document.getElementById("wl-guests")?.value || 2),
                    preferred_time: document.getElementById("wl-time")?.value || null,
                    customer_phone: document.getElementById("wl-phone")?.value.trim() || null,
                    note: document.getElementById("wl-note")?.value.trim() || null,
                });
                document.getElementById("waitlist-modal").hidden = true;
                notify(res.detail || "Đã đăng ký hàng chờ!", "success");
            } catch (err) {
                notify(err.message || "Không đăng ký được hàng chờ.", "danger");
            }
        });

        window.addEventListener("tr:home-branches-loaded", (e) => {
            if (state.heatmapVisible) drawTrendMap();
            hydratePromoCardPhotos(e.detail || getAllBranches());
        });
    });
})();
