"""Portable shoot sheets and editing sidecars. No media or source paths are embedded."""

from __future__ import annotations

import io
import json
import re
import zipfile
from html import escape
from pathlib import Path

from .captions import srt
from .planner import Plan


def reel_name(plan: Plan) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", plan["title"].casefold())[:55].strip("-")
    return f"{name or 'reel'}-{plan['variant'].lower()}"


def shoot_sheet(plan: Plan) -> str:
    """A printable offline page that can also be read on a phone."""
    title = escape(plan["title"])
    shots = []
    clip = 0
    kinds = {"title": "Series", "eye": "Eye contact", "close": "Final line", "hold": "Hold"}
    for shot in plan["shots"]:
        if shot["kind"] == "broll":
            clip += 1
        label = kinds.get(shot["kind"], f"Clip {clip:02}")
        start, end = shot["start"], shot["end"]
        line = " ".join(w["word"] for w in plan["words"] if start <= w["start"] < end)
        shots.append(f'<tr><td>{start:.1f}–{end:.1f}s</td><td><b>{label}</b><br>'
                     f'{escape(shot["label"])}</td><td>{escape(line)}</td></tr>')
    checks = "".join(
        f'<li><b>{escape(c["title"])}</b> &nbsp; {escape(c["message"])}</li>'
        for c in plan["checks"] if c["level"] != "good"
    )
    other = plan["brief"]["alt_hook" if plan["variant"] == "A" else "hook"]
    alternate = f"<p>Other opening card &nbsp; {escape(other)}</p>" if other else ""
    question = escape(plan["question"]) or "Write one question a viewer could answer from experience."
    speech = escape(" ".join(w["word"] for w in plan["words"]))
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Shoot sheet</title>
<style>
body{{margin:4vw auto;padding:0 5%;max-width:920px;background:#fffdf6;color:#242623;
font:16px/1.5 system-ui,sans-serif}}header{{border-bottom:1px solid;padding-bottom:1em}}
small,h2{{font:700 .8em system-ui;letter-spacing:.09em;text-transform:uppercase;color:#365849}}
h1,blockquote{{font:normal clamp(1.6rem,5vw,2.75rem)/1.14 Georgia,serif;margin:.4em 0}}
h2{{margin-top:2em}}blockquote{{border-left:4px solid #c86032;padding-left:.6em;font-size:1.6em}}
p,td,li,blockquote,h1{{overflow-wrap:anywhere}}.read{{font:1.35em/1.6 Georgia,serif}}
table{{border-collapse:collapse;width:100%;font-size:.92em}}td,th{{border-top:1px solid #c8cec7;
text-align:left;vertical-align:top;padding:.65em .4em}}td:first-child{{font-variant-numeric:tabular-nums}}
td:nth-child(2){{width:40%}}tr,li{{break-inside:avoid}}h2{{break-after:avoid}}
@media print{{body{{font-size:10pt;background:white;margin:0;padding:0}}h1{{font-size:22pt}}}}
</style>
<header><small>Reel Studio &nbsp; / &nbsp; {escape(plan["series"]) or "Shoot sheet"}</small>
<h1>{title}</h1>{plan["word_count"]} words &nbsp; · &nbsp; {plan["duration_s"]:.1f}s including hold
&nbsp; · &nbsp; {plan["wpm"]} rehearsal wpm &nbsp; · &nbsp; {plan["timing"]} caption timing</header>
<h2>Opening card {plan["variant"]}</h2><blockquote>{escape(plan["hook"])}</blockquote>{alternate}
<h2>Read aloud</h2><p class="read">{speech}</p>
<p>Record vertically in soft side light with a quiet background. Keep the mic below your chin.
Start on the first word. Stay with the lens for one second after the last line.</p>
<h2>Film in this order</h2>
<p>Keep the presenter visible below the top inset. Use original, wordless cutaways.
The series, turning point and closing line play directly to camera.</p>
<table><thead><tr><th>Time</th><th>Picture</th><th>Voice</th></tr></thead><tbody>{"".join(shots)}</tbody></table>
<h2>Review before sharing</h2><ul>{checks}
<li>Play once muted to check the opening card and caption placement, then listen for clipped words.</li>
<li>For a card test, keep the rest of the edit fixed. Compare both versions over the same interval.</li></ul>
<h2>Pinned comment</h2><p>{question}</p></html>
"""


def kit_bytes(plan: Plan) -> bytes:
    """Build a round-trippable brief, printable sheet, sidecars and measurement template."""
    output = io.BytesIO()
    variant = {"duration_s": plan["duration_s"], "reach": None, "avg_watch_s": None}
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in (
            ("brief", plan["brief"]),
            ("plan", plan),
            ("results", {"a": variant, "b": variant}),
        ):
            archive.writestr(f"{name}.json", json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        archive.writestr("shoot.html", shoot_sheet(plan))
        archive.writestr("captions.srt", srt(plan["captions"]))
        archive.writestr("post.txt", plan["post_caption"] + "\n")
        archive.writestr("script.txt", plan["script"] + "\n")
    return output.getvalue()


def write_kit(plan: Plan, target: Path, *, overwrite: bool = False) -> Path:
    if target.suffix.lower() != ".zip":
        raise ValueError("Choose a .zip destination for the shoot kit.")
    bundle = kit_bytes(plan)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb" if overwrite else "xb") as file:
        file.write(bundle)
    return target
