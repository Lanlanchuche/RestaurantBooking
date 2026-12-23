"""
email_service.py

Dịch vụ gửi email thông báo tự động.
Hỗ trợ gửi email bất đồng bộ thông qua ThreadPoolExecutor, định dạng HTML
email với giao diện sáng (light theme) theo bảng màu wine / gold / paper
của TableReserve.

Hai cách gửi, chọn bằng EMAIL_PROVIDER (mặc định "auto"):

1. HTTPS API (khuyến nghị khi deploy lên PaaS — cổng 443 luôn mở):
       EMAIL_PROVIDER = resend | sendgrid | brevo
       RESEND_API_KEY / SENDGRID_API_KEY / BREVO_API_KEY
       EMAIL_FROM = "TableReserve <no-reply@domain-cua-ban>"

2. SMTP (chỉ dùng khi máy chủ cho phép cổng 25/465/587):
       SMTP_HOST (mặc định: smtp.gmail.com)
       SMTP_PORT (mặc định: 587)
       SMTP_USER
       SMTP_PASSWORD
       SMTP_USE_SSL (mặc định: false — dùng STARTTLS; bật cho cổng 465)
       SMTP_TIMEOUT (mặc định: 15 giây)
       SMTP_MAX_RETRIES (mặc định: 3 lần)
       SMTP_RETRY_DELAY (mặc định: 2 giây, tăng dần theo cấp số nhân)

Chế độ "auto": dùng API key HTTPS nếu có (resend → sendgrid → brevo),
sau đó mới đến SMTP nếu có SMTP_USER/SMTP_PASSWORD.

Nếu không cấu hình được cách nào, email sẽ được in ra log ở mức WARNING
thay vì gửi thật để phục vụ phát triển.

Lưu ý triển khai: Render chặn outbound tới cổng 25/465/587 với web service
gói Free (từ 26/09/2025), nên Gmail SMTP chỉ gửi được khi nâng lên gói trả
phí hoặc chuyển sang EMAIL_PROVIDER dùng HTTPS API.

Mỗi email được gửi dưới dạng multipart/alternative gồm bản text/plain và
text/html. Các lần gửi được đưa vào hàng đợi của ThreadPoolExecutor và tự
động thử lại khi SMTP gặp lỗi tạm thời.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import parseaddr
from html.parser import HTMLParser

logger = logging.getLogger(__name__)

# Khóa cấu hình email được lưu bền vững trong bảng system_settings trên database.
EMAIL_SETTING_KEYS = (
    "EMAIL_PROVIDER",
    "GMAIL_SCRIPT_URL",
    "GMAIL_SCRIPT_TOKEN",
    "OWNER_NOTIFICATION_EMAIL",
    "EMAIL_FROM",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
)
_BOOTSTRAP_SETTING_KEYS = (
    "GMAIL_SCRIPT_URL",
    "GMAIL_SCRIPT_TOKEN",
    "OWNER_NOTIFICATION_EMAIL",
    "EMAIL_FROM",
    "SMTP_USER",
    "SMTP_PASSWORD",
)
_DB_EMAIL_SETTINGS: dict[str, str] = {}

_SEATING_AREA_LABELS = {
    "indoor": "Trong nhà",
    "window": "Cạnh cửa sổ / ban công",
    "vip": "Phòng VIP riêng",
    "outdoor": "Ngoài trời",
}


def _seating_area_label(area: str | None) -> str:
    raw = (area or "").strip()
    if not raw:
        return ""
    return _SEATING_AREA_LABELS.get(raw.lower(), raw)


def _cfg_get(name: str, default: str = "") -> str:
    """Ưu tiên cấu hình từ bảng system_settings (Neon DB), sau đó tới biến môi trường."""
    if name in _DB_EMAIL_SETTINGS:
        val = (_DB_EMAIL_SETTINGS.get(name) or "").strip()
        return val if val else default
    return (os.getenv(name) or default).strip()


def load_email_settings_from_db(session_factory) -> dict[str, str]:
    """
    Nạp cấu hình email từ bảng system_settings vào cache RAM khi khởi động.

    Nếu một khóa bootstrap chưa có trong database nhưng đang có ở biến môi trường
    (.env local hoặc Render Environment), tự động chép sang database một lần để
    các instance sau (kể cả Render spin-down) vẫn đọc được cấu hình thống nhất.
    """
    from backend.models import SystemSetting

    db = session_factory()
    try:
        rows = (
            db.query(SystemSetting)
            .filter(SystemSetting.key.in_(EMAIL_SETTING_KEYS))
            .all()
        )
        _DB_EMAIL_SETTINGS.clear()
        existing_keys: set[str] = set()
        for row in rows:
            existing_keys.add(row.key)
            _DB_EMAIL_SETTINGS[row.key] = (row.value or "").strip()

        bootstrapped = False
        for key in _BOOTSTRAP_SETTING_KEYS:
            if key in existing_keys:
                continue
            env_val = (os.getenv(key) or "").strip()
            if env_val:
                db.add(SystemSetting(key=key, value=env_val))
                _DB_EMAIL_SETTINGS[key] = env_val
                bootstrapped = True

        if bootstrapped:
            db.commit()
            logger.info("Đã đồng bộ cấu hình email từ biến môi trường sang database (system_settings).")
        elif rows:
            logger.info("Đã nạp %d cấu hình email từ database (system_settings).", len(rows))
        return dict(_DB_EMAIL_SETTINGS)
    except Exception:
        db.rollback()
        logger.exception("Không nạp được cấu hình email từ bảng system_settings.")
        return dict(_DB_EMAIL_SETTINGS)
    finally:
        db.close()


def save_email_settings_to_db(db, updates: dict[str, str]) -> dict[str, str]:
    """Lưu bền vững các khóa cấu hình email vào bảng system_settings và cập nhật cache RAM."""
    from backend.models import SystemSetting

    allowed = {k: ("" if v is None else str(v).strip()) for k, v in updates.items() if k in EMAIL_SETTING_KEYS}
    if not allowed:
        return dict(_DB_EMAIL_SETTINGS)

    existing_rows = {
        row.key: row
        for row in db.query(SystemSetting).filter(SystemSetting.key.in_(allowed.keys())).all()
    }
    for key, val in allowed.items():
        row = existing_rows.get(key)
        if row is not None:
            row.value = val
        else:
            db.add(SystemSetting(key=key, value=val))
    db.commit()

    for key, val in allowed.items():
        _DB_EMAIL_SETTINGS[key] = val
        os.environ[key] = val
    return dict(_DB_EMAIL_SETTINGS)

# Việt Nam không có giờ mùa hè, dùng UTC+7 cố định để tránh phụ thuộc tzdata
# trên Windows (thư viện zoneinfo cần gói tzdata nếu hệ điều hành không có).
LOCAL_TIMEZONE = timezone(timedelta(hours=7))

DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
DEFAULT_SMTP_TIMEOUT_SECONDS = 15
DEFAULT_GAS_TIMEOUT_SECONDS = 20.0
DEFAULT_SMTP_MAX_RETRIES = 3
DEFAULT_SMTP_RETRY_DELAY_SECONDS = 2.0

DEFAULT_FROM_NAME = "TableReserve"

# Các nhà cung cấp gửi email qua HTTPS API (không dùng cổng SMTP).
HTTP_PROVIDERS = ("resend", "sendgrid", "brevo")

HTTP_API_ENDPOINTS = {
    "resend": "https://api.resend.com/emails",
    "sendgrid": "https://api.sendgrid.com/v3/mail/send",
    "brevo": "https://api.brevo.com/v3/smtp/email",
}

API_KEY_ENV = {
    "resend": "RESEND_API_KEY",
    "sendgrid": "SENDGRID_API_KEY",
    "brevo": "BREVO_API_KEY",
}


class EmailDeliveryError(Exception):
    """Lỗi trả về từ HTTPS API của nhà cung cấp email."""

    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        self.retryable = status_code == 429 or status_code >= 500
        super().__init__(f"HTTP {status_code}: {body[:300]}")


class EmailConfigError(Exception):
    """Cấu hình email thiếu hoặc sai — không thử lại vì không thể tự khỏi."""

    retryable = False


def _env_bool(name: str, default: bool = False) -> bool:
    """Đọc biến cấu hình dạng boolean."""

    raw_value = _cfg_get(name)

    if not raw_value:
        return default

    return raw_value.lower() in {"1", "true", "yes", "on"}


def _env_number(
    name: str,
    default,
    cast,
    minimum,
):
    """Đọc biến cấu hình dạng số, có kiểm tra hợp lệ và giá trị tối thiểu."""

    raw_value = _cfg_get(name)

    if not raw_value:
        return default

    try:
        value = cast(raw_value.strip())
    except ValueError:
        logger.warning(
            "Biến %s=%r không hợp lệ, dùng mặc định %s.",
            name,
            raw_value,
            default,
        )
        return default

    return max(minimum, value)


_SYNTHETIC_DEMO_DOMAINS = ("@hanoi.vn", "@tablereserve.vn", "@example.com", "@localhost", ".local")


def _is_synthetic_demo_email(addr: str | None) -> bool:
    """Trả True nếu địa chỉ email thuộc domain mẫu không thể nhận Gmail thật."""
    raw = (addr or "").strip().lower()
    if not raw or "@" not in raw:
        return True
    return any(raw.endswith(suffix) for suffix in _SYNTHETIC_DEMO_DOMAINS)


def _fallback_real_email() -> str | None:
    """Email nhận thông báo dự phòng cho tài khoản demo hoặc nhà hàng chưa đặt Gmail thật."""
    candidates = [
        _cfg_get("OWNER_NOTIFICATION_EMAIL"),
        parseaddr(_cfg_get("EMAIL_FROM"))[1].strip(),
        _cfg_get("SMTP_USER"),
    ]
    for candidate in candidates:
        if candidate and "@" in candidate:
            return candidate
    return None


def _gas_config() -> dict:
    """Đọc cấu hình Google Apps Script Web App relay từ Neon DB / biến môi trường."""
    return {
        "url": _cfg_get("GMAIL_SCRIPT_URL"),
        "token": _cfg_get("GMAIL_SCRIPT_TOKEN"),
    }


def _smtp_config() -> dict:
    """Đọc cấu hình SMTP từ Neon DB / biến môi trường tại thời điểm gửi."""
    host = _cfg_get("SMTP_HOST", DEFAULT_SMTP_HOST)
    raw_password = _cfg_get("SMTP_PASSWORD")
    if "gmail.com" in host.lower():
        password = "".join(raw_password.split())
    else:
        password = raw_password.strip()

    return {
        "host": host or DEFAULT_SMTP_HOST,
        "port": _env_number(
            "SMTP_PORT",
            DEFAULT_SMTP_PORT,
            int,
            1,
        ),
        "user": _cfg_get("SMTP_USER"),
        "password": password,
        "use_ssl": _env_bool("SMTP_USE_SSL"),
        "timeout": _env_number(
            "SMTP_TIMEOUT",
            float(DEFAULT_SMTP_TIMEOUT_SECONDS),
            float,
            1.0,
        ),
        "max_retries": _env_number(
            "SMTP_MAX_RETRIES",
            DEFAULT_SMTP_MAX_RETRIES,
            int,
            1,
        ),
        "retry_delay": _env_number(
            "SMTP_RETRY_DELAY",
            DEFAULT_SMTP_RETRY_DELAY_SECONDS,
            float,
            0.0,
        ),
    }


def _from_address() -> str:
    """Địa chỉ gửi hiển thị trên email, ưu tiên EMAIL_FROM rồi tới SMTP_USER."""

    explicit = _cfg_get("EMAIL_FROM")

    if explicit:
        return explicit

    smtp_user = _cfg_get("SMTP_USER")

    if smtp_user:
        return f"{DEFAULT_FROM_NAME} <{smtp_user}>"

    return ""


def _api_key_for(provider: str) -> str:
    """Đọc API key tương ứng với nhà cung cấp HTTPS."""

    return _cfg_get(API_KEY_ENV.get(provider, ""))


def _resolve_provider() -> str:
    """
    Xác định cách gửi email.

    Giá trị EMAIL_PROVIDER hợp lệ: auto, gas (apps_script), smtp, resend, sendgrid, brevo, mock.
    Chế độ auto ưu tiên HTTPS API (không bị chặn cổng khi deploy), rồi Google Apps Script (gas),
    sau đó SMTP, cuối cùng là mock (chỉ ghi log).
    """

    raw_value = _cfg_get("EMAIL_PROVIDER", "auto").lower()

    if raw_value in {"gas", "apps_script"}:
        if _gas_config()["url"]:
            return "gas"

        logger.warning(
            "EMAIL_PROVIDER=%s nhưng thiếu GMAIL_SCRIPT_URL, chuyển sang chế độ auto.",
            raw_value,
        )
    elif raw_value in HTTP_PROVIDERS:
        if _api_key_for(raw_value):
            return raw_value

        logger.warning(
            "EMAIL_PROVIDER=%s nhưng thiếu %s, chuyển sang chế độ auto.",
            raw_value,
            API_KEY_ENV[raw_value],
        )
    elif raw_value == "smtp":
        smtp = _smtp_config()

        if smtp["user"] and smtp["password"]:
            return "smtp"

        logger.warning(
            "EMAIL_PROVIDER=smtp nhưng thiếu SMTP_USER/SMTP_PASSWORD, "
            "chuyển sang mock mode."
        )
        return "mock"
    elif raw_value == "mock":
        return "mock"
    elif raw_value not in {"", "auto"}:
        logger.warning(
            "EMAIL_PROVIDER=%r không hợp lệ, dùng chế độ auto.",
            raw_value,
        )

    for provider in HTTP_PROVIDERS:
        if _api_key_for(provider):
            return provider

    if _gas_config()["url"]:
        return "gas"

    smtp = _smtp_config()

    if smtp["user"] and smtp["password"]:
        return "smtp"

    return "mock"


def _email_config() -> dict:
    """Cấu hình gửi email dùng chung cho GAS, SMTP và HTTPS API."""

    smtp = _smtp_config()
    gas = _gas_config()
    provider = _resolve_provider()
    default_timeout = (
        max(DEFAULT_GAS_TIMEOUT_SECONDS, smtp["timeout"])
        if provider == "gas"
        else smtp["timeout"]
    )

    return {
        "provider": provider,
        "api_key": _api_key_for(provider) if provider in HTTP_PROVIDERS else "",
        "gas": gas,
        "from": _from_address(),
        "timeout": _env_number(
            "EMAIL_TIMEOUT",
            default_timeout,
            float,
            1.0,
        ),
        "max_retries": _env_number(
            "EMAIL_MAX_RETRIES",
            smtp["max_retries"],
            int,
            1,
        ),
        "retry_delay": _env_number(
            "EMAIL_RETRY_DELAY",
            smtp["retry_delay"],
            float,
            0.0,
        ),
        "smtp": smtp,
    }


def _post_json(url: str, headers: dict, payload: dict, timeout: float) -> None:
    """POST JSON tới API của nhà cung cấp, raise EmailDeliveryError khi lỗi."""

    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()

            if not 200 <= response.status < 300:
                raise EmailDeliveryError(response.status, "")

    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", "replace")
        raise EmailDeliveryError(exc.code, error_body) from exc


def _send_via_http(
    provider: str,
    config: dict,
    to_email: str,
    subject: str,
    html_content: str,
    text_content: str,
) -> None:
    """Gửi email qua HTTPS API (Resend / SendGrid / Brevo)."""

    if not config["api_key"]:
        raise EmailConfigError(
            f"Thiếu {API_KEY_ENV[provider]} cho EMAIL_PROVIDER={provider}."
        )

    if not config["from"]:
        raise EmailConfigError(
            "Thiếu EMAIL_FROM (địa chỉ gửi đã xác thực ở nhà cung cấp email)."
        )

    from_name, from_email = parseaddr(config["from"])

    if not from_email:
        from_email = config["from"]
        from_name = DEFAULT_FROM_NAME

    url = HTTP_API_ENDPOINTS[provider]

    if provider == "resend":
        headers = {"Authorization": f"Bearer {config['api_key']}"}
        payload = {
            "from": config["from"],
            "to": [to_email],
            "subject": subject,
            "html": html_content,
        }

        if text_content:
            payload["text"] = text_content

    elif provider == "sendgrid":
        headers = {"Authorization": f"Bearer {config['api_key']}"}
        payload = {
            "personalizations": [{"to": [{"email": to_email}]}],
            "from": {
                "email": from_email,
                "name": from_name or DEFAULT_FROM_NAME,
            },
            "subject": subject,
            "content": [
                {"type": "text/plain", "value": text_content or subject},
                {"type": "text/html", "value": html_content},
            ],
        }

    else:  # brevo
        headers = {"api-key": config["api_key"], "accept": "application/json"}
        payload = {
            "sender": {
                "email": from_email,
                "name": from_name or DEFAULT_FROM_NAME,
            },
            "to": [{"email": to_email}],
            "subject": subject,
            "htmlContent": html_content,
        }

        if text_content:
            payload["textContent"] = text_content

    _post_json(url, headers, payload, config["timeout"])


def _send_via_gas(
    config: dict,
    to_email: str,
    subject: str,
    html_content: str,
    text_content: str,
) -> None:
    """Gửi email qua Google Apps Script Web App relay (HTTPS, tự xử lý redirect 302)."""

    gas = config.get("gas") or {}
    script_url = (gas.get("url") or "").strip()
    token = (gas.get("token") or "").strip()

    if not script_url:
        raise EmailConfigError("Thiếu GMAIL_SCRIPT_URL cho Google Apps Script.")

    lower_url = script_url.lower()
    is_local_test = lower_url.startswith(("http://127.0.0.1", "http://localhost"))
    if not lower_url.startswith("https://") and not is_local_test:
        raise EmailConfigError(
            "GMAIL_SCRIPT_URL phải là URL HTTPS của Google Apps Script Web App (https://script.google.com/macros/s/.../exec)."
        )

    from_name, _ = parseaddr(config.get("from") or "")
    payload = {
        "token": token,
        "to": to_email,
        "subject": subject,
        "html": html_content,
        "text": text_content or "",
        "fromName": from_name or DEFAULT_FROM_NAME,
    }

    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        script_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=config["timeout"]) as response:
            resp_body = response.read().decode("utf-8", "replace")
            final_url = (response.geturl() or "").lower()
            status_code = response.status
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", "replace")
        raise EmailDeliveryError(exc.code, error_body) from exc

    stripped = resp_body.lstrip().lower()
    if (
        "accounts.google.com" in final_url
        or stripped.startswith("<!doctype html")
        or stripped.startswith("<html")
    ):
        raise EmailConfigError(
            "Link Google Apps Script trả về trang đăng nhập/HTML. Khi Deploy Web App trên "
            "script.google.com, hãy chọn 'Quyền truy cập: Bất kỳ ai (Anyone)' rồi cập nhật lại URL /exec."
        )

    if not 200 <= status_code < 300:
        raise EmailDeliveryError(status_code, resp_body)

    try:
        resp_json = json.loads(resp_body)
    except json.JSONDecodeError as exc:
        raise EmailConfigError(
            f"Phản hồi từ Google Apps Script không phải JSON hợp lệ: {resp_body[:200]}"
        ) from exc

    if not isinstance(resp_json, dict) or resp_json.get("ok") is not True:
        err_msg = resp_json.get("error") if isinstance(resp_json, dict) else resp_body[:200]
        raise EmailConfigError(f"Google Apps Script báo lỗi: {err_msg}")


def log_email_status() -> None:
    """Ghi log cách gửi email đang dùng để dễ chẩn đoán khi deploy."""

    config = _email_config()
    provider = config["provider"]
    running_on_render = bool(os.getenv("RENDER"))

    if provider == "mock":
        logger.warning(
            "Chưa cấu hình email: cần đặt GMAIL_SCRIPT_URL (Google Apps Script), %s, "
            "hoặc SMTP_USER/SMTP_PASSWORD. Email sẽ chỉ được in ra log (mock mode).",
            "/".join(API_KEY_ENV.values()),
        )
        return

    if provider == "gas":
        logger.info("Email provider: gas (Google Apps Script HTTPS Relay).")
        return

    if provider == "smtp":
        logger.info(
            "Email provider: SMTP (%s:%s).",
            config["smtp"]["host"],
            config["smtp"]["port"],
        )

        if running_on_render:
            logger.warning(
                "Render chặn outbound tới cổng 25/465/587 trên gói Free, nên "
                "SMTP (cả 465 và 587) có thể timeout. Hãy đặt GMAIL_SCRIPT_URL "
                "(Google Apps Script) hoặc EMAIL_PROVIDER=brevo|sendgrid|resend kèm API key."
            )
        return

    logger.info(
        "Email provider: %s (HTTPS API), gửi từ %s.",
        provider,
        config["from"] or "(chưa đặt EMAIL_FROM)",
    )


class _HTMLToTextParser(HTMLParser):
    """
    Chuyển HTML email sang text/plain.

    Bỏ qua nội dung <style>/<script>/<head> và biến các thẻ block
    (div, p, h2, br...) thành dấu xuống dòng để bản text vẫn dễ đọc.
    """

    BLOCK_TAGS = {"div", "p", "h2", "h3", "br", "li", "tr"}
    SKIP_TAGS = {"style", "script", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return

        if tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return

        if tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return

        text = data.strip()

        if text:
            self._parts.append(text + " ")

    def get_text(self) -> str:
        raw_text = "".join(self._parts)

        lines = [line.strip() for line in raw_text.splitlines()]

        result: list[str] = []

        for line in lines:
            if line:
                result.append(line)
            elif result and result[-1] != "":
                # Chỉ giữ tối đa một dòng trống giữa các đoạn.
                result.append("")

        return "\n".join(result).strip()


def _html_to_text(html_content: str) -> str:
    """Tạo bản text/plain từ nội dung HTML của email."""

    parser = _HTMLToTextParser()

    try:
        parser.feed(html_content)
        parser.close()
        return parser.get_text()
    except Exception:
        logger.exception("Không thể chuyển HTML email sang text/plain.")
        return ""


class EmailService:
    """
    Lớp cung cấp các tiện ích xử lý và gửi email thông báo.
    """

    def __init__(self):
        """Khởi tạo pool thread để gửi email bất đồng bộ không làm block (nghẽn) event loop."""

        self.executor = ThreadPoolExecutor(max_workers=5)
        self._shutdown = False

    def _ensure_executor(self) -> None:
        """Tạo lại thread pool nếu service đã bị shutdown (ví dụ app khởi động lại)."""

        if self._shutdown:
            self.executor = ThreadPoolExecutor(max_workers=5)
            self._shutdown = False

    # ------------------------------------------------------------------
    # FORMATTING HELPERS
    # ------------------------------------------------------------------

    @staticmethod
    def _escape(value) -> str:
        """Escape dữ liệu người dùng trước khi chèn vào HTML."""

        return html.escape(str(value))

    @staticmethod
    def _format_datetime(value: datetime | None) -> str:
        """
        Format thời gian đặt bàn theo giờ Việt Nam (UTC+7).

        reservation_service lưu reservation_time dạng naive theo giờ Việt Nam (UTC+7),
        nên nếu value là naive thì giữ nguyên giờ địa phương (không cộng thêm +7h).
        Nếu value có tzinfo (VD: datetime.now(timezone.utc)), chuyển sang UTC+7.
        """

        if value is None:
            return "—"

        if value.tzinfo is not None:
            value = value.astimezone(LOCAL_TIMEZONE)

        return value.strftime("%d/%m/%Y %H:%M")

    def _base_html(self, title: str, body: str) -> str:
        """
        Khung HTML email giao diện sáng (light theme).

        Dùng bảng (table) và style inline thay vì CSS class vì nhiều ứng dụng
        email (Gmail, Outlook) loại bỏ thẻ <style> trong <head>.
        """

        return f"""
        <!DOCTYPE html>
        <html lang="vi">
        <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <meta name="color-scheme" content="light">
            <meta name="supported-color-schemes" content="light">
            <title>{self._escape(title)}</title>
        </head>
        <body style="margin:0; padding:0; background-color:#f4efe7;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
                   style="width:100%; background-color:#f4efe7; padding:28px 12px;">
                <tr>
                    <td align="center">
                        <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
                               style="width:100%; max-width:600px; background-color:#ffffff;
                                      border:1px solid #eadfd2; border-radius:16px;
                                      overflow:hidden;">
                            <tr>
                                <td style="height:6px; background-color:#7c2d2d; line-height:6px; font-size:0;">
                                    &nbsp;
                                </td>
                            </tr>
                            <tr>
                                <td style="padding:28px 32px 6px;">
                                    <div style="font-family:'Segoe UI',Arial,sans-serif; font-size:11px;
                                                font-weight:700; letter-spacing:0.16em;
                                                text-transform:uppercase; color:#b08d57;">
                                        TableReserve
                                    </div>
                                    <h2 style="margin:10px 0 0; font-family:'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif;
                                               font-size:23px; font-weight:700; line-height:1.35; color:#7c2d2d;">
                                        {self._escape(title)}
                                    </h2>
                                </td>
                            </tr>
                            <tr>
                                <td style="padding:18px 32px 10px;
                                           font-family:'Segoe UI',Arial,sans-serif;
                                           font-size:15px; line-height:1.65; color:#2b211c;">
                                    {body}
                                </td>
                            </tr>
                            <tr>
                                <td style="padding:6px 32px 28px;">
                                    <div style="border-top:1px solid #f0e7dc; padding-top:16px;
                                                font-family:'Segoe UI',Arial,sans-serif; font-size:12px;
                                                line-height:1.6; color:#a1958a; text-align:center;">
                                        &copy; TableReserve &mdash; Smart Restaurant Booking
                                    </div>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>
        </body>
        </html>
        """

    def _row(self, label: str, value) -> str:
        """
        Một dòng thông tin dạng nhãn — giá trị.

        Dùng <table> lồng nhau để hiển thị ổn định trên mọi ứng dụng email,
        đồng thời giữ nội dung text/plain là "Nhãn: Giá trị" trên cùng dòng.
        """

        return (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0" style="width:100%; border-collapse:collapse;">'
            "<tr>"
            '<td style="padding:10px 0; border-bottom:1px solid #f0e7dc; '
            "font-family:'Segoe UI',Arial,sans-serif; font-size:14px; font-weight:600; "
            'color:#8a7f76; width:42%; vertical-align:top;">'
            f"{self._escape(label)}:"
            "</td>"
            '<td style="padding:10px 0; border-bottom:1px solid #f0e7dc; '
            "font-family:'Segoe UI',Arial,sans-serif; font-size:14px; "
            'color:#2b211c; vertical-align:top;">'
            f"{self._escape(value)}"
            "</td>"
            "</tr>"
            "</table>"
        )

    def _branch_rows(self, branch) -> str:
        """Thông tin chi nhánh để khách hàng dễ tìm đường/liên hệ."""

        rows = self._row("Nhà hàng", branch.name)

        if getattr(branch, "address", None):
            rows += self._row("Địa chỉ", branch.address)

        if getattr(branch, "phone", None):
            rows += self._row("Điện thoại", branch.phone)

        return rows

    def _table_row(self, reservation) -> str:
        """Hiển thị số bàn, tránh trường hợp table_number = None."""

        if reservation.table_number:
            return self._row("Số bàn", f"#{reservation.table_number}")

        return self._row("Số bàn", "Nhà hàng sẽ sắp xếp khi xác nhận")

    def _extra_booking_rows(self, reservation) -> str:
        """Bổ sung khu vực ngồi, mã ưu đãi và mã Check-in QR nếu đơn có thông tin."""
        rows = ""
        seating_label = _seating_area_label(getattr(reservation, "seating_area", None))
        if seating_label:
            rows += self._row("Khu vực ngồi", seating_label)

        voucher_code = (getattr(reservation, "voucher_code", None) or "").strip()
        if voucher_code:
            discount = int(getattr(reservation, "discount_amount", 0) or 0)
            if discount > 0:
                rows += self._row("Mã ưu đãi", f"{voucher_code} (giảm {discount:,}đ)")
            else:
                rows += self._row("Mã ưu đãi", voucher_code)

        checkin_code = (getattr(reservation, "checkin_code", None) or "").strip()
        if checkin_code:
            rows += self._row("Mã Check-in QR", checkin_code)
        return rows

    def _qr_ticket_block(self, reservation, note: str | None = None) -> str:
        """Khối hiển thị vé QR trực tiếp trong email để khách quét tại quán."""
        checkin_code = (getattr(reservation, "checkin_code", None) or "").strip()
        if not checkin_code:
            return ""
        qr_data = urllib.parse.quote(checkin_code, safe="")
        qr_url = (
            "https://api.qrserver.com/v1/create-qr-code/"
            f"?size=180x180&margin=10&format=png&data={qr_data}"
        )
        note_text = note or "Đưa mã này cho lễ tân quét khi tới quán để check-in & cộng điểm thưởng."
        return (
            '<div style="margin:18px 0 6px; padding:16px; text-align:center; '
            'background-color:#faf6f0; border:1px dashed #c8a97e; border-radius:12px;">'
            '<div style="font-size:12px; font-weight:700; letter-spacing:0.08em; '
            'text-transform:uppercase; color:#7c2d2d; margin-bottom:10px;">'
            "Vé QR Check-in tại nhà hàng"
            "</div>"
            f'<img src="{self._escape(qr_url)}" width="140" height="140" '
            'alt="Mã QR Check-in" style="display:inline-block; border-radius:8px; '
            'border:1px solid #eadfd2; background:#ffffff; padding:4px;">'
            f'<div style="margin-top:8px; font-family:monospace; font-size:15px; '
            f'font-weight:700; letter-spacing:0.06em; color:#2b211c;">'
            f"{self._escape(checkin_code)}"
            "</div>"
            '<div style="margin-top:4px; font-size:12px; color:#8a7f76;">'
            f"{self._escape(note_text)}"
            "</div>"
            "</div>"
        )

    @staticmethod
    def _customer_email(customer) -> str | None:
        """Lấy email của khách hàng; tự chuyển hướng sang email nhận thông báo nếu là email demo."""

        try:
            addr = (getattr(getattr(customer, "user", None), "email", None) or "").strip()
            if addr and not _is_synthetic_demo_email(addr):
                return addr
            fallback = _fallback_real_email()
            return fallback or (addr or None)
        except Exception:
            logger.exception(
                "Không đọc được email của customer %s.",
                getattr(customer, "id", None),
            )
            return None

    @staticmethod
    def _restaurant_email(branch) -> str | None:
        """Lấy email chủ nhà hàng từ Email liên hệ trong mô tả, owner.email, hoặc fallback Gmail thật."""

        try:
            restaurant = getattr(branch, "restaurant", None)
            desc = getattr(restaurant, "description", "") or ""
            match = re.search(r"Email\s*liên\s*hệ\s*:\s*([^\s,;]+@[^\s,;]+)", desc, flags=re.IGNORECASE)
            contact_email = match.group(1).strip() if match else ""
            if contact_email and not _is_synthetic_demo_email(contact_email):
                return contact_email

            owner_email = (getattr(getattr(restaurant, "owner", None), "email", None) or "").strip()
            if owner_email and not _is_synthetic_demo_email(owner_email):
                return owner_email

            fallback = _fallback_real_email()
            return fallback or (contact_email or owner_email or None)
        except Exception:
            logger.exception(
                "Không đọc được email chủ nhà hàng của branch %s.",
                getattr(branch, "id", None),
            )
            return None

    def get_email_status(self) -> dict:
        """Trả về trạng thái cấu hình email hiện tại (không lộ mật khẩu/token)."""
        config = _email_config()
        smtp = config["smtp"]
        gas = config["gas"]
        return {
            "provider": config["provider"],
            "configured": config["provider"] != "mock",
            "storage": "neon_db",
            "gmail_script_url": gas["url"],
            "has_script_token": bool(gas["token"]),
            "smtp_host": smtp["host"],
            "smtp_port": smtp["port"],
            "smtp_user": smtp["user"],
            "has_password": bool(smtp["password"]),
            "owner_notification_email": _cfg_get("OWNER_NOTIFICATION_EMAIL"),
            "from_address": config["from"],
        }

    def save_email_settings_to_db(self, db, updates: dict[str, str]) -> dict[str, str]:
        """Lưu cấu hình email vào database system_settings qua instance email_service."""
        return save_email_settings_to_db(db, updates)

    async def send_test_notification(self, target_email: str) -> dict:
        """Gửi email kiểm tra trực tiếp để xác nhận luồng Gmail hoạt động ngay lập tức."""
        config = _email_config()
        target = (target_email or "").strip() or _fallback_real_email() or ""
        if not target or "@" not in target:
            raise ValueError("Vui lòng nhập địa chỉ Gmail nhận thử nghiệm hợp lệ.")
        if config["provider"] == "mock":
            raise ValueError(
                "Chưa cấu hình GMAIL_SCRIPT_URL (Google Apps Script) hoặc SMTP_USER/SMTP_PASSWORD. "
                "Hiện hệ thống đang chạy chế độ mock nên chưa thể gửi Gmail thật."
            )

        sender_label = (
            "Google Apps Script (Gmail cá nhân)"
            if config["provider"] == "gas"
            else (config["from"] or config["smtp"]["user"])
        )
        subject = "Kiểm tra thông báo Gmail — TableReserve"
        html_body = self._base_html(
            "Kết nối Gmail thành công",
            "<p>Đây là email kiểm tra từ hệ thống <strong>TableReserve</strong>.</p>"
            + self._row("Nhà cung cấp", config["provider"].upper())
            + self._row("Địa chỉ gửi", sender_label)
            + self._row("Địa chỉ nhận", target)
            + self._row("Thời gian", self._format_datetime(datetime.now(timezone.utc)))
            + "<p style='margin-top:14px;'>Từ bây giờ, các thông báo đặt bàn mới, xác nhận, từ chối và hủy đơn "
            "sẽ được gửi tự động tới cả khách hàng và người quản lý.</p>",
        )
        text_body = _html_to_text(html_body)

        self._ensure_executor()
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                self.executor,
                self._deliver,
                config,
                target,
                subject,
                html_body,
                text_body,
            )
        except smtplib.SMTPAuthenticationError as exc:
            raise ValueError(
                "Gmail từ chối xác thực (SMTP 535). Hãy bật xác minh 2 bước (2FA) và dùng "
                "Mật khẩu ứng dụng Gmail 16 ký tự (App Password), không dùng mật khẩu đăng nhập thường."
            ) from exc
        except Exception as exc:
            raise ValueError(f"Gửi email thử nghiệm thất bại: {exc}") from exc

        return {
            "ok": True,
            "provider": config["provider"],
            "to": target,
            "detail": f"Đã gửi email kiểm tra thành công tới {target}.",
        }

    # ------------------------------------------------------------------
    # SENDING
    # ------------------------------------------------------------------

    def _deliver_smtp(
        self,
        config: dict,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: str,
    ) -> None:
        """Gửi một email qua SMTP (chạy trong thread riêng)."""

        smtp = config["smtp"]
        message = MIMEMultipart("alternative")
        message["Subject"] = subject
        message["From"] = config["from"] or f"{DEFAULT_FROM_NAME} <{smtp['user']}>"
        message["To"] = to_email

        # Thứ tự part: text trước, HTML sau (HTML là bản ưu tiên hiển thị).
        if text_content:
            message.attach(MIMEText(text_content, "plain", "utf-8"))

        message.attach(MIMEText(html_content, "html", "utf-8"))

        if smtp["use_ssl"]:
            client = smtplib.SMTP_SSL(
                smtp["host"],
                smtp["port"],
                timeout=config["timeout"],
            )
        else:
            client = smtplib.SMTP(
                smtp["host"],
                smtp["port"],
                timeout=config["timeout"],
            )

        with client:
            if not smtp["use_ssl"]:
                client.starttls()

            client.login(smtp["user"], smtp["password"])
            client.send_message(message)

    def _deliver(
        self,
        config: dict,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: str,
    ) -> None:
        """Gửi một lần theo provider đã chọn."""

        provider = config["provider"]

        if provider == "gas":
            _send_via_gas(
                config,
                to_email,
                subject,
                html_content,
                text_content,
            )
            return

        if provider == "smtp":
            self._deliver_smtp(
                config,
                to_email,
                subject,
                html_content,
                text_content,
            )
            return

        _send_via_http(
            provider,
            config,
            to_email,
            subject,
            html_content,
            text_content,
        )

    def _send_sync(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: str | None = None,
    ) -> None:
        """
        Gửi email đồng bộ (được chạy trong ThreadPoolExecutor).

        Provider được chọn theo EMAIL_PROVIDER (auto: HTTPS API → SMTP → mock).
        Tự động thử lại tối đa EMAIL_MAX_RETRIES lần với thời gian chờ tăng dần
        (EMAIL_RETRY_DELAY, nhân đôi sau mỗi lần lỗi). Chỉ thử lại với lỗi tạm
        thời (mạng, 429, 5xx); lỗi 4xx do cấu hình sai thì dừng ngay.
        """

        config = _email_config()

        # Chặn header injection qua subject/địa chỉ người nhận.
        to_email = to_email.strip()
        subject = " ".join(str(subject).splitlines()).strip()

        if text_content is None:
            text_content = _html_to_text(html_content)

        if config["provider"] == "mock":
            logger.warning(
                "\n[MOCK EMAIL] To: %s\n[Subject]: %s\n[Body]:\n%s\n",
                to_email,
                subject,
                text_content or html_content,
            )
            return

        max_retries = config["max_retries"]

        for attempt in range(1, max_retries + 1):
            try:
                self._deliver(
                    config,
                    to_email,
                    subject,
                    html_content,
                    text_content or "",
                )

                logger.info(
                    "Đã gửi email tới %s (%s) qua %s.",
                    to_email,
                    subject,
                    config["provider"],
                )
                return

            except Exception as exc:
                retryable = getattr(exc, "retryable", True)

                if not retryable or attempt >= max_retries:
                    logger.exception(
                        "Gửi email tới %s thất bại qua %s (%s/%s lần thử).",
                        to_email,
                        config["provider"],
                        attempt,
                        max_retries,
                    )
                    return

                delay = config["retry_delay"] * (2 ** (attempt - 1))

                logger.warning(
                    "Gửi email tới %s thất bại (lần %s/%s) qua %s: %s. "
                    "Thử lại sau %.1f giây.",
                    to_email,
                    attempt,
                    max_retries,
                    config["provider"],
                    exc,
                    delay,
                )

                time.sleep(delay)

    async def _send(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: str | None = None,
    ) -> None:
        if text_content is None:
            text_content = _html_to_text(html_content)

        self._ensure_executor()

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            self.executor,
            self._send_sync,
            to_email,
            subject,
            html_content,
            text_content,
        )

    def shutdown(self) -> None:
        """Dừng thread pool và đợi các email đang gửi hoàn tất."""

        if self._shutdown:
            return

        self.executor.shutdown(wait=True)
        self._shutdown = True

    # ------------------------------------------------------------------
    # EMAIL TEMPLATES
    # ------------------------------------------------------------------

    async def send_booking_received(self, customer, branch, reservation):
        """
        Gửi thông báo có đơn đặt bàn mới (trạng thái PENDING) tới cả khách hàng và nhà hàng.

        Args:
            customer: Người dùng (khách hàng) thực hiện đặt bàn.
            branch: Chi nhánh nhà hàng được đặt.
            reservation: Đơn đặt bàn.
        """

        customer_email = self._customer_email(customer)
        restaurant_email = self._restaurant_email(branch)

        booking_rows = (
            self._row("Mã đặt bàn", f"#{reservation.id}")
            + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
            + self._row("Số khách", str(reservation.guest_count))
            + self._extra_booking_rows(reservation)
        )

        if reservation.special_request:
            booking_rows += self._row("Yêu cầu đặc biệt", reservation.special_request)

        if customer_email:
            body_customer = self._base_html(
                "Đã nhận yêu cầu đặt bàn",
                f"<p>Chào {self._escape(customer.full_name)}, "
                "yêu cầu đặt bàn của bạn đang chờ nhà hàng xác nhận.</p>"
                + self._branch_rows(branch)
                + booking_rows
                + self._row("Trạng thái", "⏳ Đang chờ xác nhận")
                + self._qr_ticket_block(
                    reservation,
                    note="Lưu lại mã QR này — sau khi nhà hàng xác nhận, đưa cho lễ tân quét lúc tới quán để check-in & cộng điểm thưởng.",
                ),
            )

            await self._send(
                customer_email,
                f"Đã nhận yêu cầu đặt bàn: {branch.name} - #{reservation.id}",
                body_customer,
            )
        else:
            logger.warning(
                "Bỏ qua email đặt bàn cho khách: customer %s không có email.",
                getattr(customer, "id", None),
            )

        if restaurant_email:
            body_restaurant = self._base_html(
                "Có đặt bàn mới cần xác nhận",
                f"<p>Khách hàng {self._escape(customer.full_name)} "
                "vừa gửi yêu cầu đặt bàn.</p>"
                + booking_rows
                + self._row("Khách hàng", customer.full_name)
                + self._row("Điện thoại", customer.phone or "—")
                + self._row("Email khách", customer_email or "—"),
            )

            await self._send(
                restaurant_email,
                f"Đơn đặt bàn mới cần xác nhận: {branch.name} - #{reservation.id}",
                body_restaurant,
            )
        else:
            logger.warning(
                "Bỏ qua email thông báo cho nhà hàng: branch %s không có email chủ sở hữu.",
                getattr(branch, "id", None),
            )

    async def send_confirmed(self, customer, branch, reservation):
        """
        Gửi thông báo xác nhận đặt bàn tới khách hàng (kèm vé QR Check-in).
        Quản lý là người thao tác xác nhận nên không gửi ngược lại cho quản lý.
        """

        customer_email = self._customer_email(customer)

        if not customer_email:
            logger.warning(
                "Bỏ qua email xác nhận cho khách: customer %s không có email.",
                getattr(customer, "id", None),
            )
            return

        subject = f"Đã xác nhận đặt bàn: {branch.name} - #{reservation.id}"

        body = self._base_html(
            "Đặt bàn của bạn đã được xác nhận",
            f"<p>Chào {self._escape(customer.full_name)}, "
            "nhà hàng đã xác nhận đơn đặt bàn của bạn.</p>"
            + self._branch_rows(branch)
            + self._row("Mã đặt bàn", f"#{reservation.id}")
            + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
            + self._row("Số khách", str(reservation.guest_count))
            + self._table_row(reservation)
            + self._extra_booking_rows(reservation)
            + self._row("Trạng thái", "✅ Đã xác nhận")
            + self._qr_ticket_block(reservation),
        )

        await self._send(customer_email, subject, body)

    async def send_rejected(self, customer, branch, reservation, reason: str):
        """
        Gửi thông báo từ chối đặt bàn tới khách hàng (trạng thái REJECTED).
        Quản lý là người thao tác từ chối nên không gửi ngược lại cho quản lý.
        """

        customer_email = self._customer_email(customer)

        if not customer_email:
            logger.warning(
                "Bỏ qua email từ chối cho khách: customer %s không có email.",
                getattr(customer, "id", None),
            )
            return

        subject = f"Từ chối đặt bàn: {branch.name} - #{reservation.id}"

        body = self._base_html(
            "Đặt bàn của bạn bị từ chối",
            f"<p>Chào {self._escape(customer.full_name)}, "
            "rất tiếc nhà hàng không thể nhận đơn đặt bàn của bạn lúc này.</p>"
            + self._branch_rows(branch)
            + self._row("Mã đặt bàn", f"#{reservation.id}")
            + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
            + self._extra_booking_rows(reservation)
            + self._row("Lý do từ chối", reason)
            + self._row("Trạng thái", "❌ Đã từ chối"),
        )

        await self._send(customer_email, subject, body)

    async def send_completed(self, customer, branch, reservation, points_earned: int = 0):
        """Gửi email cảm ơn & thông báo cộng điểm thưởng cho khách sau khi check-in QR."""
        customer_email = self._customer_email(customer)
        if not customer_email:
            logger.warning(
                "Bỏ qua email hoàn tất check-in: customer %s không có email.",
                getattr(customer, "id", None),
            )
            return

        rows = (
            self._branch_rows(branch)
            + self._row("Mã đặt bàn", f"#{reservation.id}")
            + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
            + self._row("Số khách", str(reservation.guest_count))
            + self._table_row(reservation)
            + self._extra_booking_rows(reservation)
        )
        if points_earned and int(points_earned) > 0:
            rows += self._row("Điểm thưởng nhận thêm", f"+{int(points_earned)} điểm")
        total_points = getattr(customer, "loyalty_points", None)
        if total_points is not None:
            rows += self._row("Tổng điểm tích lũy", f"{int(total_points)} điểm")
        rows += self._row("Trạng thái", "🎉 Đã hoàn tất Check-in")

        subject = f"Check-in thành công: {branch.name} - #{reservation.id}"
        body = self._base_html(
            "Check-in thành công & tích điểm thưởng",
            f"<p>Chào {self._escape(customer.full_name)}, cảm ơn bạn đã dùng bữa tại "
            f"<strong>{self._escape(branch.name)}</strong>! "
            "Vé đặt bàn của bạn đã được check-in thành công.</p>"
            + rows,
        )
        await self._send(customer_email, subject, body)

    async def send_cancelled(self, customer, branch, reservation):
        """
        Gửi thông báo khách hàng hủy đơn tới cả hai bên (trạng thái CANCELLED).

        Args:
            customer: Người dùng (khách hàng) đã hủy bàn.
            branch: Chi nhánh nhà hàng.
            reservation: Đơn đặt bàn bị hủy.
        """

        customer_email = self._customer_email(customer)
        restaurant_email = self._restaurant_email(branch)

        if customer_email:
            body_customer = self._base_html(
                "Đặt bàn đã được hủy",
                f"<p>Chào {self._escape(customer.full_name)}, "
                f"đơn đặt bàn #{reservation.id} tại "
                f"{self._escape(branch.name)} đã được hủy.</p>"
                + self._branch_rows(branch)
                + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
                + self._extra_booking_rows(reservation)
                + self._row("Trạng thái", "🚫 Đã hủy"),
            )

            await self._send(
                customer_email,
                f"Đã hủy đặt bàn: {branch.name} - #{reservation.id}",
                body_customer,
            )
        else:
            logger.warning(
                "Bỏ qua email hủy cho khách: customer %s không có email.",
                getattr(customer, "id", None),
            )

        if restaurant_email:
            body_restaurant = self._base_html(
                "Khách hàng đã hủy đặt bàn",
                f"<p>Khách hàng {self._escape(customer.full_name)} "
                f"vừa hủy đơn đặt bàn #{reservation.id} tại "
                f"{self._escape(branch.name)}.</p>"
                + self._row("Mã đặt bàn", f"#{reservation.id}")
                + self._row("Thời gian", self._format_datetime(reservation.reservation_time))
                + self._row("Khách hàng", customer.full_name)
                + self._row("Điện thoại", customer.phone or "—")
                + self._row("Email khách", customer_email or "—")
                + self._row("Trạng thái", "🚫 Đã hủy"),
            )

            await self._send(
                restaurant_email,
                f"Khách đã hủy đặt bàn: {branch.name} - #{reservation.id}",
                body_restaurant,
            )
        else:
            logger.warning(
                "Bỏ qua email hủy cho nhà hàng: branch %s không có email chủ sở hữu.",
                getattr(branch, "id", None),
            )


email_service = EmailService()
