"""Flat local Pillow cards with unique files and deferred cleanup."""

import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=32)
def font(size: int, data_font: str = ""):
    """Find a CJK font without depending on a web rendering service."""
    candidates = [
        data_font,
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for name in candidates:
        if name and Path(name).is_file():
            return ImageFont.truetype(name, size)
    raise RuntimeError("No CJK font available")


class Cards:
    """Render simple cards; retain recent files while messages are in flight."""

    def __init__(self, directory: Path, font_path: Path, logo: Path):
        self.directory = directory
        self.font_path = str(font_path)
        self.logo = logo
        self.cache = {}
        self._lock = threading.Lock()

    def render(
        self, title: str, subtitle: str, lines: list[str], cache_key: str = ""
    ) -> Path:
        """Render a card and reuse unchanged help content.

        Args:
            title: The card heading.
            subtitle: Context shown beneath the heading.
            lines: Plain text content; long lines are wrapped.
            cache_key: Optional help cache key.

        Returns:
            A uniquely named PNG under the plugin data directory.
        """
        with self._lock:
            cached = self.cache.get(cache_key) if cache_key else None
            if cached and cached.is_file():
                return cached
            body_font = font(25, self.font_path)
            wrapped = []
            measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
            for line in lines:
                part = ""
                for char in line:
                    if measure.textlength(part + char, font=body_font) > 790:
                        wrapped.append(part)
                        part = ""
                    part += char
                wrapped.append(part)
            height = max(420, 230 + len(wrapped) * 46)
            image = Image.new("RGB", (900, height), "#edf4f3")
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, 900, 9), fill="#32b9be")
            draw.text(
                (44, 37),
                "WOWS / RANDOM SHIP",
                font=font(18, self.font_path),
                fill="#407078",
            )
            draw.text((44, 76), title, font=font(40, self.font_path), fill="#153e48")
            draw.text(
                (44, 137), subtitle, font=font(20, self.font_path), fill="#56727b"
            )
            if self.logo.is_file():
                with Image.open(self.logo) as original:
                    icon = original.convert("RGB").resize(
                        (82, 82), Image.Resampling.LANCZOS
                    )
                    image.paste(icon, (772, 48))
            draw.line((44, 184, 856, 184), fill="#ccdcdf", width=2)
            for index, line in enumerate(wrapped):
                draw.text((44, 209 + index * 46), line, font=body_font, fill="#24434b")
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / f"card-{uuid.uuid4().hex}.png"
            try:
                image.save(path, "PNG")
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
