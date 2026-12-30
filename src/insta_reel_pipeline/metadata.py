"""Metadata summary builder for downloaded Instagram reels."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from .downloader import VIDEO_EXTENSIONS, default_data_dir, normalize_handle


def build_metadata_summary(profile: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Combine reels_manifest.json (if present) and *.info.json into metadata_summary.json."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    base = root / "videos" / handle
    if not base.exists():
        return {"success": False, "error": f"Profile directory not found: {base}"}

    manifest_path = base / "reels_manifest.json"
    views_map: dict[str, int] = {}
    url_map: dict[str, str] = {}
    ordered_ids: list[str] = []

    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for r in manifest.get("reels", []):
            rid = r["id"]
            if rid not in ordered_ids:
                ordered_ids.append(rid)
            views_map[rid] = int(r.get("views") or 0)
            url_map[rid] = r.get("url", "")

    for info_file in sorted(base.glob("*.info.json")):
        rid = info_file.name.removesuffix(".info.json")
        if rid not in ordered_ids:
            ordered_ids.append(rid)

    rows: list[dict[str, Any]] = []
    for rid in ordered_ids:
        info_path = base / f"{rid}.info.json"
        video_path = next(
            (base / f"{rid}{ext}" for ext in VIDEO_EXTENSIONS if (base / f"{rid}{ext}").exists()),
            None,
        )
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
        ts = info.get("timestamp")
        dt = (
            datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")
            if ts
            else ""
        )
        top_comments = [
            str(c.get("text", "")).strip()
            for c in (info.get("comments") or [])
            if isinstance(c, dict) and str(c.get("text", "")).strip()
        ][:5]
        rows.append(
            {
                "id": rid,
                "url": url_map.get(rid) or info.get("webpage_url") or "",
                "date": dt,
                "duration_s": info.get("duration"),
                "size_mb": round(video_path.stat().st_size / (1024 * 1024), 2)
                if video_path
                else 0,
                "views": views_map.get(rid) or int(info.get("view_count") or 0),
                "likes": int(info.get("like_count") or 0),
                "comments": int(info.get("comment_count") or 0),
                "caption": (info.get("description") or "").strip(),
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
        "total_views": sum(r["views"] for r in rows),
        "total_likes": sum(r["likes"] for r in rows),
        "total_comments": sum(r["comments"] for r in rows),
    }
