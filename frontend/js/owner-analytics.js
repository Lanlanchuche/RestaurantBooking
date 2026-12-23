/**
 * owner-analytics.js — QR Check-in đa tầng (Camera + Chụp ảnh + Upload), Hàng chờ & Thống kê giờ cao điểm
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
                        <span class="hourly-bar-val" style="color:${isPeak ? "var(--brand)" : "var(--muted)"};">${h.orders || ""}</span>
                        <div class="hourly-bar-fill${isPeak ? " is-peak" : ""}" style="height:${pct}%"></div>
                        <span class="hourly-bar-label">${String(h.hour)}h</span>
                    </div>`;
                })
                .join("");

            const peakLabels = (analytics.peak_hours || []).length
                ? analytics.peak_hours.map((p) => `${p.label} (${p.orders} đơn)`).join(", ")
                : "Chưa có dữ liệu";

            const occHtml = (analytics.branch_occupancy || [])
                .map(
                    (b) => `<div class="occupancy-row">
                        <div class="occupancy-row-head">
                            <strong class="occupancy-branch-name" title="${esc(b.branch_name)}">${esc(b.branch_name)}</strong>
                            <span class="occupancy-meta">${b.occupied_tables}/${b.total_tables} bàn (${b.occupancy_pct}%)${b.waitlist_count ? ` · ${b.waitlist_count} chờ` : ""}</span>
                        </div>
                        <div class="occupancy-track">
                            <div class="occupancy-fill" style="width:${b.occupancy_pct}%"></div>
                        </div>
                    </div>`
                )
                .join("");

            const st = analytics.status_breakdown || {};
            const rev = analytics.revenue_summary || {};
            const wlList = Array.isArray(waitlist) ? waitlist : [];

            const wlHtml = wlList.length
                ? wlList
                    .map(
                        (w) => `<div class="waitlist-owner-row">
                            <div class="waitlist-owner-info">
                                <strong>${esc(w.customer_name)}</strong>
                                <span class="waitlist-owner-meta">${w.guest_count} khách · ${esc(w.branch_name)} · SĐT: ${esc(w.customer_phone || "—")} · ${esc(w.status)}</span>
                            </div>
                            <button type="button" class="btn-action btn-confirm-act btn-owner-wl-notify" data-wl-id="${w.id}">Báo có bàn</button>
                        </div>`
                    )
                    .join("")
                : `<p class="analytics-empty-note">Chưa có khách nào trong hàng chờ.</p>`;

            body.innerHTML = `
                <div class="analytics-kpi-grid">
                    <div class="analytics-kpi-card">
                        <span class="analytics-kpi-label">Giờ cao điểm</span>
                        <strong class="analytics-kpi-val">${esc(peakLabels)}</strong>
                    </div>
                    <div class="analytics-kpi-card">
                        <span class="analytics-kpi-label">Lấp đầy trung bình</span>
                        <strong class="analytics-kpi-val">${analytics.overall_occupancy_pct || 0}%</strong>
                    </div>
                    <div class="analytics-kpi-card">
                        <span class="analytics-kpi-label">Hoàn tất / Hủy</span>
                        <strong class="analytics-kpi-val">${st.completion_rate_pct || 0}% / ${st.cancellation_rate_pct || 0}%</strong>
                    </div>
                    <div class="analytics-kpi-card">
                        <span class="analytics-kpi-label">Doanh thu đặt trước</span>
                        <strong class="analytics-kpi-val">${fmtVnd(rev.preorder_revenue)}</strong>
                    </div>
                </div>
                <div class="analytics-grid">
                    <div class="analytics-box">
                        <strong class="analytics-box-title">Lượng đơn theo khung giờ (10h – 22h)</strong>
                        <div class="hourly-chart">${barsHtml}</div>
                    </div>
                    <div class="analytics-box">
                        <strong class="analytics-box-title">Tỷ lệ lấp đầy bàn theo chi nhánh</strong>
                        <div class="occupancy-list">${occHtml || `<p class="analytics-empty-note">Chưa có chi nhánh hoạt động.</p>`}</div>
                    </div>
                </div>
                <div class="analytics-box" style="margin-top:14px;">
                    <strong class="analytics-box-title">Hàng chờ thông minh (${wlList.length})</strong>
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
            body.innerHTML = `<p class="analytics-empty-note">Chưa tải được thống kê: ${esc(err.message || "")}</p>`;
        }
    }

    // =========================================================
    // #2 CAMERA QR SCANNER, SNAPSHOT & MULTI-REGION DECODER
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

    function showPhotoPreview(dataUrl) {
        const wrap = document.getElementById("qr-photo-preview-wrap");
        const img = document.getElementById("qr-photo-preview");
        if (!wrap || !img) return;
        if (!dataUrl) {
            wrap.hidden = true;
            img.removeAttribute("src");
            return;
        }
        img.src = dataUrl;
        wrap.hidden = false;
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
            // ignore unsupported source
        }
        return "";
    }

    function applyAdaptiveContrast(imgData, factor = 0.92) {
        const data = imgData.data;
        let sum = 0;
        const pixels = data.length / 4;
        for (let i = 0; i < data.length; i += 4) {
            sum += data[i] * 0.299 + data[i + 1] * 0.587 + data[i + 2] * 0.114;
        }
        const threshold = Math.max(60, Math.min(195, (sum / Math.max(1, pixels)) * factor));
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

    function tryJsQrOnCanvas(canvas, ctx, contrastFactor = 0) {
        if (typeof window.jsQR !== "function") return "";
        const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        if (contrastFactor > 0) {
            applyAdaptiveContrast(imgData, contrastFactor);
        }
        const hit = window.jsQR(imgData.data, imgData.width, imgData.height, {
            inversionAttempts: "attemptBoth",
        });
        return hit && hit.data ? hit.data : "";
    }

    function drawRegionToCanvas(source, sx, sy, sw, sh, maxSide, whitePad, smoothBlur = false) {
        const scale = Math.min(1, maxSide / Math.max(sw, sh));
        const dw = Math.max(140, Math.round(sw * scale));
        const dh = Math.max(140, Math.round(sh * scale));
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
        _qrCtx.save();
        _qrCtx.fillStyle = "#ffffff";
        _qrCtx.fillRect(0, 0, cw, ch);
        _qrCtx.imageSmoothingEnabled = true;
        _qrCtx.imageSmoothingQuality = "high";
        if (smoothBlur && "filter" in _qrCtx) {
            _qrCtx.filter = "blur(0.8px)";
        }
        _qrCtx.drawImage(source, sx, sy, sw, sh, whitePad, whitePad, dw, dh);
        _qrCtx.restore();
        return { canvas: _qrCanvas, ctx: _qrCtx };
    }

    function drawCenteredToCanvas(source, srcW, srcH, cropRatio, maxSide, whitePad, smoothBlur = false) {
        const cropW = Math.round(srcW * cropRatio);
        const cropH = Math.round(srcH * cropRatio);
        const sx = Math.max(0, Math.floor((srcW - cropW) / 2));
        const sy = Math.max(0, Math.floor((srcH - cropH) / 2));
        return drawRegionToCanvas(source, sx, sy, cropW, cropH, maxSide, whitePad, smoothBlur);
    }

    async function decodeMultiPassFromSource(source, srcW, srcH) {
        // 1. BarcodeDetector gốc trên ảnh độ phân giải đầy đủ
        let raw = await tryBarcodeDetector(source);
        if (raw) return raw;

        // 2. Đa tỷ lệ toàn khung & cắt trung tâm (bắt ảnh chụp toàn màn hình / camera 12MP / sọc moiré)
        const centerRegions = [
            { sx: 0, sy: 0, sw: srcW, sh: srcH, maxSide: 1400, pad: 28, blur: false, contrast: 0 },
            { sx: 0, sy: 0, sw: srcW, sh: srcH, maxSide: 900, pad: 24, blur: false, contrast: 0 },
            { sx: 0, sy: 0, sw: srcW, sh: srcH, maxSide: 550, pad: 24, blur: true, contrast: 0 },
            {
                sx: Math.floor(srcW * 0.175),
                sy: Math.floor(srcH * 0.175),
                sw: Math.round(srcW * 0.65),
                sh: Math.round(srcH * 0.65),
                maxSide: 900,
                pad: 24,
                blur: false,
                contrast: 0,
            },
            {
                sx: Math.floor(srcW * 0.275),
                sy: Math.floor(srcH * 0.275),
                sw: Math.round(srcW * 0.45),
                sh: Math.round(srcH * 0.45),
                maxSide: 800,
                pad: 24,
                blur: false,
                contrast: 0,
            },
        ];

        // 3. 4 góc phần tư chồng lấn (62% × 62%) để bắt QR nằm lệch tâm khi chụp bằng điện thoại
        const qW = Math.round(srcW * 0.62);
        const qH = Math.round(srcH * 0.62);
        const quadRegions = [
            { sx: 0, sy: 0, sw: qW, sh: qH, maxSide: 850, pad: 22, blur: false, contrast: 0 },
            { sx: Math.max(0, srcW - qW), sy: 0, sw: qW, sh: qH, maxSide: 850, pad: 22, blur: false, contrast: 0 },
            { sx: 0, sy: Math.max(0, srcH - qH), sw: qW, sh: qH, maxSide: 850, pad: 22, blur: false, contrast: 0 },
            {
                sx: Math.max(0, srcW - qW),
                sy: Math.max(0, srcH - qH),
                sw: qW,
                sh: qH,
                maxSide: 850,
                pad: 22,
                blur: false,
                contrast: 0,
            },
        ];

        // 4. Hai lượt tăng tương phản đen-trắng + làm mịn chống lóa/bóng
        const contrastPasses = [
            { sx: 0, sy: 0, sw: srcW, sh: srcH, maxSide: 900, pad: 28, blur: true, contrast: 0.88 },
            { sx: 0, sy: 0, sw: srcW, sh: srcH, maxSide: 900, pad: 28, blur: true, contrast: 1.04 },
            {
                sx: Math.floor(srcW * 0.175),
                sy: Math.floor(srcH * 0.175),
                sw: Math.round(srcW * 0.65),
                sh: Math.round(srcH * 0.65),
                maxSide: 850,
                pad: 24,
                blur: true,
                contrast: 0.92,
            },
        ];

        for (const r of [...centerRegions, ...quadRegions, ...contrastPasses]) {
            const { canvas, ctx } = drawRegionToCanvas(
                source,
                r.sx,
                r.sy,
                r.sw,
                r.sh,
                r.maxSide,
                r.pad,
                r.blur
            );
            raw = tryJsQrOnCanvas(canvas, ctx, r.contrast);
            if (raw) return raw;
            if (!r.contrast) {
                raw = await tryBarcodeDetector(canvas);
                if (raw) return raw;
            }
        }
        return "";
    }

    function updateCameraButtons(isRunning) {
        const startBtn = document.getElementById("btn-qr-camera-start");
        const stage = document.getElementById("qr-scanner-stage");
        if (startBtn) startBtn.hidden = isRunning;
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
            showPhotoPreview("");
            const modal = document.getElementById("modal-checkin");
            if (modal) modal.hidden = true;
            if (input) input.value = "";
            setQrStatus("", "info");
            document.getElementById("btn-refresh")?.click();
            void loadOwnerAnalytics();
            return true;
        } catch (err) {
            const msg = err.message || "Không check-in được mã này.";
            setQrStatus(msg, "error");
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
        setQrStatus(`Đã nhận mã QR: ${code}`, "success");

        const autoSubmit = document.getElementById("qr-auto-submit");
        if (autoSubmit && autoSubmit.checked) {
            setQrStatus(`Đang check-in mã ${code}...`, "info");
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
                    let raw = await tryBarcodeDetector(video);
                    if (!raw) {
                        const cropRatio = _qrFrameIndex % 3 === 0 ? 1.0 : 0.72;
                        const { canvas, ctx } = drawCenteredToCanvas(
                            video,
                            video.videoWidth,
                            video.videoHeight,
                            cropRatio,
                            800,
                            18,
                            false
                        );
                        raw = tryJsQrOnCanvas(canvas, ctx, _qrFrameIndex % 2 === 0 ? 0.92 : 0);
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
        showPhotoPreview("");
        _qrFacingMode = facingMode;
        if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
            setQrStatus(
                "Trình duyệt chặn mở camera trực tiếp do đang chạy HTTP LAN. Hãy bấm nút 'Chụp ảnh QR' hoặc 'Chọn ảnh từ máy'.",
                "error"
            );
            return;
        }
        setQrStatus("Đang mở camera...", "info");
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
            setQrStatus("Đưa mã QR vào khung ngắm hoặc bấm 'Chụp khung hình' để giải mã ảnh nét cao.", "info");
            scheduleCameraScanLoop();
        } catch (err) {
            stopQrCamera();
            setQrStatus(
                `Không mở được camera (${err.name || "bị từ chối"}). Hãy thử nút 'Chụp ảnh QR' hoặc nhập mã thủ công.`,
                "error"
            );
        }
    }

    async function captureVideoFrameAndDecode() {
        const video = document.getElementById("qr-video");
        if (!video || video.readyState < 2 || !video.videoWidth) {
            setQrStatus("Camera chưa sẵn sàng khung hình, thử lại sau 1 giây.", "error");
            return;
        }
        setQrStatus("Đang chụp khung hình & phân tích QR...", "info");
        const snapCanvas = document.createElement("canvas");
        snapCanvas.width = video.videoWidth;
        snapCanvas.height = video.videoHeight;
        const sctx = snapCanvas.getContext("2d", { willReadFrequently: true });
        sctx.drawImage(video, 0, 0, snapCanvas.width, snapCanvas.height);
        showPhotoPreview(snapCanvas.toDataURL("image/jpeg", 0.92));

        const raw = await decodeMultiPassFromSource(snapCanvas, snapCanvas.width, snapCanvas.height);
        if (!raw) {
            setQrStatus("Ảnh vừa chụp chưa nhận được QR. Hãy đưa camera lại gần (15–25cm) và chụp lại.", "error");
            return;
        }
        await handleDecodedPayload(raw);
    }

    async function loadImageSourceFromFile(file) {
        let previewUrl = "";
        try {
            previewUrl = URL.createObjectURL(file);
            showPhotoPreview(previewUrl);
        } catch {
            previewUrl = "";
        }

        if (typeof window.createImageBitmap === "function") {
            try {
                const bitmap = await window.createImageBitmap(file, { imageOrientation: "from-image" });
                return {
                    source: bitmap,
                    width: bitmap.width,
                    height: bitmap.height,
                    cleanup: () => {
                        if (typeof bitmap.close === "function") bitmap.close();
                        if (previewUrl) URL.revokeObjectURL(previewUrl);
                    },
                };
            } catch {
                // fallback to HTMLImageElement
            }
        }

        const objUrl = previewUrl || URL.createObjectURL(file);
        const img = await new Promise((resolve, reject) => {
            const image = new Image();
            image.onload = () => resolve(image);
            image.onerror = () => reject(new Error("Không đọc được tệp ảnh."));
            image.src = objUrl;
        });
        return {
            source: img,
            width: img.naturalWidth || img.width || 300,
            height: img.naturalHeight || img.height || 300,
            cleanup: () => URL.revokeObjectURL(objUrl),
        };
    }

    async function decodeQrFromFile(file) {
        if (!file) return;
        stopQrCamera();
        setQrStatus("Đang phân tích ảnh QR đa vùng...", "info");
        let loaded = null;
        try {
            loaded = await loadImageSourceFromFile(file);
            const raw = await decodeMultiPassFromSource(loaded.source, loaded.width, loaded.height);
            if (!raw) {
                setQrStatus(
                    "Không tìm thấy mã QR rõ nét trong ảnh. Hãy chụp vuông góc đủ sáng hoặc dùng ảnh tải từ nút 'Tải ảnh QR' trên vé khách.",
                    "error"
                );
                return;
            }
            await handleDecodedPayload(raw);
        } catch (err) {
            setQrStatus(err.message || "Không giải mã được ảnh QR.", "error");
        } finally {
            if (loaded && typeof loaded.cleanup === "function") {
                loaded.cleanup();
            }
        }
    }

    function isTouchOrMobileDevice() {
        return (
            window.matchMedia("(pointer: coarse)").matches ||
            /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || "")
        );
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
                    showPhotoPreview("");
                }
            }).observe(checkinModal, { attributes: true, attributeFilter: ["hidden"] });
        }
        window.addEventListener("pagehide", stopQrCamera);

        const openCheckinModal = () => {
            if (checkinModal) checkinModal.hidden = false;
            showPhotoPreview("");
            setQrStatus("", "info");
            document.getElementById("checkin-code-input")?.focus();
        };
        document.getElementById("btn-owner-checkin-open")?.addEventListener("click", openCheckinModal);
        document.getElementById("dock-btn-qr")?.addEventListener("click", openCheckinModal);

        if (new URLSearchParams(window.location.search).get("open_qr") === "1") {
            openCheckinModal();
            if (window.history?.replaceState) {
                window.history.replaceState({}, document.title, window.location.pathname);
            }
        }

        // Cấu hình Gmail thông báo (Google Apps Script / SMTP)
        const GAS_TEMPLATE_CODE = `function doPost(e){var d=JSON.parse(e.postData.contents);var T='';if(T&&d.token!==T)return out({ok:false,error:'bad token'});try{MailApp.sendEmail({to:d.to,subject:d.subject,htmlBody:d.html,body:d.text||'',name:d.fromName||'TableReserve'});return out({ok:true});}catch(err){return out({ok:false,error:String(err)});}}
function out(o){return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);}`;

        const copyTextSafe = async (text) => {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
                return;
            }
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.focus();
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
        };

        document.getElementById("btn-copy-gas-code")?.addEventListener("click", async () => {
            try {
                await copyTextSafe(GAS_TEMPLATE_CODE);
                showToast("Đã sao chép mã Apps Script mẫu. Dán vào script.google.com rồi triển khai Ứng dụng web.", "success");
            } catch (err) {
                showToast("Không sao chép tự động được, vui lòng sao chép thủ công.", "danger");
            }
        });

        const emailModal = document.getElementById("modal-email-config");
        const emailStatus = document.getElementById("email-config-status");
        const setEmailStatus = (msg, kind = "info") => {
            if (!emailStatus) return;
            emailStatus.className = `qr-scan-status ${kind}`;
            emailStatus.textContent = msg;
        };
        const describeEmailProvider = (cfg) => {
            const storageTag = cfg.storage === "neon_db" ? " · Lưu bền vững trên Neon DB" : "";
            if (!cfg.configured) {
                return `Chưa cấu hình Google Apps Script (GMAIL_SCRIPT_URL) hoặc SMTP (đang chạy chế độ mock)${storageTag}.`;
            }
            if (cfg.provider === "gas") {
                return `Đang hoạt động: Google Apps Script (HTTPS cổng 443)${storageTag}.`;
            }
            return `Đang hoạt động: ${cfg.provider.toUpperCase()} (${cfg.from_address || cfg.smtp_user || ""})${storageTag}.`;
        };
        const syncTokenControls = (hasToken) => {
            const gasTokenEl = document.getElementById("cfg-gas-token");
            const clearWrap = document.getElementById("cfg-clear-gas-token-wrap");
            const clearChk = document.getElementById("cfg-clear-gas-token");
            if (gasTokenEl) {
                gasTokenEl.value = "";
                gasTokenEl.placeholder = hasToken
                    ? "Đã lưu mã bảo mật — để trống để giữ nguyên"
                    : "Để trống nếu không đặt biến T trong script";
            }
            if (clearWrap) clearWrap.hidden = !hasToken;
            if (clearChk) clearChk.checked = false;
        };
        const loadEmailConfig = async () => {
            setEmailStatus("Đang kiểm tra trạng thái Gmail...", "info");
            try {
                const cfg = await api.get("/restaurant/me/email-config");
                const gasUrlEl = document.getElementById("cfg-gas-url");
                const userEl = document.getElementById("cfg-smtp-user");
                const ownerEl = document.getElementById("cfg-owner-email");
                const testEl = document.getElementById("cfg-test-email");
                if (gasUrlEl) gasUrlEl.value = cfg.gmail_script_url || "";
                syncTokenControls(Boolean(cfg.has_script_token));
                if (userEl) userEl.value = cfg.smtp_user || "";
                if (ownerEl) ownerEl.value = cfg.owner_notification_email || cfg.restaurant_contact_email || "";
                if (testEl && !testEl.value) testEl.value = cfg.owner_notification_email || cfg.smtp_user || "";
                setEmailStatus(describeEmailProvider(cfg), cfg.configured ? "success" : "error");
            } catch (err) {
                setEmailStatus(err.message || "Không tải được cấu hình email.", "error");
            }
        };
        document.getElementById("btn-open-email-config")?.addEventListener("click", () => {
            if (emailModal) emailModal.hidden = false;
            void loadEmailConfig();
        });
        document.getElementById("btn-save-email-config")?.addEventListener("click", async () => {
            const gasUrl = document.getElementById("cfg-gas-url")?.value.trim() || "";
            const gasToken = document.getElementById("cfg-gas-token")?.value.trim() || "";
            const clearToken = Boolean(document.getElementById("cfg-clear-gas-token")?.checked);
            const payload = {
                gmail_script_url: gasUrl,
                clear_script_token: clearToken,
                smtp_user: document.getElementById("cfg-smtp-user")?.value.trim() || "",
                smtp_password: document.getElementById("cfg-smtp-password")?.value || "",
                owner_notification_email: document.getElementById("cfg-owner-email")?.value.trim() || "",
            };
            if (!clearToken && gasToken) payload.gmail_script_token = gasToken;
            try {
                const res = await api.post("/restaurant/me/email-config", payload);
                const pwEl = document.getElementById("cfg-smtp-password");
                if (pwEl) pwEl.value = "";
                syncTokenControls(Boolean(res.has_script_token));
                setEmailStatus(
                    res.configured
                        ? describeEmailProvider(res)
                        : "Đã lưu, nhưng hãy dán URL Web App Google Apps Script (/exec) hoặc cấu hình SMTP để kích hoạt.",
                    res.configured ? "success" : "info"
                );
                showToast(res.detail || "Đã lưu cấu hình Gmail.", "success");
            } catch (err) {
                setEmailStatus(err.message || "Không lưu được cấu hình.", "error");
                showToast(err.message || "Không lưu được cấu hình.", "danger");
            }
        });
        document.getElementById("btn-test-email")?.addEventListener("click", async () => {
            const target = document.getElementById("cfg-test-email")?.value.trim() || "";
            setEmailStatus("Đang gửi email kiểm tra...", "info");
            try {
                const res = await api.post("/restaurant/me/email-test", { target_email: target });
                setEmailStatus(res.detail || "Đã gửi email thử nghiệm thành công!", "success");
                showToast(res.detail || "Đã gửi email thử nghiệm!", "success");
            } catch (err) {
                setEmailStatus(err.message || "Gửi email kiểm tra thất bại.", "error");
                showToast(err.message || "Gửi email kiểm tra thất bại.", "danger");
            }
        });

        document.getElementById("btn-qr-camera-start")?.addEventListener("click", () => {
            void startQrCamera(_qrFacingMode);
        });
        document.getElementById("btn-qr-camera-snap")?.addEventListener("click", () => {
            void captureVideoFrameAndDecode();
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
        const cameraFileInput = document.getElementById("qr-camera-file-input");

        document.getElementById("btn-qr-upload")?.addEventListener("click", () => {
            fileInput?.click();
        });

        document.getElementById("btn-qr-capture")?.addEventListener("click", () => {
            if (isTouchOrMobileDevice() && cameraFileInput) {
                cameraFileInput.click();
            } else {
                void startQrCamera(_qrFacingMode);
            }
        });

        [fileInput, cameraFileInput].forEach((inp) => {
            inp?.addEventListener("change", async (e) => {
                const file = e.target.files && e.target.files[0];
                if (file) {
                    await decodeQrFromFile(file);
                }
                e.target.value = "";
            });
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
