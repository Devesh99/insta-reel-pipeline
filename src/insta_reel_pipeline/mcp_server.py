"""MCP tools for planning, editing and studying reels locally."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .aggregator import aggregate_profile_stats as _aggregate
from .creator import drafting_prompt, export_video, load_words, save_plan
from .downloader import (
    VIDEO_EXTENSIONS,
    create_manifest as _create_manifest,
    default_data_dir,
    download_from_manifest as _download_manifest,
    download_reel as _download_reel,
    normalize_handle,
    validate_reel_id,
)
from .metadata import build_metadata_summary as _build_summary
from .insights import compare_hooks as _compare_hooks
from .planner import Brief
from .prompts import REEL_ANALYSIS_TEMPLATE, profile_workflow_prompt
from .report import generate_profile_report as _generate_report

mcp = MCPServer("insta-reel-pipeline")


@mcp.prompt()
def draft_reel(idea: str, audience: str, series: str = "") -> str:
    """Develop an original short script, two opening cards and an editable shooting brief."""
    return drafting_prompt(idea, audience, series)


@mcp.tool()
def plan_reel(
    brief: Brief,
    data_dir: str = "",
    words_path: str = "",
) -> dict[str, Any]:
    """Make a local shoot kit with timed shot list, captions, post and an editable JSON brief.

    Only script (spoken words) is required. Optionally provide a local word timestamp JSON.
    Without it the timings are rehearsal estimates. No video or account access required.
    """
    root = Path(data_dir).expanduser() if data_dir else default_data_dir()
    return save_plan(brief, root, words=load_words(Path(words_path).expanduser() if words_path else None))


@mcp.tool()
def render_reel(
    source: str,
    brief: Brief,
    broll: list[str] | None = None,
    words_path: str = "",
    preview: bool = True,
    trim: bool = True,
    data_dir: str = "",
) -> dict[str, Any]:
    """Edit a user-supplied local recording with optional cutaways and word timestamp JSON.

    Returns an MP4 path and updated shoot kit. Draft at 360x640 first, then use preview=false
    for 1080x1920. Only use original or licensed footage provided for editing. Never posts.
    """
    root = Path(data_dir).expanduser() if data_dir else default_data_dir()
    return export_video(
        brief, Path(source), root, broll=[Path(p) for p in broll or []],
        words=load_words(Path(words_path).expanduser() if words_path else None),
        preview=preview, trim=trim,
    )


@mcp.tool()
def compare_hooks(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Compare Insights with reach, duration_s, avg_watch_s and optional likes, sends, window_hours per hook."""
    return _compare_hooks(a, b)


@mcp.prompt()
def analyze_instagram_profile(profile_or_url: str) -> str:
    """End-to-end zero-API-key workflow prompt to analyze an Instagram creator's reels."""
    return profile_workflow_prompt(profile_or_url)


@mcp.prompt()
def reel_analysis_template() -> str:
    """Standard Markdown template for saving per-reel analyses."""
    return REEL_ANALYSIS_TEMPLATE


@mcp.tool()
def create_manifest(
    profile: str,
    urls: list[str | dict[str, Any]],
    data_dir: str = "",
    merge_existing: bool = True,
) -> dict[str, Any]:
    """Create or update reels_manifest.json from raw reel URLs or {url, views} entries."""
    root = Path(data_dir) if data_dir else default_data_dir()
    return _create_manifest(
        profile=profile,
        urls=urls,
        data_dir=root,
        merge_existing=merge_existing,
    )


@mcp.tool()
def download_reel(
    url: str,
    profile: str,
    data_dir: str = "",
    overwrite: bool = False,
    cookies_from_browser: str = "",
) -> dict[str, Any]:
    """Download a single Instagram reel (video + .info.json) using yt-dlp."""
    root = Path(data_dir) if data_dir else default_data_dir()
    return _download_reel(
        url=url,
        profile=profile,
        data_dir=root,
        overwrite=overwrite,
        cookies_from_browser=cookies_from_browser or None,
    )


@mcp.tool()
def download_from_manifest(
    manifest_path: str,
    profile: str = "",
    data_dir: str = "",
    sleep_seconds: float = 2.0,
    overwrite: bool = False,
    cookies_from_browser: str = "",
) -> dict[str, Any]:
    """Politely batch-download reels from a reels_manifest.json file."""
    root = Path(data_dir) if data_dir else default_data_dir()
    return _download_manifest(
        manifest_path=manifest_path,
        profile=profile or None,
        data_dir=root,
        sleep_seconds=sleep_seconds,
        overwrite=overwrite,
        cookies_from_browser=cookies_from_browser or None,
    )


@mcp.tool()
def build_metadata_summary(profile: str, data_dir: str = "") -> dict[str, Any]:
    """Build metadata_summary.json from downloaded .info.json files and optional manifest."""
    root = Path(data_dir) if data_dir else default_data_dir()
    return _build_summary(profile=normalize_handle(profile), data_dir=root)


