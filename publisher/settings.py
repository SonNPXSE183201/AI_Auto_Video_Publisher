"""Hằng số và đường dẫn dùng chung."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCEL_PATH = ROOT / "AI_Auto_Video_Publisher_Theo_Bo_Truyen.xlsx"

# Token + database nằm ngoài thư mục dự án để không lẫn với file chia sẻ.
APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "StoryPublisher"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = APP_DIR / "publisher.db"
LOG_PATH = APP_DIR / "publisher.log"

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",  # playlist, thumbnail, đọc trạng thái video
]
OAUTH_PORT = 8765  # nếu dùng client loại Web: thêm http://localhost:8765/ vào Authorized redirect URIs


def find_client_secret() -> Path:
    for p in (ROOT / "client_secret.json", APP_DIR / "client_secret.json"):
        if p.exists():
            return p
    matches = sorted(ROOT.glob("client_secret*.json"))
    if matches:
        return matches[0]
    raise FileNotFoundError(
        "Không tìm thấy client_secret.json. Tải OAuth client JSON từ Google Cloud "
        f"(project Story Publisher) và đặt vào: {ROOT}"
    )


CHUNK_SIZE = 32 * 1024 * 1024  # bội số của 256 KB; RAM ≈ 3 x CHUNK_SIZE

# Đơn vị quota mặc định (có thể ghi đè trong sheet CAU_HINH bằng key quota_cost_*)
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

# Trạng thái (khớp sheet TRANG_THAI)
CHUA_DANG, DANG_UPLOAD, DA_LEN_LICH, DA_DANG, BO_QUA, LOI = (
    "CHUA_DANG", "DANG_UPLOAD", "DA_LEN_LICH", "DA_DANG", "BO_QUA", "LOI")
DONE_STATES = {DA_LEN_LICH, DA_DANG}
