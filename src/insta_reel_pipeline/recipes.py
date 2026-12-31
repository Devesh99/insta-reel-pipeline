"""Read local shooting briefs without importing their source documents into the package."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .captions import tokens

MAX_BRIEF_BYTES = 256 * 1024
EXAMPLE = Path(__file__).with_name("studio") / "example.json"


def read_text(path: Path, limit: int = MAX_BRIEF_BYTES) -> str:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds {limit // 1024} KiB.")
    return data.decode("utf-8-sig")


def example() -> dict[str, Any]:
    return json.loads(read_text(EXAMPLE))


def _plain(text: str) -> str:
    return re.sub(r"[*\x60]", "", text).strip(' \t\n\r"“”')


def parse_recipe(text: str) -> list[dict[str, Any]]:
    """Extract numbered Markdown scripts, keeping production directions out of speech."""
    sections = re.split(r"(?im)^###\s+Script\s+\d+\s*[-–—:]\s*(.+?)\s*$", text)
    if len(sections) < 3:
        raise ValueError("Expected a Markdown heading like '### Script 1 — Title (Series)'.")
    intro = _plain(sections[0]).splitlines()
    briefs = []
    for heading, body in zip(sections[1::2], sections[2::2]):
        name = _plain(heading)
        suffix = re.search(r"\s+\(([^()]+)\)$", name)
        series = re.sub(r"\s+#\d+$", "", suffix[1]) if suffix else ""
        title = name[:suffix.start()] if suffix else name
        italic = any(
            line.lstrip().lstrip("0123456789. ").startswith(series) and "italic" in line.lower()
            for line in intro
        ) if series else False

        fields: dict[str, list[str]] = {}
        current = ""
        for line in body.splitlines():
            field = re.match(r"^[-*]\s+\*\*([^*]+?)\*\*\s*(.*)$", line)
            if field:
                key = field[1].lower()
                current = next((kind for match, kind in (
                    ("card", "hook"), ("alt", "alt_hook"), ("shot", "visuals"),
                    ("visual", "visuals"), ("spoken", "script"), ("pinned", "question"),
                    ("caption", "question"),
                ) if match in key), "")
                value = field[2]
            elif line.startswith((" ", "\t", ">")):
                value = re.sub(r"^\s*(?:>|[-*]\s)\s*", "", line)
            else:
                continue
            if current and (clean := _plain(value)):
                fields.setdefault(current, []).append(clean)

        spoken = []
        pivot = ""
        mark_next = False
        for line in fields.get("script", []):
            if line.startswith("(") and line.endswith(")"):
                mark_next = bool(re.search(r"eye[- ]contact|pivot|full[- ]frame", line, re.I))
                continue
            if mark_next:
                pivot = " ".join(line.split()[:6])
                mark_next = False
            spoken.append(line)
        if not spoken:
            raise ValueError(f"Add a Spoken Script section to “{title}”.")

        visuals = []
        for row in fields.get("visuals", []):
            row = re.sub(r"^\d+:\d+.*?\d+:\d+(?:\.\d+)?\s*:\s*", "", row)
            visuals.extend(cue.strip() for cue in re.split(r"→|->", row) if cue.strip())
        brief = {key: " ".join(fields.get(key, [])) for key in ("hook", "alt_hook", "question")}
        script = " ".join(spoken)
        # Rehearse for about 34 seconds of speech instead of trusting a heading's word count.
        wpm = max(135, min(165, round(len(tokens(script)) * 60 / 34)))
        briefs.append(dict(brief, title=title, series=series, series_italic=italic,
                           script=script, pivot=pivot, visuals=visuals, wpm=wpm))
    return briefs


def load_briefs(path: Path) -> list[dict[str, Any]]:
    """Read a JSON brief, a multi-script Markdown recipe, or a plain spoken text file."""
    text = read_text(path)
    if path.suffix.lower() == ".json":
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("Use a single JSON object with a script field.")
        return [raw]
    if path.suffix.lower() == ".md":
        return parse_recipe(text)
    return [{"title": path.stem, "script": text}]
