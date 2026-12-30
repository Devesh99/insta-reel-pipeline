"""Aggregate analytics across metadata_summary.json and per-reel markdown analyses."""

from __future__ import annotations

import datetime
import json
import re
import statistics
from pathlib import Path
from typing import Any

from .downloader import default_data_dir, normalize_handle

# Match structured metadata lines like:
#   - **Category:** `human-behaviour`
#   Category: book-review
#   ## Category\n`media-analysis`
# while ignoring prose mentions of the word "category".
_CATEGORY_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*)?(?:Content\s+)?Category(?:\s+tag)?(?:\*\*)?\s*:?\s*(?:\*\*)?[ \t]+`?([a-zA-Z0-9_-]+)`?",
    re.IGNORECASE | re.MULTILINE,
)
_CATEGORY_HEADING_RE = re.compile(
    r"^\s*#{1,6}\s+(?:Content\s+)?Category(?:\s+tag)?\s*:?[ \t]*\r?\n\s*(?:[-*]\s+)?`?([a-zA-Z0-9_-]+)`?",
    re.IGNORECASE | re.MULTILINE,
)


def _extract_category(md_text: str) -> str:
    match = _CATEGORY_LINE_RE.search(md_text) or _CATEGORY_HEADING_RE.search(md_text)
    return match.group(1).lower() if match else "unknown"


def _reels_per_week(dates: list[str], count: int) -> float | None:
    if len(dates) < 2 or count <= 0:
        return None
    try:
        start = datetime.date.fromisoformat(min(dates))
        end = datetime.date.fromisoformat(max(dates))
    except ValueError:
        return None
    span_days = (end - start).days
    if span_days <= 0:
        return None
    return round(count / (span_days / 7.0), 1)


def aggregate_profile_stats(profile: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Compute overall metrics, category breakdowns, and top/bottom rankings."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    meta_path = root / "videos" / handle / "metadata_summary.json"
    res_dir = root / "results" / handle

    if not meta_path.exists():
        return {"success": False, "error": f"metadata_summary.json not found: {meta_path}"}

    meta: list[dict[str, Any]] = json.loads(meta_path.read_text(encoding="utf-8"))
    cats: dict[str, list[dict[str, Any]]] = {}
    analyzed_count = 0

    for item in meta:
        md_path = res_dir / f"{item['id']}.md"
        if md_path.exists():
            analyzed_count += 1
            cat = _extract_category(md_path.read_text(encoding="utf-8"))
        else:
            cat = "unanalyzed"
        item_views = int(item.get("views") or 0)
        item_likes = int(item.get("likes") or 0)
        item_comments = int(item.get("comments") or 0)
        eng_rate = round((item_likes + item_comments) / item_views * 100, 2) if item_views else 0.0
        enriched = {**item, "category": cat, "eng_rate": eng_rate}
        cats.setdefault(cat, []).append(enriched)

    by_category = []
    for cat, items in sorted(cats.items(), key=lambda kv: -len(kv[1])):
        by_category.append(
            {
                "category": cat,
                "count": len(items),
                "avg_views": round(sum(i["views"] for i in items) / len(items)),
                "avg_likes": round(sum(i["likes"] for i in items) / len(items), 1),
                "avg_comments": round(sum(i["comments"] for i in items) / len(items), 1),
                "avg_eng_rate": round(sum(i["eng_rate"] for i in items) / len(items), 2),
            }
        )

    all_items = [i for items in cats.values() for i in items]
    views = [i["views"] for i in all_items]
    total_views = sum(views)
    total_likes = sum(i["likes"] for i in all_items)
    total_comments = sum(i["comments"] for i in all_items)
    dates = [i["date"] for i in all_items if i.get("date")]

    def _compact(x: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": x["id"],
            "url": x.get("url", ""),
            "date": x.get("date", ""),
            "views": x["views"],
            "likes": x["likes"],
            "comments": x["comments"],
            "eng_rate": x["eng_rate"],
            "category": x["category"],
        }

    return {
        "success": True,
        "profile": handle,
        "total_reels": len(all_items),
        "analyzed_reels": analyzed_count,
        "date_range": f"{min(dates)} to {max(dates)}" if dates else "",
        "reels_per_week": _reels_per_week(dates, len(all_items)),
        "overall": {
            "total_views": total_views,
            "avg_views": round(statistics.mean(views)) if views else 0,
            "median_views": round(statistics.median(views)) if views else 0,
            "min_views": min(views) if views else 0,
            "max_views": max(views) if views else 0,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "engagement_rate_pct": round(((total_likes + total_comments) / total_views) * 100, 2)
            if total_views
            else 0.0,
        },
        "by_category": by_category,
        "top_10_by_views": [_compact(x) for x in sorted(all_items, key=lambda x: -x["views"])[:10]],
        "bottom_5_by_views": [_compact(x) for x in sorted(all_items, key=lambda x: x["views"])[:5]],
        "top_5_by_engagement": [
            _compact(x) for x in sorted(all_items, key=lambda x: -x["eng_rate"])[:5]
        ],
    }
