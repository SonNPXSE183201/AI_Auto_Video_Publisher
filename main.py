"""AI Auto Video Publisher — đăng video từ Google Drive lên YouTube theo file Excel.

Cách dùng:
  python main.py auth [YT_MAIN]        Đăng nhập Google cho tài khoản (lần đầu / khi token hết hạn)
  python main.py check                 Kiểm tra Excel: tiêu đề, lịch, lỗi — KHÔNG upload
  python main.py run --once            Chạy 1 lượt
  python main.py run                   Chạy liên tục (mặc định 10 phút/lượt)
  python main.py gen TRUYEN_A 20       Tạo sẵn dòng TAP-001..TAP-020 cho một bộ
"""
import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from publisher import settings


def setup_logging():
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger("publisher")
    root.setLevel(logging.INFO)
    fh = logging.FileHandler(settings.LOG_PATH, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)


def cmd_auth(args):
    from publisher.auth import login
    login(args.account)
    print(f"Đã lưu token cho {args.account} tại {settings.APP_DIR}")


def cmd_check(args):
    from publisher.db import DB
    from publisher.excel_io import load
    from publisher.planner import plan

    wb = load(args.excel)
    tz = ZoneInfo(str(wb.config.get("default_timezone") or "Asia/Ho_Chi_Minh"))
    db = DB()
    jobs = plan(wb)
    now = datetime.now(timezone.utc)
    if not jobs:
        print("Không có tập nào trong các sheet TRUYEN_*")
    for s in wb.series:
        print(f"\n=== {s.sheet} — {s.name} {'(có CAU_HINH_BO)' if s.cfg else '(CHƯA có dòng CAU_HINH_BO)'}")
        for j in [x for x in jobs if x.sheet == s.sheet]:
            row = db.job(j.key)
            st = row["status"] if row else "-"
            when = j.publish_at.astimezone(tz).strftime("%d/%m/%Y %H:%M") if j.publish_at else "chưa có lịch"
            flag = "OK " if j.eligible and not j.errors else ("ERR" if j.errors else "-- ")
            print(f"[{flag}] {j.ep.get('episode_key'):8} | {when:16} | db={st:11} | {len(j.title):3} ký tự | {j.title}")
            if j.reason_skip:
                print(f"        bỏ qua: {j.reason_skip}")
            for e in j.errors:
                print(f"        lỗi: {e}")
            if j.publish_at and j.publish_at < now and not (row and row["status"] in ("DA_LEN_LICH", "DA_DANG")):
                print("        lỗi: giờ phát đã qua — sửa yt_date/yt_time hoặc start_date")
            if args.files and j.eligible and not j.errors:
                _check_file(j)


def _check_file(j):
    from publisher.drive import file_id_from_url
    from publisher.runner import Clients
    try:
        drive, _ = Clients().get(j.account)
        fid = file_id_from_url(j.video_url) if j.video_url else None
        m = drive.meta(fid) if fid else drive.find(j.video_folder, j.video_pattern)
        print(f"        video: {m['name']} ({int(m['size']) / 1e9:.2f} GB)")
    except Exception as e:  # noqa: BLE001
        print(f"        video: LỖI {e}")


def acquire_single_instance_lock():
    """Chỉ cho 1 tiến trình run chạy, tránh 2 bản cùng upload một tập."""
    import msvcrt
    fh = open(settings.APP_DIR / "run.lock", "a+")
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("Tool đang chạy ở một cửa sổ khác. Đóng cửa sổ đó trước nếu muốn chạy lại.")
        sys.exit(1)
    return fh  # giữ file mở suốt thời gian chạy


def cmd_run(args):
    from publisher.runner import Runner
    _lock = acquire_single_instance_lock()  # noqa: F841
    runner = Runner(args.excel)
    log = logging.getLogger("publisher")
    log.info("Tool bắt đầu chạy (mỗi %d phút một lượt). Đóng cửa sổ này để dừng.", args.interval)
    while True:
        try:
            summary = runner.run_once()
            log.info("Xong lượt: %s | quota đã dùng hôm nay: %d", summary, runner.db.quota_used())
        except PermissionError:
            log.warning("Không đọc được file Excel (đang bị khóa). Thử lại lượt sau.")
        except Exception:  # noqa: BLE001
            log.exception("Lượt chạy lỗi")
        if args.once:
            break
        time.sleep(args.interval * 60)


def cmd_gen(args):
    from publisher.excel_io import generate_episodes
    n = generate_episodes(args.excel, args.sheet, args.count, args.account)
    print(f"Đã thêm {n} dòng vào {args.sheet}. Nhớ đổi approved=ENABLE cho các tập muốn đăng.")


def main():
    p = argparse.ArgumentParser(description="AI Auto Video Publisher")
    p.add_argument("--excel", default=str(settings.EXCEL_PATH))
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("auth")
    a.add_argument("account", nargs="?", default="YT_MAIN")
    a.set_defaults(func=cmd_auth)
    c = sub.add_parser("check")
    c.add_argument("--files", action="store_true", help="Kiểm tra luôn file video trên Drive (cần đã auth)")
    c.set_defaults(func=cmd_check)
    r = sub.add_parser("run")
    r.add_argument("--once", action="store_true")
    r.add_argument("--interval", type=int, default=10, help="Phút giữa các lượt")
    r.set_defaults(func=cmd_run)
    g = sub.add_parser("gen")
    g.add_argument("sheet")
    g.add_argument("count", type=int)
    g.add_argument("--account", default="YT_MAIN")
    g.set_defaults(func=cmd_gen)
    args = p.parse_args()
    if args.cmd == "run":
        setup_logging()
    args.func(args)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
