"""Local fleet cards: flat nautical graphics, official ship renders, and safe files."""

import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .constants import DISPLAY_NAME, NATION_LABELS, TYPE_LABELS, VERSION

WIDTH = 1080
PAPER = "#eef3ef"
INK = "#173e48"
MUTED = "#678181"
LINE = "#dce6e1"
TEAL = "#247f80"
GOLD = "#eac79b"
BUNDLED_FONT = (
    Path(__file__).resolve().parents[1] / "assets/fonts/NotoSansSC-Regular.otf"
)


@lru_cache(maxsize=48)
def font(size: int, data_font: str = ""):
    """Use an optional personal font, the shipped OFL font, then system fonts."""
    candidates = [
        data_font,
        str(BUNDLED_FONT),
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for name in candidates:
        if name and Path(name).is_file():
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
    raise RuntimeError("No usable CJK font available")


def wrap(draw, text, face, width):
    """Wrap CJK and long Latin words by measured pixels, preserving newlines."""
    result = []
    for paragraph in str(text).split("\n"):
        line = ""
        for char in paragraph:
            if line and draw.textlength(line + char, font=face) > width:
                result.append(line)
                line = ""
            line += char
        result.append(line)
    return result


def _draw_ship_spotlight(image: Image.Image, box: tuple[int, int, int, int]) -> None:
    """Blend a soft nautical spotlight glow behind the ship render stage."""
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (int(w * 0.08), int(h * 0.14), int(w * 0.92), int(h * 0.88)),
        fill=(84, 178, 184, 52),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=28))
    base_crop = image.crop(box).convert("RGBA")
    blended = Image.alpha_composite(base_crop, glow).convert("RGB")
    image.paste(blended, (x0, y0))


