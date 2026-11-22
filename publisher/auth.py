"""Đăng nhập OAuth và lưu token theo account_key (sheet TAI_KHOAN)."""
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from . import settings


class AuthError(Exception):
    pass


def token_path(account: str):
    return settings.APP_DIR / f"token_{account}.json"


def login(account: str) -> Credentials:
    secret = settings.find_client_secret()
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), settings.SCOPES)
    creds = flow.run_local_server(
        port=settings.OAUTH_PORT, prompt="consent", access_type="offline",
        authorization_prompt_message="Mở trình duyệt để đăng nhập Google: {url}",
        success_message="Đăng nhập xong, có thể đóng tab này.",
    )
    token_path(account).write_text(creds.to_json(), encoding="utf-8")
    return creds


def refresh(account: str, creds: Credentials) -> None:
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise AuthError(
            f"Token của {account} đã hết hạn hoặc bị thu hồi ({e}). "
            f"Chạy lại: python main.py auth {account}. "
            "Lưu ý: app ở chế độ Testing thì token chỉ sống 7 ngày."
        ) from e
    token_path(account).write_text(creds.to_json(), encoding="utf-8")


def get_creds(account: str) -> Credentials:
    p = token_path(account)
    if not p.exists():
        raise AuthError(f"Chưa đăng nhập tài khoản {account}. Chạy: python main.py auth {account}")
    creds = Credentials.from_authorized_user_file(str(p), settings.SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise AuthError(f"Token {account} không có refresh_token. Chạy lại: python main.py auth {account}")
        refresh(account, creds)
    return creds
