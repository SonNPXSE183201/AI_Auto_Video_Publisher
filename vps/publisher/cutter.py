"""Cắt một đoạn của video trên Google Drive ra file tạm trên VPS để upload (ffmpeg, giữ nguyên chất lượng).

Dùng khi 1 file trên Drive dài hơn giới hạn 12 tiếng của YouTube: Sheet ghi cut_start / cut_end cho từng phần.
File tạm nằm ở ~/.story-publisher/cut và bị xoá ngay khi YouTube nhận xong.
"""
import json
import logging
import os
import re
import shutil
import subprocess

from . import settings

log = logging.getLogger("publisher")
CUT_DIR = settings.APP_DIR / "cut"
YOUTUBE_MAX_SECONDS = 12 * 3600          # YouTube xoá video dài hơn 12 tiếng
SAFE_MAX_SECONDS = YOUTUBE_MAX_SECONDS - 5 * 60


def parse_seconds(v):
    """'5:30:12' / '330:12' / 19812 / '19812.5' → giây (float). Trống → None."""
    if v is None or str(v).strip() == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    if not 2 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise ValueError(f"Mốc cắt không hợp lệ: {v} (dùng giây hoặc h:mm:ss)")
    sec = 0.0
    for p in parts:
        sec = sec * 60 + float(p)
    return sec


def fmt(sec) -> str:
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec % 3600 // 60:02}:{sec % 60:02}"


def cut_path(job_key: str):
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", job_key)
    return CUT_DIR / f"{safe}.mp4"


def probe_duration(path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=120, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def make_cut(http, file_id: str, start: float, end, dest, source_size: int = 0, source_seconds: float = 0):
    """Tạo dest = đoạn [start, end) của file Drive. end=None nghĩa là tới hết file."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("VPS chưa cài ffmpeg (sudo apt-get install ffmpeg)")
    CUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in CUT_DIR.glob("*.part.mp4"):
        old.unlink(missing_ok=True)
    # Ước lượng dung lượng cần + 2 GB dự phòng
    if source_size and source_seconds:
        span = (end or source_seconds) - (start or 0)
        need = int(source_size * span / source_seconds) + 2 * 1024 ** 3
        free = shutil.disk_usage(CUT_DIR).free
        if free < need:
            raise RuntimeError(f"Ổ đĩa VPS còn {free / 1e9:.1f} GB, cần ~{need / 1e9:.1f} GB để cắt video")
    tmp = dest.with_suffix(".part.mp4")
    url = f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media&supportsAllDrives=true"
    auth = http.auth_headers()["Authorization"]
    cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-y",
           "-headers", f"Authorization: {auth}\r\n",
           "-reconnect", "1", "-reconnect_on_network_error", "1", "-reconnect_delay_max", "30"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", url]
    if end:
        cmd += ["-t", f"{end - (start or 0):.3f}"]
    cmd += ["-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-avoid_negative_ts", "make_zero", str(tmp)]
    log.info("Đang cắt video %s → %s (%s - %s)", file_id, dest.name, fmt(start), fmt(end) if end else "hết")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=4 * 3600)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg cắt video lỗi: {(r.stderr or '').strip()[-400:]}")
    dur = probe_duration(tmp)
    if dur > SAFE_MAX_SECONDS:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Đoạn cắt dài {fmt(dur)} > 11:55:00; YouTube sẽ xoá video dài hơn 12 tiếng")
    os.replace(tmp, dest)
    log.info("Cắt xong %s: %s, %.2f GB", dest.name, fmt(dur), dest.stat().st_size / 1e9)
    return dest


def read_local(path):
    def read_range(a, b):
        with open(path, "rb") as f:
            f.seek(a)
            return f.read(b - a + 1)
    return read_range
