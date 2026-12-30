"""Built-in prompt templates for native multimodal AI hosts."""

from __future__ import annotations

REEL_ANALYSIS_TEMPLATE = """# Reel Analysis: `<id>`
- **URL:** <url>
- **Upload Date:** <YYYY-MM-DD>
- **Views / Likes / Comments:** <views> views · <likes> likes · <comments> comments
- **Caption:** <caption>
- **Topic / Reference:** <book, show, concept, or theme>
- **Spoken Hook:** <first sentence, verbatim or close>
- **Core Thesis:** <2-3 sentence takeaway>
- **Format & Visuals:** <setting, framing, props, captions, text overlays>
- **Audio & Delivery:** <language mix, tone, pacing, background music>
- **Engagement / Comment Signals:** <notable comments, creator CTAs/pinned questions>
- **Category:** `<one-line-slug>` (e.g., `human-behaviour`, `book-review`, `media-analysis`, `personal-story`, `psychology`, `relationships`)
"""


def profile_workflow_prompt(profile_or_url: str) -> str:
    """Return an end-to-end agent workflow prompt for analyzing an Instagram profile."""
    return (
        f"Analyze the Instagram Reels profile `{profile_or_url}` end-to-end using the "
        "`insta-reel-pipeline` MCP server:\n\n"
        "1. **Collect reel URLs:** If you have browser access, open the profile's `/reels/` tab "
        "and collect all visible public reel URLs and view counts (pause cleanly if a login wall "
        "or gate appears — never bypass it). If not, ask the user for a browser session cookie "
        "option (`cookies_from_browser`) or a list of reel URLs.\n"
        "2. **Prepare in one call:** Call `prepare_profile(profile=..., urls=...)` to write "
        "`reels_manifest.json`, politely download each reel with `yt-dlp` (skipping existing), "
        "build `metadata_summary.json`, and get `unanalyzed_videos` + `analysis_template`.\n"
        "3. **Inspect natively (no external API key):** For each video in `unanalyzed_videos`, "
        "inspect it directly with your host's video/file reader (use low FPS + audio; for files "
        ">10 MB switch to frames + transcript to keep context light). Batch with parallel subagents "
        "if there are more than ~8 reels.\n"
        "4. **Save each analysis:** Call `save_reel_analysis(profile, reel_id, content)` matching "
        "`analysis_template` (include `Category: `<slug>`` so aggregation works accurately).\n"
        "5. **Scorecard & stats:** Call `generate_profile_report(profile)` and "
        "`aggregate_profile_stats(profile)`.\n"
        "6. **Viral-gap benchmark:** Do a quick web search for current viral patterns in the "
        "creator's niche (hooks, pacing, B-roll, episodic series, CTAs). Compare them directly "
        "against the analyzed catalog and deliver **3 specific, data-backed actionable items** "
        "the creator can execute on their next 3 reels."
    )
