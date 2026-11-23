"""AI Auto Video Publisher — bản chạy trên VPS.

Thường bạn KHÔNG cần gõ lệnh này: trên VPS chỉ cần gõ  ap  để mở bảng điều khiển.
  python app.py menu      Bảng điều khiển (mặc định)
  python app.py setup     Cài đặt lần đầu: đăng nhập Google, tạo Google Sheet, nhập dữ liệu cũ
  python app.py run       Chạy liên tục (dịch vụ systemd gọi lệnh này)
  python app.py check     Kiểm tra lịch trong Sheet, không upload
"""
import argparse
import json
import logging
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

from publisher import settings as S

SERVICE = "story-publisher"
TZ_VN = ZoneInfo("Asia/Ho_Chi_Minh")
CONFIG_KEYS = [
    ("tam_dung", "NO", "Đổi thành YES để tạm dừng upload tập mới (tool vẫn chạy, tập đã lên lịch vẫn phát). Đổi lại NO để chạy tiếp."),
    ("vps_lan_chay_cuoi", "", "Tool VPS tự ghi: lần chạy gần nhất và trạng thái. Quá 30 phút không đổi = tool có vấn đề."),
    ("vps_quota_hom_nay", "", "Tool VPS tự ghi: quota YouTube đã dùng hôm nay / tổng (reset ~14–15h giờ VN)."),
]

# ------------------------------------------------------------------ giao diện chữ
B, G, Y, R, C, X = "\033[1m", "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[0m"


def title(text):
    print(f"\n{B}{C}{'═' * 64}\n  {text}\n{'═' * 64}{X}")


def ok(text):
    print(f"  {G}✔{X} {text}")


def warn(text):
    print(f"  {Y}!{X} {text}")


def err(text):
    print(f"  {R}✘{X} {text}")


def ask(text, default=""):
    try:
        v = input(f"  {B}{text}{X} ").strip()
    except EOFError:
        return default
    return v or default


def yes_no(text, default=True):
    v = ask(f"{text} [{'C/k' if default else 'c/K'}]:", "c" if default else "k").lower()
    return v.startswith(("c", "y"))


def pause():
    ask("Nhấn Enter để quay lại menu...")


def sh(*cmd, sudo=False):
    if sudo and shutil.which("sudo") and not _is_root():
        cmd = ("sudo", *cmd)
    return subprocess.run(cmd, capture_output=True, text=True)


def _is_root():
    import os
    return os.geteuid() == 0


def service_state():
    r = sh("systemctl", "is-active", SERVICE)
    return r.stdout.strip() or "unknown"


# ------------------------------------------------------------------ Google
def project_id():
    try:
        d = json.loads(S.find_client_secret().read_text(encoding="utf-8"))
        return (d.get("installed") or d.get("web") or {}).get("project_id", "")
    except (FileNotFoundError, json.JSONDecodeError):
        return ""


def explain_api_error(e):
    from publisher.gclient import ApiError
    if isinstance(e, ApiError) and e.status == 403 and ("SERVICE_DISABLED" in e.message or "has not been used" in e.message
                                                         or e.reason in ("accessNotConfigured", "SERVICE_DISABLED")):
        api = "sheets.googleapis.com" if "sheets" in e.message.lower() else "drive.googleapis.com"
        err("API Google chưa được bật cho project.")
        print(f"    Mở link này trên máy tính, bấm nút BẬT (Enable), đợi 1 phút rồi chạy lại:\n"
              f"    https://console.cloud.google.com/apis/library/{api}?project={project_id()}")
        return True
    if isinstance(e, ApiError) and e.status == 403 and "insufficient" in e.message.lower():
        err("Lần đăng nhập trước thiếu quyền Google Sheet. Hãy chọn 'Đăng nhập Google lại' trong menu.")
        return True
    return False


def has_token():
    return (S.APP_DIR / "token_YT_MAIN.json").exists()


def token_has_all_scopes():
    try:
        d = json.loads((S.APP_DIR / "token_YT_MAIN.json").read_text(encoding="utf-8"))
        return set(S.SCOPES) <= set(d.get("scopes") or [])
    except (FileNotFoundError, json.JSONDecodeError):
        return False


def do_login():
    from publisher.auth import login
    title("ĐĂNG NHẬP GOOGLE (tài khoản quản lý kênh YouTube)")
    login("YT_MAIN")
    ok("Đã đăng nhập. Tool sẽ tự gia hạn, không cần đăng nhập lại (trừ khi bạn thu hồi quyền).")


def http():
    from publisher.gclient import GoogleHttp
    return GoogleHttp("YT_MAIN")


