"""Offline integration checks using generated colors and a test tone, no camera files."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import imageio_ffmpeg
import pytest
from PIL import Image

from insta_reel_pipeline.planner import build_plan
from insta_reel_pipeline.render import FPS, _edit, _scan, media_status, render_reel


def _ffmpeg(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-nostats", *args],
        capture_output=True, check=True, timeout=90,
    )


def _take(path: Path, *, length: int = 9, voice: bool = True) -> None:
    # The green stripe marks a presenter's eye line in the source.
    args = ["-f", "lavfi", "-i", f"color=c=0x242424:s=180x320:r=30:d={length}"]
    if voice:
        args.extend([
            "-f", "lavfi", "-i", f"sine=f=500:d={length}:r=48000", "-af",
            "volume='if(between(t,0,0.5)+between(t,2,2.7)+gte(t,7.8),0,1)':eval=frame",
            "-c:a", "aac",
        ])
    _ffmpeg(
        *args, "-vf", "drawbox=x=0:y=96:w=iw:h=12:c=lime:t=fill",
        "-metadata", "title=private camera roll", "-c:v", "libx264", str(path),
    )


def _frame(movie: Path, t: float) -> Image.Image:
    result = _ffmpeg(
        "-ss", str(t), "-i", str(movie), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    )
    return Image.frombytes("RGB", (360, 640), result.stdout)


def _bright(frame: Image.Image, y: int, height: int) -> int:
    strip = frame.crop((0, y, frame.width, y + height)).convert("L")
    return sum(strip.histogram()[190:])


def test_edit_tracks_source_time_and_protects_words() -> None:
    gaps = [(0, 1), (2, 3), (4, 4.24), (5, 6), (7, 9)]
    edit = _edit(9, gaps, True, [{"start": 5.2, "end": 5.4}])
    assert edit.cuts == [(0, 30), (63, 87)]
    assert edit.remap(1.2) == 0.2
    assert edit.remap(5.2) == 3.4
    assert edit.speech_frames == 7 * FPS + 1 - 54
    uncut = _edit(9, gaps, False, [])
    assert not uncut.cuts
    assert uncut.speech_frames + FPS == 9 * FPS
    with pytest.raises(ValueError, match="beyond"):
        _edit(2, [], True, [{"start": 0, "end": 3}])


def test_preview_real_frames_audio_and_aligned_captions(tmp_path: Path) -> None:
    take = tmp_path / "a take's [01].mp4"
    still = tmp_path / "opening %.jpg"
    clip = tmp_path / "blue.mov"
    output = tmp_path / "my reel.mp4"
    _take(take)
    Image.new("RGB", (480, 318), "red").save(still)
    _ffmpeg(
        "-f", "lavfi", "-i", "color=blue:s=160x120:d=0.25",
        "-f", "lavfi", "-i", "sine=f=980:r=48000:d=0.25",
        "-c:v", "libx264", "-c:a", "aac", str(clip),
    )
    words = [
        {"word": "Opening.", "start": 0.55, "end": 1.2},
        {"word": "Middle.", "start": 3.2, "end": 4.2},
        {"word": "Turn.", "start": 5, "end": 5.5},
        {"word": "Finish.", "start": 7, "end": 7.75},
    ]
    plan = build_plan({
        "script": "Opening. Middle. Turn. Finish.",
        "series": "Evening notes", "series_italic": True,
        "hook": "“a thought” — it's 100% yours, [even] at 5:30.",
    }, words=words)
    result = render_reel(plan, take, output, preview=True, broll=[still, clip])
    assert result["success"] and result["width"] == 360 and result["height"] == 640
    assert result["source_duration_s"] == pytest.approx(9, abs=0.03)
    assert result["duration_s"] == pytest.approx(7.9, abs=0.12)
    assert len(result["cuts"]) == 2
    timeline = result["plan"]
    assert timeline["timing"] == "aligned"
    assert timeline["words"][0]["start"] == pytest.approx(0.05, abs=0.04)
    assert timeline["words"][1]["start"] == pytest.approx(2.25, abs=0.08)
    assert plan["words"] == words  # The user can reuse the source plan for another cut.
    assert not list(tmp_path.glob(".reel-*"))

    opening = _frame(output, 0.2)
    assert opening.getpixel((90, 245))[0] > 210  # Top art
    assert opening.getpixel((90, 320))[1] > 190  # Presenter reanchored below
    assert _bright(opening, 370, 110) > 1000  # Rounded card
    assert _bright(opening, 486, 50) > 15  # Subtitle
    assert _bright(_frame(output, 1.1), 486, 50) == 0  # Gap in marked words

    title = next(s for s in timeline["shots"] if s["kind"] == "title")
    cleared = _frame(output, (title["start"] + title["end"]) / 2)
    assert cleared.getpixel((90, 202))[1] > 190  # Returned to full frame
    assert _bright(cleared, 62, 80) > 50  # Series title
    assert _bright(cleared, 370, 110) == 0
    assert _frame(output, title["end"] + 0.7).getpixel((90, 145))[2] > 210  # Short clip held
    hold = _frame(output, timeline["speech_s"] + 0.35)
    assert hold.getpixel((90, 202))[1] > 190
    assert _bright(hold, 486, 50) == 0
    last = _frame(output, timeline["duration_s"] - 0.05)
    assert last.convert("L").getextrema()[1] < 15

    duration, silences, _ = _scan(output)
    assert duration == pytest.approx(timeline["duration_s"], abs=0.03)
    assert silences[0][0] > 1  # No remaining lead-in
    assert 0.16 < silences[0][1] - silences[0][0] < 0.27
    assert silences[-1][1] - silences[-1][0] >= 0.95
    assert b"private camera roll" not in output.read_bytes()


def test_delivery_encoding_and_no_overwrite(tmp_path: Path) -> None:
    take, output = tmp_path / "source.mp4", tmp_path / "edit.mp4"
    _take(take, length=2)
    plan = build_plan({"script": "A small moment."})
    result = render_reel(plan, take, output, trim=False)
    assert result["duration_s"] == pytest.approx(3, abs=0.04)
    assert result["cuts"] == []
    assert "estimated" in " ".join(result["warnings"])
    movie = output.read_bytes()
    assert movie.index(b"moov") < movie.index(b"mdat")
    info = _ffmpeg("-i", str(output), "-t", "0.1", "-f", "null", "-").stderr.decode()
    assert re.search(r"Video: h264.*yuv420p.*1080x1920.*30 fps", info)
    assert re.search(r"Audio: aac.*48000 Hz", info)
    with pytest.raises(FileExistsError):
        render_reel(plan, take, output)
    with pytest.raises(ValueError, match="separate"):
        render_reel(plan, take, take, overwrite=True)
    broken = tmp_path / "damaged.png"
    broken.write_bytes(b"not an image")
    with pytest.raises(ValueError, match="image"):
        render_reel(plan, take, output, broll=[broken], overwrite=True)
    assert output.read_bytes() == movie
    assert not list(tmp_path.glob(".reel-*"))


def test_actionable_input_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    take, output = tmp_path / "take.mp4", tmp_path / "out.mp4"
    _take(take, voice=False)
    plan = build_plan({"script": "Picture only."})
    with pytest.raises(ValueError, match="voice track"):
        render_reel(plan, take, output)
    with pytest.raises(ValueError, match="local"):
        render_reel(plan, tmp_path / "index.m3u8", output)
    with pytest.raises(ValueError, match="focus_y"):
        render_reel(plan, take, output, focus_y=float("nan"))
    with pytest.raises(ValueError, match="24"):
        render_reel(plan, take, output, broll=[take] * 25)
    # Even if the extension is misleading, FFmpeg may only demux local video.
    playlist = tmp_path / "playlist.mp4"
    playlist.write_text("ffconcat version 1.0\nfile take.mp4\n", encoding="ascii")
    with pytest.raises(ValueError, match="Could not read"):
        render_reel(plan, playlist, output)
    assert not output.exists()
    monkeypatch.setenv("IMAGEIO_FFMPEG_EXE", str(tmp_path / "missing-ffmpeg"))
    assert not media_status()["available"]
