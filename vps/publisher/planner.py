"""Ghép dữ liệu tập + cấu hình bộ thành Job, tính lịch, kiểm tra hợp lệ."""
import string
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import settings
from .sheet_io import Episode, Series

WEEKDAYS = {"T2": 0, "T3": 1, "T4": 2, "T5": 3, "T6": 4, "T7": 5, "CN": 6}


class _Ctx(dict):
    def __missing__(self, key):
        return ""


def render(template: str, ctx: dict) -> str:
    return string.Formatter().vformat(str(template), (), _Ctx(ctx))


def yes(v, default=False) -> bool:
    if v is None or str(v).strip() == "":
        return default
    return str(v).strip().upper() in ("YES", "Y", "TRUE", "1", "ENABLE", "CÓ")


def _parse_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if v:
        s = str(v).strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                pass
        raise ValueError(f"Ngày không hợp lệ: {v} (dùng yyyy-mm-dd)")
    return None


def _parse_time(v):
    if isinstance(v, time):
        return v
    if isinstance(v, datetime):
        return v.time()
    if isinstance(v, (int, float)) and 0 <= v < 1:  # Excel lưu giờ dạng phân số của ngày
        minutes = round(v * 24 * 60)
        return time(minutes // 60, minutes % 60)
    if v:
        h, m = str(v).strip().split(":")[:2]
        return time(int(h), int(m))
    return None


def _split(v, sep=","):
    return [x.strip() for x in str(v or "").replace("\n", sep).split(sep) if x.strip()]


def nth_slot(start: date, times: list, interval: int, weekdays: set, n: int):
    d, count, guard = start, 0, 0
    while guard < 20000:
        if (d - start).days % max(1, interval) == 0 and (not weekdays or d.weekday() in weekdays):
            for t in times:
                if count == n:
                    return d, t
                count += 1
        d += timedelta(days=1)
        guard += 1
    raise ValueError("Không tính được lịch")


@dataclass
class Job:
    key: str
    series: Series
    ep: Episode
    tap_so: int
    account: str
    title: str = ""
    desc_template: str = ""
    tags: list = field(default_factory=list)
    hashtags: str = ""
    privacy_final: str = "public"
    publish_at: datetime = None  # UTC
    lead_days: float = 2
    body_extra: dict = field(default_factory=dict)
    notify: bool = True
    playlist_id: str = None
    playlist_title: str = None
    playlist_privacy: str = "public"
    video_url: str = None
    video_folder: str = None
    video_pattern: str = None
    thumb_url: str = None
    thumb_folder: str = None
    thumb_pattern: str = None
    cut_start: float = None      # giây; có cut_start/cut_end → chỉ upload đoạn này của file Drive
    cut_end: float = None
    priority: int = 100          # nhỏ hơn = upload trước (cột yt_priority)
    badge_text: str = None       # chữ vẽ lại lên ô đỏ của thumbnail (thumb_badge_template ở CAU_HINH_BO)
    errors: list = field(default_factory=list)
    eligible: bool = False   # approved + youtube_enable
    reason_skip: str = ""

    @property
    def sheet(self):
        return self.series.sheet

    def context(self, extra=None) -> dict:
        ctx = {k: (v if v is not None else "") for k, v in self.ep.data.items()}
        ctx.update({
            "ten_bo": self.series.c("ten_bo", self.series.name),
            "ten_bo_dai": self.series.c("ten_bo_dai", self.series.c("ten_bo", self.series.name)),
            "tap_so": self.tap_so, "ten_tap": self.ep.get("ten_tap", ""),
        })
        ctx.update(extra or {})
        return ctx

    def description(self, playlist_url="", prev_url="", next_url="") -> str:
        text = render(self.desc_template, self.context(
            {"playlist_url": playlist_url, "tap_truoc_url": prev_url, "tap_sau_url": next_url}))
        if self.hashtags and self.hashtags not in text:
            text = text.rstrip() + "\n\n" + self.hashtags
        return text.strip()

    def build_body(self, description: str) -> dict:
        status = {"privacyStatus": self.privacy_final, **self.body_extra.get("status", {})}
        if self.publish_at and self.privacy_final == "public":
            status["privacyStatus"] = "private"
            status["publishAt"] = self.publish_at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        body = {"snippet": {"title": self.title, "description": description, "tags": self.tags,
                            **self.body_extra.get("snippet", {})},
                "status": status}
        for part in ("recordingDetails", "paidProductPlacementDetails", "contentDetails"):
            if self.body_extra.get(part):
                body[part] = self.body_extra[part]
        return body


def plan(wb, now=None) -> list:
    now = now or datetime.now(timezone.utc)
    cfg = {**settings.DEFAULTS, **{k: v for k, v in wb.config.items() if v not in (None, "")}}
    default_tz = str(cfg.get("default_timezone") or "Asia/Ho_Chi_Minh")
    title_max = int(cfg.get("title_max_len") or 100)
    jobs = []
    for s in wb.series:
        seen = set()
        auto_rank = 0
        eps = sorted(s.episodes, key=lambda e: (e.get("tap_so") or 0, e.row))
        for ep in eps:
            j = _build(s, ep, cfg, default_tz, title_max, now)
            if ep.get("episode_key") in seen:
                j.errors.append(f"Trùng episode_key {ep.get('episode_key')} trong sheet")
            seen.add(ep.get("episode_key"))
            if j.eligible and not ep.get("yt_date"):
                try:
                    j.publish_at = _auto_slot(s, ep, auto_rank, default_tz)
                except ValueError as e:
                    j.errors.append(str(e))
                auto_rank += 1
                if j.publish_at is None and not j.errors:
                    j.errors.append("Thiếu lịch: điền yt_date/yt_time hoặc start_date + publish_times ở CAU_HINH_BO")
            jobs.append(j)
    return jobs


def _auto_slot(s: Series, ep: Episode, rank: int, default_tz: str):
    start = _parse_date(s.c("start_date"))
    if not start:
        return None
    times = sorted(t for t in (_parse_time(x) for x in _split(s.c("publish_times"), ";")) if t)
    if not times:
        raise ValueError("CAU_HINH_BO thiếu publish_times")
    wd = {WEEKDAYS[x.upper()] for x in _split(s.c("weekdays"), ";") if x.upper() in WEEKDAYS}
    d, t = nth_slot(start, times, int(s.c("interval_days", 1) or 1), wd, rank)
    tz = ZoneInfo(str(ep.get("yt_timezone") or s.c("timezone") or default_tz))
    return datetime.combine(d, t, tz).astimezone(timezone.utc)


def _build(s: Series, ep: Episode, cfg, default_tz, title_max, now) -> Job:
    tap = ep.get("tap_so")
    try:
        tap = int(tap)
    except (TypeError, ValueError):
        tap = 0
    key = f"{s.sheet}|{ep.get('episode_key')}|YOUTUBE"
    j = Job(key=key, series=s, ep=ep, tap_so=tap,
            account=str(ep.get("yt_account") or s.c("yt_account") or "YT_MAIN"))
    j.eligible = (str(ep.get("approved", "")).upper() == "ENABLE"
                  and str(ep.get("youtube_enable", "")).upper() == "ENABLE")
    if str(ep.get("youtube_enable", "")).upper() != "ENABLE":
        j.reason_skip = "youtube_enable=DISABLE"
    elif str(ep.get("approved", "")).upper() != "ENABLE":
        j.reason_skip = "approved chưa ENABLE"

    for k, v in ep.data.items():
        if isinstance(v, str) and v.startswith("="):
            j.errors.append(f"Ô {k} chứa công thức Excel; hãy dùng mẫu trong CAU_HINH_BO")

    try:
        j.title = render(ep.get("yt_title") or s.c("title_template") or "{ten_bo} - Phần {tap_so}", j.context()).strip()
    except (ValueError, KeyError, IndexError) as e:
        j.errors.append(f"Mẫu tiêu đề lỗi: {e}")
    if not j.title:
        j.errors.append("Tiêu đề trống")
    if len(j.title) > title_max:
        j.errors.append(f"Tiêu đề {len(j.title)} ký tự > {title_max}")
    if "<" in j.title or ">" in j.title:
        j.errors.append("Tiêu đề không được chứa < hoặc >")

    j.desc_template = str(ep.get("yt_description") or s.c("desc_template") or "")
    j.hashtags = str(ep.get("yt_hashtags") or s.c("hashtags_default") or "")
    try:
        sample = j.description("https://www.youtube.com/playlist?list=" + "X" * 34, "https://youtu.be/XXXXXXXXXXX")
        if len(sample.encode("utf-8")) > 5000:
            j.errors.append(f"Mô tả {len(sample.encode('utf-8'))} byte > 5000")
        if "<" in sample or ">" in sample:
            j.errors.append("Mô tả không được chứa < hoặc >")
    except (ValueError, KeyError, IndexError) as e:
        j.errors.append(f"Mẫu mô tả lỗi: {e}")

    j.tags = _split(ep.get("yt_tags") or s.c("tags_default"))
    tag_len = sum(len(t) + (2 if " " in t else 0) for t in j.tags) + max(0, len(j.tags) - 1)
    if tag_len > 500:
        j.errors.append(f"Thẻ dài {tag_len} ký tự > 500")

    privacy = str(ep.get("yt_privacy") or s.c("privacy_on_publish") or "public").strip().lower()
    if privacy not in ("public", "private", "unlisted"):
        j.errors.append(f"yt_privacy không hợp lệ: {privacy}")
    j.privacy_final = privacy

    # Lịch đăng
    try:
        d = _parse_date(ep.get("yt_date"))
        if d:
            t = _parse_time(ep.get("yt_time")) or (
                _parse_time(_split(s.c("publish_times"), ";")[0]) if s.c("publish_times") else None)
            if not t:
                raise ValueError("Thiếu yt_time")
            tz = ZoneInfo(str(ep.get("yt_timezone") or s.c("timezone") or default_tz))
            j.publish_at = datetime.combine(d, t, tz).astimezone(timezone.utc)
    except (ValueError, KeyError) as e:
        j.errors.append(str(e))
    j.lead_days = float(s.c("upload_lead_days") or cfg.get("upload_lead_days") or 2)

    # Metadata nâng cao
    cat = ep.get("yt_category") or s.c("category")
    snippet, status = {}, {}
    if cat:
        cid = settings.CATEGORY_IDS.get(str(cat).strip().lower()) or (int(cat) if str(cat).isdigit() else None)
        if cid is None:
            j.errors.append(f"Danh mục không hợp lệ: {cat}")
        else:
            snippet["categoryId"] = str(cid)
    if ep.get("yt_video_language") or s.c("video_language"):
        snippet["defaultAudioLanguage"] = str(ep.get("yt_video_language") or s.c("video_language"))
    if ep.get("yt_title_language") or s.c("video_language"):
        snippet["defaultLanguage"] = str(ep.get("yt_title_language") or s.c("video_language"))
    status["selfDeclaredMadeForKids"] = yes(ep.get("yt_made_for_kids") or s.c("made_for_kids"))
    status["containsSyntheticMedia"] = yes(ep.get("yt_altered_content") or s.c("altered_content"))
    if ep.get("yt_license"):
        status["license"] = str(ep.get("yt_license"))
    if ep.get("yt_embeddable"):
        status["embeddable"] = yes(ep.get("yt_embeddable"))
    extra = {"snippet": snippet, "status": status}
    if ep.get("yt_recording_date"):
        try:
            extra["recordingDetails"] = {"recordingDate": _parse_date(ep.get("yt_recording_date")).isoformat() + "T00:00:00Z"}
        except ValueError as e:
            j.errors.append(str(e))
    if ep.get("yt_paid_promotion"):
        extra["paidProductPlacementDetails"] = {"hasPaidProductPlacement": yes(ep.get("yt_paid_promotion"))}
    if yes(ep.get("yt_age_restricted")):
        extra["contentDetails"] = {"contentRating": {"ytRating": "ytAgeRestricted"}}
    j.body_extra = extra
    j.notify = yes(ep.get("yt_notify_subscribers") or s.c("notify_subscribers"), default=True)

    j.playlist_id = ep.get("yt_playlist_id") or s.c("playlist_id")
    j.playlist_title = render(s.c("playlist_title") or "{ten_bo_dai}", j.context()) if s.cfg else None
    j.playlist_privacy = s.c("playlist_privacy", "public")

    src = str(ep.get("source_type") or "GOOGLE_DRIVE").upper()
    j.video_url = ep.get("video_url")
    j.video_folder, j.video_pattern = s.c("drive_video_folder"), s.c("video_name_pattern")
    if src != "GOOGLE_DRIVE" and j.video_url:
        j.errors.append(f"source_type {src} chưa hỗ trợ (tool đang chỉ đọc từ Google Drive)")
    if not j.video_url and not (j.video_folder and j.video_pattern):
        j.errors.append("Thiếu video: điền video_url hoặc drive_video_folder + video_name_pattern ở CAU_HINH_BO")
    if j.video_pattern:
        try:
            j.video_pattern = render(j.video_pattern, j.context())
        except (ValueError, KeyError) as e:
            j.errors.append(f"video_name_pattern lỗi: {e}")
    j.thumb_url = ep.get("yt_thumbnail_url")
    j.thumb_folder, j.thumb_pattern = s.c("drive_thumb_folder"), s.c("thumb_name_pattern")
    if j.thumb_pattern:
        try:
            j.thumb_pattern = render(j.thumb_pattern, j.context())
        except (ValueError, KeyError) as e:
            j.errors.append(f"thumb_name_pattern lỗi: {e}")
    badge = ep.get("thumb_badge") or s.c("thumb_badge_template")
    if badge:
        try:
            j.badge_text = render(badge, j.context()).strip() or None
        except (ValueError, KeyError, IndexError) as e:
            j.errors.append(f"thumb_badge_template lỗi: {e}")

    # Cắt 1 đoạn của file (file gốc dài hơn 12 tiếng)
    from .cutter import parse_seconds, SAFE_MAX_SECONDS
    try:
        j.cut_start = parse_seconds(ep.get("cut_start"))
        j.cut_end = parse_seconds(ep.get("cut_end"))
        if j.cut_start is not None or j.cut_end is not None:
            j.cut_start = j.cut_start or 0.0
            if j.cut_end is not None and j.cut_end <= j.cut_start:
                j.errors.append("cut_end phải lớn hơn cut_start")
            elif j.cut_end is not None and j.cut_end - j.cut_start > SAFE_MAX_SECONDS:
                j.errors.append("Đoạn cắt dài hơn 11:55:00 (YouTube giới hạn 12 tiếng)")
    except ValueError as e:
        j.errors.append(str(e))
    try:
        j.priority = int(float(ep.get("yt_priority") or 100))
    except (TypeError, ValueError):
        j.errors.append(f"yt_priority không hợp lệ: {ep.get('yt_priority')}")
    return j
