/**
 * TableReserve — Google Apps Script gửi email qua Gmail cá nhân.
 *
 * Cách triển khai:
 *   1. Mở https://script.google.com → Dự án mới → dán toàn bộ file này.
 *   2. (Tùy chọn) Điền mã bảo mật vào biến T (khớp GMAIL_SCRIPT_TOKEN trong .env).
 *   3. Triển khai → Triển khai mới → Loại: Ứng dụng web.
 *      - Thực thi dưới dạng: Tôi
 *      - Quyền truy cập: Bất kỳ ai (Anyone)
 *   4. Sao chép URL kết thúc bằng /exec → dán vào GMAIL_SCRIPT_URL.
 */

// Để trống '' nếu không dùng mã bảo mật.
var T = '';

function doPost(e) {
  try {
    var d = JSON.parse(e.postData.contents);

    if (T && d.token !== T) {
      return out({ ok: false, error: 'bad token' });
    }
    if (!d.to || !d.subject) {
      return out({ ok: false, error: 'missing to/subject' });
    }

    MailApp.sendEmail({
      to: d.to,
      subject: d.subject,
      htmlBody: d.html || '',
      body: d.text || '',
      name: d.fromName || 'TableReserve'
    });

    return out({ ok: true });
  } catch (err) {
    return out({ ok: false, error: String(err) });
  }
}

function doGet() {
  return out({ ok: true, service: 'TableReserve Gmail relay' });
}

function out(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
