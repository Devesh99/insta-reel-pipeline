"""Metadata summary builder for downloaded Instagram reels."""

from __future__ import annotations

import datetime
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any, BinaryIO

from .downloader import (
    VIDEO_EXTENSIONS,
    default_data_dir,
    normalize_handle,
    observed_count,
    read_manifest,
    validate_reel_id,
)


def local_video(directory: Path, reel_id: str) -> Path | None:
    for extension in VIDEO_EXTENSIONS:
        path = directory / f"{reel_id}{extension}"
        if path.is_file():
            return path
    return None


def _find_box(stream: BinaryIO, end: int, name: bytes) -> int:
    """Seek across ISO BMFF siblings and return the matching box's end offset."""
    while stream.tell() + 8 <= end:
        start = stream.tell()
        size = int.from_bytes(stream.read(4), "big")
        kind = stream.read(4)
        if size == 1:
            size = int.from_bytes(stream.read(8), "big")
        elif size == 0:
            size = end - start
        if not stream.tell() <= start + size <= end:
            break
        if kind == name:
            return start + size
        stream.seek(start + size)
    return 0


def mp4_duration(path: Path | None) -> float | None:
    """Read the MP4/MOV movie header without decoding frames or loading movie data."""
    if not path or path.suffix.lower() not in {".mp4", ".mov"}:
        return None
    try:
        with path.open("rb") as stream:
            movie_end = _find_box(stream, path.stat().st_size, b"moov")
            header_end = _find_box(stream, movie_end, b"mvhd")
            if not header_end:
                return None
            header = stream.read(min(32, header_end - stream.tell()))
    except OSError:
        return None
    if not header or header[0] not in (0, 1):
        return None
    # FullBox flags, creation and modification times, timescale, duration.
    width = 4 if header[0] == 0 else 8
    offset = 4 + 2 * width
    if len(header) < offset + 4 + width:
        return None
    scale = int.from_bytes(header[offset : offset + 4], "big")
    ticks = int.from_bytes(header[offset + 4 : offset + 4 + width], "big")
    if not scale or not ticks or ticks == 2 ** (8 * width) - 1:
        return None
    return round(ticks / scale, 3) or None


def local_duration(path: Path | None) -> float | None:
    """Fall back to FFmpeg for fragmented movies and WebM files, without decoding."""
    if not path:
        return None
    duration = mp4_duration(path)
    if duration:
        return duration
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        if path.stat().st_size < 8:
            return None
        demuxer = "mov" if path.suffix.lower() in {".mp4", ".mov"} else "matroska"
        probe = subprocess.run(
            [
                get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-protocol_whitelist", "file",
                "-f", demuxer, "-i", str(path.resolve()), "-map", "0:v:0",
                "-t", "0", "-c", "copy", "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
        )
    except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr, re.MULTILINE)
    if probe.returncode or not match:
        return None
    return int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]) or None


def duration_seconds(value: Any) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return seconds if not isinstance(value, bool) and math.isfinite(seconds) and seconds > 0 else None


def _upload_date(info: dict[str, Any]) -> str:
    try:
        timestamp = datetime.datetime.fromtimestamp(info.get("timestamp"), datetime.timezone.utc)
        return timestamp.date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        try:
            return datetime.date.fromisoformat(info.get("upload_date", "")).isoformat()
        except (TypeError, ValueError):
            return ""


def build_metadata_summary(profile: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Combine reels_manifest.json (if present) and *.info.json into metadata_summary.json."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    base = root / "videos" / handle
    if not base.exists():
        return {"success": False, "error": f"Profile directory not found: {base}"}

    manifest_path = base / "reels_manifest.json"
    try:
        manifest = read_manifest(manifest_path, handle) if manifest_path.exists() else {}
        entries = {row["id"]: row for row in manifest.get("reels", [])}
        ids = set(entries)
        for info_file in base.glob("*.info.json"):
            ids.add(validate_reel_id(info_file.name.removesuffix(".info.json")))
    except ValueError as exc:
        return {"success": False, "error": str(exc)}

    rows: list[dict[str, Any]] = []
    for rid in sorted(ids):
        info_path = base / f"{rid}.info.json"
        video_path = local_video(base, rid)
        entry = entries.get(rid, {})
        try:
            info = json.loads(info_path.read_text(encoding="utf-8-sig")) if info_path.exists() else {}
            if not isinstance(info, dict):
                raise ValueError("Expected a JSON object.")
        except (OSError, ValueError) as exc:
            return {"success": False, "error": f"Check {info_path.name}. {exc}"}
        comments = info.get("comments")
        top_comments = [
            str(c.get("text", "")).strip()
            for c in (comments if isinstance(comments, list) else [])
            if isinstance(c, dict) and str(c.get("text", "")).strip()
        ][:5]
        rows.append(
            {
                "id": rid,
                "url": entry.get("url") or info.get("webpage_url") or "",
                "date": _upload_date(info),
                "duration_s": duration_seconds(info.get("duration")) or local_duration(video_path),
                "size_mb": round(video_path.stat().st_size / (1024 * 1024), 2)
                if video_path
                else 0,
                "views": entry["views"] if entry.get("views") is not None else observed_count(info.get("view_count")),
                "likes": observed_count(info.get("like_count")),
                "comments": observed_count(info.get("comment_count")),
                "caption": str(info.get("description") or "").strip(),
                "top_comments": top_comments,
            }
        )

    # Sort newest first; reels without dates go last.
    rows.sort(key=lambda r: (r["date"] != "", r["date"], r["id"]), reverse=True)

    out_path = base / "metadata_summary.json"
    out_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "success": True,
        "profile": handle,
        "summary_path": str(out_path),
        "count": len(rows),
        "total_size_mb": round(sum(r["size_mb"] for r in rows), 2),
        "total_views": sum(r["views"] or 0 for r in rows),
        "total_likes": sum(r["likes"] or 0 for r in rows),
        "total_comments": sum(r["comments"] or 0 for r in rows),
    }