@mcp.tool()
def list_profile_videos(profile: str, data_dir: str = "") -> dict[str, Any]:
    """List downloaded video files and analysis status so the host AI can inspect them natively."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    vid_dir = root / "videos" / handle
    res_dir = root / "results" / handle
    if not vid_dir.exists():
        return {"success": False, "error": f"Profile directory not found: {vid_dir}"}

    meta_map: dict[str, dict[str, Any]] = {}
    meta_path = vid_dir / "metadata_summary.json"
    if meta_path.exists():
        for row in json.loads(meta_path.read_text(encoding="utf-8")):
            meta_map[row["id"]] = row

    videos = []
    for vfile in sorted(p for p in vid_dir.iterdir() if p.suffix.lower() in VIDEO_EXTENSIONS):
        rid = vfile.stem
        md_path = res_dir / f"{rid}.md"
        meta = meta_map.get(rid, {})
        videos.append(
            {
                "id": rid,
                "video_path": str(vfile),
                "size_mb": round(vfile.stat().st_size / (1024 * 1024), 2),
                "views": meta.get("views", 0),
                "likes": meta.get("likes", 0),
                "comments": meta.get("comments", 0),
                "date": meta.get("date", ""),
                "analyzed": md_path.exists(),
                "analysis_path": str(md_path) if md_path.exists() else None,
            }
        )

    return {
        "success": True,
        "profile": handle,
        "count": len(videos),
        "analyzed_count": sum(1 for v in videos if v["analyzed"]),
        "videos": videos,
    }


@mcp.tool()
def prepare_profile(
    profile: str,
    urls: list[str | dict[str, Any]] | None = None,
    sleep_seconds: float = 2.0,
    cookies_from_browser: str = "",
    data_dir: str = "",
) -> dict[str, Any]:
    """One-shot prep: update manifest, download missing reels, summarize metadata, and return unanalyzed videos + analysis template."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    vid_dir = root / "videos" / handle
    manifest_path = vid_dir / "reels_manifest.json"

    skipped_invalid = []
    if urls:
        created = _create_manifest(profile=handle, urls=urls, data_dir=root, merge_existing=True)
        if not created["success"]:
            return created
        skipped_invalid = created["skipped_invalid"]

    if not manifest_path.exists():
        return {
            "success": False,
            "profile": handle,
            "error": (
                "No reels_manifest.json found yet. Pass `urls=[...]` to prepare_profile "
                "(e.g., public reel URLs collected from the profile's /reels/ tab)."
            ),
        }

    dl_result = _download_manifest(
        manifest_path=manifest_path,
        profile=handle,
        data_dir=root,
        sleep_seconds=sleep_seconds,
        cookies_from_browser=cookies_from_browser or None,
    )
    if "failed" not in dl_result:
        return dl_result
    summary = _build_summary(profile=handle, data_dir=root)
    listing = list_profile_videos(profile=handle, data_dir=str(root))
    unanalyzed = [v for v in listing.get("videos", []) if not v["analyzed"]]

    return {
        "success": dl_result["failed"] == 0 and summary["success"] and listing["success"],
        "profile": handle,
        "data_dir": str(root),
        "download_stats": {
            "total": dl_result["total"],
            "ok": dl_result["ok"],
            "skipped": dl_result["skipped"],
            "failed": dl_result["failed"],
        },
        "summary": summary,
        "skipped_invalid": skipped_invalid,
        "failures": [item for item in dl_result["results"] if not item["success"]],
        "already_analyzed": listing.get("analyzed_count", 0),
        "unanalyzed_videos": unanalyzed,
        "analysis_template": REEL_ANALYSIS_TEMPLATE,
        "next_steps": [
            "Inspect each video in `unanalyzed_videos` natively (use frames+audio, or frames+transcript for files >10 MB).",
            "Save each breakdown via `save_reel_analysis(profile, reel_id, content)` using `analysis_template`.",
            "Call `generate_profile_report(profile)` and `aggregate_profile_stats(profile)`.",
            "Use sample sizes, missing counts and medians to suggest three tests. Draft an original brief with plan_reel.",
        ],
    }


@mcp.tool()
def save_reel_analysis(
    profile: str,
    reel_id: str,
    content: str,
    data_dir: str = "",
) -> dict[str, Any]:
    """Save a structured markdown analysis for a reel to <data_dir>/results/<profile>/<reel_id>.md."""
    handle = normalize_handle(profile)
    rid = validate_reel_id(reel_id)
    root = Path(data_dir) if data_dir else default_data_dir()
    res_dir = root / "results" / handle
    res_dir.mkdir(parents=True, exist_ok=True)
    out_path = res_dir / f"{rid}.md"
    out_path.write_text(content, encoding="utf-8")
    return {"success": True, "analysis_path": str(out_path)}


@mcp.tool()
def aggregate_profile_stats(profile: str, data_dir: str = "") -> dict[str, Any]:
    """Compute category averages, overall stats, and top/bottom rankings for a profile."""
    root = Path(data_dir) if data_dir else default_data_dir()
    return _aggregate(profile=normalize_handle(profile), data_dir=root)


@mcp.tool()
def generate_profile_report(
    profile: str,
    data_dir: str = "",
    output_path: str = "",
) -> dict[str, Any]:
    """Generate a shareable Markdown scorecard report for a profile."""
    root = Path(data_dir) if data_dir else default_data_dir()
    out = Path(output_path) if output_path else None
    return _generate_report(profile=normalize_handle(profile), data_dir=root, output_path=out)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
