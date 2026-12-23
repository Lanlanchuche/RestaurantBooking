"""Unit test cho backend/services/email_service.py.

Các test này không gửi email thật: SMTP được mock hoặc thay bằng fake client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from backend.services import email_service as email_module


# ----------------------------------------------------------------------
# HELPERS
# ----------------------------------------------------------------------


def make_customer(
    email: str = "customer@example.com",
    full_name: str = "Nguyễn Văn A",
    phone: str = "0901234567",
    customer_id: int = 1,
):
    return SimpleNamespace(
        id=customer_id,
        full_name=full_name,
        phone=phone,
        loyalty_points=180,
        user=SimpleNamespace(email=email),
    )


def make_branch(
    owner_email: str = "owner@example.com",
    branch_id: int = 10,
    restaurant_id: int = 5,
):
    restaurant = SimpleNamespace(owner=SimpleNamespace(email=owner_email))

    return SimpleNamespace(
        id=branch_id,
        restaurant_id=restaurant_id,
        name="TableReserve Hà Nội",
        address="1 Tràng Tiền, Hà Nội",
        phone="024 1234 5678",
        restaurant=restaurant,
    )


def make_reservation(**overrides):
    data = {
        "id": 42,
        "table_number": 7,
        "seating_area": "window",
        "checkin_code": "TR-000042-ABCD",
        "guest_count": 4,
        # Lưu naive theo giờ Việt Nam (UTC+7): 17:00.
        "reservation_time": datetime(2026, 1, 1, 17, 0, 0),
        "special_request": "Bàn gần cửa sổ",
        "status": "PENDING",
    }
    data.update(overrides)

    return SimpleNamespace(**data)


@pytest.fixture
def service():
    return email_module.email_service


@pytest.fixture
def sent_messages(monkeypatch, service):
    """Bắt các email thay vì gửi thật."""

    messages: list[dict] = []

    async def fake_send(
        to_email: str,
        subject: str,
        html_content: str,
        text_content: str | None = None,
    ) -> None:
        messages.append(
            {
                "to": to_email,
                "subject": subject,
                "html": html_content,
                "text": text_content,
            }
        )

    monkeypatch.setattr(service, "_send", fake_send)

    return messages


# ----------------------------------------------------------------------
# FORMATTING
# ----------------------------------------------------------------------


def test_format_datetime_preserves_naive_vietnam_time_and_converts_aware_utc(service):
    # Naive datetime từ reservation_service đã là giờ Việt Nam -> KHÔNG cộng thêm +7h.
    assert (
        service._format_datetime(datetime(2026, 1, 1, 17, 0))
        == "01/01/2026 17:00"
    )
    # Timezone-aware UTC -> chuyển sang giờ Việt Nam (UTC+7).
    assert (
        service._format_datetime(
            datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
        )
        == "01/01/2026 07:00"
    )
    assert service._format_datetime(None) == "—"


def test_row_escapes_user_content(service):
    row = service._row("Lý do", "<script>alert('x')</script>")

    assert "<script>" not in row
    assert "&lt;script&gt;" in row


def test_table_row_handles_missing_table_number(service):
    assert "#7" in service._table_row(make_reservation())
    assert "Nhà hàng sẽ sắp xếp khi xác nhận" in service._table_row(
        make_reservation(table_number=None)
    )


def test_html_to_text_removes_style_and_markup(service):
    html_content = service._base_html(
        "Tiêu đề",
        "<p>Xin chào</p>" + service._row("Nhà hàng", "ABC"),
    )

    text_content = email_module._html_to_text(html_content)

    assert "font-family" not in text_content
    assert "<p>" not in text_content
    assert "Tiêu đề" in text_content
    assert "Nhà hàng: ABC" in text_content


# ----------------------------------------------------------------------
# TEMPLATES & RECIPIENTS
# ----------------------------------------------------------------------


def test_send_booking_received_sends_to_customer_and_restaurant(
    service,
    sent_messages,
):
    asyncio.run(
        service.send_booking_received(
            make_customer(),
            make_branch(),
            make_reservation(),
        )
    )

    assert [message["to"] for message in sent_messages] == [
        "customer@example.com",
        "owner@example.com",
    ]

    customer_mail, restaurant_mail = sent_messages

    assert "Đã nhận yêu cầu đặt bàn" in customer_mail["subject"]
    assert "Đơn đặt bàn mới cần xác nhận" in restaurant_mail["subject"]
    assert "17:00" in customer_mail["html"]
    assert "TR-000042-ABCD" in customer_mail["html"]
    assert "api.qrserver.com/v1/create-qr-code" in customer_mail["html"]
    assert "Georgia" not in customer_mail["html"]
    assert "Cạnh cửa sổ / ban công" in customer_mail["html"]
    assert "1 Tràng Tiền" in customer_mail["html"]
    assert "Bàn gần cửa sổ" in restaurant_mail["html"]


def test_send_confirmed_sends_only_to_customer_with_qr_ticket(service, sent_messages):
    asyncio.run(
        service.send_confirmed(
            make_customer(),
            make_branch(),
            make_reservation(table_number=None),
        )
    )

    assert [message["to"] for message in sent_messages] == [
        "customer@example.com",
    ]

    customer_mail = sent_messages[0]

    assert "Đã xác nhận đặt bàn" in customer_mail["subject"]
    assert "Nhà hàng sẽ sắp xếp khi xác nhận" in customer_mail["html"]
    assert "TR-000042-ABCD" in customer_mail["html"]
    assert "api.qrserver.com/v1/create-qr-code" in customer_mail["html"]
    assert "Cạnh cửa sổ / ban công" in customer_mail["html"]
    assert "Đã xác nhận" in customer_mail["html"]


def test_send_rejected_sends_only_to_customer_and_escapes_reason(service, sent_messages):
    asyncio.run(
        service.send_rejected(
            make_customer(),
            make_branch(),
            make_reservation(),
            "<b>Hết bàn</b>",
        )
    )

    assert [message["to"] for message in sent_messages] == [
        "customer@example.com",
    ]

    assert "&lt;b&gt;Hết bàn&lt;/b&gt;" in sent_messages[0]["html"]
    assert "Từ chối đặt bàn" in sent_messages[0]["subject"]
    assert "TR-000042-ABCD" in sent_messages[0]["html"]


def test_send_confirmed_skips_missing_customer_email(service, sent_messages):
    """Thiếu email khách vẫn an toàn, không raise."""

    asyncio.run(
        service.send_confirmed(
            make_customer(email=None),
            make_branch(),
            make_reservation(),
        )
    )

    assert sent_messages == []


def test_send_completed_sends_checkin_points_to_customer(service, sent_messages):
    asyncio.run(
        service.send_completed(
            make_customer(),
            make_branch(),
            make_reservation(),
            points_earned=90,
        )
    )

    assert [message["to"] for message in sent_messages] == [
        "customer@example.com",
    ]
    mail = sent_messages[0]
    assert "Check-in thành công" in mail["subject"]
    assert "+90 điểm" in mail["html"]
    assert "180 điểm" in mail["html"]
    assert "TR-000042-ABCD" in mail["html"]


def test_send_rejected_skips_missing_customer_email(service, sent_messages):
    """Thiếu email khách vẫn an toàn, không raise và không gửi ngược lại cho quản lý."""

    asyncio.run(
        service.send_rejected(
            make_customer(email=None),
            make_branch(),
            make_reservation(),
            "Nhà hàng kín bàn",
        )
    )

    assert sent_messages == []


def test_send_cancelled_sends_distinct_emails(service, sent_messages):
    asyncio.run(
        service.send_cancelled(
            make_customer(),
            make_branch(),
            make_reservation(),
        )
    )

    assert len(sent_messages) == 2
    assert "Đã hủy đặt bàn" in sent_messages[0]["subject"]
    assert "Khách đã hủy đặt bàn" in sent_messages[1]["subject"]
    assert "Khách hàng đã hủy" in sent_messages[1]["html"]


# ----------------------------------------------------------------------
# HTTPS API PROVIDERS (RENDER-FRIENDLY)
# ----------------------------------------------------------------------


def clear_email_env(monkeypatch):
    """Xoá toàn bộ cấu hình email (env + DB cache) để test chế độ auto."""

    email_module._DB_EMAIL_SETTINGS.clear()
    for name in (
        "EMAIL_PROVIDER",
        "EMAIL_FROM",
        "EMAIL_TIMEOUT",
        "EMAIL_MAX_RETRIES",
        "EMAIL_RETRY_DELAY",
        "RESEND_API_KEY",
        "SENDGRID_API_KEY",
        "BREVO_API_KEY",
        "GMAIL_SCRIPT_URL",
        "GMAIL_SCRIPT_TOKEN",
        "OWNER_NOTIFICATION_EMAIL",
        "SMTP_USER",
        "SMTP_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)


def test_resolve_provider_prefers_https_api(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("BREVO_API_KEY", "brevo-key")
    monkeypatch.setenv("RESEND_API_KEY", "resend-key")

    # auto: ưu tiên resend rồi mới tới sendgrid/brevo/smtp.
    assert email_module._resolve_provider() == "resend"

    monkeypatch.delenv("RESEND_API_KEY")
    assert email_module._resolve_provider() == "brevo"

    monkeypatch.delenv("BREVO_API_KEY")
    assert email_module._resolve_provider() == "smtp"

    monkeypatch.delenv("SMTP_USER")
    monkeypatch.delenv("SMTP_PASSWORD")
    assert email_module._resolve_provider() == "mock"


def test_send_via_brevo_builds_expected_payload(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", "brevo-key")
    monkeypatch.setenv("EMAIL_FROM", "TableReserve <sender@example.com>")

    captured = {}

    def fake_post_json(url, headers, payload, timeout):
        captured.update(
            {
                "url": url,
                "headers": headers,
                "payload": payload,
                "timeout": timeout,
            }
        )

    monkeypatch.setattr(email_module, "_post_json", fake_post_json)

    config = email_module._email_config()

    email_module._send_via_http(
        "brevo",
        config,
        "customer@example.com",
        "Tiêu đề",
        "<p>Xin chào</p>",
        "Xin chào",
    )

    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["headers"]["api-key"] == "brevo-key"
    assert captured["payload"]["sender"] == {
        "email": "sender@example.com",
        "name": "TableReserve",
    }
    assert captured["payload"]["to"] == [{"email": "customer@example.com"}]
    assert captured["payload"]["htmlContent"] == "<p>Xin chào</p>"
    assert captured["payload"]["textContent"] == "Xin chào"


def test_send_sync_does_not_retry_on_client_error(monkeypatch, caplog):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "resend-key")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")
    monkeypatch.setenv("EMAIL_MAX_RETRIES", "3")
    monkeypatch.setenv("EMAIL_RETRY_DELAY", "0")

    attempts = []

    def fake_send_via_http(*args, **kwargs):
        attempts.append(1)
        raise email_module.EmailDeliveryError(422, '{"message":"invalid from"}')

    monkeypatch.setattr(email_module, "_send_via_http", fake_send_via_http)

    with caplog.at_level(
        logging.ERROR,
        logger="backend.services.email_service",
    ):
        email_module.email_service._send_sync(
            "customer@example.com",
            "Subject",
            "<p>Hello</p>",
            "Hello",
        )

    # Lỗi 4xx (sai sender/API key) không thử lại.
    assert len(attempts) == 1
    assert "invalid from" in caplog.text


def test_send_sync_retries_on_server_error_then_succeeds(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "sendgrid")
    monkeypatch.setenv("SENDGRID_API_KEY", "sg-key")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")
    monkeypatch.setenv("EMAIL_MAX_RETRIES", "3")
    monkeypatch.setenv("EMAIL_RETRY_DELAY", "0")

    attempts = {"count": 0}

    def fake_send_via_http(*args, **kwargs):
        attempts["count"] += 1

        if attempts["count"] < 3:
            raise email_module.EmailDeliveryError(503, "service unavailable")

    monkeypatch.setattr(email_module, "_send_via_http", fake_send_via_http)

    email_module.email_service._send_sync(
        "customer@example.com",
        "Subject",
        "<p>Hello</p>",
        "Hello",
    )

    assert attempts["count"] == 3


def test_send_sync_posts_json_to_http_provider(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", "brevo-key")
    monkeypatch.setenv("EMAIL_FROM", "TableReserve <sender@example.com>")
    monkeypatch.setenv("EMAIL_MAX_RETRIES", "1")

    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            received["path"] = self.path
            received["api-key"] = self.headers.get("api-key")
            received["body"] = json.loads(self.rfile.read(length))
            self.send_response(202)
            self.end_headers()
            self.wfile.write(b'{"messageId":"abc"}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        port = server.server_address[1]
        monkeypatch.setitem(
            email_module.HTTP_API_ENDPOINTS,
            "brevo",
            f"http://127.0.0.1:{port}/v3/smtp/email",
        )

        email_module.email_service._send_sync(
            "customer@example.com",
            "Tiêu đề",
            "<p>Xin chào</p>",
            "Xin chào",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert received["path"] == "/v3/smtp/email"
    assert received["api-key"] == "brevo-key"
    assert received["body"]["to"] == [{"email": "customer@example.com"}]
    assert received["body"]["subject"] == "Tiêu đề"
    assert received["body"]["htmlContent"] == "<p>Xin chào</p>"


def test_log_email_status_warns_on_render_smtp(monkeypatch, caplog):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("RENDER", "true")

    with caplog.at_level(
        logging.WARNING,
        logger="backend.services.email_service",
    ):
        email_module.log_email_status()

    assert "Render chặn outbound" in caplog.text


def test_resolve_provider_auto_supports_gas(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("GMAIL_SCRIPT_URL", "https://script.google.com/macros/s/abc/exec")
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")

    assert email_module._resolve_provider() == "gas"


def test_send_via_gas_posts_payload_to_web_app(monkeypatch):
    clear_email_env(monkeypatch)
    monkeypatch.setenv("EMAIL_PROVIDER", "gas")
    monkeypatch.setenv("GMAIL_SCRIPT_TOKEN", "secret-token")
    monkeypatch.setenv("EMAIL_MAX_RETRIES", "1")

    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            received["body"] = json.loads(self.rfile.read(length))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        port = server.server_address[1]
        monkeypatch.setenv("GMAIL_SCRIPT_URL", f"http://127.0.0.1:{port}/exec")

        email_module.email_service._send_sync(
            "customer@example.com",
            "Tiêu đề",
            "<p>Xin chào</p>",
            "Xin chào",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert received["body"]["token"] == "secret-token"
    assert received["body"]["to"] == "customer@example.com"
    assert received["body"]["subject"] == "Tiêu đề"
    assert received["body"]["html"] == "<p>Xin chào</p>"
    assert received["body"]["text"] == "Xin chào"
    assert received["body"]["fromName"] == "TableReserve"


def test_db_email_settings_override_env_and_no_hardcoded_render_url(monkeypatch):
    clear_email_env(monkeypatch)
    assert not hasattr(email_module, "_DEFAULT_RENDER_GAS_URL")
    assert not hasattr(email_module, "_DEFAULT_RENDER_OWNER_EMAIL")

    monkeypatch.setenv("GMAIL_SCRIPT_URL", "https://script.google.com/macros/s/from-env/exec")
    monkeypatch.setitem(
        email_module._DB_EMAIL_SETTINGS,
        "GMAIL_SCRIPT_URL",
        "https://script.google.com/macros/s/from-db/exec",
    )
    monkeypatch.setitem(
        email_module._DB_EMAIL_SETTINGS,
        "GMAIL_SCRIPT_TOKEN",
        "",
    )
    monkeypatch.setenv("GMAIL_SCRIPT_TOKEN", "stale-env-token")

    gas_cfg = email_module._gas_config()
    assert gas_cfg["url"] == "https://script.google.com/macros/s/from-db/exec"
    assert gas_cfg["token"] == ""
    assert email_module.email_service.get_email_status()["storage"] == "neon_db"


# ----------------------------------------------------------------------
# SMTP CONFIG / MOCK / RETRY / PLAIN TEXT
# ----------------------------------------------------------------------


def test_smtp_config_falls_back_on_invalid_values(monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "abc")
    monkeypatch.setenv("SMTP_TIMEOUT", "xyz")
    monkeypatch.setenv("SMTP_MAX_RETRIES", "0")

    config = email_module._smtp_config()

    assert config["port"] == email_module.DEFAULT_SMTP_PORT
    assert config["timeout"] == float(
        email_module.DEFAULT_SMTP_TIMEOUT_SECONDS
    )
    # Số lần thử luôn tối thiểu là 1.
    assert config["max_retries"] == 1


def test_send_sync_uses_mock_when_smtp_not_configured(
    monkeypatch,
    caplog,
):
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)

    with caplog.at_level(
        logging.WARNING,
        logger="backend.services.email_service",
    ):
        email_module.email_service._send_sync(
            "customer@example.com",
            "Subject",
            "<p>Xin chào</p>",
            "Xin chào",
        )

    assert "[MOCK EMAIL]" in caplog.text
    assert "Xin chào" in caplog.text


def test_send_sync_retries_on_transient_failure(monkeypatch, caplog):
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("SMTP_USE_SSL", "false")
    monkeypatch.setenv("SMTP_MAX_RETRIES", "3")
    monkeypatch.setenv("SMTP_RETRY_DELAY", "0")

    state = {"attempts": 0}

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            pass

        def login(self, *args):
            pass

        def send_message(self, message):
            state["attempts"] += 1

            if state["attempts"] < 3:
                raise OSError("temporary failure")

    monkeypatch.setattr(email_module.smtplib, "SMTP", FakeSMTP)

    with caplog.at_level(
        logging.WARNING,
        logger="backend.services.email_service",
    ):
        email_module.email_service._send_sync(
            "customer@example.com",
            "Subject",
            "<p>Hello</p>",
            "Hello",
        )

    assert state["attempts"] == 3
    assert "thất bại (lần 1/3)" in caplog.text


def test_send_generates_plain_text_part(monkeypatch):
    captured = {}

    def fake_send_sync(
        to_email,
        subject,
        html_content,
        text_content,
    ):
        captured["text"] = text_content

    monkeypatch.setattr(
        email_module.email_service,
        "_send_sync",
        fake_send_sync,
    )

    asyncio.run(
        email_module.email_service._send(
            "customer@example.com",
            "Subject",
            "<html><body><p>Xin chào</p></body></html>",
        )
    )

    assert captured["text"] == "Xin chào"
