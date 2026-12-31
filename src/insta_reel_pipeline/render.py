"""Render a local talking-head edit from a reel plan, without a shell or network."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import imageio_ffmpeg
from PIL import Image, ImageOps

from ._overlays import caption_track, cards
from .planner import retime_plan

FPS = 30
SAMPLES = 48000 // FPS
VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm", "-threads", "2"]
_NORM = "loudnorm=I=-16:TP=-1.5:LRA=11"
_RESAMPLE = "aresample=48000:first_pts=0"


def media_status() -> dict:
    """Locate the bundled executable or the user's IMAGEIO_FFMPEG_EXE override."""
    try:
        binary = imageio_ffmpeg.get_ffmpeg_exe()
        version = imageio_ffmpeg.get_ffmpeg_version()
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        return {"available": False, "ffmpeg": "", "error": "Install FFmpeg or set IMAGEIO_FFMPEG_EXE."}
    return {"available": True, "ffmpeg": binary, "version": version, "error": ""}


def _run(
    args: list[str], task: str, *, quiet: bool = False, cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-nostats"]
    if quiet:
        cmd.extend(["-loglevel", "error"])
    try:
        result = subprocess.run(
            cmd + args, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", timeout=1800,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"Could not {task}. Check FFmpeg and the input files.") from exc
    if result.returncode:
        if "matches no streams" in result.stderr and "0:a" in result.stderr:
            raise ValueError("The talking-head video needs a voice track.")
        raise ValueError(f"Could not {task}. {result.stderr.strip()[-500:]}")
    return result


def _local_file(path: Path, allowed: set[str]) -> Path:
    path = Path(path).expanduser()
    if str(path).startswith(("//", "\\\\")) or path.suffix.lower() not in allowed:
        raise ValueError("Choose a local file ending in " + ", ".join(sorted(allowed)) + ".")
    if not path.is_file():
        raise ValueError(f"Media file not found: {path.name}")
    return path.resolve()


def _scan(source: Path) -> tuple[float, list[tuple[float, float]], bool]:
    """Measure the actual decoded audio, including delay relative to the first picture."""
    result = _run([
        *_INPUT, "-i", str(source), "-map", "0:a:0", "-af",
        f"{_RESAMPLE},highpass=f=80,silencedetect=noise=-38dB:d=0.07",
        "-progress", "pipe:1", "-f", "null", "-",
    ], "read the voice track")
    video = re.search(r"Stream #0:.*?Video:.*", result.stderr)
    if not video:
        raise ValueError("Choose a talking-head video with picture and sound.")
    hdr = bool(re.search("smpte2084|arib-std-b67", video.group()))
    progress = re.findall(r"^out_time_us=(\d+)", result.stdout, re.M)
    length = int(progress[-1]) / 1_000_000 if progress else 0
    starts = re.findall(r"silence_start: ([\d.eE+-]+)", result.stderr)
    ends = re.findall(r"silence_end: ([\d.eE+-]+)", result.stderr)
    gaps = [(float(start), float(end)) for start, end in zip(starts, ends)]
    if length < 1:
        raise ValueError("Choose a video with at least one second of speech.")
    if gaps and gaps[0][0] < 0.01 and gaps[0][1] >= length - 0.01:
        raise ValueError("No audible voice detected. Check the recording volume and microphone.")
    return length, gaps, hdr


@dataclass(frozen=True)
class _Edit:
    speech_frames: int
    cuts: list[tuple[int, int]]

    def remap(self, seconds: float) -> float:
        """Transform a source timestamp through the same whole-frame cuts as the AV."""
        frame = seconds * FPS
        removed = sum(max(0, min(frame, end) - start) for start, end in self.cuts)
        return round(min(frame - removed, self.speech_frames) / FPS, 6)

    def select(self, media: str) -> str:
        if not self.cuts:
            return ""

        def skip(cuts: list[tuple[int, int]]) -> str:
            # A single sum of hundreds of pauses exceeds FFmpeg's expression
            # nesting limit. Binary search also keeps long takes cheap to decode.
            if len(cuts) <= 8:
                return "+".join(f"between(n,{a},{b - 1})" for a, b in cuts)
            mid = len(cuts) // 2
            return f"if(lt(n,{cuts[mid][0]}),{skip(cuts[:mid])},{skip(cuts[mid:])})"

        return f"{media}select='not({skip(self.cuts)})',"


def _edit(length: float, gaps: list[tuple[float, float]], trim: bool, words: list[dict]) -> _Edit:
    """Keep a short natural pause. Cuts use exact 30 fps/1,600 sample boundaries."""
    frames = math.ceil(length * FPS)
    end = frames
    cuts: list[tuple[int, int]] = []
    if words and (words[0]["start"] < 0 or words[-1]["end"] > length + 0.04):
        raise ValueError("Word timings extend beyond the recording. Use timestamps from this take.")
    for start, stop in gaps:
        if stop >= length - 0.01:
            # Keep a real gaze when available. Only clone the last frame if needed.
            end = min(frames, math.ceil(start * FPS) + 1)
            if words:
                end = max(end, min(frames, math.ceil(words[-1]["end"] * FPS)))
            if not trim:
                end = max(end, frames - FPS)
        elif trim and start < 0.01:
            first = min(stop, words[0]["start"]) if words else stop
            if first * FPS >= 1:
                cuts.append((0, int(first * FPS)))
        elif trim and stop - start > 0.25:
            a, b = math.ceil(start * FPS) + 3, math.floor(stop * FPS) - 3
            # A quiet syllable can look like digital silence. Never cut a marked word.
            if a < b and not any(w["start"] < b / FPS and w["end"] > a / FPS for w in words):
                cuts.append((a, b))
    speech = end - sum(b - a for a, b in cuts)
    if not FPS <= speech <= 180 * FPS:
        raise ValueError("Use a take with 1–180 seconds of speech after trimming.")
    return _Edit(speech, cuts)


def _voice(source: Path, edit: _Edit, frames: int) -> str:
    """Measure the *edited* track for two-pass loudness normalization."""
    chain = (
        f"{_RESAMPLE},asetnsamples=n={SAMPLES}:p=1,{edit.select('a')}asetpts=N/SR/TB,"
        f"atrim=end_sample={edit.speech_frames * SAMPLES},highpass=f=80,"
        "equalizer=f=3000:t=q:w=1:g=2"
    )
    analysis = _run([
        *_INPUT, "-i", str(source), "-map", "0:a:0", "-af", f"{chain},{_NORM}:print_format=json",
        "-f", "null", "-",
    ], "measure the edited voice")
    match = re.search(r'\{\s*"input_i".*?\}', analysis.stderr, re.S)
    norm = _NORM
    if match:
        stats = json.loads(match.group())
        params = {f"measured_{key}": float(stats[f"input_{key}"]) for key in ("i", "tp", "lra", "thresh")}
        params["offset"] = float(stats["target_offset"])
        if all(math.isfinite(x) for x in params.values()):
            norm += "".join(f":{k}={v}" for k, v in params.items())
    return (
        f"{chain},{norm},aresample=48000,"
        f"afade=t=out:st={edit.speech_frames / FPS - 0.01:.6f}:d=0.01,"
        f"apad=whole_len={frames * SAMPLES},atrim=end_sample={frames * SAMPLES}"
    )


def _fit(width: int, height: int) -> str:
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1"
    )


def _visible(frames: int, enter: bool, leave: bool) -> str:
    filters = f"format=yuva420p,tpad=stop_mode=clone:stop={frames},trim=end_frame={frames}"
    fade = min(9, max(1, frames // 2))
    if enter:
        filters += f",fade=t=in:n={fade}:alpha=1"
    if leave:
        filters += f",fade=t=out:s={frames - fade}:n={fade}:alpha=1"
    return filters


def _still(path: Path, target: Path, width: int, height: int) -> Path:
    # Decode actual image files, not a path interpreted by FFmpeg as an image sequence.
    try:
        with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            ImageOps.fit(image, (width, height), Image.Resampling.LANCZOS).save(target)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Could not read image {path.name}. Choose a JPEG, PNG or WebP.") from exc
    return target


def _montage(
    files: list[Path], shots: list[dict], args: list[str], graph: list[str],
    root: Path, width: int, height: int, focus_y: float,
) -> str:
    """Build one alpha track. Clips cut directly within a run and fade at its edges."""
    box = 2 * round(height * 0.21)
    panels = [(round(s["start"] * FPS), round(s["end"] * FPS)) for s in shots if s["kind"] == "broll"]
    if not files or not panels:
        return ""

    # Decode each clip once. A single 4K phone recording can be reused across
    # dozens of shots. Share the smaller cropped frames, not dozens of decoders.
    sources: dict[Path, list[int]] = {}
    for i in range(len(panels)):
        sources.setdefault(files[i % len(files)], []).append(i)
    for path, positions in sources.items():
        index = args.count("-i")
        if path.suffix.lower() in IMAGE_TYPES:
            png = _still(path, root / f"photo{index}.png", width, box)
            args.extend(["-f", "png_pipe", "-i", png.name])
        else:
            longest = max(panels[i][1] - panels[i][0] for i in positions)
            args.extend([*_INPUT, "-t", f"{longest / FPS:.6f}", "-i", str(path)])
        labels = "".join(f"[shot{i}]" for i in positions)
        graph.append(
            f"[{index}:v:0]setpts=PTS-STARTPTS,fps={FPS}:round=up,{_fit(width, box)},"
            f"format=yuva420p,split={len(positions)}{labels}"
        )

    runs: list[tuple[int, int]] = []
    segments = []
    cursor = 0
    for i, (a, b) in enumerate(panels):
        if a > cursor:
            graph.append(f"color=black@0:s={width}x{box}:r={FPS},format=yuva420p,trim=end_frame={a-cursor}[gap{i}]")
            segments.append(f"[gap{i}]")
        enter = a > cursor
        leave = i == len(panels) - 1 or panels[i + 1][0] != b
        if enter or not runs:
            runs.append((a, b))
        else:
            runs[-1] = (runs[-1][0], b)
        graph.append(f"[shot{i}]{_visible(b - a, enter, leave)}[clip{i}]")
        segments.append(f"[clip{i}]")
        cursor = b
    graph.append(f"{''.join(segments)}concat=n={len(segments)}:v=1:a=0,setpts=N/({FPS}*TB)[art]")

    # Ease the original crop down as the panel appears. No squashing or double image.
    shift = 2 * round(min(box, max(0, (0.5 - focus_y) * height)) / 2)
    if not shift:
        return ""
    ramps = []
    for start, end in runs:
        fade = min(9, max(1, (end - start) // 2))
        first = f"clip((n-{start})/{fade},0,1)*" if start else ""
        ramps.append(f"{first}clip(({end}-n)/{fade},0,1)")
    return (
        f",pad=iw:ih+{shift}:0:{shift},fillborders=top={shift}:mode=mirror,"
        f"crop=iw:{height}:0:'{shift}*(0.5+0.5*cos(PI*({'+'.join(ramps)})))'"
    )


def _graph(
    source: Path, files: list[Path], plan: dict, root: Path, edit: _Edit,
    width: int, height: int, frames: int, focus_y: float, hdr: bool,
) -> tuple[list[str], str]:
    args = [*_INPUT, "-i", str(source)]
    graph = [f"[0:a:0]{_voice(source, edit, frames)}[voice]"]
    reposition = _montage(files, plan["shots"], args, graph, root, width, height, focus_y)
    grade = (
        "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
        "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
    ) if hdr else ""
    graph.append(
        f"[0:V:0]fps={FPS}:start_time=0,tpad=stop_mode=clone:stop={frames},"
        f"{edit.select('')}trim=end_frame={frames},setpts=N/({FPS}*TB),{_fit(width, height)},"
        f"{grade}format=yuv420p,eq=contrast=1.025:brightness=-0.012:saturation=0.99,"
        f"colorchannelmixer=rr=1.04:bb=0.96,format=yuv420p,vignette=angle=PI/11:dither=0"
        f"{reposition}[presenter]"
    )
    base = "presenter"
    if files and any(s["kind"] == "broll" for s in plan["shots"]):
        graph.append("[presenter][art]overlay=eof_action=pass[split]")
        base = "split"
    for i, (path, y, start, end) in enumerate(cards(plan, root, width)):
        index = args.count("-i")
        args.extend(["-f", "png_pipe", "-i", path.name])
        first = round(start * FPS)
        count = max(1, round(end * FPS) - first)
        graph.append(
            f"[{index}:v:0]fps={FPS}:round=up,{_visible(count, first > 0, True)},"
            f"setpts=(N+{first})/({FPS}*TB)[card{i}]"
        )
        graph.append(f"[{base}][card{i}]overlay=y=H*{y}-h/2:eof_action=pass[text{i}]")
        base = f"text{i}"
    if plan["captions"]:
        index = args.count("-i")
        track = caption_track(plan["captions"], root, width, FPS)
        # Only generated PNG names enter this list. Keep it relative since FFmpeg
        # parses a '#' in its parent folder (e.g. a Windows sandbox) as a fragment.
        args.extend(["-protocol_whitelist", "file", "-f", "concat", "-safe", "0", "-i", track.name])
        graph.append(f"[{index}:v:0]fps={FPS},format=yuva420p[lines]")
        graph.append(f"[{base}][lines]overlay=y=H*0.8-h/2:eof_action=pass[subtitled]")
        base = "subtitled"
    graph.append(f"[{base}]fade=t=out:s={frames - 10}:n=9,format=yuv420p[video]")
    return args, ";\n".join(graph)


def _publish(movie: Path, output: Path, overwrite: bool) -> None:
    if overwrite:
        movie.replace(output)
        return
    try:
        os.link(movie, output)
    except FileExistsError:
        raise
    except OSError:
        # FAT and some removable drives do not support hard links.
        with movie.open("rb") as src, output.open("xb") as dest:
            shutil.copyfileobj(src, dest)


def render_reel(
    plan: dict,
    source: Path,
    output: Path,
    *,
    broll: list[Path] | None = None,
    preview: bool = False,
    trim: bool = True,
    overwrite: bool = False,
    focus_y: float | None = None,
) -> dict:
    """Render an MP4 and return the actual timeline, including any silence edits.

    focus_y is the eye height in the center-cropped 9:16 recording (top 0, bottom 1).
    All source media is read-only. The original recording supplies the only audio.
    """
    if focus_y is None:
        focus_y = plan.get("brief", plan).get("focus_y", 0.32)
    if not 0 <= focus_y <= 1:
        raise ValueError("Set focus_y between 0 (top) and 1 (bottom).")
    if len(broll or []) > 24:
        raise ValueError("Choose up to 24 B-roll files.")
    source = _local_file(source, VIDEO_TYPES)
    files = [_local_file(p, VIDEO_TYPES | IMAGE_TYPES) for p in broll or []]
    target = Path(output).expanduser().absolute()
    if target.suffix.lower() != ".mp4" or str(target).startswith(("//", "\\\\")):
        raise ValueError("Choose a local .mp4 output path.")
    if target.resolve() in [source, *files]:
        raise ValueError("Choose a separate output file. Source media is never overwritten.")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target.name} already exists. Choose another name or request overwrite.")
    status = media_status()
    if not status["available"]:
        raise ValueError(status["error"])
    length, gaps, hdr = _scan(source)
    words = plan["words"] if plan.get("timing") == "aligned" else []
    edit = _edit(length, gaps, trim, words)
    remapped = [
        {**w, "start": edit.remap(w["start"]), "end": edit.remap(w["end"])} for w in words
    ]
    final = retime_plan(
        plan, edit.speech_frames / FPS, words=remapped or None,
        pauses=[(edit.remap(a), edit.remap(b)) for a, b in gaps],
    )
    frames = round(final["duration_s"] * FPS)
    width, height = (360, 640) if preview else (1080, 1920)
    warnings = []
    if not 0.08 <= focus_y <= 0.5:
        warnings.append("Check the crop. For clear eyes and lips, film with eyes 8–50% from the top.")
    if not words:
        wpm = round(final["word_count"] * 60 / final["speech_s"])
        if wpm > 250 or wpm < 80:
            warnings.append(
                f"Check the recording against your script. {final['word_count']} words in "
                f"{final['speech_s']:.1f}s implies {wpm} words per minute."
            )
        warnings.append("Caption timing is estimated. Check lip sync or supply word timestamps from this take.")
    slots = sum(s["kind"] == "broll" for s in final["shots"])
    if not files:
        warnings.append("No B-roll supplied. The presenter stays full frame.")
    elif slots > len(files):
        warnings.append(f"Reusing {len(files)} B-roll files in order across {slots} shots.")
    elif slots < len(files):
        warnings.append(f"Using the first {slots} of {len(files)} B-roll files.")

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".reel-") as tmp:
        root = Path(tmp)
        movie = root / "export.mp4"
        args, graph = _graph(source, files, final, root, edit, width, height, frames, focus_y, hdr)
        # Long plans can exceed the Windows command-line limit.
        script = root / "filters.txt"
        script.write_text(graph, encoding="ascii")
        major = re.match(r"\d+", status["version"])
        flag = "-filter_complex_script" if major and int(major.group()) < 7 else "-/filter_complex"
        _run([
            *args, "-filter_complex_threads", "3", flag, script.name,
            "-map", "[video]", "-map", "[voice]", "-map_metadata", "-1", "-map_chapters", "-1",
            "-c:v", "libx264", "-preset", "ultrafast" if preview else "medium",
            "-crf", "22" if preview else "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", movie.name,
        ], "render the video", quiet=True, cwd=root)
        if not movie.exists() or movie.stat().st_size < 1024:
            raise ValueError("The video could not be decoded. Check the recording and B-roll files.")
        _publish(movie, target, overwrite)
    return {
        "success": True, "output_path": str(target), "duration_s": final["duration_s"],
        "width": width, "height": height, "fps": FPS, "plan": final, "warnings": warnings,
        "source_duration_s": round(length, 3),
        "cuts": [{"start": round(a / FPS, 3), "end": round(b / FPS, 3)} for a, b in edit.cuts],
    }
