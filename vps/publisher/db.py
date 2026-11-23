"""SQLite: nguồn trạng thái chuẩn (chống đăng trùng, resume upload, quota, nhật ký chờ ghi Google Sheet)."""
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from . import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  job_key TEXT PRIMARY KEY, sheet TEXT, episode_key TEXT, tap_so INTEGER,
  status TEXT, video_id TEXT, upload_url TEXT, file_id TEXT, file_name TEXT, file_size INTEGER,
  bytes_done INTEGER DEFAULT 0, publish_at TEXT, attempts INTEGER DEFAULT 0, last_error TEXT,
  thumb_done INTEGER DEFAULT 0, playlist_done INTEGER DEFAULT 0, playlist_id TEXT,
  published_at TEXT, title_len INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS quota(day TEXT PRIMARY KEY, used INTEGER);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT, sheet TEXT, episode_key TEXT, platform TEXT,
  action TEXT, old_status TEXT, new_status TEXT, attempt INTEGER, details TEXT,
  post_id TEXT, post_url TEXT, synced INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS series_updates(sheet TEXT PRIMARY KEY, playlist_id TEXT, synced INTEGER DEFAULT 0);
"""


def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def quota_day() -> str:
    # Quota YouTube reset lúc 0h giờ Thái Bình Dương
    return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


class DB:
    def __init__(self, path=settings.DB_PATH):
        self.con = sqlite3.connect(str(path), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self.con.commit()

    # ---- jobs ----
    def job(self, key):
        return self.con.execute("SELECT * FROM jobs WHERE job_key=?", (key,)).fetchone()

    def jobs(self):
        return self.con.execute("SELECT * FROM jobs").fetchall()

    def upsert(self, key, **fields):
        fields["updated_at"] = now_iso()
        if self.job(key) is None:
            fields.setdefault("status", settings.CHUA_DANG)
            cols = ["job_key", *fields]
            self.con.execute(f"INSERT INTO jobs({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                             [key, *fields.values()])
        else:
            sets = ",".join(f"{k}=?" for k in fields)
            self.con.execute(f"UPDATE jobs SET {sets} WHERE job_key=?", [*fields.values(), key])
        self.con.commit()

    def video_id_for(self, sheet, tap_so):
        r = self.con.execute("SELECT video_id FROM jobs WHERE sheet=? AND tap_so=? AND video_id IS NOT NULL",
                             (sheet, tap_so)).fetchone()
        return r["video_id"] if r else None

    def tap_by_video(self, sheet):
        rows = self.con.execute("SELECT video_id, tap_so FROM jobs WHERE sheet=? AND video_id IS NOT NULL", (sheet,))
        return {r["video_id"]: r["tap_so"] for r in rows}

    # ---- quota ----
    def quota_used(self) -> int:
        r = self.con.execute("SELECT used FROM quota WHERE day=?", (quota_day(),)).fetchone()
        return r["used"] if r else 0

    def add_quota(self, units: int):
        self.con.execute("INSERT INTO quota(day, used) VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET used=used+?",
                         (quota_day(), units, units))
        self.con.commit()

    def exhaust_quota(self, limit: int):
        self.con.execute("INSERT INTO quota(day, used) VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET used=?",
                         (quota_day(), limit, limit))
        self.con.commit()

    # ---- events / series ----
    def event(self, sheet, episode_key, action, old, new, attempt=0, details="", post_id="", post_url=""):
        self.con.execute(
            "INSERT INTO events(time,sheet,episode_key,platform,action,old_status,new_status,attempt,details,post_id,post_url)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (now_iso(), sheet, episode_key, "YOUTUBE", action, old, new, attempt, details[:1000], post_id, post_url))
        self.con.commit()

    def unsynced_events(self):
        return self.con.execute("SELECT * FROM events WHERE synced=0 ORDER BY id").fetchall()

    def mark_events_synced(self, ids):
        self.con.executemany("UPDATE events SET synced=1 WHERE id=?", [(i,) for i in ids])
        self.con.commit()

    def set_series_playlist(self, sheet, playlist_id):
        self.con.execute("INSERT INTO series_updates(sheet, playlist_id, synced) VALUES(?,?,0) "
                         "ON CONFLICT(sheet) DO UPDATE SET playlist_id=?, synced=0", (sheet, playlist_id, playlist_id))
        self.con.commit()

    def series_playlist(self, sheet):
        r = self.con.execute("SELECT playlist_id FROM series_updates WHERE sheet=?", (sheet,)).fetchone()
        return r["playlist_id"] if r else None

    def unsynced_series(self):
        return self.con.execute("SELECT * FROM series_updates WHERE synced=0").fetchall()

    def mark_series_synced(self, sheets):
        self.con.executemany("UPDATE series_updates SET synced=1 WHERE sheet=?", [(s,) for s in sheets])
        self.con.commit()
