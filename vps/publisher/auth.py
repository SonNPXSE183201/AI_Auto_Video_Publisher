"""Đăng nhập Google trên VPS (không có trình duyệt): mở link trên máy tính rồi dán link trả về."""
from urllib.parse import parse_qs, urlparse

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from . import settings


class AuthError(Exception):
    pass


def token_path(account: str):
    return settings.APP_DIR / f"token_{account}.json"


def login(account: str = "YT_MAIN") -> Credentials:
    flow = Flow.from_client_secrets_file(str(settings.find_client_secret()), settings.SCOPES,
                                         redirect_uri=settings.OAUTH_REDIRECT)
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    print("\n  BƯỚC 1. Bôi đen và copy cả đường link dưới đây, dán vào Chrome trên máy tính của bạn:\n")
    print("  " + url + "\n")
    print("  BƯỚC 2. Chọn đúng tài khoản Google của kênh → Nâng cao → Đi tới Story Publisher → Tiếp tục.")
    print("  BƯỚC 3. Cuối cùng Chrome báo 'Không thể truy cập trang web này' — vậy là ĐÚNG.")
    print("          Copy toàn bộ địa chỉ trên thanh địa chỉ (bắt đầu bằng http://localhost:8765/...)")
    print("          rồi dán vào đây (chuột phải để dán) và nhấn Enter.\n")
    while True:
        pasted = input("  Dán link vào đây: ").strip()
        code = parse_qs(urlparse(pasted).query).get("code", [None])[0] if "code=" in pasted else pasted
        if not code:
            print("  Link không có mã đăng nhập. Hãy copy lại toàn bộ địa chỉ.")
            continue
        try:
            flow.fetch_token(code=code)
            break
        except Exception as e:  # noqa: BLE001
            print(f"  Không đăng nhập được ({e.__class__.__name__}). Mỗi link chỉ dùng 1 lần — làm lại từ BƯỚC 1.")
            return login(account)
    creds = flow.credentials
    token_path(account).write_text(creds.to_json(), encoding="utf-8")
    token_path(account).chmod(0o600)
    return creds


def refresh(account: str, creds: Credentials) -> None:
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise AuthError(
            f"Đăng nhập Google của {account} đã hết hạn hoặc bị thu hồi ({e}). "
            "Mở bảng điều khiển → chọn 'Đăng nhập Google lại'.") from e
    token_path(account).write_text(creds.to_json(), encoding="utf-8")


def get_creds(account: str) -> Credentials:
    p = token_path(account)
    if not p.exists():
        raise AuthError(f"Chưa đăng nhập Google cho {account}. Mở bảng điều khiển → 'Đăng nhập Google lại'.")
    creds = Credentials.from_authorized_user_file(str(p), settings.SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise AuthError(f"Token {account} không có refresh_token. Đăng nhập Google lại.")
        refresh(account, creds)
    return creds
