"""Validated, resumable Instagram downloads and local manifests."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import Any
from urllib.parse import SplitResult, urlsplit

VIDEO_EXTENSIONS = (".mp4", ".webm", ".mkv", ".mov")
_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
_ROUTES = {"accounts", "direct", "explore", "p", "reel", "reels", "share", "stories", "tv"}
_HANDLE = r"[A-Za-z0-9._]{1,30}"
_SHORTCODE = r"[A-Za-z0-9_-]{1,64}"
_PROFILE_PATH = re.compile(rf"/@?({_HANDLE})(?:/reels)?/?")
_REEL_PATH = re.compile(rf"/(?:({_HANDLE})/)?(reel|reels|p|tv)/({_SHORTCODE})/?")
# An extension does not turn these device names into regular files on Windows.
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.IGNORECASE)


def default_data_dir() -> Path:
    """Return REEL_PIPELINE_DATA_DIR if set, else ~/.insta-reel-pipeline/data."""
    env_dir = os.environ.get("REEL_PIPELINE_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".insta-reel-pipeline" / "data"


def _instagram_parts(value: str) -> SplitResult:
    """Validate the authority separately from path, query and fragment."""
    raw = value.strip() if isinstance(value, str) else ""
    if raw.partition("/")[0].lower() in _HOSTS:
        raw = f"https://{raw}"
    if not raw or "\\" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("Use a public Instagram URL.")
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or parts.netloc.lower() not in _HOSTS:
        raise ValueError("Use an instagram.com URL without credentials or a port.")
    return parts


def _validate_handle(handle: str) -> str:
    if (
        not re.fullmatch(_HANDLE, handle)
        or handle.startswith(".")
        or handle.endswith(".")
        or ".." in handle
        or _DEVICE.match(handle)
    ):
        raise ValueError("Use a valid Instagram handle such as @demo_creator.")
    return handle


def normalize_handle(profile_or_url: str) -> str:
    """Normalize a handle or genuine Instagram profile URL to a safe folder name."""
    raw = profile_or_url.strip() if isinstance(profile_or_url, str) else ""
    if "/" in raw.removesuffix("/") or raw.rstrip("/").lower() in _HOSTS:
        match = _PROFILE_PATH.fullmatch(_instagram_parts(raw).path)
        if not match or match[1].lower() in _ROUTES:
            raise ValueError("Use an Instagram profile URL or @handle.")
        return _validate_handle(match[1])
    return _validate_handle(raw.removeprefix("@").removesuffix("/"))


def validate_reel_id(reel_id: str) -> str:
    """Validate a reel shortcode before using it as a filename."""
    rid = reel_id.strip() if isinstance(reel_id, str) else ""
    if not re.fullmatch(_SHORTCODE, rid) or _DEVICE.match(rid):
        raise ValueError("Invalid reel ID. Use the shortcode from the Instagram URL.")
    return rid


def _reel(url: str) -> tuple[str, str]:
    parts = _instagram_parts(url)
    match = _REEL_PATH.fullmatch(parts.path)
    if not match:
        raise ValueError("Use an Instagram /reel/, /p/ or /tv/ link with a single shortcode.")
    owner, kind, rid = match.groups()
    if (owner and owner.lower() in _ROUTES) or (kind.startswith("reel") and rid.lower() == "audio"):
        raise ValueError("Use a direct link to a reel or post.")
    owner_path = f"{_validate_handle(owner)}/" if owner else ""
    if kind == "reels":
        kind = "reel"
    host = parts.netloc.lower().removeprefix("m.")
    return validate_reel_id(rid), f"https://{host}/{owner_path}{kind}/{rid}/"


def clean_instagram_url(url: str) -> str:
    """Check a reel URL and strip tracking parameters and fragments."""
    return _reel(url)[1]


def extract_reel_id(url: str) -> str | None:
    try:
        return _reel(url)[0]
    except ValueError:
        return None


def _link_label(raw: Any) -> str:
    """Show which link failed without echoing credentials or tracking parameters."""
    label = re.split(r"[?#]", raw.strip(), 1)[0] if isinstance(raw, str) else ""
    return "" if "@" in label else label


def observed_count(value: Any) -> int | None:
    """Keep observed zero distinct from a hidden or invalid count."""
    if isinstance(value, str) and len(value) <= 32:
        value = value.strip()
        if re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", value):
            value = int(value.replace(",", ""))
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def _entry(item: Any) -> dict[str, Any]:
    if isinstance(item, str):
        item = {"url": item}
    if not isinstance(item, dict) or not isinstance(item.get("url"), str):
        raise ValueError("Each entry needs an Instagram URL.")
    rid, url = _reel(item["url"])
    if item.get("id", rid) != rid:
        raise ValueError("The supplied ID does not match its URL.")
    count = observed_count(item.get("views"))
    if count is None and item.get("views") is not None:
        raise ValueError("Use a nonnegative whole view count or null if hidden.")
    return {"id": rid, "url": url, "views": count}


def _merge(by_id: dict[str, dict[str, Any]], entry: dict[str, Any]) -> None:
    rid = entry["id"]
    previous = by_id.get(rid, {})
    if entry["views"] is None:
        entry["views"] = previous.get("views")
    by_id[rid] = {**previous, **entry}


def read_manifest(path: Path, profile: str | None = None) -> dict[str, Any]:
    """Check every entry before starting any download, including hand-edited files."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path.name} at line {exc.lineno}, column {exc.colno}.") from None
    except UnicodeDecodeError:
        raise ValueError(f"Save {path.name} as UTF-8 JSON.") from None
    except RecursionError:
        raise ValueError(f"Check the nesting of the records in {path.name}.") from None
    except OSError as exc:
        raise ValueError(f"Cannot read manifest {path}: {exc.strerror}") from None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("reels"), list):
        raise ValueError("A manifest must contain a reels list.")
    owner = manifest.get("profile")
    if owner is not None and not isinstance(owner, str):
        raise ValueError("The manifest profile must be an Instagram handle or profile URL.")
    if not owner and not profile:
        raise ValueError("Add a profile to the manifest or supply --profile.")
    handle = normalize_handle(owner or profile)
    records: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(manifest["reels"], start=1):
        try:
            entry = _entry(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid manifest entry {index}. {exc}") from None
        _merge(records, {**raw, **entry} if isinstance(raw, dict) else entry)
    return {**manifest, "profile": handle, "reels": list(records.values())}


def _save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    """Replace the current manifest only after fully writing the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    temporary = Path(temp.name)
    try:
        with temp:
            json.dump(manifest, temp, indent=2, ensure_ascii=False, allow_nan=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def create_manifest(
    profile: str,
    urls: list[str | dict[str, Any]],
    data_dir: Path | None = None,
    merge_existing: bool = True,
) -> dict[str, Any]:
    """Merge usable URLs, preserving earlier measurements when new views are hidden."""
    skipped: list[str] = []
    warnings: list[str] = []
    try:
        handle = normalize_handle(profile)
        root = Path(data_dir) if data_dir else default_data_dir()
        path = root / "videos" / handle / "reels_manifest.json"
        existing = read_manifest(path, handle) if merge_existing and path.exists() else {}
        if existing and existing["profile"].lower() != handle.lower():
            raise ValueError("The existing manifest belongs to a different profile.")
        by_id = {entry["id"]: entry for entry in existing.get("reels", [])}
        if not isinstance(urls, list) or not urls:
            raise ValueError("Supply at least one public Instagram reel URL.")
        for index, item in enumerate(urls, start=1):
            try:
                _merge(by_id, _entry(item))
            except ValueError as exc:
                raw = item.get("url") if isinstance(item, dict) else item
                skipped.append(_link_label(raw) or f"Entry {index}")
                warnings.append(f"Entry {index}. {exc}")
        if len(skipped) == len(urls):
            raise ValueError(f"No valid reel URLs were supplied. {warnings[0]}")
        manifest = {
            **existing,
            "profile": handle,
            "profile_url": f"https://www.instagram.com/{handle}/",
            "reels": list(by_id.values()),
        }
        _save_manifest(path, manifest)
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc), "skipped_invalid": skipped}
    return {
        "success": True,
        "profile": handle,
        "manifest_path": str(path),
        "count": len(by_id),
        "skipped_invalid": skipped,
        "warnings": warnings,
    }


def _find_video_file(out_dir: Path, reel_id: str) -> Path | None:
    for ext in VIDEO_EXTENSIONS:
        candidate = out_dir / f"{reel_id}{ext}"
        if candidate.is_file() and candidate.stat().st_size:
            return candidate
    return None


def download_reel(
    url: str,
    profile: str,
    data_dir: Path | None = None,
    overwrite: bool = False,
    cookies_from_browser: str | None = None,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Download one validated Instagram post and its metadata using yt-dlp."""
    try:
        handle = normalize_handle(profile)
        rid, cleaned_url = _reel(url)
        if type(timeout_seconds) not in (int, float) or not 0 < timeout_seconds <= TIMEOUT_MAX:
            raise ValueError(f"Use a positive download timeout up to {TIMEOUT_MAX:g} seconds.")
        if cookies_from_browser is not None and not isinstance(cookies_from_browser, str):
            raise ValueError("Supply a browser name for cookies.")
        root = Path(data_dir) if data_dir else default_data_dir()
        out_dir = root / "videos" / handle
        out_dir.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as exc:
        return {"success": False, "url": _link_label(url), "error": str(exc)}

    result = {"id": rid, "url": cleaned_url}
    try:
        video = _find_video_file(out_dir, rid)
        skipped = bool(video and not overwrite)
        if not skipped:
            cmd = [
                sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings", "--no-progress",
                "--no-playlist", "--write-info-json",
            ]
            if cookies_from_browser:
                cmd.extend(["--cookies-from-browser", cookies_from_browser.strip()])
            if overwrite:
                cmd.append("--force-overwrites")
            cmd.extend(["-P", str(out_dir), "-o", f"{rid}.%(ext)s", "--", cleaned_url])
            proc = subprocess.run(
                cmd, capture_output=True, text=True, errors="replace", timeout=timeout_seconds,
            )
            if proc.returncode:
                reason = (proc.stderr or proc.stdout or "").strip()[-500:] or "yt-dlp failed"
                return {**result, "success": False, "error": reason}
            video = _find_video_file(out_dir, rid)
        if not video:
            return {
                **result, "success": False,
                "error": "No nonempty video was saved. Check that this is an accessible video post.",
            }
        info = out_dir / f"{rid}.info.json"
        return {
            **result,
            "success": True,
            "skipped": skipped,
            "video_path": str(video),
            "info_path": str(info) if info.is_file() else None,
            "size_mb": round(video.stat().st_size / (1024 * 1024), 2),
        }
    except subprocess.TimeoutExpired:
        return {**result, "success": False, "error": f"yt-dlp timed out after {timeout_seconds}s"}
    except (OSError, ValueError, OverflowError) as exc:
        return {**result, "success": False, "error": f"Could not save this video. {exc}"}


def download_from_manifest(
    manifest_path: str | Path,
    profile: str | None = None,
    data_dir: Path | None = None,
    sleep_seconds: float = 2.0,
    overwrite: bool = False,
    cookies_from_browser: str | None = None,
) -> dict[str, Any]:
    """Validate the whole manifest first, then report each local or remote result."""
    try:
        if not isinstance(manifest_path, (str, os.PathLike)):
            raise ValueError("Supply the path to a JSON manifest.")
        if type(sleep_seconds) not in (int, float) or not 0 <= sleep_seconds <= TIMEOUT_MAX:
            raise ValueError(f"Use a delay between 0 and {TIMEOUT_MAX:g} seconds.")
        manifest = read_manifest(Path(manifest_path).expanduser(), profile)
        target = normalize_handle(profile) if profile else manifest["profile"]
        reels = manifest["reels"]
        if not reels:
            raise ValueError("Add at least one reel to the manifest before downloading.")
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}

    results = []
    for index, entry in enumerate(reels):
        result = download_reel(
            entry["url"], profile=target, data_dir=data_dir, overwrite=overwrite,
            cookies_from_browser=cookies_from_browser,
        )
        results.append(result)
        if index + 1 < len(reels) and not result.get("skipped") and sleep_seconds:
            time.sleep(sleep_seconds)

    failures = [row for row in results if not row["success"]]
    summary = {
        "success": not failures,
        "profile": target,
        "total": len(results),
        "ok": len(results) - len(failures),
        "skipped": sum(bool(row.get("skipped")) for row in results),
        "failed": len(failures),
        "results": results,
    }
    if failures:
        summary["error"] = f"{len(failures)} of {len(results)} downloads failed. {failures[0]['error']}"
    return summary
