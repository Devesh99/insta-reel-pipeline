"""Offline unit tests for insta-reel-pipeline."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from insta_reel_pipeline.aggregator import _extract_category, aggregate_profile_stats
from insta_reel_pipeline.downloader import (
    clean_instagram_url,
    create_manifest,
    download_reel,
    extract_reel_id,
    normalize_handle,
    validate_reel_id,
)
from insta_reel_pipeline.mcp_server import prepare_profile, save_reel_analysis
from insta_reel_pipeline.metadata import build_metadata_summary
from insta_reel_pipeline.report import generate_profile_report


def test_normalize_handle() -> None:
    assert normalize_handle("@demo_creator") == "demo_creator"
    assert normalize_handle("https://www.instagram.com/demo_creator/reels/") == "demo_creator"
    assert normalize_handle("demo_creator/") == "demo_creator"


@pytest.mark.parametrize("bad", ["", "..", "../etc", "foo/bar", "bad handle!"])
def test_normalize_handle_rejects_traversal(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_handle(bad)


def test_validate_reel_id() -> None:
    assert validate_reel_id("SampleId123") == "SampleId123"
    with pytest.raises(ValueError):
        validate_reel_id("../../evil")


def test_extract_reel_id_and_clean_url() -> None:
    assert extract_reel_id("https://www.instagram.com/demo_creator/reel/ABC123xyz/?igsh=123") == "ABC123xyz"
    assert extract_reel_id("https://www.instagram.com/reel/XYZ_99/") == "XYZ_99"
    assert extract_reel_id("https://www.instagram.com/p/POST1/") == "POST1"
    assert extract_reel_id("https://example.com/nope") is None
    assert (
        clean_instagram_url("https://www.instagram.com/reel/ABC123/?igsh=xyz#top")
        == "https://www.instagram.com/reel/ABC123/"
    )


def test_extract_category_ignores_prose_mentions() -> None:
    md = (
        "# Reel Analysis: `R1`\n"
        "- **Core Thesis:** The category feels fresh and relatable.\n"
        "- **Category:** `book-review`\n"
    )
    assert _extract_category(md) == "book-review"
    assert _extract_category("# Reel\n## Category\n`media-analysis`\n") == "media-analysis"
    assert _extract_category("# Reel\n## Content Category\n- human-behaviour\n") == "human-behaviour"
    assert _extract_category("# Reel\nNo category line here.\n") == "unknown"


def test_download_reel_timeout_handled_cleanly(tmp_path: Path) -> None:
    with patch("insta_reel_pipeline.downloader.subprocess.run") as mock_run:
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="yt-dlp", timeout=1)
        res = download_reel(
            "https://www.instagram.com/reel/SLOW1/",
            profile="tester",
            data_dir=tmp_path,
            timeout_seconds=1,
        )
    assert res["success"] is False
    assert "timed out" in res["error"]


def test_prepare_profile_requires_manifest_or_urls(tmp_path: Path) -> None:
    res = prepare_profile("@new_user", data_dir=tmp_path)
    assert res["success"] is False
    assert res["profile"] == "new_user"
    assert "urls" in res["error"]


def test_save_reel_analysis_rejects_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_reel_analysis("tester", "../escape", "# bad", data_dir=tmp_path)


def test_manifest_metadata_aggregate_and_report(tmp_path: Path) -> None:
    res = create_manifest(
        "@creator_one",
        [
            {"url": "https://www.instagram.com/reel/R1/?igsh=abc", "views": 2000},
            "https://www.instagram.com/reel/R2/",
            "https://www.instagram.com/reel/R3/",
            "https://invalid.example.com/skip",
        ],
        data_dir=tmp_path,
    )
    assert res["success"] is True
    assert res["count"] == 3
    assert res["skipped_invalid"] == ["https://invalid.example.com/skip"]

    vid_dir = tmp_path / "videos" / "creator_one"
    manifest = json.loads((vid_dir / "reels_manifest.json").read_text(encoding="utf-8"))
    assert manifest["reels"][0]["url"] == "https://www.instagram.com/reel/R1/"

    (vid_dir / "R1.mp4").write_bytes(b"fake1")
    (vid_dir / "R1.info.json").write_text(
        json.dumps(
            {
                "timestamp": 1767225600,
                "like_count": 100,
                "comment_count": 20,
                "description": "First reel",
                "comments": [{"text": "Nice!"}, {"text": "   "}],
            }
        ),
        encoding="utf-8",
    )
    (vid_dir / "R2.webm").write_bytes(b"fake2")
    (vid_dir / "R2.info.json").write_text(
        json.dumps(
            {
                "timestamp": 1767312000,
                "view_count": 500,
                "like_count": 40,
                "comment_count": 10,
                "description": "Second reel",
            }
        ),
        encoding="utf-8",
    )
    (vid_dir / "R3.mp4").write_bytes(b"fake3")
    (vid_dir / "R3.info.json").write_text(
        json.dumps(
            {
                "timestamp": 1767830400,
                "view_count": 1000,
                "like_count": 50,
                "comment_count": 5,
                "description": "Third reel",
            }
        ),
        encoding="utf-8",
    )

    summary = build_metadata_summary("creator_one", data_dir=tmp_path)
    assert summary["success"] is True
    assert summary["count"] == 3
    assert summary["total_views"] == 3500

    rows = json.loads((vid_dir / "metadata_summary.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in rows] == ["R3", "R2", "R1"]
    assert rows[2]["top_comments"] == ["Nice!"]

    res_dir = tmp_path / "results" / "creator_one"
    res_dir.mkdir(parents=True)
    # Two human-behaviour reels (n=2) vs one media-analysis outlier (n=1)
    (res_dir / "R1.md").write_text("# R1\n- **Category:** `media-analysis`\n", encoding="utf-8")
    (res_dir / "R2.md").write_text("# R2\n- **Category:** `human-behaviour`\n", encoding="utf-8")
    (res_dir / "R3.md").write_text("# R3\n- **Category:** `human-behaviour`\n", encoding="utf-8")

    stats = aggregate_profile_stats("creator_one", data_dir=tmp_path)
    assert stats["success"] is True
    assert stats["analyzed_reels"] == 3
    assert stats["overall"]["total_likes"] == 190
    assert stats["reels_per_week"] == 3.0
    assert stats["top_10_by_views"][0]["id"] == "R1"

    rep = generate_profile_report("creator_one", data_dir=tmp_path)
    assert rep["success"] is True
    md = Path(rep["report_path"]).read_text(encoding="utf-8")
    assert "# Instagram Reels Scorecard: @creator_one" in md
    assert "Top Discovery Category:** `human-behaviour`" in md
    assert "[`R1`](https://www.instagram.com/reel/R1/)" in md
    assert "reels/week" in md
