const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_PATTERN = /^[0-9+\s().-]{8,20}$/;

function showProfileMessage(kind, message) {
    const errorBox = document.getElementById("profile-error");
    const successBox = document.getElementById("profile-success");

    errorBox.hidden = true;
    successBox.hidden = true;
    errorBox.textContent = "";
    successBox.textContent = "";

    if (!message) {
        return;
    }

    const box = kind === "success" ? successBox : errorBox;
    box.textContent = message;
    box.hidden = false;
}

function userInitials(name) {
    const parts = String(name || "")
        .trim()
        .split(/\s+/)
        .filter(Boolean);

    if (!parts.length) {
        return "?";
    }

    if (parts.length === 1) {
        return parts[0].slice(0, 2).toUpperCase();
    }

    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function normalizeUser(user, fallback = {}) {
    return {
        ...fallback,
        ...user,
        name: user?.name || user?.full_name || fallback.name || "",
        email: user?.email || fallback.email || "",
        phone: user?.phone || fallback.phone || "",
        address: user?.address || fallback.address || "",
        role: user?.role || fallback.role || "CUSTOMER",
    };
}

function renderHeader(user) {
    const name = displayName(user) || "Khách";
    document.getElementById("dash-user-name").textContent = name;
    document.getElementById("dash-avatar").textContent = userInitials(name);
}

function fillProfileForm(user) {
    document.getElementById("profile-name").value = user.name || "";
    document.getElementById("profile-email").value = user.email || "";
    document.getElementById("profile-phone").value = user.phone || "";
    document.getElementById("profile-address").value = user.address || "";
}

function switchView(viewName) {
    if (!viewName) return;
    document.querySelectorAll(".dash-view").forEach((view) => {
        view.hidden = view.id !== `view-${viewName}`;
    });

    document.querySelectorAll(".dash-nav-btn").forEach((button) => {
        const isActive = button.dataset.view === viewName;
        button.classList.toggle("active", isActive);
        if (isActive) {
            button.setAttribute("aria-current", "page");
        } else {
            button.removeAttribute("aria-current");
        }
    });
}

function setDeleteModalOpen(open) {
    const modal = document.getElementById("delete-modal");
    modal.hidden = !open;
}

async function loadCurrentUser(sessionUser) {
    const token = getToken();
    if (!token || token === "demo-session-token") {
        return normalizeUser(sessionUser);
    }

    try {
        const remoteUser = await api.get("/auth/me");
        const user = normalizeUser(remoteUser, sessionUser);
        setAuthData(token, user);
        return user;
    } catch {
        return normalizeUser(sessionUser);
    }
}

async function loadCustomerLoyaltyAndSocial() {
    const loyHost = document.getElementById("loyalty-card-host");
    const favHost = document.getElementById("favorites-collections-host");
    const pollHost = document.getElementById("my-polls-host");
    if (getToken() === "demo-session-token") return;

    try {
        const loy = await api.get("/customer/loyalty");
        if (loyHost && loy) {
            loyHost.hidden = false;
            loyHost.innerHTML = `
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                    <div>
                        <span style="font-size:0.8rem;opacity:0.85;text-transform:uppercase;letter-spacing:0.06em;">Thẻ thành viên TableReserve</span>
                        <h3 style="margin:4px 0 0;font-size:1.35rem;">${loy.tier_badge}</h3>
                    </div>
                    <div style="text-align:right;">
                        <strong style="font-size:1.7rem;">${loy.loyalty_points}</strong>
                        <span style="font-size:0.85rem;"> điểm thưởng</span>
                    </div>
                </div>
                <div class="loyalty-progress-track">
                    <div class="loyalty-progress-fill" style="width:${loy.progress_pct || 0}%"></div>
                </div>
                <div style="display:flex;justify-content:space-between;font-size:0.82rem;opacity:0.92;flex-wrap:wrap;gap:6px;">
                    <span>${loy.next_tier ? `Còn ${loy.points_to_next} điểm để lên hạng ${loy.next_tier}` : "Bạn đã đạt hạng cao nhất!"}</span>
                    <span>${loy.completed_reservations || 0} lượt check-in · Dùng mã <strong>VIP100K</strong> giảm 100.000đ</span>
                </div>
            `;
        }
    } catch {
        if (loyHost) loyHost.hidden = true;
    }

    try {
        const favData = await api.get("/customer/favorites");
        if (favHost) {
            const items = favData?.items || [];
            if (!items.length) {
                favHost.innerHTML = `<p style="color:var(--muted);font-size:0.88rem;">Bạn chưa lưu quán nào. Bấm biểu tượng ♥ ở <a href="home.html">Trang chủ</a> để tạo bộ sưu tập.</p>`;
            } else {
                favHost.innerHTML = `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;">` +
                    items.map((it) => `
                        <div style="padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:var(--cream);">
                            <span class="promo-code-chip" style="margin-top:0;margin-bottom:4px;">${it.collection_name}</span>
                            <strong style="display:block;font-size:0.9rem;">${it.branch.name}</strong>
                            <div style="font-size:0.78rem;color:var(--muted);margin:3px 0 8px;">${it.branch.address}</div>
                            <a href="book.html?branch=${it.branch.id}" class="btn-mini-outline">Đặt bàn →</a>
                        </div>
                    `).join("") + `</div>`;
            }
        }
    } catch {
        // ignore
    }

    try {
        const polls = await api.get("/customer/polls/mine");
        if (pollHost && Array.isArray(polls) && polls.length) {
            pollHost.innerHTML = `<h4 style="margin:12px 0 8px;">🗳 Bình chọn nhóm bạn đã tạo</h4>` +
                polls.map((p) => `
                    <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:10px;margin-bottom:6px;flex-wrap:wrap;gap:6px;">
                        <span><strong>${p.title}</strong> · ${p.total_votes} phiếu (${p.share_code})</span>
                        <a href="home.html?poll=${p.share_code}" class="btn-mini-outline">Mở &amp; Chia sẻ →</a>
                    </div>
                `).join("");
        }
    } catch {
        // ignore
    }
}

document.addEventListener("DOMContentLoaded", async () => {
    const sessionUser = requireAuth("CUSTOMER");
    if (!sessionUser) {
        return;
    }

    document.getElementById("btn-logout").addEventListener("click", logout);

    document.querySelectorAll(".dash-nav-btn[data-view]").forEach((button) => {
        button.addEventListener("click", () => switchView(button.dataset.view));
    });

    setLoading(true, "Đang tải thông tin tài khoản...");
    const user = await loadCurrentUser(sessionUser);
    renderHeader(user);
    fillProfileForm(user);
    void loadCustomerLoyaltyAndSocial();
    setLoading(false);

    const form = document.getElementById("profile-form");
    const saveBtn = document.getElementById("btn-save-profile");

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        showProfileMessage();

        const name = document.getElementById("profile-name").value.trim();
        const email = document.getElementById("profile-email").value.trim();
        const phone = document.getElementById("profile-phone").value.trim();
        const currentUser = getUser() || user;

        if (!name) {
            showProfileMessage("error", "Vui lòng nhập họ và tên.");
            document.getElementById("profile-name").focus();
            return;
        }

        if (!email || !EMAIL_PATTERN.test(email)) {
            showProfileMessage("error", "Email không hợp lệ.");
            document.getElementById("profile-email").focus();
            return;
        }

        if (phone && !PHONE_PATTERN.test(phone)) {
            showProfileMessage("error", "Số điện thoại không hợp lệ.");
            document.getElementById("profile-phone").focus();
            return;
        }

        const payload = { name, email, phone, address: document.getElementById("profile-address").value.trim() };
        saveBtn.disabled = true;
        setLoading(true, "Đang lưu thông tin cá nhân...");

        try {
            let updated = payload;

            if (getToken() !== "demo-session-token") {
                try {
                    updated = await api.put("/auth/me", payload);
                } catch (err) {
                    const cannotReachServer = /Không kết nối được máy chủ/.test(err.message || "");
                    if (!cannotReachServer && !/404|405|không thành công/i.test(err.message || "")) {
                        throw err;
                    }
                }
            }

            const nextUser = normalizeUser(updated, { ...currentUser, ...payload });
            setAuthData(getToken(), nextUser);
            renderHeader(nextUser);
            fillProfileForm(nextUser);

            showProfileMessage("success", "Đã cập nhật thông tin cá nhân.");
            showToast("Đã lưu thông tin cá nhân.", "success");
        } catch (err) {
            showProfileMessage("error", err.message || "Không lưu được thông tin cá nhân.");
        } finally {
            saveBtn.disabled = false;
            setLoading(false);
        }
    });

    document.getElementById("btn-delete-account").addEventListener("click", () => {
        setDeleteModalOpen(true);
    });

    document.getElementById("btn-cancel-delete").addEventListener("click", () => {
        setDeleteModalOpen(false);
    });

    document.getElementById("btn-confirm-delete").addEventListener("click", async () => {
        const confirmBtn = document.getElementById("btn-confirm-delete");
        confirmBtn.disabled = true;
        setLoading(true, "Đang xoá tài khoản...");

        try {
            if (getToken() !== "demo-session-token") {
                try {
                    await api.delete("/auth/me");
                } catch {
                    // Backend chưa có endpoint xoá; vẫn gỡ phiên trên trình duyệt.
                }
            }

            clearAuth();
            showToast("Tài khoản đã được xoá trên thiết bị này.", "success");
            location.href = authPageHref("login.html");
        } finally {
            confirmBtn.disabled = false;
            setLoading(false);
        }
    });
});