def sheet_id_from(text):
    import re
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", text)
    return m.group(1) if m else (text if re.fullmatch(r"[A-Za-z0-9_-]{30,}", text) else None)


def ensure_config_keys(book):
    wb = book.load()
    for key, default, note in CONFIG_KEYS:
        if key not in wb.config_rows:
            book.set_config(key, default, note)
    return book.load()


# ------------------------------------------------------------------ CÀI ĐẶT LẦN ĐẦU
def cmd_setup(_args=None):
    title("CÀI ĐẶT LẦN ĐẦU — làm lần lượt 5 bước")

    # 1. client_secret
    print(f"\n{B}Bước 1/5. File chìa khóa của ứng dụng Google (client_secret.json){X}")
    src = S.IMPORT_DIR / "client_secret.json"
    dst = S.APP_DIR / "client_secret.json"
    if src.exists():
        shutil.copy(src, dst)
        dst.chmod(0o600)
    try:
        S.find_client_secret()
        ok("Đã có.")
    except FileNotFoundError as e:
        err(str(e))
        return

    # 2. Đăng nhập
    print(f"\n{B}Bước 2/5. Đăng nhập Google{X}")
    if has_token() and token_has_all_scopes():
        ok("Đã đăng nhập từ trước.")
    else:
        do_login()

    # 3. Google Sheet
    print(f"\n{B}Bước 3/5. Google Sheet điều khiển (thay cho file Excel){X}")
    from publisher.gclient import ApiError
    from publisher.sheet_io import SheetBook
    cfg = S.load_config()
    if cfg.get("sheet_id") and not yes_no(f"Đang dùng Sheet {cfg['sheet_id'][:12]}…  Giữ nguyên?", True):
        cfg.pop("sheet_id")
    if not cfg.get("sheet_id"):
        print("  Cần một Google Sheet chuyển từ file Excel của bạn (làm 1 lần):")
        print("    1. Mở drive.google.com → Mới → Tải tệp lên → chọn file Excel AI_Auto_Video_Publisher_Theo_Bo_Truyen.xlsx")
        print("    2. Mở file vừa tải lên → menu Tệp → Lưu dưới dạng Google Trang tính")
        print("    3. Copy link của Google Sheet mới (thanh địa chỉ) rồi dán vào đây")
        sid = None
        while not sid:
            sid = sheet_id_from(ask("Dán link Google Sheet (docs.google.com/spreadsheets/d/...):"))
        S.save_config(sheet_id=sid)
    book = SheetBook(http(), S.load_config()["sheet_id"])
    try:
        wb = ensure_config_keys(book)
    except ApiError as e:
        if not explain_api_error(e):
            err(f"Không đọc được Sheet: {e}")
        return
    ok(f"Sheet: {book.url}")
    for s in wb.series:
        ok(f"{s.sheet}: {len(s.episodes)} tập")

    # 4. Database cũ
    print(f"\n{B}Bước 4/5. Lịch sử upload từ máy tính (để không đăng trùng, upload dở thì làm tiếp){X}")
    old = S.IMPORT_DIR / "publisher.db"
    if old.exists():
        n_new = _count_jobs(S.DB_PATH)
        if n_new == 0 or yes_no(f"Trên VPS đã có {n_new} tập trong lịch sử. Ghi đè bằng dữ liệu từ máy tính?", False):
            sh("systemctl", "stop", SERVICE, sudo=True)  # không thay database khi tool đang ghi
            if S.DB_PATH.exists():
                S.DB_PATH.rename(S.DB_PATH.with_suffix(f".db.truoc_{datetime.now():%Y%m%d_%H%M}"))
            shutil.copy(old, S.DB_PATH)
            old.rename(old.with_suffix(".db.da_nhap"))
            ok(f"Đã nhập {_count_jobs(S.DB_PATH)} tập từ máy tính.")
    else:
        ok("Không có dữ liệu cũ cần nhập." if S.DB_PATH.exists() else "Bắt đầu mới.")

    # 5. Bật tool
    print(f"\n{B}Bước 5/5. Bật tool chạy nền 24/7{X}")
    r = sh("systemctl", "enable", "--now", SERVICE, sudo=True)
    sh("systemctl", "restart", SERVICE, sudo=True)
    time.sleep(3)
    if service_state() == "active":
        ok("Tool đang chạy. Tắt máy tính thoải mái — VPS tự làm việc.")
    else:
        err(f"Chưa bật được tool: {r.stderr.strip()}")
    print(f"\n  Từ giờ bạn chỉ cần sửa lịch trong Google Sheet:\n  {C}{book.url}{X}\n")


