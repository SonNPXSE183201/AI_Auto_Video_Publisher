"""Đọc Google Sheet điều khiển và ghi trạng thái ngược lại (thay cho file Excel ở bản máy tính).

Cấu trúc sheet giống hệt file Excel cũ: TRUYEN_* (dòng 6 là tiêu đề cột), CAU_HINH_BO, CAU_HINH, TAI_KHOAN, NHAT_KY.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import quote

from .gclient import GoogleHttp

API = "https://sheets.googleapis.com/v4/spreadsheets"
SERIES_MARKERS = {"SERIES_SHEET_V2", "SERIES_SHEET_V3"}
HEADER_ROW, FIRST_ROW, LAST_ROW = 6, 7, 106
CB_HEADER_ROW, CB_FIRST_ROW = 4, 6
DATE_COLUMNS = {"yt_date", "start_date", "yt_recording_date", "tt_date"}
EPOCH = date(1899, 12, 30)  # ngày gốc của số ngày trong Google Sheets / Excel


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
    config_rows: dict = field(default_factory=dict)  # key CAU_HINH → số dòng


def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(sheet: str, row: int, col: int) -> str:
    return f"'{sheet}'!{col_letter(col)}{row}"


def _cell(grid, r, c):
    """r, c tính từ 1 như trong Sheet."""
    try:
        v = grid[r - 1][c - 1]
    except IndexError:
        return None
    return None if v == "" else v


def _header_map(grid, row):
    if len(grid) < row:
        return {}
    return {str(v).strip(): i + 1 for i, v in enumerate(grid[row - 1]) if str(v).strip()}


def _to_date(v):
    if isinstance(v, (int, float)) and v > 1000:
        return EPOCH + timedelta(days=int(v))
    return v


class SheetBook:
    def __init__(self, http: GoogleHttp, sheet_id: str):
        self.http, self.id = http, sheet_id

    @property
    def url(self):
        return f"https://docs.google.com/spreadsheets/d/{self.id}/edit"

    def titles(self) -> list:
        r = self.http.request("GET", f"{API}/{self.id}", params={"fields": "properties.title,sheets.properties.title"})
        return [s["properties"]["title"] for s in r.json()["sheets"]]

    def read(self, ranges: list) -> dict:
        r = self.http.request("GET", f"{API}/{self.id}/values:batchGet",
                              params={"ranges": ranges, "valueRenderOption": "UNFORMATTED_VALUE",
                                      "dateTimeRenderOption": "SERIAL_NUMBER", "majorDimension": "ROWS"})
        return {i: vr.get("values", []) for i, vr in enumerate(r.json().get("valueRanges", []))}

    def write(self, cells: dict) -> None:
        """cells: {"'Sheet'!A1": value}"""
        if not cells:
            return
        data = [{"range": rng, "values": [[("" if v is None else v)]]} for rng, v in cells.items()]
        for i in range(0, len(data), 500):
            self.http.request("POST", f"{API}/{self.id}/values:batchUpdate",
                              json={"valueInputOption": "RAW", "data": data[i:i + 500]})

    def append(self, sheet: str, rows: list) -> None:
        if rows:
            self.http.request("POST", f"{API}/{self.id}/values/{quote(f'{sheet}!A4:L')}:append",
                              params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                              json={"values": [["" if v is None else v for v in r] for r in rows]})

    # ------------------------------------------------------------------ load
    def load(self, prefix="TRUYEN_") -> Workbook:
        titles = self.titles()
        fixed = [t for t in ("CAU_HINH", "TAI_KHOAN", "CAU_HINH_BO") if t in titles]
        series_titles = [t for t in titles if t.startswith(prefix)]
        ranges = [f"'{t}'!A1:F200" for t in fixed if t != "CAU_HINH_BO"]
        ranges += [f"'{t}'!A1:CZ200" for t in fixed if t == "CAU_HINH_BO"]
        ranges += [f"'{t}'!A1:CZ{LAST_ROW}" for t in series_titles]
        grids = self.read(ranges)
        order = [t for t in fixed if t != "CAU_HINH_BO"] + [t for t in fixed if t == "CAU_HINH_BO"] + series_titles
        by_title = {t: grids.get(i, []) for i, t in enumerate(order)}

        config, config_rows = {}, {}
        for r, row in enumerate(by_title.get("CAU_HINH", []), start=1):
            if r >= 3 and row and str(row[0]).strip():
                config[str(row[0]).strip()] = row[1] if len(row) > 1 and row[1] != "" else None
                config_rows[str(row[0]).strip()] = r

        accounts = {}
        g = by_title.get("TAI_KHOAN", [])
        hm = _header_map(g, 4)
        for r in range(5, len(g) + 1):
            key = _cell(g, r, hm.get("account_key", 1))
            if key:
                accounts[str(key).strip()] = {h: _cell(g, r, c) for h, c in hm.items()}

        cfg_rows = {}
        g = by_title.get("CAU_HINH_BO", [])
        hm = _header_map(g, CB_HEADER_ROW)
        for r in range(CB_FIRST_ROW, len(g) + 1):
            sheet = _cell(g, r, hm.get("series_sheet", 1))
            if sheet:
                cfg_rows[str(sheet).strip()] = {h: (_to_date(_cell(g, r, c)) if h in DATE_COLUMNS else _cell(g, r, c))
                                                for h, c in hm.items()}

        series = []
        for t in series_titles:
            g = by_title[t]
            if _cell(g, 2, 2) not in SERIES_MARKERS:
                continue
            hm = _header_map(g, HEADER_ROW)
            s = Series(sheet=t, name=str(_cell(g, 2, 5) or t), cfg=cfg_rows.get(t, {}))
            for r in range(FIRST_ROW, min(len(g), LAST_ROW) + 1):
                data = {h: (_to_date(_cell(g, r, c)) if h in DATE_COLUMNS else _cell(g, r, c)) for h, c in hm.items()}
                if data.get("episode_key"):
                    s.episodes.append(Episode(t, r, data))
            s.header = hm
            series.append(s)
        wb = Workbook(series=series, config=config, accounts=accounts, config_rows=config_rows)
        self._headers = {s.sheet: s.header for s in series}
        self._cb_header = _header_map(by_title.get("CAU_HINH_BO", []), CB_HEADER_ROW)
        self._cb_rows = {k: r for r, k in ((r, _cell(by_title.get("CAU_HINH_BO", []), r, self._cb_header.get("series_sheet", 1)))
                                           for r in range(CB_FIRST_ROW, len(by_title.get("CAU_HINH_BO", [])) + 1)) if k}
        self._config_rows = config_rows
        return wb

    # ------------------------------------------------------------------ write
    def write_back(self, cell_updates: dict, events: list, series_updates: dict) -> None:
        cells = {}
        for (sheet, row), values in cell_updates.items():
            hm = self._headers.get(sheet, {})
            for col, val in values.items():
                if col in hm:
                    cells[a1(sheet, row, hm[col])] = val
        for sheet, pid in (series_updates or {}).items():
            if sheet in self._cb_rows and "playlist_id" in self._cb_header:
                cells[a1("CAU_HINH_BO", self._cb_rows[sheet], self._cb_header["playlist_id"])] = pid
        self.write(cells)
        self.append("NHAT_KY", [[e["id"], e["time"], e["sheet"], e["episode_key"], e["platform"], e["action"],
                                 e["old_status"], e["new_status"], e["attempt"], e["details"],
                                 e["post_id"], e["post_url"]] for e in events])

    def set_config(self, key: str, value, note: str = "") -> None:
        """Ghi một dòng key/value trong sheet CAU_HINH (thêm dòng mới nếu chưa có)."""
        row = getattr(self, "_config_rows", {}).get(key)
        if row:
            self.write({a1("CAU_HINH", row, 2): value})
        else:
            self.http.request("POST", f"{API}/{self.id}/values/{quote('CAU_HINH!A3:D')}:append",
                              params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                              json={"values": [[key, "" if value is None else value, "Tool VPS", note]]})
