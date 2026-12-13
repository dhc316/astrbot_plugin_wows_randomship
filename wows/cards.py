"""Local fleet cards: flat nautical graphics, bundled CJK type and safe files."""

import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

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
        self, ship: dict, source: str, condition: str, candidates: int, verified=None
    ) -> Path:
        """Render a draw card with a chart grid, ship identity and pool metrics."""
        with self._lock:
            measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
            name = str(ship.get("name") or ship.get("name_en") or "未知舰船")
            size = 70
            while size > 38 and measure.textlength(name, font=self.face(size)) > 870:
                size -= 2
            name_rows = wrap(measure, name, self.face(size), 870)
            conditions = wrap(measure, condition, self.face(26), 850)
            hero_bottom = 430 + max(0, len(name_rows) - 1) * (size + 16)
            height = hero_bottom + 380 + max(0, len(conditions) - 1) * 40
            image = Image.new("RGB", (WIDTH, height), PAPER)
            self.header(image)
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle(
                (44, 148, WIDTH - 44, hero_bottom), radius=27, fill=INK
            )
            for x in range(650, 1040, 65):
                draw.line((x, 160, x - 90, hero_bottom - 10), fill="#214b54", width=1)
            for y in range(200, hero_bottom, 58):
                draw.line((600, y, 1010, y), fill="#214b54", width=1)
            self.text(draw, (79, 181), "本次出航", 22, "#b6d0ce")
            tier = str(ship.get("tier") or "?")
            draw.rounded_rectangle((867, 177, 996, 225), radius=13, fill="#31565d")
            self.text(draw, (887, 188), "T" + tier, 27, GOLD)
            y = 246
            for row in name_rows:
                self.text(draw, (77, y), row, size, "#f4f8f3")
                y += size + 16
            english = str(ship.get("name_en") or "")
            if english and english != name:
                english_rows = wrap(draw, english, self.face(20), 850)
                self.text(
                    draw,
                    (81, min(y + 5, hero_bottom - 90)),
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
