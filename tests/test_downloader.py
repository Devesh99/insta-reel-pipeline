"""Offline coverage of URL validation, manifest edits and resumable batches."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from insta_reel_pipeline import downloader
from insta_reel_pipeline.metadata import build_metadata_summary

LINK = "https://www.instagram.com/reel/ID1/"


@pytest.fixture(autouse=True)
def process(monkeypatch: pytest.MonkeyPatch) -> Mock:
    fake = Mock(side_effect=AssertionError("Unexpected downloader invocation"))
    monkeypatch.setattr(downloader.subprocess, "run", fake)
    return fake


@pytest.mark.parametrize("raw", [
    "https://example.com/instagram.com/owner/",
    "https://evilinstagram.com/owner/",
    "http://instagram.com@invalid.example/owner",
    "www.instagram.com/reel/ID1",
    "https://www.instagram.com/owner/reel/ID1",
    "https://www.instagram.com/accounts/login",
    "owner.", "con.txt", "LPT1", "a..b", "two/parts", "@@owner",
])
def test_profiles_must_be_handles_or_valid_profile_links(raw: str) -> None:
    with pytest.raises(ValueError):
        downloader.normalize_handle(raw)


@pytest.mark.parametrize("raw", [
    "https://instagram.com.evil.test/reel/ID1/",
    "https://invalid.example/?redirect=https://www.instagram.com/reel/ID1/",
    "https://www.instagram.com@invalid.example/reel/ID1/",
    "https://name:password@instagram.com/reel/ID1/",
    "https://www.instagram.com:8080/reel/ID1/",
    "https://[invalid/reel/ID1/",
    "https://www.insta\ngram.com/reel/ID1/",
    "ftp://instagram.com/reel/ID1/",
    "https://www.instagram.com/share/reel/ID1/",
    "https://www.instagram.com/reels/audio/",
    "https://www.instagram.com/reel/ID1.mov",
    "https://www.instagram.com/reel/ID1/more",
    "https://www.instagram.com/reel/ID1%2Ffake",
    "https://www.instagram.com/../reel/ID1/",
    "https://www.instagram.com/reel/AUX/",
    "--option https://www.instagram.com/reel/ID1",
])
def test_bad_links_are_rejected_before_download(raw: str, tmp_path: Path, process: Mock) -> None:
    assert downloader.extract_reel_id(raw) is None
    assert downloader.download_reel(raw, "creator", data_dir=tmp_path)["success"] is False
    assert not (tmp_path / "videos").exists()
    process.assert_not_called()


def test_normalization_supports_mobile_links_and_post_paths() -> None:
    assert downloader.normalize_handle("www.instagram.com/@first.last/reels/?a=1") == "first.last"
    assert downloader.clean_instagram_url(
        "http://m.instagram.com/first.last/reels/Ab_c-9?igsh=private#more"
    ) == "https://instagram.com/first.last/reel/Ab_c-9/"
    assert downloader.extract_reel_id("instagram.com/p/P12") == "P12"
    assert downloader.extract_reel_id("https://Instagram.com/tv/TV1/") == "TV1"


def test_merge_preserves_zero_and_distinguishes_missing_views(tmp_path: Path) -> None:
    other = LINK.replace("ID1", "ID2")
    res = downloader.create_manifest("creator", [{"url": LINK, "views": "1,000"}, other], tmp_path)
    path = Path(res["manifest_path"])
    original = json.loads(path.read_text(encoding="utf-8"))
    original["note"] = "Keep this note."
    path.write_text(json.dumps(original), encoding="utf-8-sig")
    downloader.create_manifest("creator", [LINK, {"url": other, "views": None}], tmp_path)
    merged = downloader.read_manifest(path)
    assert merged["note"] == "Keep this note."
    assert [r["views"] for r in merged["reels"]] == [1000, None]

    downloader.create_manifest("creator", [{"url": LINK, "views": 0}, LINK], tmp_path)
    assert [r["views"] for r in downloader.read_manifest(path)["reels"]] == [0, None]
    for rid in ("ID1", "ID2"):
        (path.parent / f"{rid}.info.json").write_text('{"view_count": 300}', encoding="utf-8")
    result = build_metadata_summary("creator", tmp_path)
    assert result["total_views"] == 300
    rows = json.loads(Path(result["summary_path"]).read_text(encoding="utf-8"))
    assert {r["id"]: r["views"] for r in rows} == {"ID1": 0, "ID2": 300}


def test_create_rejects_all_bad_entries_without_erasing_existing_file(tmp_path: Path) -> None:
    result = downloader.create_manifest("creator", [LINK, {"url": LINK, "views": -1}], tmp_path)
    assert result["success"] and result["skipped_invalid"] == [LINK]
    path = Path(result["manifest_path"])
    before = path.read_bytes()
    bad = downloader.create_manifest("creator", [{"url": LINK, "views": 1.1}], tmp_path)
    assert not bad["success"] and "whole" in bad["error"]
    assert path.read_bytes() == before

    path.write_text("{incomplete", encoding="utf-8")
    failed = downloader.create_manifest("creator", [LINK], tmp_path)
    assert not failed["success"] and "line 1" in failed["error"]
    assert path.read_text(encoding="utf-8") == "{incomplete"


@pytest.mark.parametrize("problem", [
    None, {}, {"url": 123}, {"id": "MISMATCH", "url": LINK},
    {"url": "https://invalid.example/reel/ID1"},
    {"url": LINK, "views": -1}, {"url": LINK, "views": True},
])
def test_bad_last_entry_prevents_all_requests(problem: object, tmp_path: Path, process: Mock) -> None:
    path = tmp_path / "reels.json"
    path.write_text(json.dumps({"profile": "creator", "reels": [{"url": LINK}, problem]}), encoding="utf-8")
    result = downloader.download_from_manifest(path, data_dir=tmp_path)
    assert result["success"] is False
    assert "entry 2" in result["error"]
    assert "failed" not in result
    process.assert_not_called()


def test_unusable_manifests_and_delays_return_helpful_errors(tmp_path: Path, process: Mock) -> None:
    path = tmp_path / "reels.json"
    assert "Cannot read" in downloader.download_from_manifest(path)["error"]
    for text in (b"{", b"[]", b"{}", b'{"profile":"demo","reels":[]}', b"\xff"):
        path.write_bytes(text)
        assert downloader.download_from_manifest(path)["error"]
    path.write_text(json.dumps({"reels": [LINK]}), encoding="utf-8")
    assert "profile" in downloader.download_from_manifest(path)["error"]
    for invalid in (-0.1, float("nan"), float("inf")):
        failed = downloader.download_from_manifest(path, profile="creator", sleep_seconds=invalid)
        assert "delay" in failed["error"]
    process.assert_not_called()


def test_offline_batch_skips_downloaded_reels_and_reports_failures(
    tmp_path: Path, process: Mock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    delay = Mock()
    monkeypatch.setattr(downloader.time, "sleep", delay)
    urls = [LINK.replace("ID1", f"ID{i}") for i in range(1, 5)]
    manifest = tmp_path / "custom.json"
    manifest.write_text(json.dumps({"reels": [*urls, {"url": urls[-1]}]}), encoding="utf-8")
    directory = tmp_path / "videos" / "creator"
    directory.mkdir(parents=True)
    (directory / "ID1.mov").write_bytes(b"cached")

    def run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[-1] == urls[1]:
            return subprocess.CompletedProcess(cmd, 1, stderr="Post unavailable")
        if cmd[-1] == urls[2]:
            raise OSError("Download unavailable")
        (directory / "ID4.webm").write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0)

    process.side_effect = run
    result = downloader.download_from_manifest(manifest, "@creator", tmp_path, sleep_seconds=0.5)
    assert (result["total"], result["ok"], result["skipped"], result["failed"]) == (4, 2, 1, 2)
    assert not result["success"] and "2 of 4" in result["error"]
    assert result["results"][0]["skipped"]
    assert "Post unavailable" in result["results"][1]["error"]
    assert result["results"][-1]["video_path"].endswith("ID4.webm")
    assert delay.call_count == 2
    assert process.call_count == 3


def test_overwrite_reaches_yt_dlp_without_url_parameters(tmp_path: Path, process: Mock) -> None:
    target = tmp_path / "videos" / "creator"
    target.mkdir(parents=True)
    (target / "ID1.mp4").write_bytes(b"old")
    process.side_effect = None
    process.return_value = subprocess.CompletedProcess([], 0)
    result = downloader.download_reel(LINK + "?igsh=private", "creator", tmp_path, overwrite=True)
    cmd = process.call_args.args[0]
    assert result["success"] and not result["skipped"]
    assert "--force-overwrites" in cmd
    assert "--cookies-from-browser" not in cmd
    assert cmd[-1] == LINK
