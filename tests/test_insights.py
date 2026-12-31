"""Offline checks for the public scorecard and private Insights comparison."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from insta_reel_pipeline.aggregator import _extract_hook, aggregate_profile_stats
from insta_reel_pipeline.insights import compare_hooks
from insta_reel_pipeline.metadata import build_metadata_summary, local_duration, mp4_duration
from insta_reel_pipeline.prompts import REEL_ANALYSIS_TEMPLATE, profile_workflow_prompt
from insta_reel_pipeline.report import render_markdown_report

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
VARIANT = {"reach": 1000, "duration_s": 35, "avg_watch_s": 12, "window_hours": 48}


def test_compare_example_uses_reach_and_watch_fraction() -> None:
    examples = json.loads((EXAMPLES / "hooks.json").read_text(encoding="utf-8"))
    result = compare_hooks(**examples)
    assert result["warnings"] == []
    assert result["b"]["sends_per_1000_reached"] == 12.5
    assert result["a"]["avg_watch_pct"] == 40
    assert result["delta_b_minus_a"] == {
        "avg_watch_s": 3.5,
        "avg_watch_percentage_points": 10,
        "likes_per_1000_reached": 10,
        "sends_per_1000_reached": 5,
    }
    assert "B had 3.5 s" in result["next_step"]


def test_hidden_counts_and_replays_are_not_zero_or_capped() -> None:
    result = compare_hooks(
        dict(VARIANT, likes=0, sends=None),
        dict(VARIANT, likes=3, sends=0, duration_s=20, avg_watch_s=25),
    )
    assert result["delta_b_minus_a"]["likes_per_1000_reached"] == 3
    assert result["delta_b_minus_a"]["sends_per_1000_reached"] is None
    assert result["b"]["avg_watch_pct"] == 125
    assert "100%" in " ".join(result["warnings"])
    assert "Lengths differ" in " ".join(result["warnings"])
    assert "Match the two cut lengths" in result["next_step"]


@pytest.mark.parametrize("field,value", [
    ("reach", 0), ("reach", True), ("duration_s", 0), ("duration_s", float("nan")),
    ("avg_watch_s", -1), ("avg_watch_s", float("inf")), ("likes", -1),
    ("sends", 1.5), ("window_hours", 0),
])
def test_bad_metrics_report_the_variant_and_field(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=rf"b\.{field}"):
        compare_hooks(VARIANT, {**VARIANT, field: value})


def test_comparison_cautions_for_small_samples_unequal_windows_and_tradeoffs() -> None:
    small = compare_hooks(VARIANT, dict(VARIANT, reach=20))
    assert "50 per 1,000" in " ".join(small["warnings"])
    uneven = compare_hooks(VARIANT, dict(VARIANT, window_hours=4))
    assert "same age" in uneven["next_step"]
    split = compare_hooks(dict(VARIANT, sends=15), dict(VARIANT, avg_watch_s=13, sends=8))
    assert "different directions" in split["next_step"]


def _box(name: bytes, payload: bytes, *, extended: bool = False) -> bytes:
    if extended:
        return (1).to_bytes(4, "big") + name + (16 + len(payload)).to_bytes(8, "big") + payload
    return (8 + len(payload)).to_bytes(4, "big") + name + payload


def _movie(version: int, ticks: int, scale: int = 1000) -> bytes:
    width = 8 if version else 4
    header = bytes([version]) + bytes(3 + 2 * width) + scale.to_bytes(4, "big") + ticks.to_bytes(width, "big")
    return _box(b"free", b"") + _box(b"mdat", b"moov") + _box(b"moov", _box(b"mvhd", header), extended=True)


@pytest.mark.parametrize("version", [0, 1])
def test_movie_header_does_not_require_ffmpeg(tmp_path: Path, version: int) -> None:
    clip = tmp_path / "clip.mov"
    clip.write_bytes(_movie(version, 33050))
    assert local_duration(clip) == 33.05
    for invalid in (_movie(version, 0), _movie(version, 1, 0), _movie(0, 2**32 - 1), b"truncated"):
        clip.write_bytes(invalid)
        assert mp4_duration(clip) is None


def test_fragmented_movie_uses_local_probe(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(_movie(0, 0))
    with patch("imageio_ffmpeg.get_ffmpeg_exe", return_value="ffmpeg"), patch(
        "insta_reel_pipeline.metadata.subprocess.run"
    ) as probe:
        probe.return_value.returncode = 0
        probe.return_value.stderr = "  Duration: 00:01:02.50, start: 0.0"
        assert local_duration(clip) == 62.5
        assert "file" == probe.call_args.args[0][probe.call_args.args[0].index("-protocol_whitelist") + 1]
        probe.side_effect = OSError("Unavailable")
        assert local_duration(clip) is None


def test_summary_keeps_missing_fields_and_recovers_dates_and_runtime(tmp_path: Path) -> None:
    base = tmp_path / "videos" / "demo"
    base.mkdir(parents=True)
    (base / "R1.info.json").write_text(
        '{"view_count": 100, "like_count": 0, "upload_date": "20240229"}', encoding="utf-8"
    )
    (base / "R1.mp4").write_bytes(_movie(0, 31000))
    (base / "R2.info.json").write_text(
        '{"like_count": 5, "comment_count": -1, "timestamp": "invalid"}', encoding="utf-8"
    )
    summary = build_metadata_summary("demo", data_dir=tmp_path)
    rows = json.loads(Path(summary["summary_path"]).read_text(encoding="utf-8"))
    assert rows[0]["duration_s"] == 31
    assert rows[0]["date"] == "2024-02-29"
    assert rows[0]["likes"] == 0
    assert rows[0]["comments"] is None
    assert rows[1]["views"] is rows[1]["comments"] is None
    assert summary["total_likes"] == 5


@pytest.mark.parametrize("text, expected", [
    ('- **Spoken Hook:** "What changed? The weather."', "question"),
    ("## Spoken Hook\n\n> A ticket arrived. Where to?", "statement"),
    ("- Hook: None (text only)", "no speech"),
    ("- **Spoken Hook:** <first sentence>", None),
    ("Talked about this hook? Maybe.", None),
    ("## Spoken Hook\n\n## Core Thesis\n\nWhat changed?", None),
    ("- **Spoken Hook:** unknown.", None),
    ("- **Spoken Hook:** “你呢？”", "question"),
    ("- **Spoken Hook:** Silent rooms make me nervous.", "statement"),
    ("- **Spoken Hook:** None of us expected that.", "statement"),
    ('- **Spoken Hook:** "What?!"', "question"),
])
def test_hook_reads_the_first_recorded_sentence(text: str, expected: str | None) -> None:
    assert _extract_hook(text) == expected


def test_analysis_prompt_stays_aligned_with_the_standalone_template() -> None:
    template = EXAMPLES.parent / "prompts" / "reel_analysis.md"
    assert REEL_ANALYSIS_TEMPLATE in template.read_text(encoding="utf-8")
    prompt = profile_workflow_prompt("@test")
    for tool in ("prepare_profile", "save_reel_analysis", "plan_reel", "compare_hooks"):
        assert tool in prompt


def _catalog(root: Path, entries: list[dict], notes: dict[str, str] | None = None) -> dict:
    video = root / "videos" / "demo"
    video.mkdir(parents=True, exist_ok=True)
    (video / "metadata_summary.json").write_text(json.dumps(entries), encoding="utf-8")
    results = root / "results" / "demo"
    results.mkdir(parents=True, exist_ok=True)
    for key, note in (notes or {}).items():
        (results / f"{key}.md").write_text(note, encoding="utf-8")
    return aggregate_profile_stats("demo", data_dir=root)


def test_missing_measurements_never_enter_rankings_or_rate_denominators(tmp_path: Path) -> None:
    rows = [
        {"id": "R1", "views": 100, "likes": 9, "comments": 1, "date": "2026-01-01"},
        {"id": "R2", "views": 0, "likes": 1000, "comments": 200, "date": "invalid"},
        {"id": "R3", "views": 400, "likes": 10, "comments": None},
        {"id": "R4", "views": 300, "likes": 0, "comments": 0, "date": "2026-01-08"},
        {"id": "R5"},
    ]
    stats = _catalog(tmp_path, rows, {"R1": "Category: parks", "R3": "Category: food", "R4": " "})
    assert stats["analyzed_reels"] == 2
    assert stats["coverage"]["engagement"] == 2
    assert stats["overall"]["engagement_views"] == 400
    assert stats["overall"]["engagement_rate_pct"] == 2.5
    assert stats["overall"]["median_views"] == 300
    assert stats["reels_per_week"] == 2
    assert [r["id"] for r in stats["bottom_5_by_views"]] == ["R1", "R4", "R3"]
    assert [r["eng_rate"] for r in stats["top_5_by_engagement"]] == [10, 0]
    report = render_markdown_report(stats)
    assert "Top Discovery Category" not in report
    assert "Public engagement rate | 2.5% | 2" in report
    assert "too little evidence" in report


def test_no_data_is_not_reported_as_poor_performance(tmp_path: Path) -> None:
    assert "Add reel URLs" in render_markdown_report(_catalog(tmp_path, []))
    stats = _catalog(tmp_path, [{"id": "R1"}])
    assert stats["top_5_by_engagement"] == []
    assert stats["overall"]["engagement_rate_pct"] is None
    assert "Public engagement rate | — | 0" in render_markdown_report(stats)


def test_archive_fallback_is_read_only(tmp_path: Path) -> None:
    base = tmp_path / "videos" / "demo"
    base.mkdir(parents=True)
    (base / "R1.mp4").write_bytes(_movie(0, 38500))
    stats = _catalog(tmp_path, [{"id": "R1", "duration_s": None}])
    assert stats["overall"]["median_duration_s"] == 38.5
    assert stats["by_duration"][0]["duration_band"] == "30–42 s"
    assert json.loads((base / "metadata_summary.json").read_text(encoding="utf-8"))[0]["duration_s"] is None


def _example(root: Path) -> str:
    """Fictional example with one outlier, a hidden count and an unobserved view total."""
    rows = []
    notes = {}
    examples = [
        ("parks", True, 36, 5200, 244, 16),
        ("food", False, 27, 3400, 189, 15),
        ("parks", True, 38, 6100, 327, 23),
        ("food", False, 28, 3700, 200, None),
        ("parks", False, 31, 4100, 227, 19),
        ("trains", True, 49, 31000, 963, 29),
        ("food", True, 29, 4900, 248, 21),
        ("parks", False, 35, None, 103, 4),
    ]
    for i, (category, question, seconds, views, likes, comments) in enumerate(examples, start=1):
        rid = f"Sample{i}"
        rows.append({
            "id": rid, "date": f"2026-03-{2 * i:02}", "duration_s": seconds,
            "views": views, "likes": likes, "comments": comments,
        })
        opening = "What did we miss?" if question else "The shortcut was longer."
        notes[rid] = f"- **Spoken Hook:** {opening}\n- **Category:** `{category}`"
    stats = _catalog(root, list(reversed(rows)), notes)
    return render_markdown_report(stats, display_name="City walks (fictional example)")


def test_sample_report_is_reproducible(tmp_path: Path) -> None:
    report = _example(tmp_path)
    assert "Questions had 5,650 median views (n=4)" in report
    assert "Top Discovery Category:** `parks`" in report
    assert report == (EXAMPLES / "sample_report.md").read_text(encoding="utf-8")
