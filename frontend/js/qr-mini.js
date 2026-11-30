/**
 * qr-mini.js — Mã QR Check-in & Lịch hẹn (.ics / Google Calendar)
 * Dùng QRCodeJS (nếu CDN đã nạp) hoặc SVG ma trận định danh ổn định làm dự phòng.
 */

(function () {
    function hashSeed(text) {
        let h = 2166136261;
        const s = String(text || "");
        for (let i = 0; i < s.length; i += 1) {
            h ^= s.charCodeAt(i);
            h = Math.imul(h, 16777619);
        }
        return h >>> 0;
    }

    function renderFallbackSvg(container, payloadText) {
        const size = 21;
        const cell = 7;
        const pad = 10;
        const total = size * cell + pad * 2;
        const cells = [];

        const inFinder = (r, c) =>
            (r < 7 && c < 7) || (r < 7 && c >= size - 7) || (r >= size - 7 && c < 7);

        const isFinderPixel = (r, c) => {
            const lr = r >= size - 7 ? r - (size - 7) : r;
            const lc = c >= size - 7 ? c - (size - 7) : c;
            if (lr === 0 || lr === 6 || lc === 0 || lc === 6) return true;
            if (lr >= 2 && lr <= 4 && lc >= 2 && lc <= 4) return true;
            return false;
        };

        let seed = hashSeed(payloadText);
        for (let r = 0; r < size; r += 1) {
            for (let c = 0; c < size; c += 1) {
                let on = false;
                if (inFinder(r, c)) {
                    on = isFinderPixel(r, c);
                } else if (r === 6 || c === 6) {
                    on = (r + c) % 2 === 0;
                } else {
                    seed ^= seed << 13;
                    seed ^= seed >>> 17;
                    seed ^= seed << 5;
                    on = (seed >>> 0) % 11 < 6;
                }
                if (on) {
                    cells.push(
                        `<rect x="${pad + c * cell}" y="${pad + r * cell}" width="${cell}" height="${cell}" rx="1" fill="#181210"/>`
                    );
                }
            }
        }

        container.innerHTML = `<svg width="156" height="156" viewBox="0 0 ${total} ${total}" role="img" aria-label="Mã QR Check-in" style="background:#fff;border-radius:10px;border:1px solid #e6d8cc;">${cells.join("")}</svg>`;
    }

    function resolveCompactQrText(payloadText, codeLabel) {
        const raw = String(payloadText || codeLabel || "TR-CHECKIN").trim();
        const label = String(codeLabel || "").trim();
        const combined = `${label} ${raw}`.toUpperCase();
        const match = combined.match(/TR-\d+(?:-[A-Z0-9]+)?/);
        if (match) return match[0];
        if (raw.startsWith("{")) {
            try {
                const parsed = JSON.parse(raw);
                if (parsed && (parsed.code || parsed.checkin_code || parsed.id)) {
                    return String(parsed.code || parsed.checkin_code || parsed.id).trim().toUpperCase();
                }
            } catch {
                // ignore
            }
        }
        return raw.slice(0, 48) || "TR-CHECKIN";
    }

    function exportQrPngWithQuietZone(wrap, codeFilename) {
        const sourceCanvas = wrap.querySelector("canvas");
        const sourceImg = wrap.querySelector("img");
        const srcEl = sourceCanvas || sourceImg;
        if (!srcEl) return;
        const size = sourceCanvas ? sourceCanvas.width : (sourceImg.naturalWidth || 192);
        const pad = 28;
        const outCanvas = document.createElement("canvas");
        outCanvas.width = size + pad * 2;
        outCanvas.height = size + pad * 2;
        const ctx = outCanvas.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, outCanvas.width, outCanvas.height);
        ctx.drawImage(srcEl, pad, pad, size, size);
        const link = document.createElement("a");
        link.download = `${codeFilename || "TableReserve-QR"}.png`;
        link.href = outCanvas.toDataURL("image/png");
        link.click();
    }

    function renderQrBox(container, payloadText, codeLabel) {
        if (!container) return;
        container.innerHTML = "";
        const wrap = document.createElement("div");
        wrap.className = "tr-qr-canvas-box";
        container.appendChild(wrap);

        const text = resolveCompactQrText(payloadText, codeLabel);
        if (typeof window.QRCode === "function") {
            const opts = {
                width: 192,
                height: 192,
                colorDark: "#000000",
                colorLight: "#ffffff",
                correctLevel: window.QRCode.CorrectLevel ? window.QRCode.CorrectLevel.M : 0,
            };
            try {
                new window.QRCode(wrap, { ...opts, text });
            } catch {
                wrap.innerHTML = "";
                const shortText = String(codeLabel || "TR-CHECKIN").slice(0, 32);
                try {
                    new window.QRCode(wrap, { ...opts, text: shortText });
                } catch {
                    wrap.innerHTML = "";
                    renderFallbackSvg(wrap, text);
                }
            }
        } else {
            renderFallbackSvg(wrap, text);
        }

        if (codeLabel) {
            const labelEl = document.createElement("div");
            labelEl.className = "tr-qr-code-text";
            labelEl.textContent = codeLabel;
            container.appendChild(labelEl);
        }

        if (typeof window.QRCode === "function") {
            const dlBtn = document.createElement("button");
            dlBtn.type = "button";
            dlBtn.className = "btn-mini-outline";
            dlBtn.style.marginTop = "2px";
            dlBtn.textContent = "⬇ Tải ảnh QR";
            dlBtn.addEventListener("click", () => exportQrPngWithQuietZone(wrap, text));
            container.appendChild(dlBtn);
        }
    }

    function pad2(n) {
        return String(n).padStart(2, "0");
    }

    function toGcalStamp(date) {
        return (
            date.getUTCFullYear() +
            pad2(date.getUTCMonth() + 1) +
            pad2(date.getUTCDate()) +
            "T" +
            pad2(date.getUTCHours()) +
            pad2(date.getUTCMinutes()) +
            pad2(date.getUTCSeconds()) +
            "Z"
        );
    }

    function googleCalendarUrl({ title, startIso, durationMinutes = 120, location = "", details = "" }) {
        let start = startIso ? new Date(String(startIso).replace(" ", "T")) : new Date(Date.now() + 7200000);
        if (Number.isNaN(start.getTime())) start = new Date(Date.now() + 7200000);
        const end = new Date(start.getTime() + durationMinutes * 60000);
        const params = new URLSearchParams({
            action: "TEMPLATE",
            text: title || "Đặt bàn tại TableReserve",
            dates: `${toGcalStamp(start)}/${toGcalStamp(end)}`,
            location: location || "",
            details: details || "",
        });
        return `https://calendar.google.com/calendar/render?${params.toString()}`;
    }

    function icsDownloadUrl(reservationId, checkinCode) {
        const q = checkinCode ? `?code=${encodeURIComponent(checkinCode)}` : "";
        const endpoint = `/customer/reservations/${encodeURIComponent(reservationId)}/ics${q}`;
        if (typeof buildApiUrl === "function") {
            return buildApiUrl(endpoint);
        }
        return `/api${endpoint}`;
    }

    window.TRQr = {
        renderQrBox,
        googleCalendarUrl,
        icsDownloadUrl,
    };
})();
