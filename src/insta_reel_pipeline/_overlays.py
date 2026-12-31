"""Rasterize typography separately from FFmpeg. User text is never a filter expression."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


_FACES = {
    "hook": ("segoeui.ttf", "Arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
    "caption": ("segoeuii.ttf", "Arial Italic.ttf", "LiberationSans-Italic.ttf", "DejaVuSans-Oblique.ttf"),
    "series": ("georgia.ttf", "Georgia.ttf", "LiberationSerif-Regular.ttf", "DejaVuSerif.ttf"),
    "italic": ("georgiai.ttf", "Georgia Italic.ttf", "LiberationSerif-Italic.ttf", "DejaVuSerif-Italic.ttf"),
}


@lru_cache(maxsize=4)
def _face(kind: str) -> str | None:
    # Pillow searches installed font folders on Windows, macOS and Linux.
    for name in _FACES[kind]:
        try:
            return ImageFont.truetype(name, 40).path
        except OSError:
            continue
    return None


def _lines(font: ImageFont.FreeTypeFont, text: str, width: int, limit: int) -> str:
    """Balance short headlines so the last line doesn't contain a single orphan word."""
    if limit == 1 or font.getlength(text) <= width:
        return text
    words = text.split()

    def wrap(max_width: float) -> list[str]:
        lines: list[str] = []
        for word in words:
            if lines and font.getlength(lines[-1] + " " + word) <= max_width:
                lines[-1] += " " + word
            else:
                lines.append(word)
        return lines

    lines = wrap(width)
    if 1 < len(lines) <= limit:
        low, high = 0.0, float(width)
        for _ in range(8):
            mid = (low + high) / 2
            candidate = wrap(mid)
            if len(candidate) <= len(lines):
                lines, high = candidate, mid
            else:
                low = mid
    return "\n".join(lines)


def _art(text: str, kind: str, width: int) -> Image.Image:
    """Draw at delivery resolution for consistent typography at preview size."""
    text = " ".join(text.split())
    is_card = kind == "hook"
    is_caption = kind == "caption"
    size, limit = (48, 3) if is_card else (54, 1) if is_caption else (80, 2)
    max_width = 868 if is_card else 916
    face = _face(kind)
    canvas = Image.new("RGBA", (1080, 128 if is_caption else 304))
    draw = ImageDraw.Draw(canvas)
    for pt in range(size, 15, -2):
        font = ImageFont.truetype(face, pt) if face else ImageFont.load_default(size=pt)
        wrapped = _lines(font, text, max_width, limit)
        spacing = round(pt * 0.15)
        x0, y0, x1, y1 = draw.multiline_textbbox((0, 0), wrapped, font, spacing=spacing, align="center")
        if x1 - x0 <= max_width and wrapped.count("\n") < limit:
            break
    else:
        raise ValueError(f"Shorten the {kind} text so it fits on screen.")

    x = (canvas.width - x1 - x0) // 2
    y = (canvas.height - y1 - y0) // 2
    if is_card:
        rect = (x + x0 - 24, y + y0 - 24, x + x1 + 24, y + y1 + 24)
        draw.rounded_rectangle(rect, radius=16, fill=(255, 255, 255, 242))
    else:
        draw.multiline_text((x, y + 3), wrapped, (0, 0, 0, 145), font, spacing=spacing, align="center")
        canvas = canvas.filter(ImageFilter.GaussianBlur(5))
        draw = ImageDraw.Draw(canvas)
    draw.multiline_text(
        (x, y), wrapped, "#111111" if is_card else "white", font, spacing=spacing, align="center"
    )
    if width != 1080:
        canvas = canvas.resize((width, 2 * round(canvas.height * width / 2160)), Image.Resampling.LANCZOS)
    return canvas


def caption_track(captions: list[dict], root: Path, width: int, fps: int) -> Path:
    """One PNG per cue, including transparent gaps. A final blank ends the last cue."""
    track = root / "captions.ffconcat"
    sequence = ["ffconcat version 1.0"]
    Image.new("RGBA", (width, 2 * round(128 * width / 2160))).save(root / "blank.png")

    def add(filename: str, frames: int) -> None:
        sequence.extend([f"file {filename}", f"option framerate {fps}", f"duration {frames / fps:.9f}"])

    cursor = 0
    for i, cue in enumerate(captions):
        start = max(cursor, round(float(cue["start"]) * fps))
        end = max(start + 1, round(float(cue["end"]) * fps))
        if start > cursor:
            add("blank.png", start - cursor)
        name = f"cue{i}.png"
        _art(cue["text"].lower(), "caption", width).save(root / name)
        add(name, end - start)
        cursor = end
    add("blank.png", 1)
    track.write_text("\n".join(sequence) + "\n", encoding="ascii")
    return track


def cards(plan: dict, root: Path, width: int):
    """Yield the file, center line and visible interval of each static overlay."""
    if plan["hook"]:
        card = root / "hook.png"
        _art(plan["hook"], "hook", width).save(card)
        yield card, 0.675, 0.0, plan["hook_end_s"]
    title = next((s for s in plan["shots"] if s["kind"] == "title"), None)
    if plan.get("series") and title:
        card = root / "series.png"
        _art(plan["series"], "italic" if plan.get("series_italic") else "series", width).save(card)
        yield card, 0.16, title["start"], title["end"]
