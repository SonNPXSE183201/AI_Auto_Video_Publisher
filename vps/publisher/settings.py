"""Hằng số và đường dẫn dùng chung (bản chạy trên VPS Linux)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Dữ liệu riêng (token, database, cấu hình) nằm ngoài thư mục code để cập nhật code không mất dữ liệu.
APP_DIR = Path(os.environ.get("STORY_PUBLISHER_HOME", Path.home() / ".story-publisher"))
APP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = APP_DIR / "publisher.db"
LOG_PATH = APP_DIR / "publisher.log"
CONFIG_PATH = APP_DIR / "config.json"
# Lưu ý: Google không cho xin drive.file cùng lúc với quyền YouTube (lỗi 400 invalid_request).
IMPORT_DIR = APP_DIR / "import"  # file gửi từ máy tính lên (client_secret, Excel, database cũ)

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets",     # đọc/ghi Google Sheet điều khiển
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]
OAUTH_REDIRECT = "http://localhost:8765/"


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_config(**changes) -> dict:
    cfg = {**load_config(), **changes}
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def find_client_secret() -> Path:
    for p in (APP_DIR / "client_secret.json", IMPORT_DIR / "client_secret.json"):
        if p.exists():
            return p
    raise FileNotFoundError(
        "Chưa có file client_secret.json. Chạy lại 1_CAI_DAT_LEN_VPS.bat trên máy tính để gửi file này lên.")


CHUNK_SIZE = 32 * 1024 * 1024  # bội số của 256 KB; RAM ≈ 3 x CHUNK_SIZE

QUOTA_COST = {
    "upload": 1600,
    "thumbnail": 50,
    "playlist_create": 50,
    "playlist_insert": 50,
    "list": 1,
    "caption": 400,
}
DEFAULTS = {
    "daily_quota_units": 10000,
    "default_timezone": "Asia/Ho_Chi_Minh",
    "title_max_len": 100,
    "upload_lead_days": 2,
    "max_attempts": 3,
    "min_minutes_before_publish": 15,
}

CATEGORY_IDS = {
    "phim & hoạt hình": 1, "ô tô & xe cộ": 2, "âm nhạc": 10, "thú cưng & động vật": 15,
    "thể thao": 17, "du lịch & sự kiện": 19, "trò chơi": 20, "con người & blog": 22,
    "hài kịch": 23, "giải trí": 24, "tin tức & chính trị": 25, "hướng dẫn & phong cách": 26,
    "giáo dục": 27, "khoa học & công nghệ": 28, "phi lợi nhuận & hoạt động xã hội": 29,
}

CHUA_DANG, DANG_UPLOAD, DA_LEN_LICH, DA_DANG, BO_QUA, LOI = (
    "CHUA_DANG", "DANG_UPLOAD", "DA_LEN_LICH", "DA_DANG", "BO_QUA", "LOI")
DONE_STATES = {DA_LEN_LICH, DA_DANG}