def _count_jobs(path):
    if not path.exists():
        return 0
    try:
        con = sqlite3.connect(str(path))
        return con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    except sqlite3.Error:
        return 0


# ------------------------------------------------------------------ CHẠY NỀN
def setup_logging():
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger("publisher")
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(S.LOG_PATH, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh_ = logging.StreamHandler(sys.stdout)
    sh_.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh_)


def cmd_run(args):
    import fcntl
    lock = open(S.APP_DIR / "run.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("Tool đang chạy ở nơi khác (dịch vụ nền). Không chạy bản thứ hai.")
        sys.exit(1)
    setup_logging()
    log = logging.getLogger("publisher")
    from publisher.runner import Runner
    while True:
        sid = S.load_config().get("sheet_id")
        if not sid:
            log.error("Chưa cài đặt Google Sheet. Gõ: ap → chọn 'Cài đặt lần đầu'.")
        else:
            try:
                runner = getattr(cmd_run, "runner", None) or Runner(sid)
                cmd_run.runner = runner
                summary = runner.run_once()
                log.info("Xong lượt: %s | quota đã dùng hôm nay: %d", summary, runner.db.quota_used())
            except Exception:  # noqa: BLE001
                log.exception("Lượt chạy lỗi")
                cmd_run.runner = None
        if args.once:
            break
        time.sleep(args.interval * 60)


# ------------------------------------------------------------------ BẢNG ĐIỀU KHIỂN
def show_status():
    title("TÌNH TRẠNG TOOL")
    st = service_state()
    label = {"active": f"{G}ĐANG CHẠY{X}", "inactive": f"{Y}ĐANG TẮT{X}", "failed": f"{R}BỊ LỖI{X}"}.get(st, st)
    print(f"  Tool nền:       {label}")
    cfg = S.load_config()
    if cfg.get("sheet_id"):
        print(f"  Google Sheet:   https://docs.google.com/spreadsheets/d/{cfg['sheet_id']}/edit")
    if not S.DB_PATH.exists():
        warn("Chưa có dữ liệu. Hãy chạy 'Cài đặt lần đầu'.")
        return
    from publisher.db import DB
    db = DB()
    print(f"  Quota hôm nay:  {db.quota_used()} / 10000 (đủ ~5 tập/ngày, reset lúc ~14–15h giờ VN)")
    last = _last_log_line("Xong lượt")
    if last:
        print(f"  Lượt gần nhất:  {last[:19]}")
    rows = db.jobs()
    up = [r for r in rows if r["status"] == "DANG_UPLOAD"]
    print(f"\n  {B}Đang upload:{X}")
    if not up:
        print("    (không có)")
    for r in up:
        pct = r["bytes_done"] * 100 // r["file_size"] if r["file_size"] else 0
        bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
        print(f"    {r['sheet']} {r['episode_key']}  {bar} {pct}%")
    soon = sorted([r for r in rows if r["status"] == "DA_LEN_LICH" and r["publish_at"]], key=lambda r: r["publish_at"])
    print(f"\n  {B}Sắp phát (đã upload xong, chờ đến giờ):{X}")
    if not soon:
        print("    (không có)")
    for r in soon[:6]:
        t = datetime.fromisoformat(r["publish_at"]).astimezone(TZ_VN).strftime("%d/%m %H:%M")
        print(f"    {t}  {r['sheet']} {r['episode_key']}  https://youtu.be/{r['video_id']}")
    if len(soon) > 6:
        print(f"    … và {len(soon) - 6} tập nữa")
    errs = [r for r in rows if r["status"] == "LOI"]
    if errs:
        print(f"\n  {B}{R}Tập bị lỗi ({len(errs)}):{X}")
        for r in errs[:8]:
            print(f"    {r['sheet']} {r['episode_key']}: {(r['last_error'] or '')[:110]}")
        print("    → Sửa trong Sheet rồi đặt yt_status = CHUA_DANG để tool thử lại.")
    done = sum(1 for r in rows if r["status"] == "DA_DANG")
    print(f"\n  Tổng: {done} tập đã phát, {len(soon)} chờ phát, {len(up)} đang upload, {len(errs)} lỗi.")


def _last_log_line(contains):
    try:
        for line in reversed(S.LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]):
            if contains in line:
                return line
    except FileNotFoundError:
        pass
    return None


def show_log():
    title("NHẬT KÝ 40 DÒNG GẦN NHẤT")
    try:
        lines = S.LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except FileNotFoundError:
        lines = ["(chưa có nhật ký)"]
    for line in lines:
        color = R if " ERROR " in line else (Y if " WARNING " in line else "")
        print(f"  {color}{line}{X}")


