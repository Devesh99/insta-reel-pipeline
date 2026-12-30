"""yt-dlp downloader utilities for Instagram Reels."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

VIDEO_EXTENSIONS = (".mp4", ".webm", ".mkv", ".mov")
_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]+$")
_REEL_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def default_data_dir() -> Path:
    """Return REEL_PIPELINE_DATA_DIR if set, else ~/.insta-reel-pipeline/data."""
    env_dir = os.environ.get("REEL_PIPELINE_DATA_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".insta-reel-pipeline" / "data"


def normalize_handle(profile_or_url: str) -> str:
    """Normalize and validate '@handle', 'handle', or profile URL to a safe folder name."""
    raw = profile_or_url.strip()
    match = re.search(r"instagram\.com/([A-Za-z0-9._]+)", raw)
    if match and match.group(1).lower() not in {"reel", "p", "tv", "reels"}:
        handle = match.group(1).strip("/")
    else:
        handle = raw.lstrip("@").strip("/")

    if not handle or handle in {".", ".."} or ".." in handle or not _HANDLE_RE.fullmatch(handle):
        raise ValueError(f"Invalid Instagram handle: {profile_or_url!r}")
    return handle


def validate_reel_id(reel_id: str) -> str:
    """Validate a reel shortcode so it cannot traverse directories."""
    rid = reel_id.strip()
    if not rid or not _REEL_ID_RE.fullmatch(rid):
        raise ValueError(f"Invalid reel ID: {reel_id!r}")
    return rid


def clean_instagram_url(url: str) -> str:
    """Strip tracking query parameters (e.g. ?igsh=...) and fragments from an Instagram URL."""
    parts = urlsplit(url.strip())
    path = parts.path if parts.path.endswith("/") else f"{parts.path}/"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def extract_reel_id(url: str) -> str | None:
    patterns = [
        r"instagram\.com/(?:[^/]+/)?reel/([A-Za-z0-9_-]+)",
        r"instagram\.com/(?:[^/]+/)?p/([A-Za-z0-9_-]+)",
        r"instagram\.com/(?:[^/]+/)?tv/([A-Za-z0-9_-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def _find_video_file(out_dir: Path, reel_id: str) -> Path | None:
    for ext in VIDEO_EXTENSIONS:
        candidate = out_dir / f"{reel_id}{ext}"
        if candidate.exists():
            return candidate
    return None


def create_manifest(
    profile: str,
    urls: list[str | dict[str, Any]],
    data_dir: Path | None = None,
    merge_existing: bool = True,
) -> dict[str, Any]:
    """Create or update reels_manifest.json from a list of URLs or {url, views} dicts."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    out_dir = root / "videos" / handle
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "reels_manifest.json"

    by_id: dict[str, dict[str, Any]] = {}
    if merge_existing and manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in existing.get("reels", []):
            if entry.get("id"):
                by_id[entry["id"]] = entry

    skipped_invalid: list[str] = []
    for item in urls:
        if isinstance(item, str):
            raw_url = item.strip()
            views = 0
        else:
            raw_url = str(item.get("url", "")).strip()
            views = int(item.get("views") or 0)
        rid = extract_reel_id(raw_url)
        if not rid:
            skipped_invalid.append(raw_url)
            continue
        url = clean_instagram_url(raw_url)
        prev = by_id.get(rid, {})
        by_id[rid] = {
            "id": rid,
            "url": url,
            "views": views or int(prev.get("views") or 0),
        }

    manifest = {
        "profile": handle,
        "profile_url": f"https://www.instagram.com/{handle}/",
        "reels": list(by_id.values()),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "success": True,
        "profile": handle,
        "manifest_path": str(manifest_path),
        "count": len(manifest["reels"]),
        "skipped_invalid": skipped_invalid,
    }


def download_reel(
    url: str,
    profile: str,
    data_dir: Path | None = None,
    overwrite: bool = False,
    cookies_from_browser: str | None = None,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Download a single Instagram reel and its .info.json metadata via yt-dlp."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    out_dir = root / "videos" / handle
    out_dir.mkdir(parents=True, exist_ok=True)

    reel_id = extract_reel_id(url)
    if not reel_id:
        return {"success": False, "url": url, "error": "Could not extract reel ID from URL"}
    cleaned_url = clean_instagram_url(url)

    existing_video = _find_video_file(out_dir, reel_id)
    info_path = out_dir / f"{reel_id}.info.json"

    if existing_video and not overwrite:
        return {
            "success": True,
            "skipped": True,
            "id": reel_id,
            "url": cleaned_url,
            "video_path": str(existing_video),
            "info_path": str(info_path) if info_path.exists() else None,
            "size_mb": round(existing_video.stat().st_size / (1024 * 1024), 2),
        }

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-warnings",
        "--no-progress",
        "--write-info-json",
    ]
    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser.strip()])
    cmd.extend(["-o", str(out_dir / "%(id)s.%(ext)s"), cleaned_url])

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "id": reel_id,
            "url": cleaned_url,
            "error": f"yt-dlp timed out after {timeout_seconds}s",
        }

    downloaded_video = _find_video_file(out_dir, reel_id)
    if proc.returncode != 0 or not downloaded_video:
        return {
            "success": False,
            "id": reel_id,
            "url": cleaned_url,
            "error": (proc.stderr or proc.stdout or "yt-dlp failed").strip()[-500:],
        }

    return {
        "success": True,
        "skipped": False,
        "id": reel_id,
        "url": cleaned_url,
        "video_path": str(downloaded_video),
        "info_path": str(info_path) if info_path.exists() else None,
        "size_mb": round(downloaded_video.stat().st_size / (1024 * 1024), 2),
    }


def download_from_manifest(
    manifest_path: str | Path,
    profile: str | None = None,
    data_dir: Path | None = None,
    sleep_seconds: float = 2.0,
    overwrite: bool = False,
    cookies_from_browser: str | None = None,
) -> dict[str, Any]:
    """Politely batch-download reels listed in a reels_manifest.json file."""
    mpath = Path(manifest_path)
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    raw_profile = profile or manifest.get("profile", "")
    if not raw_profile:
        return {"success": False, "error": "Profile name not provided and missing from manifest"}
    target_profile = normalize_handle(raw_profile)

    reels = manifest.get("reels", [])
    results = []
    ok = 0
    skipped = 0
    failed = 0

    for idx, entry in enumerate(reels):
        url = entry["url"]
        res = download_reel(
            url,
            profile=target_profile,
            data_dir=data_dir,
            overwrite=overwrite,
            cookies_from_browser=cookies_from_browser,
        )
        results.append(res)
        if res["success"]:
            ok += 1
            if res.get("skipped"):
                skipped += 1
        else:
            failed += 1

        if idx < len(reels) - 1 and not res.get("skipped") and sleep_seconds > 0:
            time.sleep(sleep_seconds)

    return {
        "success": failed == 0,
        "profile": target_profile,
        "total": len(reels),
        "ok": ok,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }
