"""Summarize observed public metrics and derive testable editing ideas."""

from __future__ import annotations

import datetime
import json
import re
import statistics
from pathlib import Path
from typing import Any

from .downloader import default_data_dir, normalize_handle, validate_reel_id
from .metadata import duration_seconds, local_duration, local_video, observed_count


def _analysis_field(markdown: str, label: str) -> str:
    """Read a labeled list item or a standalone heading followed by its value."""
    match = re.search(
        rf"^[ \t]*(?:(?:[-*][ \t]+)?(?:\*\*)?{label}(?:\*\*)?[ \t]*:(?:\*\*)?"
        rf"|#{{1,6}}[ \t]+{label}:?[ \t]*\r?\n\s*(?:[-*][ \t]+)?)(.*)$",
        markdown,
        re.IGNORECASE | re.MULTILINE,
    )
    return match[1].strip(" \t\r`*>") if match else ""


def _extract_category(md_text: str) -> str:
    value = _analysis_field(md_text, r"(?:Content\s+)?Category(?:\s+tag)?")
    match = re.match(r"[a-zA-Z0-9_-]+", value)
    return match[0].lower() if match else "unknown"


def _extract_hook(md_text: str) -> str | None:
    """Use the first sentence's punctuation, leaving missing or ambiguous notes out."""
    value = _analysis_field(md_text, r"(?:Spoken\s+)?Hook")
    if re.match(r"^(?:no (?:spoken hook|speech|dialogue)|none|silent)\s*(?:$|[.(:/–—-])", value, re.I):
        return "no speech"
    if not value or value[0] in "<([#" or re.match(r"^(?:n/a|unknown|unclear)\b", value, re.I):
        return None
    ending = re.search(r"[.!?…।？。！]+(?=\s|[\"“”‘’']|$)", value)
    if not ending:
        return None
    return "question" if "?" in ending[0] or "？" in ending[0] else "statement"


def _reels_per_week(dates: list[str], count: int) -> float | None:
    if len(dates) < 2 or count <= 0:
        return None
    span = (datetime.date.fromisoformat(max(dates)) - datetime.date.fromisoformat(min(dates))).days
    return round(7.0 * count / span, 1) if span else None


