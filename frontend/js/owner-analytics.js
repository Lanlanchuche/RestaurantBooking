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
    let _qrFrameIndex = 0;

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

    async function tryBarcodeDetector(source) {
        if (!("BarcodeDetector" in window)) return "";
        try {
            const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
            const codes = await detector.detect(source);
            if (codes && codes.length && codes[0].rawValue) {
                return codes[0].rawValue;
            }
        } catch {
            // ignore unsupported frame
        }
        return "";
    }

    function applyAdaptiveContrast(imgData) {
        const data = imgData.data;
        let sum = 0;
        const pixels = data.length / 4;
        for (let i = 0; i < data.length; i += 4) {
            sum += data[i] * 0.299 + data[i + 1] * 0.587 + data[i + 2] * 0.114;
        }
        const threshold = Math.max(70, Math.min(185, (sum / Math.max(1, pixels)) * 0.92));
        for (let i = 0; i < data.length; i += 4) {
            const lum = data[i] * 0.299 + data[i + 1] * 0.587 + data[i + 2] * 0.114;
            const val = lum < threshold ? 0 : 255;
            data[i] = val;
            data[i + 1] = val;
            data[i + 2] = val;
            data[i + 3] = 255;
        }
        return imgData;
    }

    function tryJsQrOnCanvas(canvas, ctx, enhanceContrast = false) {
        if (typeof window.jsQR !== "function") return "";
        const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        if (enhanceContrast) {
            applyAdaptiveContrast(imgData);
        }
        const hit = window.jsQR(imgData.data, imgData.width, imgData.height, {
            inversionAttempts: "attemptBoth",
        });
        return hit && hit.data ? hit.data : "";
    }

    function drawCroppedToCanvas(source, srcW, srcH, cropRatio, maxSide, whitePad) {
        const cropW = Math.round(srcW * cropRatio);
        const cropH = Math.round(srcH * cropRatio);
        const sx = Math.max(0, Math.floor((srcW - cropW) / 2));
        const sy = Math.max(0, Math.floor((srcH - cropH) / 2));
        const scale = Math.min(1, maxSide / Math.max(cropW, cropH));
        const dw = Math.max(140, Math.round(cropW * scale));
        const dh = Math.max(140, Math.round(cropH * scale));
        if (!_qrCanvas) {
            _qrCanvas = document.createElement("canvas");
            _qrCtx = _qrCanvas.getContext("2d", { willReadFrequently: true });
        }
        const cw = dw + whitePad * 2;
        const ch = dh + whitePad * 2;
        if (_qrCanvas.width !== cw || _qrCanvas.height !== ch) {
            _qrCanvas.width = cw;
            _qrCanvas.height = ch;
        }
        _qrCtx.fillStyle = "#ffffff";
        _qrCtx.fillRect(0, 0, cw, ch);
        _qrCtx.drawImage(source, sx, sy, cropW, cropH, whitePad, whitePad, dw, dh);
        return { canvas: _qrCanvas, ctx: _qrCtx };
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
                    _qrFrameIndex += 1;
                    // Lượt 1: BarcodeDetector gốc trực tiếp trên video độ phân giải đầy đủ
                    let raw = await tryBarcodeDetector(video);
                    // Lượt 2: Cắt vùng khung ngắm trung tâm (72%) sắc nét cho jsQR
                    if (!raw) {
                        const cropRatio = _qrFrameIndex % 3 === 0 ? 1.0 : 0.72;
                        const { canvas, ctx } = drawCroppedToCanvas(
                            video,
                            video.videoWidth,
                            video.videoHeight,
                            cropRatio,
                            800,
                            18
                        );
                        raw = tryJsQrOnCanvas(canvas, ctx, _qrFrameIndex % 2 === 0);
                        if (!raw && _qrFrameIndex % 2 === 1) {
                            raw = await tryBarcodeDetector(canvas);
                        }
                    }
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
        }, 120);
    }

    async function startQrCamera(facingMode = _qrFacingMode) {
        stopQrCamera();
        _qrFacingMode = facingMode;
        if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
            setQrStatus(
                "Trình duyệt chặn camera trực tiếp khi mở qua HTTP LAN. Hãy bấm nút '🖼 Chụp / Chọn ảnh QR' bên cạnh để chụp/chọn ảnh mã QR.",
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
            setQrStatus("📷 Đưa mã QR trên vé của khách vào giữa khung vuông (cách 15–25cm) để quét tự động.", "info");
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
        setQrStatus("⏳ Đang phân tích ảnh QR đa tầng...", "info");
        const objUrl = URL.createObjectURL(file);
        try {
            const img = await new Promise((resolve, reject) => {
                const image = new Image();
                image.onload = () => resolve(image);
                image.onerror = () => reject(new Error("Không đọc được tệp ảnh."));
                image.src = objUrl;
            });

            const srcW = img.naturalWidth || img.width || 300;
            const srcH = img.naturalHeight || img.height || 300;

            // Lượt 1: BarcodeDetector gốc trực tiếp trên ảnh độ phân giải gốc
            let raw = await tryBarcodeDetector(img);

            // Lượt 2..5: Đa tỷ lệ + cắt trung tâm + tăng tương phản đen-trắng
            const passes = [
                { crop: 1.0, maxSide: 1600, pad: 28, contrast: false },
                { crop: 1.0, maxSide: 800, pad: 24, contrast: false },
                { crop: 0.68, maxSide: 900, pad: 24, contrast: false },
                { crop: 1.0, maxSide: 1000, pad: 28, contrast: true },
                { crop: 0.68, maxSide: 900, pad: 24, contrast: true },
            ];
            for (const pass of passes) {
                if (raw) break;
                const { canvas, ctx } = drawCroppedToCanvas(img, srcW, srcH, pass.crop, pass.maxSide, pass.pad);
                raw = tryJsQrOnCanvas(canvas, ctx, pass.contrast);
                if (!raw && !pass.contrast) {
                    raw = await tryBarcodeDetector(canvas);
                }
            }

            if (!raw) {
                setQrStatus("Không tìm thấy mã QR rõ nét trong ảnh. Hãy thử chụp vuông góc hơn hoặc dùng nút '⬇ Tải ảnh QR' trên vé khách.", "error");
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
