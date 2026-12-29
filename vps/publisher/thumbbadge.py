"""Vẽ lại ô số tập ("PHẦN 08") màu đỏ trên thumbnail khi số phần trên YouTube khác số in trên ảnh.

Tìm ô đỏ lớn nhất trên ảnh, xoá chữ cũ bằng màu đỏ của chính ô (giữ độ chuyển màu theo chiều dọc),
rồi viết chữ mới cùng vị trí, cùng chiều cao. Không chắc chắn tìm đúng ô thì trả về None để giữ ảnh gốc.
"""
import io
import logging
from collections import deque

from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger("publisher")

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-BlackItalic.ttf",
    "/usr/share/fonts/truetype/roboto/unhinted/RobotoCondensed-BoldItalic.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-BoldOblique.ttf",
]
CELL = 8  # kích thước ô lưới khi tìm vùng đỏ


def _is_red(p):
    r, g, b = p[:3]
    return r > 150 and g < 90 and b < 90 and r - max(g, b) > 90


def _is_white(p):
    r, g, b = p[:3]
    return r > 200 and g > 200 and b > 200


def _font(size):
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    raise OSError("Không tìm thấy font để vẽ số tập (cài gói fonts-roboto)")


def _find_badge(img):
    """Trả về bbox (x0, y0, x1, y1) của ô đỏ lớn nhất, hoặc None."""
    w, h = img.size
    px = img.load()
    gw, gh = w // CELL, h // CELL
    grid = [[False] * gw for _ in range(gh)]
    for gy in range(gh):
        for gx in range(gw):
            hits = 0
            for dy in (1, 4, 7):
                for dx in (1, 4, 7):
                    if _is_red(px[gx * CELL + dx, gy * CELL + dy]):
                        hits += 1
            grid[gy][gx] = hits >= 5
    seen = [[False] * gw for _ in range(gh)]
    best = None
    for sy in range(gh):
        for sx in range(gw):
            if not grid[sy][sx] or seen[sy][sx]:
                continue
            q = deque([(sx, sy)])
            seen[sy][sx] = True
            cells, x0, y0, x1, y1 = 0, sx, sy, sx, sy
            while q:
                x, y = q.popleft()
                cells += 1
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < gw and 0 <= ny < gh and grid[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        q.append((nx, ny))
            if best is None or cells > best[0]:
                best = (cells, x0, y0, x1, y1)
    if not best:
        return None
    cells, x0, y0, x1, y1 = best
    bx0, by0, bx1, by1 = x0 * CELL, y0 * CELL, (x1 + 1) * CELL, (y1 + 1) * CELL
    bw, bh = bx1 - bx0, by1 - by0
    # Kiểm tra hình dạng: ô ngang, cỡ vừa phải, phần lớn là đỏ
    if not (0.08 * w <= bw <= 0.4 * w and 0.04 * h <= bh <= 0.2 * h and 1.8 <= bw / bh <= 5.5):
        return None
    if cells / ((x1 - x0 + 1) * (y1 - y0 + 1)) < 0.45:
        return None
    # Nới bbox ra theo pixel đỏ thật ở mép
    pad = CELL
    return max(0, bx0 - pad), max(0, by0 - pad), min(w, bx1 + pad), min(h, by1 + pad)


def redraw_badge(raw: bytes, text: str):
    """Trả về bytes PNG đã thay chữ trong ô đỏ, hoặc None nếu không tìm thấy ô một cách chắc chắn."""
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    box = _find_badge(img)
    if not box:
        return None
    x0, y0, x1, y1 = box
    px = img.load()

    # Phạm vi ngang của ô ở từng dòng + màu đỏ trung bình của dòng
    rows = {}
    for y in range(y0, y1):
        reds = [x for x in range(x0, x1) if _is_red(px[x, y])]
        if len(reds) < 10:
            continue
        cols = [px[x, y] for x in reds]
        color = tuple(sum(c[i] for c in cols) // len(cols) for i in range(3))
        rows[y] = (reds[0], reds[-1], color)
    if len(rows) < (y1 - y0) * 0.5:
        return None
    top, bottom = min(rows), max(rows)
    height = bottom - top
    inset = max(4, int(height * 0.18))

    # Đo chữ cũ (pixel trắng trong lòng ô)
    wx0 = wy0 = 10 ** 9
    wx1 = wy1 = -1
    for y, (l, r, _c) in rows.items():
        for x in range(l + inset, r - inset):
            if _is_white(px[x, y]):
                wx0, wy0, wx1, wy1 = min(wx0, x), min(wy0, y), max(wx1, x), max(wy1, y)
    if wx1 < 0:
        return None
    old_h = wy1 - wy0
    cx, cy = (wx0 + wx1) / 2, (wy0 + wy1) / 2

    # Xoá chữ cũ: mọi pixel không đỏ trong lòng ô → màu đỏ của dòng đó
    for y, (l, r, color) in rows.items():
        if y < top + inset * 0.5 or y > bottom - inset * 0.5:
            continue
        for x in range(l + inset, r - inset + 1):
            if not _is_red(px[x, y]):
                px[x, y] = color

    # Viết chữ mới lên lớp riêng rồi kéo giãn cho cao bằng chữ cũ (giống kiểu chữ cao, hẹp của thumbnail)
    mid = [(l, r) for y, (l, r, _c) in rows.items() if abs(y - cy) < height * 0.2] or \
          [(l, r) for (l, r, _c) in rows.values()]
    inner_w = min(r for _l, r in mid) - max(l for l, _r in mid) - 2 * inset
    size = max(20, int(old_h))
    font = _font(size)
    stroke = max(2, int(size * 0.06))
    shadow = max(2, int(size * 0.05))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    bx = probe.textbbox((0, 0), text, font=font, stroke_width=stroke)
    lw, lh = bx[2] - bx[0] + shadow + 4, bx[3] - bx[1] + shadow + 4
    layer = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    o = (2 - bx[0], 2 - bx[1])
    ld.text((o[0] + shadow, o[1] + shadow), text, font=font, fill=(70, 0, 0, 220),
            stroke_width=stroke, stroke_fill=(70, 0, 0, 220))
    ld.text(o, text, font=font, fill=(255, 255, 255, 255), stroke_width=stroke, stroke_fill=(20, 20, 20, 255))
    target_h = int(old_h * 1.08)
    target_w = int(lw * 0.80 * target_h / lh)
    if target_w > inner_w:
        scale = inner_w / target_w
        target_w, target_h = int(target_w * scale), int(target_h * scale)
    layer = layer.resize((max(1, target_w), max(1, target_h)), Image.LANCZOS)
    img.paste(layer, (int(cx - target_w / 2), int(cy - target_h / 2)), layer)

    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
