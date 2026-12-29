"""Vòng xử lý: đọc Google Sheet → lập kế hoạch → upload các tập đến hạn → kiểm tra → ghi ngược Sheet."""
import logging
from datetime import datetime, timedelta, timezone

from . import settings
from .auth import AuthError
from .db import DB, now_iso
from .drive import Drive, file_id_from_url
from .sheet_io import SheetBook, a1
from .gclient import ApiError, GoogleHttp, QuotaExceeded
from .planner import Job, plan, yes
from .youtube import SessionExpired, YouTube, prepare_thumbnail
from . import cutter
from .thumbbadge import redraw_badge

log = logging.getLogger("publisher")
S = settings


def _iso(ts: str) -> str:
    """'2026-11-23T10:00:00Z' → ISO có múi giờ, khớp định dạng lưu trong DB."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).isoformat()


class Clients:
    """Mỗi account_key một bộ client Drive + YouTube."""

    def __init__(self):
        self._c = {}

    def get(self, account):
        if account not in self._c:
            http = GoogleHttp(account)
            self._c[account] = (Drive(http), YouTube(http))
        return self._c[account]


class Runner:
    def __init__(self, sheet_id: str, account: str = "YT_MAIN", db: DB = None):
        self.book = SheetBook(GoogleHttp(account), sheet_id)
        self.db = db or DB()
        self.clients = Clients()
        self.paused = False
        self._pl_tried = {}  # job_key → lần cuối thử thêm playlist
        self._pl_recent = {}  # playlist_id → video vừa chèn (bù cho danh sách YouTube trả chậm)

    # ------------------------------------------------------------------ helpers
    def cost(self, name):
        return int(self.cfg.get(f"quota_cost_{name}") or S.QUOTA_COST[name])

    def quota_left(self):
        return int(self.cfg.get("daily_quota_units") or S.DEFAULTS["daily_quota_units"]) - self.db.quota_used()

    def set_status(self, job: Job, new, details="", **fields):
        row = self.db.job(job.key)
        old = row["status"] if row else None
        self.db.upsert(job.key, status=new, **fields)
        if new != old or details:
            r = self.db.job(job.key)
            vid = r["video_id"] or ""
            self.db.event(job.sheet, job.ep.get("episode_key"), "STATUS", old, new,
                          r["attempts"], details, vid, f"https://youtu.be/{vid}" if vid else "")
        log.info("[%s] %s → %s %s", job.key, old, new, details)

    def fail(self, job: Job, msg):
        row = self.db.job(job.key)
        attempts = (row["attempts"] if row else 0) + 1
        self.set_status(job, S.LOI, msg, attempts=attempts, last_error=msg[:500])

    # ------------------------------------------------------------------ main
    def run_once(self, dry_run=False) -> dict:
        wb = self.book.load()
        self.wb = wb
        self.cfg = {**S.DEFAULTS, **{k: v for k, v in wb.config.items() if v not in (None, "")}}
        jobs = plan(wb)
        now = datetime.now(timezone.utc)
        summary = {"uploaded": 0, "verified": 0, "errors": 0, "waiting": 0, "quota_stop": False}
        # Mỗi lượt đọc lại danh sách file Drive, để thấy video/thumbnail mới thả lên sau khi tool khởi động
        for drive, _yt in self.clients._c.values():
            drive._folders.clear()
        self.paused = yes(wb.config.get("tam_dung"))
        if self.paused:
            log.info("Sheet CAU_HINH đang đặt tam_dung = YES → không upload tập mới (vẫn kiểm tra tập đã lên lịch).")

        for j in jobs:
            self._sync_manual_reset(j)

        # 1) Kiểm tra các video đã lên lịch / đã đăng
        if not dry_run:
            for j in jobs:
                row = self.db.job(j.key)
                if row and row["status"] == S.DA_LEN_LICH:
                    try:
                        if self._reschedule(j, row, now):
                            row = self.db.job(j.key)
                        if not row["thumb_done"]:
                            drive, yt = self.clients.get(j.account)
                            self._try_thumbnail(j, drive, yt, row)
                        last = self._pl_tried.get(j.key)
                        if not row["playlist_done"] and (not last or now - last > timedelta(hours=1)):
                            _, yt = self.clients.get(j.account)
                            if self._playlist_step(j, yt, self.db.job(j.key)) is None and row["thumb_done"]:
                                self.db.upsert(j.key, last_error=None)
                            row = self.db.job(j.key)
                        if self._verify(j, row, now):
                            summary["verified"] += 1
                    except (ApiError, AuthError) as e:
                        log.warning("Không kiểm tra được %s: %s", j.key, e)

        # 2) Upload các tập đến hạn, ưu tiên giờ phát sớm nhất
        due = []
        for j in jobs:
            row = self.db.job(j.key)
            status = row["status"] if row else None
            if not j.eligible or status in S.DONE_STATES:
                continue
            if j.errors:
                if not dry_run and (status != S.LOI or (row and row["last_error"] != "; ".join(j.errors))):
                    self.db.upsert(j.key, sheet=j.sheet, episode_key=j.ep.get("episode_key"), tap_so=j.tap_so,
                                   status=S.LOI, last_error="; ".join(j.errors))
                summary["errors"] += 1
                continue
            if row and row["status"] == S.LOI and row["attempts"] >= int(self.cfg["max_attempts"]):
                continue
            min_gap = timedelta(minutes=int(self.cfg["min_minutes_before_publish"]))
            if j.publish_at and j.publish_at < now + min_gap and not (row and row["upload_url"]):
                msg = f"Giờ phát {j.publish_at.isoformat()} đã qua hoặc quá gần; sửa lịch rồi đặt yt_status=CHUA_DANG"
                if not dry_run:
                    self.db.upsert(j.key, sheet=j.sheet, episode_key=j.ep.get("episode_key"), tap_so=j.tap_so,
                                   status=S.LOI, last_error=msg, attempts=int(self.cfg["max_attempts"]))
                summary["errors"] += 1
                continue
            if j.publish_at and now < j.publish_at - timedelta(days=j.lead_days):
                summary["waiting"] += 1
                continue
            due.append(j)
        # yt_priority nhỏ hơn được upload trước; cùng mức thì giờ phát sớm hơn trước
        due.sort(key=lambda x: (x.priority, x.publish_at or now))

        if not dry_run and not self.paused:
            for j in due:
                need = self.cost("upload") + self.cost("thumbnail") + self.cost("playlist_insert") + 10
                row = self.db.job(j.key)
                if not (row and row["video_id"]) and self.quota_left() < need:
                    log.info("Quota hôm nay còn %d < %d, dừng; chạy tiếp sau khi reset quota", self.quota_left(), need)
                    summary["quota_stop"] = True
                    break
                try:
                    self.process(j)
                    summary["uploaded"] += 1
                except QuotaExceeded as e:
                    self.db.exhaust_quota(int(self.cfg["daily_quota_units"]))
                    self.set_status(j, (self.db.job(j.key) or {"status": S.CHUA_DANG})["status"] or S.CHUA_DANG,
                                    f"Dừng vì hết quota/giới hạn upload: {e.reason}")
                    summary["quota_stop"] = True
                    break
                except AuthError as e:
                    self.fail(j, str(e))
                    summary["errors"] += 1
                    break
                except FileNotFoundError as e:
                    # Video chưa có trên Drive (đang sản xuất): chờ, không tính là lỗi, lượt sau tự thử lại.
                    # Nếu tới sát giờ phát vẫn chưa có, bước kiểm tra giờ phát ở trên sẽ báo LOI.
                    msg = f"Chờ video: {e}; lượt sau tự thử lại"
                    if (self.db.job(j.key) or {"last_error": None})["last_error"] != msg[:500]:
                        log.warning("[%s] %s", j.key, msg)
                        self.set_status(j, S.CHUA_DANG, msg, last_error=msg[:500])
                    summary["waiting"] += 1
                except Exception as e:  # noqa: BLE001 - ghi lỗi từng tập, tiếp tục tập khác
                    log.exception("Lỗi khi xử lý %s", j.key)
                    self.fail(j, f"{e.__class__.__name__}: {e}")
                    summary["errors"] += 1
                finally:
                    self.sync_sheet(jobs)

        if not dry_run:
            self.sync_sheet(jobs)
            self.heartbeat(summary)
        self.last_jobs = jobs
        return summary

    def heartbeat(self, summary):
        """Ghi 'tool còn sống' vào sheet CAU_HINH để xem từ điện thoại."""
        rows = self.wb.config_rows
        cells = {}
        stamp = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M")
        if "vps_lan_chay_cuoi" in rows:
            state = "TẠM DỪNG" if self.paused else ("HẾT QUOTA HÔM NAY" if summary.get("quota_stop") else "ĐANG CHẠY")
            cells[a1("CAU_HINH", rows["vps_lan_chay_cuoi"], 2)] = f"{stamp} — {state}"
        if "vps_quota_hom_nay" in rows:
            cells[a1("CAU_HINH", rows["vps_quota_hom_nay"], 2)] = (
                f"{self.db.quota_used()} / {int(self.cfg['daily_quota_units'])}")
        try:
            self.book.write(cells)
        except (ApiError, OSError) as e:
            log.warning("Không ghi được trạng thái tool vào Sheet: %s", e)

    def _sync_manual_reset(self, j: Job):
        """Người dùng đặt yt_status=CHUA_DANG cho tập đang LOI → cho chạy lại."""
        row = self.db.job(j.key)
        if row and row["status"] == S.LOI and str(j.ep.get("yt_status", "")).upper() == S.CHUA_DANG:
            self.db.upsert(j.key, status=S.CHUA_DANG, attempts=0, last_error=None)

    # ------------------------------------------------------------------ 1 tập
    def process(self, j: Job):
        drive, yt = self.clients.get(j.account)
        self.db.upsert(j.key, sheet=j.sheet, episode_key=j.ep.get("episode_key"), tap_so=j.tap_so,
                       title_len=len(j.title),
                       publish_at=j.publish_at.isoformat() if j.publish_at else None)
        row = self.db.job(j.key)

        if not row["video_id"]:
            # nguồn video
            cut = j.cut_start is not None or j.cut_end is not None
            local = None
            if row["file_id"] and not cut:
                meta = {"id": row["file_id"], "name": row["file_name"], "size": row["file_size"]}
                meta["mimeType"] = "video/*"
            else:
                fid = row["file_id"] or (file_id_from_url(j.video_url) if j.video_url else None)
                if j.video_url and not fid:
                    raise ValueError(f"Không đọc được ID Drive từ video_url: {j.video_url}")
                meta = drive.meta(fid) if fid else drive.find(j.video_folder, j.video_pattern)
                secs = int((meta.get("videoMediaMetadata") or {}).get("durationMillis") or 0) / 1000
                if cut:
                    local = cutter.cut_path(j.key)
                    if not local.exists():
                        if row["upload_url"]:
                            # file tạm đã mất (VPS khởi động lại...): cắt lại và mở phiên upload mới
                            self.db.upsert(j.key, upload_url=None, bytes_done=0)
                        cutter.make_cut(drive.http, meta["id"], j.cut_start, j.cut_end, local,
                                        int(meta.get("size") or 0), secs)
                    meta = {"id": meta["id"], "mimeType": meta.get("mimeType"),
                            "name": f"{meta['name']} [{cutter.fmt(j.cut_start)}-"
                                    f"{cutter.fmt(j.cut_end) if j.cut_end else 'hết'}]",
                            "size": local.stat().st_size}
                    if row["file_size"] and int(row["file_size"]) != meta["size"]:
                        self.db.upsert(j.key, upload_url=None, bytes_done=0)
                elif secs > cutter.SAFE_MAX_SECONDS:
                    raise ValueError(f"Video dài {cutter.fmt(secs)}, YouTube sẽ xoá video dài hơn 12 tiếng. "
                                     "Hãy chia thành 2 phần bằng cột cut_start / cut_end.")
                self.db.upsert(j.key, file_id=meta["id"], file_name=meta["name"], file_size=int(meta["size"]))
                row = self.db.job(j.key)
            size = int(meta["size"])

            playlist_id = self._ensure_playlist(j, yt)
            prev = self.db.video_id_for(j.sheet, j.tap_so - 1)
            desc = j.description(f"https://www.youtube.com/playlist?list={playlist_id}" if playlist_id else "",
                                 f"https://youtu.be/{prev}" if prev else "")

            url = row["upload_url"]
            start = 0
            if url:
                try:
                    st = yt.query_offset(url, size)
                    if isinstance(st, dict):
                        self._uploaded(j, st)
                        url = None
                    else:
                        start = st
                        log.info("[%s] Tiếp tục upload từ %.1f%%", j.key, start * 100 / size)
                except SessionExpired:
                    log.info("[%s] Phiên upload cũ hết hạn, tạo phiên mới", j.key)
                    url = None
                    start = 0
            if not self.db.job(j.key)["video_id"]:
                if not url:
                    url = yt.start_upload(j.build_body(desc), size, meta.get("mimeType"), j.notify)
                    self.db.add_quota(self.cost("upload"))
                    self.db.upsert(j.key, upload_url=url, bytes_done=0)
                    self.set_status(j, S.DANG_UPLOAD, f"Bắt đầu upload {meta['name']} ({size / 1e9:.2f} GB)")
                last_pct = [-1]

                def progress(done):
                    pct = int(done * 100 / size)
                    if pct != last_pct[0]:
                        last_pct[0] = pct
                        self.db.upsert(j.key, bytes_done=done)
                        if pct % 5 == 0:
                            log.info("[%s] %d%%", j.key, pct)
                            self._show_progress(j, pct)

                reader = cutter.read_local(local) if local else (lambda a, b: drive.read_range(meta["id"], a, b))
                video = yt.upload_stream(url, size, reader, start, progress)
                self._uploaded(j, video)
            if local:
                local.unlink(missing_ok=True)

        row = self.db.job(j.key)
        vid = row["video_id"]
        self._try_thumbnail(j, drive, yt, row)
        # playlist
        pl_note = self._playlist_step(j, yt, row)

        final = S.DA_LEN_LICH if (j.publish_at and j.privacy_final == "public") else S.DA_DANG
        cur = self.db.job(j.key)
        note = cur["last_error"] if not cur["thumb_done"] else pl_note  # giữ ghi chú thiếu thumbnail/playlist
        self.set_status(j, final, "Đã lên lịch " + j.publish_at.isoformat() if final == S.DA_LEN_LICH
                        else f"Đã đăng ({j.privacy_final})",
                        upload_url=None, attempts=0, last_error=note,
                        published_at=now_iso() if final == S.DA_DANG else None)

    def _try_thumbnail(self, j: Job, drive: Drive, yt: YouTube, row) -> bool:
        """Đặt thumbnail nếu có. Thiếu ảnh trên Drive thì bỏ qua, lượt sau thử lại."""
        if row["thumb_done"] or not (j.thumb_url or (j.thumb_folder and j.thumb_pattern)):
            return False
        try:
            fid = file_id_from_url(j.thumb_url) if j.thumb_url else drive.find(j.thumb_folder, j.thumb_pattern)["id"]
        except FileNotFoundError:
            msg = f"Chưa thấy thumbnail '{j.thumb_pattern or j.thumb_url}' trên Drive; sẽ thử lại lượt sau"
            if row["last_error"] != msg:
                log.warning("[%s] %s", j.key, msg)
                self.db.upsert(j.key, last_error=msg)
            return False
        raw = drive.read_all(fid)
        if j.badge_text:
            try:
                redrawn = redraw_badge(raw, j.badge_text)
            except Exception as e:  # noqa: BLE001 - lỗi vẽ thì vẫn dùng ảnh gốc
                log.warning("[%s] Không vẽ lại được số tập trên thumbnail: %s", j.key, e)
                redrawn = None
            if redrawn:
                raw = redrawn
            else:
                log.warning("[%s] Không tìm thấy ô số tập trên thumbnail, dùng ảnh gốc", j.key)
        img, mime = prepare_thumbnail(raw)
        yt.set_thumbnail(row["video_id"], img, mime)
        self.db.add_quota(self.cost("thumbnail"))
        self.db.upsert(j.key, thumb_done=1, last_error=None)
        self.db.event(j.sheet, j.ep.get("episode_key"), "THUMBNAIL", row["status"], row["status"], 0,
                      "Đã đặt thumbnail", row["video_id"])
        return True

    def _uploaded(self, j: Job, video: dict):
        vid = video["id"]
        st = video.get("status", {})
        # Lưu đúng giờ YouTube đã nhận (phiên upload có thể tạo từ trước khi Sheet đổi giờ)
        actual = st.get("publishAt")
        fields = {"publish_at": _iso(actual)} if actual else {}
        self.db.upsert(j.key, video_id=vid, upload_url=None, **fields)
        if st.get("uploadStatus") in ("rejected", "failed"):
            raise ApiError(0, st.get("uploadStatus"),
                           st.get("rejectionReason") or st.get("failureReason") or "YouTube từ chối video")
        if j.publish_at and j.privacy_final == "public" and not st.get("publishAt"):
            log.warning("[%s] YouTube không ghi nhận publishAt. Nếu app chưa qua audit, video có thể bị khóa Private.", j.key)
        self.db.event(j.sheet, j.ep.get("episode_key"), "UPLOAD_XONG", S.DANG_UPLOAD, S.DANG_UPLOAD, 0,
                      f"video_id={vid}", vid, f"https://youtu.be/{vid}")

    def _ensure_playlist(self, j: Job, yt: YouTube):
        pid = j.playlist_id or self.db.series_playlist(j.sheet)
        if pid or not j.playlist_title:
            return pid
        pid = yt.create_playlist(j.playlist_title, j.playlist_privacy)
        self.db.add_quota(self.cost("playlist_create"))
        self.db.set_series_playlist(j.sheet, pid)
        j.playlist_id = pid
        log.info("Đã tạo playlist %s cho %s", pid, j.sheet)
        return pid

    def _playlist_step(self, j: Job, yt: YouTube, row):
        """Thêm video vào playlist. Lỗi playlist không làm hỏng tập (video đã upload xong):
        ghi chú lại và để bước kiểm tra tập đã lên lịch thử lại sau (tối đa 1 lần/giờ)."""
        if row["playlist_done"] or not row["video_id"]:
            return None
        self._pl_tried[j.key] = datetime.now(timezone.utc)
        try:
            playlist_id = self._ensure_playlist(j, yt)
            if not playlist_id:
                return None
            self._add_to_playlist(j, yt, playlist_id, row["video_id"])
        except QuotaExceeded:
            raise
        except ApiError as e:
            msg = f"Chưa thêm được vào playlist ({e.reason}): {e.message}"[:500]
            log.warning("[%s] %s; sẽ thử lại sau", j.key, msg)
            self.db.upsert(j.key, last_error=msg)
            return msg
        self.db.upsert(j.key, playlist_done=1, playlist_id=playlist_id)
        return None

    def _add_to_playlist(self, j: Job, yt: YouTube, pid: str, vid: str):
        existing = yt.playlist_video_ids(pid)
        self.db.add_quota(self.cost("list"))
        if vid in existing:
            return
        taps = self.db.tap_by_video(j.sheet)
        # YouTube trả danh sách chậm vài chục giây: video vừa chèn ở lượt trước có thể chưa hiện ra.
        # Ghép chúng vào đúng chỗ để tính vị trí, tránh đảo thứ tự khi chèn nhiều phần liên tiếp.
        recent = self._pl_recent.setdefault(pid, [])
        for rv in recent:
            if rv not in existing and rv in taps:
                k = next((i for i, o in enumerate(existing) if o in taps and taps[o] > taps[rv]), len(existing))
                existing.insert(k, rv)
        position = None
        for i, other in enumerate(existing):
            if other in taps and taps[other] > j.tap_so:
                position = i
                break
        try:
            yt.insert_playlist_item(pid, vid, position)
        except ApiError as e:
            if e.reason != "manualSortRequired" or position is None:
                raise
            # Playlist không để "Thủ công" → YouTube không cho chèn theo vị trí; thêm vào cuối
            log.warning("[%s] Playlist %s không sắp xếp thủ công, thêm Phần %s vào cuối danh sách. "
                        "Đổi playlist sang 'Thủ công' trong YouTube Studio để tool tự xếp đúng thứ tự.",
                        j.key, pid, j.tap_so)
            self.db.add_quota(self.cost("playlist_insert"))
            yt.insert_playlist_item(pid, vid, None)
        self.db.add_quota(self.cost("playlist_insert"))
        recent.append(vid)
        del recent[:-20]

    def _reschedule(self, j: Job, row, now) -> bool:
        """Sheet đổi yt_date/yt_time của tập đã lên lịch → cập nhật publishAt trên YouTube."""
        if not (j.publish_at and row["publish_at"] and row["video_id"]) or j.privacy_final != "public":
            return False
        old = datetime.fromisoformat(row["publish_at"])
        if abs((old - j.publish_at).total_seconds()) < 60:
            return False
        if old <= now:
            return False  # đã phát rồi, không đổi
        min_gap = timedelta(minutes=int(self.cfg["min_minutes_before_publish"]))
        if j.publish_at < now + min_gap:
            msg = f"Giờ mới {j.publish_at.isoformat()} đã qua hoặc quá gần; vẫn giữ giờ cũ {old.isoformat()}"
            if row["last_error"] != msg:
                self.db.upsert(j.key, last_error=msg)
            return False
        _, yt = self.clients.get(j.account)
        yt.update_status(row["video_id"], {"privacyStatus": "private",
                                           "publishAt": j.publish_at.strftime("%Y-%m-%dT%H:%M:%S.000Z")})
        self.db.add_quota(self.cost("thumbnail"))  # videos.update = 50 đơn vị
        self.db.upsert(j.key, publish_at=j.publish_at.isoformat())
        self.db.event(j.sheet, j.ep.get("episode_key"), "DOI_LICH", row["status"], row["status"], 0,
                      f"{old.isoformat()} → {j.publish_at.isoformat()}", row["video_id"])
        log.info("[%s] Đổi giờ phát %s → %s", j.key, old.isoformat(), j.publish_at.isoformat())
        return True

    def _verify(self, j: Job, row, now) -> bool:
        if not row["publish_at"]:
            return False
        pub = datetime.fromisoformat(row["publish_at"])
        if now < pub:
            return False
        _, yt = self.clients.get(j.account)
        v = yt.video_status(row["video_id"])
        self.db.add_quota(self.cost("list"))
        if v is None:
            self.fail(j, "Không tìm thấy video trên YouTube (đã bị xóa?)")
            return False
        st = v.get("status", {})
        if st.get("privacyStatus") == "public":
            self.set_status(j, S.DA_DANG, "Đã công khai đúng lịch", published_at=now_iso())
            return True
        if now > pub + timedelta(hours=1):
            self.fail(j, "Quá giờ phát 1 tiếng mà video vẫn chưa Public. Có thể app chưa qua audit nên bị khóa Private.")
        return False

    def _show_progress(self, j: Job, pct: int):
        col = getattr(j.series, "header", {}).get("yt_upload_progress")
        if not col:
            return
        try:
            self.book.write({a1(j.sheet, j.ep.row, col): f"{pct}%"})
        except Exception as e:  # noqa: BLE001 - chỉ là hiển thị, không làm hỏng upload
            log.debug("Không ghi được tiến độ: %s", e)

    # ------------------------------------------------------------------ Sheet
    def sync_sheet(self, jobs):
        updates = {}
        for j in jobs:
            row = self.db.job(j.key)
            vals = {}
            if row:
                vid = row["video_id"]
                vals = {
                    "yt_status": row["status"], "yt_video_id": vid,
                    "yt_post_url": f"https://youtu.be/{vid}" if vid else None,
                    "yt_actual_published_at": row["published_at"], "yt_error": row["last_error"],
                    "yt_source_file": row["file_name"],
                    "yt_upload_progress": (f"{row['bytes_done'] * 100 // row['file_size']}%"
                                           if row["file_size"] else None),
                    "yt_publish_at_utc": row["publish_at"], "yt_title_length": row["title_len"] or len(j.title),
                    "updated_at": row["updated_at"],
                }
            elif not j.eligible and str(j.ep.get("youtube_enable", "")).upper() == "DISABLE":
                if j.ep.get("yt_status") in (None, "", S.CHUA_DANG):
                    vals = {"yt_status": S.BO_QUA}
            else:
                vals = {"yt_title_length": len(j.title),
                        "yt_error": "; ".join(j.errors) if j.errors else None,
                        "yt_publish_at_utc": j.publish_at.isoformat() if j.publish_at else None}
            changed = {k: v for k, v in vals.items() if j.ep.data.get(k) != v}
            if changed:
                updates[(j.sheet, j.ep.row)] = changed
        events = self.db.unsynced_events()
        series = {r["sheet"]: r["playlist_id"] for r in self.db.unsynced_series()}
        if not (updates or events or series):
            return True
        try:
            self.book.write_back(updates, events, series)
        except (ApiError, OSError) as e:
            log.warning("Chưa ghi được trạng thái vào Google Sheet (%s); sẽ ghi ở lượt sau.", e)
            return False
        for (sheet, r), vals in updates.items():
            for j in jobs:
                if j.sheet == sheet and j.ep.row == r:
                    j.ep.data.update(vals)
        self.db.mark_events_synced([e["id"] for e in events])
        self.db.mark_series_synced(list(series))
        return True
