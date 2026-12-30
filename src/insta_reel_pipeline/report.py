"""Shareable Markdown profile report generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .aggregator import aggregate_profile_stats
from .downloader import default_data_dir, normalize_handle


def _reel_link(entry: dict[str, Any]) -> str:
    rid = entry["id"]
    url = entry.get("url")
    return f"[`{rid}`]({url})" if url else f"`{rid}`"


def render_markdown_report(stats: dict[str, Any], display_name: str | None = None) -> str:
    """Render aggregated profile statistics into a clean, shareable Markdown report."""
    profile = display_name or f"@{stats['profile']}"
    overall = stats["overall"]
    by_cat = stats.get("by_category", [])
    top_views = stats.get("top_10_by_views", [])
    bottom_views = stats.get("bottom_5_by_views", [])
    top_eng = stats.get("top_5_by_engagement", [])

    # Exclude unanalyzed/unknown buckets and prefer n >= 2 categories so single outliers don't skew takeaways.
    real_cats = [c for c in by_cat if c["category"] not in {"unanalyzed", "unknown"}]
    benchmark_cats = [c for c in real_cats if c["count"] >= 2] or real_cats
    best_reach_cat = max(benchmark_cats, key=lambda c: c["avg_views"]) if benchmark_cats else None
    best_eng_cat = max(benchmark_cats, key=lambda c: c["avg_eng_rate"]) if benchmark_cats else None

    cadence = stats.get("reels_per_week")
    date_label = stats.get("date_range") or "N/A"
    if cadence:
        date_label = f"{date_label} (~{cadence} reels/week)"

    lines = [
        f"# Instagram Reels Scorecard: {profile}",
        "",
        "> Generated with [`insta-reel-pipeline`](https://github.com/Devesh99/insta-reel-pipeline) — **0 API keys, 0 cloud bills.**",
        "",
        "## Overview",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| **Reels analyzed** | {stats['analyzed_reels']} / {stats['total_reels']} |",
        f"| **Date range** | {date_label} |",
        f"| **Total views** | {overall['total_views']:,} |",
        f"| **Avg / Median views** | {overall['avg_views']:,} / {overall['median_views']:,} |",
        f"| **Min / Max views** | {overall['min_views']:,} / {overall['max_views']:,} |",
        f"| **Total likes / comments** | {overall['total_likes']:,} / {overall['total_comments']:,} |",
        f"| **Overall engagement rate** | **{overall['engagement_rate_pct']}%** |",
        "",
    ]

    if best_reach_cat or best_eng_cat:
        lines.append("## Quick Takeaways")
        lines.append("")
        if best_reach_cat:
            lines.append(
                f"- **Top Discovery Category:** `{best_reach_cat['category']}` "
                f"(avg **{best_reach_cat['avg_views']:,} views**, {best_reach_cat['avg_comments']} avg comments, n={best_reach_cat['count']})"
            )
        if best_eng_cat:
            lines.append(
                f"- **Highest Loyalty / Engagement:** `{best_eng_cat['category']}` "
                f"(**{best_eng_cat['avg_eng_rate']}%** avg engagement, n={best_eng_cat['count']})"
            )
        if overall["avg_views"] and overall["median_views"]:
            skew = (
                "outlier-driven (a few hits lift the average)"
                if overall["avg_views"] > overall["median_views"] * 1.15
                else "consistent across the catalog"
            )
            lines.append(
                f"- **Distribution:** {skew} (avg {overall['avg_views']:,} vs. median {overall['median_views']:,})."
            )
        lines.append("")

    if by_cat:
        lines.extend(
            [
                "## Performance by Category",
                "",
                "| Category | Reels | Avg Views | Avg Likes | Avg Comments | Avg Eng % |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for c in by_cat:
            lines.append(
                f"| `{c['category']}` | {c['count']} | {c['avg_views']:,} | "
                f"{c['avg_likes']} | {c['avg_comments']} | {c['avg_eng_rate']}% |"
            )
        lines.append("")

    if top_views:
        lines.extend(
            [
                "## Top 10 Reels by Views",
                "",
                "| # | Reel | Date | Views | Likes | Comments | Eng % | Category |",
                "|---:|---|---|---:|---:|---:|---:|---|",
            ]
        )
        for i, r in enumerate(top_views, 1):
            lines.append(
                f"| {i} | {_reel_link(r)} | {r['date']} | {r['views']:,} | "
                f"{r['likes']} | {r['comments']} | {r['eng_rate']}% | `{r['category']}` |"
            )
        lines.append("")

    if top_eng:
        lines.extend(
            [
                "## Top 5 Reels by Engagement Rate",
                "",
                "| Reel | Date | Views | Likes | Comments | Eng % | Category |",
                "|---|---|---:|---:|---:|---:|---|",
            ]
        )
        for r in top_eng:
            lines.append(
                f"| {_reel_link(r)} | {r['date']} | {r['views']:,} | "
                f"{r['likes']} | {r['comments']} | **{r['eng_rate']}%** | `{r['category']}` |"
            )
        lines.append("")

    if bottom_views:
        lines.extend(
            [
                "## Bottom 5 Reels by Views",
                "",
                "| Reel | Date | Views | Likes | Comments | Eng % | Category |",
                "|---|---|---:|---:|---:|---:|---|",
            ]
        )
        for r in bottom_views:
            lines.append(
                f"| {_reel_link(r)} | {r['date']} | {r['views']:,} | "
                f"{r['likes']} | {r['comments']} | {r['eng_rate']}% | `{r['category']}` |"
            )
        lines.append("")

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