def cmd_check(_args=None):
    title("KIỂM TRA LỊCH TRONG GOOGLE SHEET (không upload)")
    from publisher.db import DB
    from publisher.gclient import ApiError
    from publisher.planner import plan
    from publisher.sheet_io import SheetBook
    sid = S.load_config().get("sheet_id")
    if not sid:
        err("Chưa cài đặt Google Sheet.")
        return
    try:
        wb = SheetBook(http(), sid).load()
    except ApiError as e:
        if not explain_api_error(e):
            err(str(e))
        return
    db, now, n_err = DB(), datetime.now(timezone.utc), 0
    all_jobs = plan(wb)
    for s in wb.series:
        jobs = [j for j in all_jobs if j.sheet == s.sheet]
        on = [j for j in jobs if j.eligible]
        print(f"\n  {B}{s.sheet}{X} — {len(jobs)} tập, {len(on)} tập đã duyệt (approved = ENABLE)")
        for j in jobs:
            row = db.job(j.key)
            st = row["status"] if row else "CHUA_DANG"
            problems = list(j.errors)
            if j.eligible and j.publish_at and j.publish_at < now and st not in ("DA_LEN_LICH", "DA_DANG"):
                problems.append("giờ phát đã qua — sửa yt_date / yt_time")
            if not problems:
                continue
            n_err += 1
            print(f"    {R}✘{X} {j.ep.get('episode_key')}: {'; '.join(problems)}")
    print()
    ok("Không có lỗi nào.") if n_err == 0 else warn(f"{n_err} tập cần sửa (xem ở trên).")


def toggle_service(start: bool):
    r = sh("systemctl", "start" if start else "stop", SERVICE, sudo=True)
    time.sleep(2)
    if r.returncode == 0:
        ok("Đã bật tool." if start else "Đã tắt tool. Upload đang dở sẽ làm tiếp khi bật lại.")
    else:
        err(r.stderr.strip())


def cmd_menu(_args=None):
    while True:
        st = service_state()
        dot = f"{G}● đang chạy{X}" if st == "active" else f"{R}● đang tắt{X}"
        title(f"AI AUTO VIDEO PUBLISHER — BẢNG ĐIỀU KHIỂN   {dot}")
        items = [
            ("1", "Xem tình trạng (đang upload gì, sắp phát gì, lỗi gì)", show_status),
            ("2", "Xem nhật ký hoạt động", show_log),
            ("3", "Kiểm tra lịch trong Google Sheet có lỗi không", cmd_check),
            ("4", "Bật tool" if st != "active" else "Tắt tool", lambda: toggle_service(st != "active")),
            ("5", "Khởi động lại tool (sau khi sửa Sheet không cần làm việc này)",
             lambda: (sh("systemctl", "restart", SERVICE, sudo=True), ok("Đã khởi động lại."))),
            ("6", "Đăng nhập Google lại", lambda: (do_login(), sh("systemctl", "restart", SERVICE, sudo=True))),
            ("7", "Cài đặt lần đầu / đổi Google Sheet", cmd_setup),
            ("0", "Thoát (tool vẫn chạy nền)", None),
        ]
        for k, label, _ in items:
            print(f"   {B}{k}{X}. {label}")
        choice = ask("\nChọn số rồi nhấn Enter:")
        if choice == "0" or choice == "":
            print("  Tạm biệt! Tool vẫn tiếp tục chạy trên VPS.\n")
            return
        for k, _, fn in items:
            if k == choice and fn:
                try:
                    fn()
                except KeyboardInterrupt:
                    print()
                except Exception as e:  # noqa: BLE001
                    if not explain_api_error(e):
                        err(f"{e.__class__.__name__}: {e}")
                pause()
                break
        else:
            warn("Không có lựa chọn này.")


def main():
    p = argparse.ArgumentParser(description="AI Auto Video Publisher (VPS)")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("menu").set_defaults(func=cmd_menu)
    sub.add_parser("setup").set_defaults(func=cmd_setup)
    sub.add_parser("check").set_defaults(func=cmd_check)
    sub.add_parser("login").set_defaults(func=lambda a: do_login())
    r = sub.add_parser("run")
    r.add_argument("--once", action="store_true")
    r.add_argument("--interval", type=int, default=10, help="Phút giữa các lượt")
    r.set_defaults(func=cmd_run)
    args = p.parse_args()
    try:
        (getattr(args, "func", None) or cmd_menu)(args)
    except KeyboardInterrupt:
        print("\n  Đã thoát.")


if __name__ == "__main__":
    main()
