"""YouTube Data API: resumable upload dạng stream, thumbnail, playlist, kiểm tra trạng thái."""
import io
import logging
import queue
import threading

import requests

from . import settings
from .gclient import ApiError, GoogleHttp, backoff, error_reason, QUOTA_REASONS, QuotaExceeded

log = logging.getLogger("publisher")
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"


class SessionExpired(Exception):
    """Phiên resumable upload không còn hiệu lực, cần tạo phiên mới."""


class YouTube:
    def __init__(self, http: GoogleHttp):
        self.http = http

    # ---------- upload ----------
    def start_upload(self, body: dict, size: int, mime: str, notify: bool) -> str:
        r = self.http.request(
            "POST", f"{UPLOAD}/videos",
            params={"uploadType": "resumable", "part": ",".join(body.keys()),
                    "notifySubscribers": "true" if notify else "false"},
            json=body,
            headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime or "video/*"},
        )
        return r.headers["Location"]

    def query_offset(self, url: str, size: int):
        """Trả về dict video nếu đã xong, hoặc số byte tiếp theo cần gửi."""
        for i in range(6):
            try:
                r = self.http.raw("PUT", url, data=b"", headers={"Content-Range": f"bytes */{size}"}, timeout=60)
            except (requests.ConnectionError, requests.Timeout):
                backoff(i)
                continue
            if r.status_code in (200, 201):
                return r.json()
            if r.status_code == 308:
                rng = r.headers.get("Range")
                return int(rng.split("-")[1]) + 1 if rng else 0
            if r.status_code in (404, 410):
                raise SessionExpired()
            if r.status_code >= 500:
                backoff(i)
                continue
            reason, msg = error_reason(r)
            raise ApiError(r.status_code, reason, msg)
        raise ApiError(0, "network", "Không hỏi được trạng thái phiên upload")

    def _put_chunk(self, url, pos, end, size, data):
        offset = pos
        for i in range(8):
            try:
                r = self.http.raw("PUT", url, data=data[offset - pos:],
                                  headers={"Content-Range": f"bytes {offset}-{end}/{size}"})
                if r.status_code in (200, 201):
                    return r.json()
                if r.status_code == 308:
                    rng = r.headers.get("Range")
                    return int(rng.split("-")[1]) + 1 if rng else 0
                if r.status_code in (404, 410):
                    raise SessionExpired()
                reason, msg = error_reason(r)
                if reason in QUOTA_REASONS:
                    raise QuotaExceeded(r.status_code, reason, msg)
                if r.status_code < 500:
                    raise ApiError(r.status_code, reason, msg)
                log.warning("YouTube lỗi %s khi nhận đoạn %d-%d, thử lại", r.status_code, offset, end)
            except (requests.ConnectionError, requests.Timeout) as e:
                log.warning("Mạng lỗi khi đẩy đoạn %d-%d (%s), thử lại", offset, end, e.__class__.__name__)
            backoff(i)
            st = self.query_offset(url, size)
            if isinstance(st, dict) or st < pos or st > end:
                return st
            offset = st
        raise ApiError(0, "network", f"Đẩy đoạn {pos}-{end} thất bại sau nhiều lần thử")

    def upload_stream(self, url, size, read_range, start, on_progress):
        """Tải đoạn kế tiếp từ Drive trong lúc đẩy đoạn hiện tại lên YouTube."""
        while True:
            result = self._upload_from(url, size, read_range, start, on_progress)
            if isinstance(result, dict):
                return result
            start = result  # YouTube nhận lệch offset → chạy lại từ vị trí server báo

    def _upload_from(self, url, size, read_range, start, on_progress):
        chunk = settings.CHUNK_SIZE
        q: queue.Queue = queue.Queue(maxsize=2)
        stop = threading.Event()

        def put(item):
            while not stop.is_set():
                try:
                    q.put(item, timeout=1)
                    return True
                except queue.Full:
                    continue
            return False

        def producer():
            pos = start
            try:
                while pos < size and not stop.is_set():
                    end = min(pos + chunk, size) - 1
                    data = read_range(pos, end)
                    if len(data) != end - pos + 1:
                        raise IOError(f"Drive trả {len(data)} byte, cần {end - pos + 1}")
                    if not put((pos, end, data)):
                        return
                    pos = end + 1
            except Exception as e:  # chuyển lỗi sang luồng chính
                put(e)

        t = threading.Thread(target=producer, daemon=True)
        t.start()
        try:
            if start >= size:  # đã gửi đủ byte nhưng chưa nhận phản hồi cuối
                st = self.query_offset(url, size)
                if isinstance(st, dict):
                    return st
                if st >= size:
                    raise ApiError(0, "upload", "Phiên upload đã nhận đủ byte nhưng không trả về video")
                return st
            while True:
                item = q.get()
                if isinstance(item, Exception):
                    raise item
                pos, end, data = item
                res = self._put_chunk(url, pos, end, size, data)
                if isinstance(res, dict):
                    on_progress(size)
                    return res
                on_progress(res)
                if res != end + 1:
                    return res
        finally:
            stop.set()

    # ---------- sau upload ----------
    def set_thumbnail(self, video_id: str, image: bytes, mime: str = "image/jpeg"):
        self.http.request("POST", f"{UPLOAD}/thumbnails/set", params={"videoId": video_id},
                          data=image, headers={"Content-Type": mime})

    def create_playlist(self, title: str, privacy: str = "public", description: str = "") -> str:
        r = self.http.request("POST", f"{API}/playlists", params={"part": "snippet,status"}, json={
            "snippet": {"title": title[:150], "description": description},
            "status": {"privacyStatus": privacy or "public"}})
        return r.json()["id"]

    def playlist_video_ids(self, playlist_id: str) -> list:
        ids, token = [], None
        while True:
            params = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": 50}
            if token:
                params["pageToken"] = token
            data = self.http.request("GET", f"{API}/playlistItems", params=params).json()
            ids += [i["contentDetails"]["videoId"] for i in data.get("items", [])]
            token = data.get("nextPageToken")
            if not token:
                return ids

    def insert_playlist_item(self, playlist_id: str, video_id: str, position=None):
        snippet = {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}
        if position is not None:
            snippet["position"] = position
        self.http.request("POST", f"{API}/playlistItems", params={"part": "snippet"}, json={"snippet": snippet})

    def update_status(self, video_id: str, changes: dict) -> dict:
        """Sửa phần status của video. YouTube ghi đè cả phần status nên phải gửi lại các trường hiện có."""
        cur = self.video_status(video_id)
        if cur is None:
            raise ApiError(404, "notFound", f"Không thấy video {video_id}")
        st = cur["status"]
        body = {k: st[k] for k in ("privacyStatus", "publishAt", "license", "embeddable",
                                   "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia")
                if k in st}
        body.update(changes)
        r = self.http.request("PUT", f"{API}/videos", params={"part": "status"},
                              json={"id": video_id, "status": body})
        return r.json()["status"]

    def video_status(self, video_id: str):
        data = self.http.request("GET", f"{API}/videos", params={
            "part": "status,snippet,processingDetails", "id": video_id}).json()
        items = data.get("items", [])
        return items[0] if items else None


def prepare_thumbnail(raw: bytes) -> tuple[bytes, str]:
    """Đảm bảo ảnh ≤ 2MB; nếu lớn hơn thì resize về 1280x720 và nén JPEG."""
    limit = 2 * 1024 * 1024
    if len(raw) <= limit and (raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n"):
        return raw, "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
    from PIL import Image
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((1280, 720))
    for q in (92, 85, 75, 65, 55):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= limit:
            return buf.getvalue(), "image/jpeg"
    raise ValueError("Không nén được thumbnail xuống dưới 2MB")
