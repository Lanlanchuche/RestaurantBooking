/**
 * group.js — Trang Bàn Nhóm chuyên biệt (Hẹn nhau ở giữa + Bình chọn quán ăn nhóm bạn)
 */

(function () {
    const HANOI_PRESETS = [
        { label: "Hồ Hoàn Kiếm", lat: 21.0285, lng: 105.8542 },
        { label: "ĐH Bách Khoa Hà Nội", lat: 21.0048, lng: 105.8432 },
        { label: "Cầu Giấy", lat: 21.0362, lng: 105.7906 },
        { label: "Hồ Tây", lat: 21.0585, lng: 105.8226 },
        { label: "Đống Đa (Thái Hà)", lat: 21.0118, lng: 105.8213 },
        { label: "Mỹ Đình", lat: 21.0289, lng: 105.7745 },
        { label: "Thanh Xuân (Royal City)", lat: 21.0033, lng: 105.8152 },
        { label: "Ba Đình (Liễu Giai)", lat: 21.0319, lng: 105.8122 },
    ];

    const MEMBER_COLORS = ["#dc2626", "#2563eb", "#059669", "#d97706", "#7c3aed", "#db2777", "#0891b2", "#65a30d"];
    const FALLBACK_IMG = "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=640&q=80";

    const state = {
        branches: [],
        members: [
            { label: "Bạn A", presetIdx: 1, lat: HANOI_PRESETS[1].lat, lng: HANOI_PRESETS[1].lng, address: HANOI_PRESETS[1].label },
            { label: "Bạn B", presetIdx: 2, lat: HANOI_PRESETS[2].lat, lng: HANOI_PRESETS[2].lng, address: HANOI_PRESETS[2].label },
            { label: "Bạn C", presetIdx: 3, lat: HANOI_PRESETS[3].lat, lng: HANOI_PRESETS[3].lng, address: HANOI_PRESETS[3].label },
        ],
        midpointCandidates: [],
        selectedPollBranchIds: [],
        map: null,
        overlayLayer: null,
        activePollCode: "",
    };

    function esc(text) {
        return String(text == null ? "" : text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function norm(text) {
        return String(text || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .replace(/đ/g, "d")
            .replace(/Đ/g, "D")
            .toLowerCase();
    }

    function notify(msg, type = "info") {
        if (typeof showToast === "function") showToast(msg, type);
    }

    function userInitials(name) {
        const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
        if (!parts.length) return "?";
        if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
        return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }

    function initHeader() {
        const user = typeof getUser === "function" ? getUser() : null;
        const name = (user && typeof displayName === "function" ? displayName(user) : "") || "Khách";
        const avatar = document.getElementById("dash-avatar");
        const nameEl = document.getElementById("dash-user-name");
        if (avatar) avatar.textContent = userInitials(name);
        if (nameEl) nameEl.textContent = name;

        const creatorInput = document.getElementById("poll-creator-input");
        if (creatorInput && !creatorInput.value && name !== "Khách") {
            creatorInput.value = name;
        }
        document.getElementById("btn-logout")?.addEventListener("click", () => {
            if (typeof logout === "function") logout();
        });
    }

    /* ===================== TABS ===================== */
    function switchGroupTab(tab) {
        document.querySelectorAll("[data-group-tab]").forEach((btn) => {
            const active = btn.dataset.groupTab === tab;
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-selected", String(active));
        });
        const midPanel = document.getElementById("group-panel-midpoint");
        const pollPanel = document.getElementById("group-panel-poll");
        if (midPanel) midPanel.hidden = tab !== "midpoint";
        if (pollPanel) pollPanel.hidden = tab !== "poll";
        if (tab === "midpoint" && state.map) {
            window.setTimeout(() => state.map.invalidateSize(), 120);
        }
    }

    function switchPollSubtab(subtab) {
        document.querySelectorAll("[data-poll-subtab]").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.pollSubtab === subtab);
        });
        document.getElementById("poll-view-create").hidden = subtab !== "create";
        document.getElementById("poll-view-mine").hidden = subtab !== "mine";
        document.getElementById("poll-view-vote").hidden = subtab !== "vote";
        if (subtab === "mine") renderMyPolls();
    }

    /* ===================== DATA LOAD ===================== */
    async function loadBranches() {
        setLoading(true, "Đang tải dữ liệu nhà hàng...");
        try {
            const data = await api.get("/customer/branches");
            state.branches = Array.isArray(data) ? data.filter((b) => b.is_active !== false) : [];
        } catch (err) {
            state.branches = [];
            notify(err.message || "Không tải được danh sách nhà hàng.", "danger");
        } finally {
            setLoading(false);
        }
        renderBranchSuggestions("");
    }

    /* ===================== MIDPOINT MAP & MEMBERS ===================== */
    function initMidpointMap() {
        const host = document.getElementById("group-midpoint-map");
        if (!host || typeof L === "undefined" || state.map) return;
        state.map = L.map(host, { preferCanvas: true }).setView([21.0285, 105.8342], 12);
        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 19,
            attribution: "&copy; OpenStreetMap",
        }).addTo(state.map);
        state.overlayLayer = L.layerGroup().addTo(state.map);
        window.setTimeout(() => state.map.invalidateSize(), 180);
    }

    function renderMembers() {
        const host = document.getElementById("group-members-list");
        if (!host) return;
        host.innerHTML = state.members
            .map((m, idx) => {
                const color = MEMBER_COLORS[idx % MEMBER_COLORS.length];
                const options = HANOI_PRESETS.map(
                    (p, pi) => `<option value="${pi}"${m.presetIdx === pi ? " selected" : ""}>${esc(p.label)}</option>`
                ).join("");
                return `<div class="group-member-row" data-idx="${idx}">
                    <span class="group-member-dot" style="background:${color};"></span>
                    <input type="text" class="gm-label" value="${esc(m.label)}" placeholder="Tên">
                    <select class="gm-preset" aria-label="Chọn khu vực">
                        ${options}
                        <option value="-1"${m.presetIdx === -1 ? " selected" : ""}>Tự nhập địa chỉ</option>
                    </select>
                    <input type="text" class="gm-addr" value="${esc(m.address)}" placeholder="VD: 120 Xuân Thủy, Cầu Giấy">
                    <button type="button" class="btn-mini-outline gm-gps" title="Lấy GPS hiện tại">GPS</button>
                    <button type="button" class="gm-remove" title="Xóa thành viên"${state.members.length <= 2 ? " disabled" : ""}>&times;</button>
                </div>`;
            })
            .join("");

        host.querySelectorAll(".group-member-row").forEach((row) => {
            const idx = Number(row.dataset.idx);
            const labelEl = row.querySelector(".gm-label");
            const presetEl = row.querySelector(".gm-preset");
            const addrEl = row.querySelector(".gm-addr");
            labelEl?.addEventListener("input", () => {
                state.members[idx].label = labelEl.value;
            });
            presetEl?.addEventListener("change", () => {
                const pi = Number(presetEl.value);
                state.members[idx].presetIdx = pi;
                if (pi >= 0 && HANOI_PRESETS[pi]) {
                    state.members[idx].lat = HANOI_PRESETS[pi].lat;
                    state.members[idx].lng = HANOI_PRESETS[pi].lng;
                    state.members[idx].address = HANOI_PRESETS[pi].label;
                    if (addrEl) addrEl.value = HANOI_PRESETS[pi].label;
                }
            });
            addrEl?.addEventListener("change", () => {
                const val = addrEl.value.trim();
                state.members[idx].address = val;
                const hit = HANOI_PRESETS.find((p) => norm(val).includes(norm(p.label)));
                if (!hit) state.members[idx].presetIdx = -1;
            });
            row.querySelector(".gm-gps")?.addEventListener("click", () => {
                if (!navigator.geolocation) {
                    notify("Trình duyệt không hỗ trợ định vị GPS.", "warning");
                    return;
                }
                navigator.geolocation.getCurrentPosition(
                    (pos) => {
                        state.members[idx].lat = pos.coords.latitude;
                        state.members[idx].lng = pos.coords.longitude;
                        state.members[idx].presetIdx = -2;
                        state.members[idx].address = `${pos.coords.latitude.toFixed(5)}, ${pos.coords.longitude.toFixed(5)}`;
                        if (addrEl) addrEl.value = state.members[idx].address;
                        notify(`Đã cập nhật GPS cho ${state.members[idx].label}.`, "success");
                    },
                    () => notify("Không lấy được quyền GPS.", "danger"),
                    { enableHighAccuracy: true, timeout: 8000 }
                );
            });
            row.querySelector(".gm-remove")?.addEventListener("click", () => {
                if (state.members.length <= 2) return;
                state.members.splice(idx, 1);
                renderMembers();
            });
        });
    }

    async function geocodeQuick(address) {
        const coordMatch = String(address).match(/(-?\d{1,2}[.,]\d+)\s*[,;]\s*(-?\d{1,3}[.,]\d+)/);
        if (coordMatch) {
            return {
                lat: parseFloat(coordMatch[1].replace(",", ".")),
                lng: parseFloat(coordMatch[2].replace(",", ".")),
            };
        }
        try {
            const url = `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=vn&q=${encodeURIComponent(address)}`;
            const res = await fetch(url, { headers: { Accept: "application/json" } });
            const data = await res.json();
            if (Array.isArray(data) && data.length) {
                return { lat: parseFloat(data[0].lat), lng: parseFloat(data[0].lon) };
            }
        } catch {
            // fallback below
        }
        return null;
    }

    function drawRoutesOnMap(routes, branch) {
        initMidpointMap();
        if (!state.map || !state.overlayLayer) return;
        state.overlayLayer.clearLayers();
        const bLat = Number(branch.latitude);
        const bLng = Number(branch.longitude);
        const bounds = [];

        if (Number.isFinite(bLat) && Number.isFinite(bLng)) {
            bounds.push([bLat, bLng]);
            L.marker([bLat, bLng], {
                icon: L.divIcon({
                    className: "custom-leaflet-marker selected-pin",
                    html: `<div class="map-pin-inner"><span class="map-pin-label">★</span></div>`,
                    iconSize: [28, 28],
                    iconAnchor: [14, 28],
                }),
            })
                .bindPopup(`<strong>${esc(branch.name)}</strong><br>${esc(branch.address)}`)
                .addTo(state.overlayLayer);
        }

        (routes || []).forEach((r, idx) => {
            const color = MEMBER_COLORS[idx % MEMBER_COLORS.length];
            const pts = (r.geometry || []).map(([lat, lng]) => [Number(lat), Number(lng)]);
            if (pts.length >= 2) {
                L.polyline(pts, { color, weight: 4.5, opacity: 0.9 }).addTo(state.overlayLayer);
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
                    .bindTooltip(`${r.label}: ${r.distance_km} km (~${r.duration_minutes}p)`)
                    .addTo(state.overlayLayer);
                bounds.push([r.origin.lat, r.origin.lng]);
            }
        });

        if (bounds.length >= 2) {
            state.map.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 15 });
        }
    }

    async function runMidpointSearch() {
        const statusEl = document.getElementById("group-map-status");
        const resultsEl = document.getElementById("group-midpoint-results");
        setLoading(true, "Đang tính điểm hẹn công bằng cho nhóm...");
        try {
            const membersPayload = [];
            for (const m of state.members) {
                let lat = m.lat;
                let lng = m.lng;
                if (m.presetIdx === -1 && m.address) {
                    const hit = await geocodeQuick(m.address);
                    if (hit) {
                        lat = hit.lat;
                        lng = hit.lng;
                    }
                }
                membersPayload.push({ label: m.label || "Thành viên", lat, lng });
            }

            const mode = document.getElementById("group-midpoint-mode")?.value || "min_max";
            const res = await api.post("/customer/branches/group-midpoint", {
                members: membersPayload,
                mode,
                limit: 5,
                include_routes: true,
            });
            state.midpointCandidates = res.candidates || [];
            if (!resultsEl) return;
            resultsEl.hidden = false;

            if (!state.midpointCandidates.length) {
                resultsEl.innerHTML = `<div class="group-card">Không tìm thấy quán phù hợp cho các vị trí đã nhập.</div>`;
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
                    return `<article class="group-candidate-card${idx === 0 ? " active" : ""}" data-mid-idx="${idx}">
                        <div class="group-candidate-head">
                            <div>
                                <h3>#${idx + 1} ${esc(c.branch.name)}</h3>
                                <p>${esc(c.branch.address)}</p>
                            </div>
                            <span class="group-fair-badge">Chênh ${c.spread_minutes} phút</span>
                        </div>
                        <div class="group-candidate-meta">Tổng quãng đường ${c.total_distance_km} km</div>
                        <div class="group-legs-wrap">${legs}</div>
                        <div class="group-candidate-actions">
                            <a href="book.html?branch=${c.branch.id}&guests=${state.members.length}" class="btn-primary" style="text-decoration:none;padding:9px 16px;font-size:0.84rem;">Đặt bàn quán này</a>
                            <button type="button" class="btn-mini-outline" data-add-poll-branch="${c.branch.id}">Đưa vào bình chọn</button>
                        </div>
                    </article>`;
                })
                .join("");

            const pickCandidate = async (idx) => {
                const cand = state.midpointCandidates[idx];
                if (!cand) return;
                resultsEl.querySelectorAll(".group-candidate-card").forEach((el, i) => el.classList.toggle("active", i === idx));
                if (statusEl) statusEl.textContent = `Đang xem: ${cand.branch.name}`;
                if (idx === 0 && Array.isArray(res.top_routes) && res.top_routes.length) {
                    drawRoutesOnMap(res.top_routes, cand.branch);
                } else {
                    try {
                        const routeRes = await api.post(`/customer/branches/${cand.branch.id}/group-routes`, membersPayload);
                        drawRoutesOnMap(routeRes.routes, cand.branch);
                    } catch {
                        // ignore
                    }
                }
            };

            resultsEl.querySelectorAll("[data-mid-idx]").forEach((card) => {
                card.addEventListener("click", (e) => {
                    if (e.target.closest("a, button")) return;
                    void pickCandidate(Number(card.dataset.midIdx));
                });
            });
            resultsEl.querySelectorAll("[data-add-poll-branch]").forEach((btn) => {
                btn.addEventListener("click", () => {
                    addPollBranch(Number(btn.dataset.addPollBranch));
                    switchGroupTab("poll");
                    switchPollSubtab("create");
                });
            });

            await pickCandidate(0);
            notify(`Đã tìm thấy điểm hẹn cân bằng nhất: ${state.midpointCandidates[0].branch.name}`, "success");
        } catch (err) {
            notify(err.message || "Không tìm được điểm hẹn nhóm.", "danger");
        } finally {
            setLoading(false);
        }
    }

    /* ===================== GROUP POLLS ===================== */
    function getMyPolls() {
        try {
            const raw = JSON.parse(localStorage.getItem("tr-my-polls") || "[]");
            return Array.isArray(raw) ? raw : [];
        } catch {
            return [];
        }
    }

    function saveMyPoll(entry) {
        const list = getMyPolls().filter((p) => p.code !== entry.code);
        list.unshift(entry);
        localStorage.setItem("tr-my-polls", JSON.stringify(list.slice(0, 15)));
    }

    function renderSelectedPollChips() {
        const countEl = document.getElementById("poll-selected-count");
        const chipsEl = document.getElementById("poll-selected-chips");
        if (countEl) countEl.textContent = String(state.selectedPollBranchIds.length);
        if (!chipsEl) return;
        chipsEl.innerHTML = state.selectedPollBranchIds
            .map((id) => {
                const b = state.branches.find((item) => Number(item.id) === Number(id));
                const label = b ? b.name : `Chi nhánh #${id}`;
                return `<span class="poll-picked-chip">${esc(label)} <button type="button" data-unpick-id="${id}" aria-label="Bỏ chọn">&times;</button></span>`;
            })
            .join("");
        chipsEl.querySelectorAll("[data-unpick-id]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const id = Number(btn.dataset.unpickId);
                state.selectedPollBranchIds = state.selectedPollBranchIds.filter((x) => x !== id);
                renderSelectedPollChips();
                renderBranchSuggestions(document.getElementById("poll-branch-search")?.value || "");
            });
        });
    }

    function addPollBranch(branchId) {
        if (state.selectedPollBranchIds.includes(branchId)) return;
        if (state.selectedPollBranchIds.length >= 6) {
            notify("Mỗi cuộc bình chọn tối đa 6 quán.", "warning");
            return;
        }
        state.selectedPollBranchIds.push(branchId);
        renderSelectedPollChips();
        renderBranchSuggestions(document.getElementById("poll-branch-search")?.value || "");
        notify("Đã thêm quán vào danh sách bình chọn.", "success");
    }

    function renderBranchSuggestions(query) {
        const host = document.getElementById("poll-branch-suggestions");
        if (!host) return;
        const q = norm(query);
        const list = state.branches
            .filter((b) => !q || norm(`${b.name} ${b.address}`).includes(q))
            .slice(0, 8);
        if (!list.length) {
            host.innerHTML = `<div style="font-size:0.84rem;color:var(--muted);padding:8px;">Không tìm thấy quán phù hợp.</div>`;
            return;
        }
        host.innerHTML = list
            .map((b) => {
                const picked = state.selectedPollBranchIds.includes(Number(b.id));
                return `<button type="button" class="poll-sugg-item${picked ? " picked" : ""}" data-pick-id="${b.id}">
                    <span><strong>${esc(b.name)}</strong><small>${esc(b.address)}</small></span>
                    <span>${picked ? "Đã chọn" : "+ Chọn"}</span>
                </button>`;
            })
            .join("");
        host.querySelectorAll("[data-pick-id]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const id = Number(btn.dataset.pickId);
                if (state.selectedPollBranchIds.includes(id)) {
                    state.selectedPollBranchIds = state.selectedPollBranchIds.filter((x) => x !== id);
                } else {
                    if (state.selectedPollBranchIds.length >= 6) {
                        notify("Tối đa 6 quán trong một cuộc bình chọn.", "warning");
                        return;
                    }
                    state.selectedPollBranchIds.push(id);
                }
                renderSelectedPollChips();
                renderBranchSuggestions(document.getElementById("poll-branch-search")?.value || "");
            });
        });
    }

    async function createGroupPoll() {
        if (state.selectedPollBranchIds.length < 2) {
            notify("Hãy chọn ít nhất 2 quán để tạo bình chọn.", "warning");
            return;
        }
        const title = document.getElementById("poll-title-input")?.value.trim() || "Tối nay cả hội ăn ở đâu?";
        const note = document.getElementById("poll-note-input")?.value.trim() || "";
        setLoading(true, "Đang tạo link bình chọn nhóm...");
        try {
            const res = await api.post("/customer/polls", {
                title,
                branch_ids: state.selectedPollBranchIds,
                event_time_text: note || null,
            });
            const shareCode = res.share_code || res.code;
            saveMyPoll({
                code: shareCode,
                title: res.title,
                created_at: res.created_at || new Date().toISOString(),
                option_count: (res.options || []).length,
            });
            notify("Đã tạo link bình chọn thành công!", "success");
            await openPollVote(shareCode);
        } catch (err) {
            notify(err.message || "Không tạo được cuộc bình chọn.", "danger");
        } finally {
            setLoading(false);
        }
    }

    async function renderMyPolls() {
        const host = document.getElementById("poll-mine-list");
        if (!host) return;
        let list = [];
        try {
            const apiList = await api.get("/customer/polls/mine");
            if (Array.isArray(apiList) && apiList.length) {
                list = apiList.map((p) => ({
                    code: p.share_code,
                    title: p.title,
                    option_count: (p.options || []).length,
                    total_votes: p.total_votes || 0,
                }));
            }
        } catch {
            // fallback localStorage
        }
        if (!list.length) {
            list = getMyPolls();
        }
        if (!list.length) {
            host.innerHTML = `<p style="color:var(--muted);font-size:0.88rem;">Bạn chưa tạo cuộc bình chọn nào.</p>`;
            return;
        }
        host.innerHTML = list
            .map(
                (p) => `<div class="poll-mine-row">
                    <div>
                        <strong>${esc(p.title)}</strong>
                        <small>Mã: ${esc(p.code)} · ${p.option_count || 0} quán${p.total_votes != null ? ` · ${p.total_votes} phiếu` : ""}</small>
                    </div>
                    <button type="button" class="btn-mini-outline" data-open-poll="${esc(p.code)}">Mở bình chọn</button>
                </div>`
            )
            .join("");
        host.querySelectorAll("[data-open-poll]").forEach((btn) => {
            btn.addEventListener("click", () => void openPollVote(btn.dataset.openPoll));
        });
    }

    async function openPollVote(code) {
        const clean = String(code || "").trim().toUpperCase();
        if (!clean) return;
        switchGroupTab("poll");
        switchPollSubtab("vote");
        const host = document.getElementById("poll-view-vote");
        if (!host) return;
        setLoading(true, "Đang tải phòng bình chọn...");
        try {
            const poll = await api.get(`/restaurants/polls/${encodeURIComponent(clean)}`);
            const shareCode = poll.share_code || clean;
            state.activePollCode = shareCode;
            const shareUrl = `${window.location.origin}${window.location.pathname}?poll=${encodeURIComponent(shareCode)}`;
            const options = Array.isArray(poll.options) ? poll.options : [];
            const totalVotes = Number(poll.total_votes) || options.reduce((s, o) => s + (Number(o.vote_count) || 0), 0);
            const sorted = [...options].sort((a, b) => (Number(b.vote_count) || 0) - (Number(a.vote_count) || 0));
            const leader = sorted[0];
            const leaderBranch = leader?.branch || leader;

            host.innerHTML = `
                <div class="group-card-head">
                    <div>
                        <h2 style="margin:0;">${esc(poll.title)}</h2>
                        <p class="group-card-sub" style="margin:4px 0 0;">Người tạo: ${esc(poll.creator_name || "Nhóm bạn")}${poll.event_time_text ? ` · ${esc(poll.event_time_text)}` : ""} · ${totalVotes} lượt bình chọn</p>
                    </div>
                    <span class="group-fair-badge">Mã: ${esc(shareCode)}</span>
                </div>
                <div class="poll-share-row">
                    <input type="text" readonly value="${esc(shareUrl)}" id="active-poll-share-url">
                    <button type="button" id="btn-copy-poll-link" class="btn-primary" style="padding:10px 16px;font-size:0.84rem;">Sao chép link</button>
                </div>
                <div class="form-group" style="max-width:340px;">
                    <label for="poll-voter-name">Tên của bạn khi bình chọn</label>
                    <input id="poll-voter-name" type="text" value="${esc(document.getElementById("poll-creator-input")?.value || "")}" placeholder="VD: Minh Anh">
                </div>
                <div class="poll-options-list">
                    ${options
                        .map((o) => {
                            const b = o.branch || o;
                            const bid = b.id;
                            const votes = Number(o.vote_count) || 0;
                            const pct = totalVotes > 0 ? Math.round((votes / totalVotes) * 100) : 0;
                            const img = b.image_url || (b.photos && b.photos[0]) || b.fallback_image_url || FALLBACK_IMG;
                            const votersText = Array.isArray(o.voters) && o.voters.length ? ` · ${o.voters.map(esc).join(", ")}` : "";
                            return `<article class="poll-vote-card">
                                <img src="${esc(img)}" alt="${esc(b.name)}" referrerpolicy="no-referrer"
                                    onerror="this.onerror=null;this.src='${FALLBACK_IMG}'">
                                <div class="poll-vote-body">
                                    <strong>${esc(b.name)}</strong>
                                    <small>${esc(b.address || "")}</small>
                                    <div class="poll-bar-track"><span style="width:${pct}%"></span></div>
                                    <div class="poll-vote-meta">${votes} phiếu (${pct}%)${votersText}</div>
                                </div>
                                <button type="button" class="btn-mini-outline" data-vote-branch="${bid}">Bình chọn</button>
                            </article>`;
                        })
                        .join("")}
                </div>
                ${
                    leaderBranch && leaderBranch.id
                        ? `<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-top:16px;padding-top:14px;border-top:1px solid var(--line);">
                            <span style="font-size:0.88rem;">Đang dẫn đầu: <strong>${esc(leaderBranch.name)}</strong></span>
                            <a href="book.html?branch=${leaderBranch.id}" class="btn-primary" style="text-decoration:none;padding:10px 18px;font-size:0.86rem;">Đặt bàn quán dẫn đầu</a>
                        </div>`
                        : ""
                }
            `;

            document.getElementById("btn-copy-poll-link")?.addEventListener("click", () => {
                if (navigator.clipboard?.writeText) {
                    navigator.clipboard.writeText(shareUrl).catch(() => {});
                }
                notify("Đã sao chép link bình chọn! Gửi cho hội bạn cùng vote nhé.", "success");
            });

            host.querySelectorAll("[data-vote-branch]").forEach((btn) => {
                btn.addEventListener("click", async () => {
                    const voterName = document.getElementById("poll-voter-name")?.value.trim() || "Thành viên";
                    try {
                        await api.post(`/restaurants/polls/${encodeURIComponent(shareCode)}/vote`, {
                            branch_id: Number(btn.dataset.voteBranch),
                            voter_name: voterName,
                        });
                        notify("Đã ghi nhận phiếu bình chọn của bạn!", "success");
                        await openPollVote(shareCode);
                    } catch (err) {
                        notify(err.message || "Không gửi được phiếu bình chọn.", "danger");
                    }
                });
            });
        } catch (err) {
            host.innerHTML = `<p style="color:var(--tr-danger);">${esc(err.message || "Không tìm thấy cuộc bình chọn này.")}</p>`;
        } finally {
            setLoading(false);
        }
    }

    document.addEventListener("DOMContentLoaded", async () => {
        if (typeof requireAuth === "function" && !requireAuth("CUSTOMER")) return;
        initHeader();
        initMidpointMap();
        renderMembers();
        renderSelectedPollChips();

        document.querySelectorAll("[data-group-tab]").forEach((btn) => {
            btn.addEventListener("click", () => switchGroupTab(btn.dataset.groupTab));
        });
        document.querySelectorAll("[data-poll-subtab]").forEach((btn) => {
            btn.addEventListener("click", () => switchPollSubtab(btn.dataset.pollSubtab));
        });
        document.getElementById("btn-group-add-member")?.addEventListener("click", () => {
            if (state.members.length >= 8) {
                notify("Tối đa 8 thành viên.", "warning");
                return;
            }
            const nextIdx = state.members.length % HANOI_PRESETS.length;
            state.members.push({
                label: `Bạn ${String.fromCharCode(65 + state.members.length)}`,
                presetIdx: nextIdx,
                lat: HANOI_PRESETS[nextIdx].lat,
                lng: HANOI_PRESETS[nextIdx].lng,
                address: HANOI_PRESETS[nextIdx].label,
            });
            renderMembers();
        });
        document.getElementById("btn-group-find-midpoint")?.addEventListener("click", runMidpointSearch);
        document.getElementById("poll-branch-search")?.addEventListener("input", (e) => {
            renderBranchSuggestions(e.target.value);
        });
        document.getElementById("btn-create-poll")?.addEventListener("click", createGroupPoll);
        document.getElementById("btn-poll-lookup")?.addEventListener("click", () => {
            const code = document.getElementById("poll-lookup-code")?.value.trim();
            if (code) void openPollVote(code);
        });

        await loadBranches();

        const urlPoll = new URLSearchParams(window.location.search).get("poll");
        if (urlPoll) {
            await openPollVote(urlPoll);
        }
    });
})();