def _duration_band(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    if seconds < 30:
        return "under 30 s"
    return "30–42 s" if seconds <= 42 else "over 42 s"


def _group_stats(items: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if item[key]:
            groups.setdefault(item[key], []).append(item)
    rows = []
    for name, members in groups.items():
        views = [m["views"] for m in members if m["views"]]
        rates = [m["eng_rate"] for m in members if m["eng_rate"] is not None]
        group = {
            key: name,
            "count": len(members),
            "views_count": len(views),
            "engagement_count": len(rates),
            "avg_views": round(statistics.mean(views)) if views else None,
            "median_views": round(statistics.median(views)) if views else None,
            "avg_eng_rate": round(statistics.mean(rates), 2) if rates else None,
        }
        for metric in ("likes", "comments"):
            values = [m[metric] for m in members if m[metric] is not None]
            group[f"avg_{metric}"] = round(statistics.mean(values), 1) if values else None
        rows.append(group)
    return sorted(rows, key=lambda r: (-r["count"], r[key]))


def _next_tests(
    hooks: list[dict[str, Any]], lengths: list[dict[str, Any]], median_duration: float | None
) -> list[str]:
    """Use medians and sample sizes to suggest hypotheses without naming a winner."""
    hook_counts = {h["hook"]: h["views_count"] for h in hooks}
    questions, statements = hook_counts.get("question", 0), hook_counts.get("statement", 0)
    if min(questions, statements) >= 3:
        medians = {h["hook"]: h["median_views"] for h in hooks}
        opening = (
            f"Questions had {medians['question']:,} median views (n={questions}) and "
            f"statements had {medians['statement']:,} (n={statements})."
        )
    elif questions or statements:
        opening = (
            f"Opening counts with observed views are {questions} for questions and {statements} for statements. "
            "There is too little evidence for a comparison."
        )
    else:
        opening = (
            "There is too little evidence to compare openings. Save the first punctuated sentence "
            "under Spoken Hook and include observed view counts."
        )
    typical = f"The median length was {median_duration:g} s. " if median_duration else ""
    comparable = [row for row in lengths if row["views_count"] >= 3]
    if len(comparable) >= 2:
        ordered = sorted(comparable, key=lambda r: r["median_views"])
        low, high = ordered[0], ordered[-1]
        typical += (
            f"Reels {high['duration_band']} had {high['median_views']:,} median views "
            f"(n={high['views_count']}) versus {low['median_views']:,} for {low['duration_band']} "
            f"(n={low['views_count']}). "
        )
    return [
        f"{opening} Record a question and a direct claim for the same first shot. "
        "Keep the rest identical and compare average watch seconds at the same age.",
        f"{typical}Make a shorter cut by dropping one example. Compare both watch seconds "
        "and the fraction of the runtime watched on average.",
        "Test a concrete closing image against a summary line. Keep the opening fixed and "
        "compare sends per 1,000 accounts reached in your own Insights.",
    ]


def aggregate_profile_stats(profile: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Compute public profile statistics on the rows that support each measure."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    video_dir = root / "videos" / handle
    meta_path = video_dir / "metadata_summary.json"
    res_dir = root / "results" / handle
    if not meta_path.exists():
        return {"success": False, "error": f"metadata_summary.json not found: {meta_path}"}

    meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    items = []
    analyzed_count = 0
    for item in meta:
        rid = validate_reel_id(item["id"])
        analysis = res_dir / f"{rid}.md"
        text = analysis.read_text(encoding="utf-8-sig").strip() if analysis.is_file() else ""
        analyzed_count += bool(text)
        duration = duration_seconds(item.get("duration_s"))
        if not duration:
            # Earlier summaries did not read movie headers. Keep those archives usable.
            duration = local_duration(local_video(video_dir, rid))
        try:
            date = datetime.date.fromisoformat(item.get("date", "")).isoformat()
        except (TypeError, ValueError):
            date = ""
        views = observed_count(item.get("views"))
        likes = observed_count(item.get("likes"))
        comments = observed_count(item.get("comments"))
        rate = (likes + comments) * 100 / views if views and likes is not None and comments is not None else None
        items.append({
            "id": rid,
            "url": item.get("url", ""),
            "date": date,
            "views": views,
            "likes": likes,
            "comments": comments,
            "duration_s": duration,
            "duration_band": _duration_band(duration),
            "category": _extract_category(text) if text else "unanalyzed",
            "hook": _extract_hook(text),
            "eng_rate": rate,
        })

    viewed = [r for r in items if r["views"]]
    complete = [r for r in viewed if r["eng_rate"] is not None]
    views = [r["views"] for r in viewed]
    dates = [r["date"] for r in items if r["date"]]
    durations = [r["duration_s"] for r in items if r["duration_s"]]
    median_duration = round(statistics.median(durations), 2) if durations else None
    eligible_views = sum(r["views"] for r in complete)
    interactions = sum(r["likes"] + r["comments"] for r in complete)
    by_hook = _group_stats(items, "hook")
    by_duration = _group_stats(items, "duration_band")

    def ranking(rows: list[dict[str, Any]], key: str, count: int, reverse: bool = True) -> list[dict[str, Any]]:
        ordered = sorted(rows, key=lambda row: row[key], reverse=reverse)
        return [
            {**row, "eng_rate": round(row["eng_rate"], 2) if row["eng_rate"] is not None else None}
            for row in ordered[:count]
        ]

    return {
        "success": True,
        "profile": handle,
        "total_reels": len(items),
        "analyzed_reels": analyzed_count,
        "date_range": f"{min(dates)} to {max(dates)}" if dates else "",
        "reels_per_week": _reels_per_week(dates, len(dates)),
        "coverage": {
            "views": len(viewed),
            "likes": sum(r["likes"] is not None for r in items),
            "comments": sum(r["comments"] is not None for r in items),
            "engagement": len(complete),
            "dates": len(dates),
            "duration": len(durations),
            "hook": sum(bool(r["hook"]) for r in items),
        },
        "overall": {
            "total_views": sum(views),
            "avg_views": round(statistics.mean(views)) if views else None,
            "median_views": round(statistics.median(views)) if views else None,
            "min_views": min(views, default=None),
            "max_views": max(views, default=None),
            "total_likes": sum(r["likes"] or 0 for r in items),
            "total_comments": sum(r["comments"] or 0 for r in items),
            "median_duration_s": median_duration,
            "engagement_views": eligible_views,
            "engagement_rate_pct": round(interactions * 100 / eligible_views, 2) if eligible_views else None,
        },
        "by_category": _group_stats(items, "category"),
        "by_hook": by_hook,
        "by_duration": by_duration,
        "next_tests": _next_tests(by_hook, by_duration, median_duration) if items else [],
        "top_10_by_views": ranking(viewed, "views", 10),
        "bottom_5_by_views": ranking(viewed, "views", 5, reverse=False),
        "top_5_by_engagement": ranking(complete, "eng_rate", 5),
    }
