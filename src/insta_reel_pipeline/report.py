"""Shareable Markdown profile report generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .aggregator import aggregate_profile_stats
from .downloader import default_data_dir, normalize_handle


def _reel_link(entry: dict[str, Any]) -> str:
    rid = entry["id"]
    # Avoid carrying tracking parameters or untrusted Markdown from downloaded metadata.
    return f"[`{rid}`](https://www.instagram.com/reel/{rid}/)" if entry.get("url") else f"`{rid}`"


def _number(value: int | float | None, suffix: str = "") -> str:
    return f"{value:,}{suffix}" if value is not None else "—"


def _group_table(title: str, rows: list[dict[str, Any]], key: str) -> list[str]:
    if not rows:
        return []
    lines = [
        f"| {title} | Reels | With views | Median views | Avg views | With rate | Avg rate |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row[key]} | {row['count']} | {row.get('views_count', row['count'])} | "
            f"{_number(row.get('median_views'))} | {_number(row['avg_views'])} | "
            f"{row.get('engagement_count', row['count'])} | {_number(row['avg_eng_rate'], '%')} |"
        )
    return [*lines, ""]


def _ranking(title: str, rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    lines = [
        f"## {title}",
        "",
        "| Reel | Date | Seconds | Opening | Views | Likes | Comments | Rate | Category |",
        "|---|---|---:|---|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(
            f"| {_reel_link(row)} | {row['date'] or '—'} | {_number(row.get('duration_s'))} | "
            f"{row.get('hook') or '—'} | {_number(row['views'])} | {_number(row['likes'])} | "
            f"{_number(row['comments'])} | {_number(row['eng_rate'], '%')} | {row['category']} |"
        )
    return [*lines, ""]


def render_markdown_report(stats: dict[str, Any], display_name: str | None = None) -> str:
    """Render a shareable scorecard with explicit denominators and testable next steps."""
    profile = display_name or f"@{stats['profile']}"
    overall = stats["overall"]
    coverage = stats.get("coverage", {})
    total = stats["total_reels"]
    lines = [
        f"# Instagram Reels Scorecard: {profile}",
        "",
        f"{stats['analyzed_reels']} of {total} reels have a saved analysis.",
        "",
    ]
    if not total:
        return "\n".join(lines) + "Add reel URLs and rebuild the metadata summary to start a scorecard.\n"

    date_label = stats.get("date_range") or "—"
    cadence = stats.get("reels_per_week")
    if cadence is not None:
        date_label += f" (~{cadence} reels/week)"

    def total_for(name: str) -> str:
        return _number(overall[f"total_{name}"] if coverage.get(name, total) else None)

    lines.extend([
        "## Overview",
        "",
        "| Metric | Value | Reels included |",
        "|---|---:|---:|",
        f"| Date range | {date_label} | {coverage.get('dates', total)} |",
        f"| Median length | {_number(overall.get('median_duration_s'), ' s')} | {coverage.get('duration', 0)} |",
        f"| Total views | {total_for('views')} | {coverage.get('views', total)} |",
        f"| Median / mean views | {_number(overall['median_views'])} / {_number(overall['avg_views'])} "
        f"| {coverage.get('views', total)} |",
        f"| Total likes | {total_for('likes')} | {coverage.get('likes', total)} |",
        f"| Total comments | {total_for('comments')} | {coverage.get('comments', total)} |",
        f"| Public engagement rate | {_number(overall['engagement_rate_pct'], '%')} "
        f"| {coverage.get('engagement', total)} |",
        "",
        "The overall rate divides likes plus comments by views across reels with all three measurements. "
        "View summaries and rankings require positive views. A dash marks an unavailable figure.",
        "",
    ])
    if stats.get("next_tests"):
        lines.extend(["## What to test next", ""])
        lines.extend(f"{i}. {test}" for i, test in enumerate(stats["next_tests"], 1))
        lines.extend([
            "",
            "> Change one element at a time. Post age, audience and topic can all affect these comparisons. "
            "Public counts alone cannot measure retention or show why a reel spread.",
            "",
        ])

    by_hook, by_duration = stats.get("by_hook", []), stats.get("by_duration", [])
    if by_hook or by_duration:
        lines.extend(["## Opening and length", ""])
        if by_hook:
            lines.extend([
                "The opening label uses the first recorded sentence’s punctuation or an explicit note "
                "that there was no spoken hook. Unclear entries are omitted.",
                "",
            ])
        lines.extend(_group_table("Opening", by_hook, "hook"))
        lines.extend(_group_table("Runtime", by_duration, "duration_band"))

    categories = stats.get("by_category", [])
    if categories:
        lines.extend(["## Performance by category", ""])
        candidates = [
            row for row in categories
            if row["category"] not in {"unanalyzed", "unknown"} and row.get("views_count", row["count"]) >= 2
            and row.get("median_views") is not None
        ]
        if candidates:
            candidates.sort(key=lambda row: row["median_views"], reverse=True)
            best = candidates[0]
            if len(candidates) == 1 or best["median_views"] > candidates[1]["median_views"]:
                note = (
                    "Only this category had at least two observed view counts."
                    if len(candidates) == 1
                    else "This comparison requires at least two observed view counts per category."
                )
                lines.extend([
                    f"**Top Discovery Category:** `{best['category']}` had "
                    f"{best['median_views']:,} median views (n={best['views_count']}). {note}",
                    "",
                ])
        lines.extend(_group_table("Category", categories, "category"))
        lines.extend([
            "Group rates average individual reel percentages. Compare the sample sizes before drawing conclusions.",
            "",
        ])

    most = stats.get("top_10_by_views", [])
    lines.extend(_ranking("Most views", most))
    rates = stats.get("top_5_by_engagement", [])
    lines.extend(_ranking("Highest public engagement rates", rates))
    if rates:
        smallest = min(row["views"] for row in rates)
        lines.extend([
            f"With {smallest:,} views, just one more interaction changes a rate by "
            f"{100 / smallest:.3g} percentage points.",
            "",
        ])
    shown = {row["id"] for row in most}
    least = [row for row in stats.get("bottom_5_by_views", []) if row["id"] not in shown]
    lines.extend(_ranking("Fewest views outside the top list", least))
    return "\n".join(lines).rstrip() + "\n"


def generate_profile_report(
    profile: str,
    data_dir: Path | None = None,
    output_path: Path | None = None,
    display_name: str | None = None,
) -> dict[str, Any]:
    """Generate and save a Markdown scorecard report for a profile."""
    handle = normalize_handle(profile)
    root = Path(data_dir) if data_dir else default_data_dir()
    stats = aggregate_profile_stats(profile=handle, data_dir=root)
    if not stats.get("success"):
        return stats

    markdown = render_markdown_report(stats, display_name=display_name)
    out = Path(output_path) if output_path else (root / "results" / handle / "profile_report.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown, encoding="utf-8")

    return {
        "success": True,
        "profile": handle,
        "report_path": str(out),
        "total_reels": stats["total_reels"],
        "analyzed_reels": stats["analyzed_reels"],
    }
