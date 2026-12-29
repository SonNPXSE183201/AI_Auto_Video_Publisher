"""Đọc file trên Google Drive: tìm theo link hoặc theo thư mục + mẫu tên, đọc theo từng đoạn."""
import fnmatch
import re

from .gclient import ApiError, GoogleHttp

API = "https://www.googleapis.com/drive/v3/files"
_FILE_PATTERNS = [re.compile(r"/file/d/([A-Za-z0-9_-]{10,})"), re.compile(r"[?&]id=([A-Za-z0-9_-]{10,})")]
_FOLDER_PATTERN = re.compile(r"/folders/([A-Za-z0-9_-]{10,})")
_BARE_ID = re.compile(r"^[A-Za-z0-9_-]{20,}$")


def file_id_from_url(url: str):
    url = (url or "").strip()
    for p in _FILE_PATTERNS:
        m = p.search(url)
        if m:
            return m.group(1)
    return url if _BARE_ID.match(url) else None


def folder_id_from_url(url: str):
    url = (url or "").strip()
    m = _FOLDER_PATTERN.search(url)
    if m:
        return m.group(1)
    return url if _BARE_ID.match(url) else None


class Drive:
    def __init__(self, http: GoogleHttp):
        self.http = http
        self._folders = {}

    def meta(self, file_id: str) -> dict:
        r = self.http.request("GET", f"{API}/{file_id}", params={
            "fields": "id,name,size,mimeType,trashed,videoMediaMetadata(durationMillis)", "supportsAllDrives": "true"})
        m = r.json()
        if m.get("trashed"):
            raise ApiError(410, "trashed", f"File {m.get('name')} đang nằm trong thùng rác")
        return m

    def list_folder(self, folder_id: str) -> list:
        if folder_id in self._folders:
            return self._folders[folder_id]
        files, token = [], None
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed=false",
                "fields": "nextPageToken,files(id,name,size,mimeType,videoMediaMetadata(durationMillis))",
                "pageSize": 1000, "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            }
            if token:
                params["pageToken"] = token
            data = self.http.request("GET", API, params=params).json()
            files += data.get("files", [])
            token = data.get("nextPageToken")
            if not token:
                break
        self._folders[folder_id] = files
        return files

    def find(self, folder_url: str, pattern: str) -> dict:
        folder_id = folder_id_from_url(folder_url)
        if not folder_id:
            raise ValueError(f"Link thư mục Drive không hợp lệ: {folder_url}")
        pat = pattern.lower()
        hits = [f for f in self.list_folder(folder_id) if fnmatch.fnmatchcase(f["name"].lower(), pat)]
        if not hits:
            raise FileNotFoundError(f"Không có file khớp mẫu '{pattern}' trong thư mục Drive")
        if len(hits) > 1:
            names = ", ".join(h["name"] for h in hits[:5])
            raise ValueError(f"Mẫu '{pattern}' khớp {len(hits)} file: {names}")
        return hits[0]

    def read_range(self, file_id: str, start: int, end: int) -> bytes:
        r = self.http.request("GET", f"{API}/{file_id}", ok=(200, 206), timeout=300,
                              params={"alt": "media", "supportsAllDrives": "true"},
                              headers={"Range": f"bytes={start}-{end}"})
        return r.content

    def read_all(self, file_id: str) -> bytes:
        return self.http.request("GET", f"{API}/{file_id}", timeout=300,
                                 params={"alt": "media", "supportsAllDrives": "true"}).content
