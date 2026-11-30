/**
 * owner-analytics.js — Tính năng #2 (QR Check-in chủ quán), #7 (Hàng chờ) & #10 (Biểu đồ giờ cao điểm & tỷ lệ lấp đầy)
 */

(function () {
    function esc(s) {
        return typeof window.escapeHtml === "function"
            ? window.escapeHtml(s)
            : String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function fmtVnd(val) {
        return new Intl.NumberFormat("vi-VN").format(Math.round(Number(val) || 0)) + "đ";
    }

    async function loadOwnerAnalytics() {
        const body = document.getElementById("owner-analytics-body");
        if (!body) return;
        try {
            const [analytics, waitlist] = await Promise.all([
                api.get("/restaurant/me/analytics"),
                api.get("/restaurant/me/waitlist").catch(() => []),
            ]);

            const hourly = analytics.hourly_distribution || [];
            const maxOrders = Math.max(1, ...hourly.map((h) => Number(h.orders) || 0));
            const peakSet = new Set((analytics.peak_hours || []).map((p) => p.hour));

            const barsHtml = hourly
                .map((h) => {
                    const pct = Math.max(4, Math.round(((Number(h.orders) || 0) / maxOrders) * 100));
                    const isPeak = peakSet.has(h.hour) && h.orders > 0;
                    return `<div class="hourly-bar-col" title="${h.label}: ${h.orders} đơn (${h.guests} khách)">
                        <span style="font-size:0.68rem;font-weight:700;color:${isPeak ? "var(--brand)" : "var(--muted)"};">${h.orders || ""}</span>
                        <div class="hourly-bar-fill${isPeak ? " is-peak" : ""}" style="height:${pct}%"></div>
                        <span class="hourly-bar-label">${String(h.hour)}h</span>
                    </div>`;
                })
                .join("");

            const peakLabels = (analytics.peak_hours || []).length
                ? analytics.peak_hours.map((p) => `<strong>${p.label}</strong> (${p.orders} đơn)`).join(", ")
                : "Chưa có khung giờ cao điểm";

            const occHtml = (analytics.branch_occupancy || [])
                .map(
                    (b) => `<div class="occupancy-row">
                        <div style="display:flex;justify-content:space-between;font-size:0.84rem;">
                            <strong>${esc(b.branch_name)}</strong>
                            <span>${b.occupied_tables}/${b.total_tables} bàn (${b.occupancy_pct}%)${b.waitlist_count ? ` · 🔔 ${b.waitlist_count} chờ` : ""}</span>
                        </div>
                        <div class="occupancy-track">
                            <div class="occupancy-fill" style="width:${b.occupancy_pct}%"></div>
                        </div>
                    </div>`
                )
                .join("");

            const st = analytics.status_breakdown || {};
            const rev = analytics.revenue_summary || {};

            const wlHtml = Array.isArray(waitlist) && waitlist.length
                ? waitlist
                    .map(
                        (w) => `<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border:1px solid var(--line);border-radius:10px;margin-top:6px;gap:8px;flex-wrap:wrap;">
                            <div style="font-size:0.84rem;">
                                <strong>${esc(w.customer_name)}</strong> (${w.guest_count} khách) · ${esc(w.branch_name)}
                                <div style="color:var(--muted);font-size:0.76rem;">📞 ${esc(w.customer_phone || "—")} · Trạng thái: ${esc(w.status)}</div>
                            </div>
                            <button type="button" class="btn-mini-outline btn-owner-wl-notify" data-wl-id="${w.id}">🔔 Báo có bàn</button>
                        </div>`
                    )
                    .join("")
                : `<p style="font-size:0.84rem;color:var(--muted);margin:6px 0 0;">Chưa có khách nào đang chờ bàn.</p>`;

            body.innerHTML = `
                <div style="display:flex;flex-wrap:wrap;gap:14px;margin-top:10px;">
                    <span class="promo-code-chip" style="font-size:0.82rem;">🔥 Giờ cao điểm: ${peakLabels}</span>
                    <span class="promo-code-chip" style="font-size:0.82rem;">📊 Lấp đầy trung bình: <strong>${analytics.overall_occupancy_pct || 0}%</strong></span>
                    <span class="promo-code-chip" style="font-size:0.82rem;">✅ Thành công: <strong>${st.completion_rate_pct || 0}%</strong> · ⊘ Huỷ/Từ chối: <strong>${st.cancellation_rate_pct || 0}%</strong></span>
                    <span class="promo-code-chip" style="font-size:0.82rem;">💰 Món đặt trước: <strong>${fmtVnd(rev.preorder_revenue)}</strong></span>
                </div>
                <div class="analytics-grid">
                    <div style="padding:14px;border:1px solid var(--line);border-radius:14px;">
                        <strong style="font-size:0.9rem;">Lượng đơn đặt bàn theo khung giờ (10h – 22h)</strong>
                        <div class="hourly-chart">${barsHtml}</div>
                    </div>
                    <div style="padding:14px;border:1px solid var(--line);border-radius:14px;">
                        <strong style="font-size:0.9rem;">Tỷ lệ lấp đầy bàn theo chi nhánh</strong>
                        <div style="margin-top:10px;">${occHtml}</div>
                    </div>
                </div>
                <div style="margin-top:14px;padding:14px;border:1px solid var(--line);border-radius:14px;">
                    <strong style="font-size:0.9rem;">🔔 Hàng chờ thông minh của khách (${Array.isArray(waitlist) ? waitlist.length : 0})</strong>
                    ${wlHtml}
                </div>
            `;

            body.querySelectorAll(".btn-owner-wl-notify").forEach((btn) => {
                btn.addEventListener("click", async () => {
                    try {
                        const res = await api.post(`/restaurant/me/waitlist/${btn.dataset.wlId}/notify`, {});
                        showToast(res.detail || "Đã báo bàn trống tới khách!", "success");
                        void loadOwnerAnalytics();
                    } catch (err) {
                        showToast(err.message || "Không gửi được thông báo.", "danger");
                    }
                });
            });
        } catch (err) {
            body.innerHTML = `<p style="font-size:0.85rem;color:var(--muted);">Chưa tải được thống kê: ${esc(err.message || "")}</p>`;
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        void loadOwnerAnalytics();
        document.getElementById("btn-refresh-analytics")?.addEventListener("click", loadOwnerAnalytics);
        window.addEventListener("tr:owner-reservations-changed", () => void loadOwnerAnalytics());

        document.getElementById("btn-owner-checkin-open")?.addEventListener("click", () => {
            const modal = document.getElementById("modal-checkin");
            if (modal) modal.hidden = false;
            document.getElementById("checkin-code-input")?.focus();
        });

        document.getElementById("btn-submit-checkin")?.addEventListener("click", async () => {
            const input = document.getElementById("checkin-code-input");
            const code = input?.value.trim();
            if (!code) {
                showToast("Vui lòng nhập mã check-in hoặc mã đơn.", "warning");
                return;
            }
            try {
                const res = await api.post("/restaurant/me/checkin", { code });
                showToast(res.detail || "Check-in thành công!", "success");
                document.getElementById("modal-checkin").hidden = true;
                if (input) input.value = "";
                document.getElementById("btn-refresh")?.click();
                void loadOwnerAnalytics();
            } catch (err) {
                showToast(err.message || "Không check-in được mã này.", "danger");
            }
        });
    });
})();