def _draw_silhouette_fallback(
    image: Image.Image, box: tuple[int, int, int, int], ship_type: str
) -> None:
    """Draw a clean vector warship silhouette when offline or icon is absent."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2 + 12
    hw = min((x1 - x0) // 2 - 22, 168)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    fill = (164, 214, 214, 72)
    outline = (212, 238, 236, 155)

    if ship_type == "Submarine":
        hull = [
            (cx - hw, cy + 8),
            (cx - hw + 18, cy - 4),
            (cx - 26, cy - 4),
            (cx - 16, cy - 34),
            (cx + 22, cy - 34),
            (cx + 28, cy - 4),
            (cx + hw - 16, cy - 2),
            (cx + hw, cy + 10),
            (cx + hw - 20, cy + 20),
            (cx - hw + 20, cy + 20),
        ]
        od.polygon(hull, fill=fill, outline=outline)
    elif ship_type == "AirCarrier":
        hull = [
            (cx - hw, cy - 6),
            (cx + hw, cy - 6),
            (cx + hw - 18, cy + 24),
            (cx - hw + 22, cy + 24),
        ]
        island = [
            (cx + 24, cy - 6),
            (cx + 30, cy - 42),
            (cx + 68, cy - 42),
            (cx + 76, cy - 6),
        ]
        od.polygon(hull, fill=fill, outline=outline)
        od.polygon(island, fill=fill, outline=outline)
    elif ship_type == "Destroyer":
        hull = [
            (cx - hw + 10, cy + 6),
            (cx + hw - 10, cy + 4),
            (cx + hw - 26, cy + 22),
            (cx - hw + 24, cy + 22),
        ]
        superstructure = [
            (cx - 56, cy + 5),
            (cx - 42, cy - 18),
            (cx - 10, cy - 18),
            (cx - 4, cy - 30),
            (cx + 18, cy - 30),
            (cx + 28, cy - 12),
            (cx + 62, cy - 12),
            (cx + 72, cy + 5),
        ]
        od.polygon(hull, fill=fill, outline=outline)
        od.polygon(superstructure, fill=fill, outline=outline)
    else:
        # Battleship / Cruiser classic capital warship silhouette
        hull = [
            (cx - hw, cy + 2),
            (cx + hw, cy - 2),
            (cx + hw - 20, cy + 26),
            (cx - hw + 20, cy + 26),
        ]
        citadel = [
            (cx - 88, cy + 1),
            (cx - 70, cy - 20),
            (cx - 34, cy - 20),
            (cx - 24, cy - 46),
            (cx + 12, cy - 46),
            (cx + 22, cy - 24),
            (cx + 58, cy - 24),
            (cx + 76, cy),
        ]
        od.polygon(hull, fill=fill, outline=outline)
        od.polygon(citadel, fill=fill, outline=outline)
        # Main turrets accent lines
        od.line((cx - 126, cy - 6, cx - 88, cy - 14), fill=outline, width=3)
        od.line((cx + 76, cy - 10, cx + 118, cy - 18), fill=outline, width=3)

    # Waterline horizon tick
    od.line((cx - hw - 12, cy + 28, cx + hw + 12, cy + 28), fill=(182, 208, 206, 95), width=2)
    merged = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    image.paste(merged)


def _paste_ship_visual(
    image: Image.Image,
    box: tuple[int, int, int, int],
    icon_path: Path | str | None,
    ship_type: str,
) -> bool:
    """Composite official WG warship artwork inside box, falling back to silhouette."""
    _draw_ship_spotlight(image, box)
    x0, y0, x1, y1 = box
    box_w, box_h = max(1, x1 - x0), max(1, y1 - y0)

    if icon_path:
        path = Path(icon_path)
        if path.is_file():
            try:
                with Image.open(path) as raw:
                    ship = raw.convert("RGBA")
                bbox = ship.getbbox()
                if bbox is not None:
                    ship = ship.crop(bbox)
                sw, sh = ship.size
                scale = min(box_w / max(1, sw), box_h / max(1, sh))
                nw = max(1, int(round(sw * scale)))
                nh = max(1, int(round(sh * scale)))
                resized = ship.resize((nw, nh), Image.Resampling.LANCZOS)
                px = x0 + (box_w - nw) // 2
                py = y0 + (box_h - nh) // 2
                image.paste(resized, (px, py), resized)
                return True
            except Exception:
                pass

    _draw_silhouette_fallback(image, box, ship_type)
    return False


class Cards:
    """Render result, account and help cards without a network renderer."""

    def __init__(self, directory: Path, font_path: Path, logo: Path):
        self.directory = directory
        self.font_path = str(font_path)
        self.logo = logo
        self.cache = {}
        self._lock = threading.Lock()

    def face(self, size):
        return font(size, self.font_path)

    def text(self, draw, xy, text, size=26, color=INK, **kwargs):
        draw.text(
            xy, str(text), font=self.face(size), fill=color, anchor="lt", **kwargs
        )

    def header(self, image):
        draw = ImageDraw.Draw(image)
        if self.logo.is_file():
            with Image.open(self.logo) as original:
                icon = original.convert("RGBA").resize(
                    (56, 56), Image.Resampling.LANCZOS
                )
                image.paste(icon, (44, 35), icon)
        self.text(draw, (116, 36), DISPLAY_NAME, 24)
        self.text(draw, (116, 71), "WORLD OF WARSHIPS / RANDOM SHIP", 12, MUTED)
        self.text(draw, (946, 48), "v" + VERSION, 19, MUTED)
        draw.line((44, 117, WIDTH - 44, 117), fill=LINE, width=2)

    def footer(self, image, y, hint="/随机战舰 帮助"):
        draw = ImageDraw.Draw(image)
        draw.line((44, y, WIDTH - 44, y), fill=LINE, width=2)
        self.text(draw, (48, y + 25), hint, 22, MUTED)
        self.text(draw, (805, y + 30), "READY TO SAIL.", 16, MUTED)

    def _save(self, image, cache_key=""):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"card-{uuid.uuid4().hex}.png"
        try:
            image.save(path, "PNG", optimize=True)
        finally:
            image.close()
        if cache_key:
            self.cache[cache_key] = path
        files = sorted(
            self.directory.glob("card-*.png"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for old in files[64:]:
            try:
                if time.time() - old.stat().st_mtime > 600:
                    old.unlink(missing_ok=True)
            except OSError:
                pass
        self.cache = {
            key: value for key, value in self.cache.items() if value.is_file()
        }
        return path

    def render(
        self, title: str, subtitle: str, lines: list[str], cache_key: str = ""
    ) -> Path:
        """Render readable rows with measured title/body wrapping and a footer."""
        with self._lock:
            cached = self.cache.get(cache_key) if cache_key else None
            if cached and cached.is_file():
                return cached
            measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
            title_rows = wrap(measure, title, self.face(44), 880)
            sub_rows = wrap(measure, subtitle, self.face(23), 880)
            rows = [wrap(measure, str(line), self.face(25), 816) for line in lines]
            heading_bottom = 165 + len(title_rows) * 61 + 22 + len(sub_rows) * 37
            body_height = sum(max(72, len(row) * 40 + 32) + 10 for row in rows)
            height = max(500, heading_bottom + body_height + 160)
            image = Image.new("RGB", (WIDTH, height), PAPER)
            self.header(image)
            draw = ImageDraw.Draw(image)
            y = 158
            for line in title_rows:
                self.text(draw, (52, y), line, 44)
                y += 61
            y += 11
            for line in sub_rows:
                self.text(draw, (54, y), line, 23, MUTED)
                y += 37
            y = heading_bottom + 18
            for index, row in enumerate(rows, 1):
                row_height = max(72, len(row) * 40 + 32)
                draw.rounded_rectangle(
                    (44, y, WIDTH - 44, y + row_height), radius=17, fill="white"
                )
                draw.rounded_rectangle(
                    (65, y + 21, 101, y + 53), radius=10, fill="#eaf2ed"
                )
                self.text(draw, (72, y + 27), f"{index:02}", 15, TEAL)
                for number, part in enumerate(row):
                    self.text(draw, (123, y + 20 + number * 40), part, 25)
                y += row_height + 10
            self.footer(image, height - 93)
            return self._save(image, cache_key)

    def render_ship(
        self,
        ship: dict,
        source: str,
        condition: str,
        candidates: int,
        verified=None,
        icon_path: Path | str | None = None,
    ) -> Path:
        """Render a draw card with chart grid, official ship visual/silhouette, and pool metrics."""
        with self._lock:
            measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
            name = str(ship.get("name") or ship.get("name_en") or "未知舰船")
            left_col_w = 450
            size = 66
            while size > 36 and measure.textlength(name, font=self.face(size)) > left_col_w:
                size -= 2
            name_rows = wrap(measure, name, self.face(size), left_col_w)
            conditions = wrap(measure, condition, self.face(26), 850)
            hero_bottom = max(446, 434 + max(0, len(name_rows) - 1) * (size + 14))
            height = hero_bottom + 380 + max(0, len(conditions) - 1) * 40
            image = Image.new("RGB", (WIDTH, height), PAPER)
            self.header(image)
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle(
                (44, 148, WIDTH - 44, hero_bottom), radius=27, fill=INK
            )
            for x in range(580, 1040, 65):
                draw.line((x, 160, x - 90, hero_bottom - 10), fill="#214b54", width=1)
            for y in range(200, hero_bottom, 58):
                draw.line((530, y, 1010, y), fill="#214b54", width=1)

            # Composite official WG warship render (or crisp silhouette fallback) on right stage
            stage_box = (545, 224, 1004, hero_bottom - 24)
            _paste_ship_visual(
                image,
                stage_box,
                icon_path or ship.get("icon_path"),
                str(ship.get("type") or ""),
            )
            draw = ImageDraw.Draw(image)

            self.text(draw, (79, 181), "本次出航", 22, "#b6d0ce")
            tier_val = ship.get("tier")
            tier_text = "超战" if str(tier_val) == "11" else f"T{tier_val or '?'}"
            tier_w = max(120, int(draw.textlength(tier_text, font=self.face(27))) + 46)
            tier_x0 = 996 - tier_w
            draw.rounded_rectangle((tier_x0, 177, 996, 225), radius=13, fill="#31565d")
            self.text(draw, (tier_x0 + 23, 186), tier_text, 27, GOLD)

            is_gold = bool(ship.get("is_premium") or ship.get("is_special"))
            name_color = GOLD if is_gold else "#f4f8f3"
            y = 246
            for row in name_rows:
                self.text(draw, (77, y), row, size, name_color)
                y += size + 14
            english = str(ship.get("name_en") or "")
            if english and english != name:
                english_rows = wrap(draw, english, self.face(20), left_col_w)
                self.text(
                    draw,
                    (81, min(y + 4, hero_bottom - 92)),
                    english_rows[0] + ("…" if len(english_rows) > 1 else ""),
                    20,
                    "#9ebdbb",
                )
            labels = [
                TYPE_LABELS.get(ship.get("type"), str(ship.get("type") or "未知舰种")),
                NATION_LABELS.get(
                    ship.get("nation"), str(ship.get("nation") or "未知国家")
                ),
            ]
            self.text(draw, (81, hero_bottom - 56), "  /  ".join(labels), 25, "#bbd4cf")
            y = hero_bottom + 24
            metrics = [("候选舰船", f"{candidates} 艘"), ("当前船池", source)]
            for index, (label, value) in enumerate(metrics):
                left = 44 + index * 504
                draw.rounded_rectangle(
                    (left, y, left + 488, y + 112), radius=20, fill="white"
                )
                self.text(draw, (left + 27, y + 21), label, 20, MUTED)
                self.text(draw, (left + 27, y + 58), value, 30)
            y += 134
            box_height = 70 + 40 * len(conditions)
            draw.rounded_rectangle(
                (44, y, WIDTH - 44, y + box_height), radius=20, fill="white"
            )
            self.text(draw, (72, y + 22), "本次筛选", 20, MUTED)
            for index, row in enumerate(conditions):
                self.text(draw, (72, y + 60 + index * 40), row, 26)
            hint = (
                "/随机战舰 登录  ·  获取完整港口"
                if verified is False
                else "/随机战舰  ·  再抽一艘"
            )
            self.footer(image, height - 93, hint)
            return self._save(image)
