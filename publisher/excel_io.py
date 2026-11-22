"""Đọc file Excel quản lý bộ truyện và ghi trạng thái ngược lại."""
from dataclasses import dataclass, field

import openpyxl

SERIES_MARKERS = {"SERIES_SHEET_V2", "SERIES_SHEET_V3"}
HEADER_ROW, FIRST_ROW, LAST_ROW = 6, 7, 106
CB_HEADER_ROW, CB_FIRST_ROW = 4, 6


@dataclass
class Episode:
    sheet: str
    row: int
    data: dict

    def get(self, key, default=None):
        v = self.data.get(key)
        if isinstance(v, str):
            v = v.strip()
            if v == "":
                return default
        return default if v is None else v


@dataclass
class Series:
    sheet: str
    name: str
    cfg: dict = field(default_factory=dict)
    episodes: list = field(default_factory=list)

    def c(self, key, default=None):
        v = self.cfg.get(key)
        if isinstance(v, str):
            v = v.strip()
            if v == "":
                return default
        return default if v is None else v


@dataclass
class Workbook:
    series: list
    config: dict
    accounts: dict


def _header_map(ws, row):
    return {str(c.value).strip(): c.column for c in ws[row] if c.value}


def load(path, prefix="TRUYEN_") -> Workbook:
    wb = openpyxl.load_workbook(path, data_only=False)
    config = {}
    if "CAU_HINH" in wb.sheetnames:
        for k, v, *_ in wb["CAU_HINH"].iter_rows(min_row=3, values_only=True):
            if k:
                config[str(k).strip()] = v
    prefix = str(config.get("sheet_prefix") or prefix)

    accounts = {}
    if "TAI_KHOAN" in wb.sheetnames:
        ws = wb["TAI_KHOAN"]
        hm = _header_map(ws, 4)
        for r in range(5, ws.max_row + 1):
            key = ws.cell(r, hm.get("account_key", 1)).value
            if key:
                accounts[str(key).strip()] = {h: ws.cell(r, c).value for h, c in hm.items()}

    cfg_rows = {}
    if "CAU_HINH_BO" in wb.sheetnames:
        ws = wb["CAU_HINH_BO"]
        hm = _header_map(ws, CB_HEADER_ROW)
        for r in range(CB_FIRST_ROW, ws.max_row + 1):
            sheet = ws.cell(r, hm["series_sheet"]).value
            if sheet:
                cfg_rows[str(sheet).strip()] = {h: ws.cell(r, c).value for h, c in hm.items()}

    series = []
    for ws in wb.worksheets:
        if not ws.title.startswith(prefix) or ws["B2"].value not in SERIES_MARKERS:
            continue
        hm = _header_map(ws, HEADER_ROW)
        s = Series(sheet=ws.title, name=str(ws["E2"].value or ws.title), cfg=cfg_rows.get(ws.title, {}))
        for r in range(FIRST_ROW, min(ws.max_row, LAST_ROW) + 1):
            data = {h: ws.cell(r, c).value for h, c in hm.items()}
            if data.get("episode_key"):
                s.episodes.append(Episode(ws.title, r, data))
        series.append(s)
    return Workbook(series=series, config=config, accounts=accounts)


def write_back(path, cell_updates: dict, events: list, series_updates: dict) -> None:
    """cell_updates: {(sheet, row): {column_name: value}}. Ném PermissionError nếu file đang bị khóa."""
    wb = openpyxl.load_workbook(path)
    for (sheet, row), values in cell_updates.items():
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        hm = _header_map(ws, HEADER_ROW)
        for col, val in values.items():
            if col in hm:
                ws.cell(row, hm[col]).value = val

    if series_updates and "CAU_HINH_BO" in wb.sheetnames:
        ws = wb["CAU_HINH_BO"]
        hm = _header_map(ws, CB_HEADER_ROW)
        for r in range(CB_FIRST_ROW, ws.max_row + 1):
            sheet = ws.cell(r, hm["series_sheet"]).value
            if sheet in series_updates:
                ws.cell(r, hm["playlist_id"]).value = series_updates[sheet]

    if events and "NHAT_KY" in wb.sheetnames:
        ws = wb["NHAT_KY"]
        r = 4
        while ws.cell(r, 1).value not in (None, ""):
            r += 1
        for e in events:
            for c, v in enumerate([e["id"], e["time"], e["sheet"], e["episode_key"], e["platform"], e["action"],
                                   e["old_status"], e["new_status"], e["attempt"], e["details"],
                                   e["post_id"], e["post_url"]], start=1):
                ws.cell(r, c).value = v
            r += 1
    wb.save(path)


def generate_episodes(path, sheet, count, account="YT_MAIN") -> int:
    """Tạo các dòng TAP-001..TAP-N còn thiếu (không ghi đè dòng đã có)."""
    wb = openpyxl.load_workbook(path)
    ws = wb[sheet]
    hm = _header_map(ws, HEADER_ROW)
    existing = {ws.cell(r, hm["episode_key"]).value for r in range(FIRST_ROW, LAST_ROW + 1)}
    free_rows = [r for r in range(FIRST_ROW, LAST_ROW + 1) if not ws.cell(r, hm["episode_key"]).value]
    added = 0
    for n in range(1, count + 1):
        key = f"TAP-{n:03d}"
        if key in existing:
            continue
        if not free_rows:
            raise ValueError("Sheet đã đầy 100 dòng")
        r = free_rows.pop(0)
        vals = {"episode_key": key, "tap_so": n, "source_type": "GOOGLE_DRIVE", "ai_auto": "DISABLE",
                "approved": "DISABLE", "youtube_enable": "ENABLE", "yt_account": account,
                "yt_status": "CHUA_DANG", "tiktok_enable": "DISABLE", "tt_status": "BO_QUA"}
        for k, v in vals.items():
            if k in hm:
                ws.cell(r, hm[k]).value = v
        added += 1
    wb.save(path)
    return added
