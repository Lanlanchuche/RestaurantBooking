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

    // =========================================================
    // #2 CAMERA QR SCANNER & IMAGE DECODER
    // =========================================================
    let _qrStream = null;
    let _qrScanTimer = null;
    let _qrFacingMode = "environment";
    let _qrBusyDecoding = false;
    let _qrCanvas = null;
    let _qrCtx = null;

    function extractCheckinCode(rawText) {
        const text = String(rawText || "").trim();
        if (!text) return "";
        if (text.startsWith("{")) {
            try {
                const obj = JSON.parse(text);
                if (obj && typeof obj === "object") {
                    const candidate = obj.code || obj.checkin_code || obj.id;
                    if (candidate !== undefined && candidate !== null && String(candidate).trim()) {
                        return String(candidate).trim().toUpperCase();
                    }
                }
            } catch {
                // ignore invalid JSON, fallback regex
            }
        }
        const match = text.toUpperCase().match(/TR-\d+(?:-[A-Z0-9]+)?/);
        if (match) return match[0];
        return text;
    }

    function setQrStatus(message, kind = "info") {
        const el = document.getElementById("qr-scan-status");
        if (!el) return;
        if (!message) {
            el.hidden = true;
            el.textContent = "";
            return;
        }
        el.hidden = false;
        el.className = `qr-scan-status ${kind}`;
        el.textContent = message;
    }

    function playScanBeep() {
        try {
            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            if (!AudioCtx) return;
            const ctx = new AudioCtx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "triangle";
            osc.frequency.setValueAtTime(1046.5, ctx.currentTime);
            gain.gain.setValueAtTime(0.14, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.16);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.16);
        } catch {
            // ignore Web Audio failure
        }
    }

    async function decodeCanvasQr(canvas, ctx, attemptBoth = false) {
        if (typeof window.jsQR === "function") {
            const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const hit = window.jsQR(imgData.data, imgData.width, imgData.height, {
                inversionAttempts: attemptBoth ? "attemptBoth" : "dontInvert",
            });
            if (hit && hit.data) return hit.data;
        }
        if ("BarcodeDetector" in window) {
            try {
                const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
                const codes = await detector.detect(canvas);
                if (codes && codes.length && codes[0].rawValue) {
                    return codes[0].rawValue;
                }
            } catch {
                // fallback silently
            }
        }
        return "";
    }

    function updateCameraButtons(isRunning) {
        const startBtn = document.getElementById("btn-qr-camera-start");
        const switchBtn = document.getElementById("btn-qr-camera-switch");
        const stopBtn = document.getElementById("btn-qr-camera-stop");
        const stage = document.getElementById("qr-scanner-stage");
        if (startBtn) startBtn.hidden = isRunning;
        if (switchBtn) switchBtn.hidden = !isRunning;
        if (stopBtn) stopBtn.hidden = !isRunning;
        if (stage) stage.hidden = !isRunning;
    }

    function stopQrCamera() {
        if (_qrScanTimer) {
            window.clearTimeout(_qrScanTimer);
            _qrScanTimer = null;
        }
        _qrBusyDecoding = false;
        if (_qrStream) {
            _qrStream.getTracks().forEach((track) => {
                try {
                    track.stop();
                } catch {
                    // ignore
                }
            });
            _qrStream = null;
        }
        const video = document.getElementById("qr-video");
        if (video) video.srcObject = null;
        updateCameraButtons(false);
    }

    async function submitCheckinCode(explicitCode) {
        const input = document.getElementById("checkin-code-input");
        const raw = explicitCode !== undefined ? explicitCode : input?.value;
        const code = extractCheckinCode(raw);
        if (!code) {
            showToast("Vui lòng nhập hoặc quét mã check-in.", "warning");
            return false;
        }
        if (input) input.value = code;
        try {
            const res = await api.post("/restaurant/me/checkin", { code });
            showToast(res.detail || "Check-in thành công!", "success");
            stopQrCamera();
            const modal = document.getElementById("modal-checkin");
            if (modal) modal.hidden = true;
            if (input) input.value = "";
            setQrStatus("", "info");
            document.getElementById("btn-refresh")?.click();
            void loadOwnerAnalytics();
            return true;
        } catch (err) {
            const msg = err.message || "Không check-in được mã này.";
            setQrStatus(`✕ ${msg}`, "error");
            showToast(msg, "danger");
            return false;
        }
    }

    async function handleDecodedPayload(rawPayload) {
        const code = extractCheckinCode(rawPayload);
        if (!code) return;
        playScanBeep();
        stopQrCamera();
        const input = document.getElementById("checkin-code-input");
        if (input) input.value = code;
        setQrStatus(`✓ Đã nhận mã QR: ${code}`, "success");

        const autoSubmit = document.getElementById("qr-auto-submit");
        if (autoSubmit && autoSubmit.checked) {
            setQrStatus(`⏳ Đang check-in mã ${code}...`, "info");
            await submitCheckinCode(code);
        } else {
            input?.focus();
        }
    }

    function scheduleCameraScanLoop() {
        if (!_qrStream) return;
        _qrScanTimer = window.setTimeout(async () => {
            if (!_qrStream) return;
            const video = document.getElementById("qr-video");
            if (video && video.readyState >= 2 && video.videoWidth > 0 && !_qrBusyDecoding) {
                _qrBusyDecoding = true;
                try {
                    if (!_qrCanvas) {
                        _qrCanvas = document.createElement("canvas");
                        _qrCtx = _qrCanvas.getContext("2d", { willReadFrequently: true });
                    }
                    const scale = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
                    const w = Math.max(160, Math.round(video.videoWidth * scale));
                    const h = Math.max(120, Math.round(video.videoHeight * scale));
                    if (_qrCanvas.width !== w || _qrCanvas.height !== h) {
                        _qrCanvas.width = w;
                        _qrCanvas.height = h;
                    }
                    _qrCtx.drawImage(video, 0, 0, w, h);
                    const raw = await decodeCanvasQr(_qrCanvas, _qrCtx, false);
                    if (raw) {
                        await handleDecodedPayload(raw);
                        _qrBusyDecoding = false;
                        return;
                    }
                } catch {
                    // continue scanning
                }
                _qrBusyDecoding = false;
            }
            scheduleCameraScanLoop();
        }, 140);
    }

    async function startQrCamera(facingMode = _qrFacingMode) {
        stopQrCamera();
        _qrFacingMode = facingMode;
        if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
            setQrStatus(
                "Trình duyệt chặn camera do trang đang mở qua HTTP LAN. Hãy bấm nút '🖼 Chụp / Chọn ảnh QR' bên cạnh để chụp trực tiếp bằng camera điện thoại, hoặc mở bằng link HTTPS.",
                "error"
            );
            return;
        }
        setQrStatus("⏳ Đang xin quyền mở camera...", "info");
        try {
            let stream;
            try {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: { ideal: facingMode }, width: { ideal: 1280 }, height: { ideal: 720 } },
                    audio: false,
                });
            } catch {
                stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
            }
            _qrStream = stream;
            const video = document.getElementById("qr-video");
            if (video) {
                video.srcObject = stream;
                await video.play().catch(() => {});
            }
            updateCameraButtons(true);
            setQrStatus("📷 Đưa mã QR trên vé của khách vào giữa khung vuông để quét tự động.", "info");
            scheduleCameraScanLoop();
        } catch (err) {
            stopQrCamera();
            setQrStatus(
                `Không mở được camera (${err.name || "bị từ chối"}). Bạn vẫn có thể bấm '🖼 Chụp / Chọn ảnh QR' hoặc nhập mã thủ công.`,
                "error"
            );
        }
    }

    async function decodeQrFromFile(file) {
        if (!file) return;
        setQrStatus("⏳ Đang đọc mã QR từ ảnh...", "info");
        const objUrl = URL.createObjectURL(file);
        try {
            const img = await new Promise((resolve, reject) => {
                const image = new Image();
                image.onload = () => resolve(image);
                image.onerror = () => reject(new Error("Không đọc được tệp ảnh."));
                image.src = objUrl;
            });
            const maxDim = 1200;
            const scale = Math.min(1, maxDim / Math.max(img.naturalWidth || 1, img.naturalHeight || 1));
            const drawW = Math.max(120, Math.round((img.naturalWidth || 300) * scale));
            const drawH = Math.max(120, Math.round((img.naturalHeight || 300) * scale));
            const pad = 20;

            const canvas = document.createElement("canvas");
            canvas.width = drawW + pad * 2;
            canvas.height = drawH + pad * 2;
            const ctx = canvas.getContext("2d", { willReadFrequently: true });
            ctx.fillStyle = "#ffffff";
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(img, pad, pad, drawW, drawH);

            const raw = await decodeCanvasQr(canvas, ctx, true);
            if (!raw) {
                setQrStatus("Không tìm thấy mã QR rõ nét trong ảnh. Hãy thử chụp gần và đủ sáng hơn hoặc nhập mã bên dưới.", "error");
                return;
            }
            await handleDecodedPayload(raw);
        } catch (err) {
            setQrStatus(err.message || "Không giải mã được ảnh QR.", "error");
        } finally {
            URL.revokeObjectURL(objUrl);
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        void loadOwnerAnalytics();
        document.getElementById("btn-refresh-analytics")?.addEventListener("click", loadOwnerAnalytics);
        window.addEventListener("tr:owner-reservations-changed", () => void loadOwnerAnalytics());

        const checkinModal = document.getElementById("modal-checkin");
        if (checkinModal && typeof MutationObserver === "function") {
            new MutationObserver(() => {
                if (checkinModal.hidden) {
                    stopQrCamera();
                }
            }).observe(checkinModal, { attributes: true, attributeFilter: ["hidden"] });
        }
        window.addEventListener("pagehide", stopQrCamera);

        document.getElementById("btn-owner-checkin-open")?.addEventListener("click", () => {
            if (checkinModal) checkinModal.hidden = false;
            setQrStatus("", "info");
            document.getElementById("checkin-code-input")?.focus();
        });

        document.getElementById("btn-qr-camera-start")?.addEventListener("click", () => {
            void startQrCamera(_qrFacingMode);
        });
        document.getElementById("btn-qr-camera-switch")?.addEventListener("click", () => {
            const nextMode = _qrFacingMode === "environment" ? "user" : "environment";
            void startQrCamera(nextMode);
        });
        document.getElementById("btn-qr-camera-stop")?.addEventListener("click", () => {
            stopQrCamera();
            setQrStatus("Đã tắt camera.", "info");
        });

        const fileInput = document.getElementById("qr-file-input");
        fileInput?.addEventListener("change", async (e) => {
            const file = e.target.files && e.target.files[0];
            if (file) {
                await decodeQrFromFile(file);
            }
            e.target.value = "";
        });

        document.getElementById("btn-submit-checkin")?.addEventListener("click", () => {
            void submitCheckinCode();
        });
        document.getElementById("checkin-code-input")?.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                void submitCheckinCode();
            }
        });
    });
})();
