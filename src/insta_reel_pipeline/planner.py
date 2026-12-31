"""Turn a spoken brief into one edit plan for rehearsal, the shoot kit and FFmpeg."""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .captions import Word, caption_cues, estimate_words, read_words, tokens

Plan = dict[str, Any]


class Brief(BaseModel):
    """Editable fields only. Output paths and source media never belong in a brief."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", strict=True)
    script: str = Field(min_length=1, max_length=4000, description="Spoken text only")
    title: str = Field(default="", max_length=100)
    series: str = Field(default="", max_length=60)
    series_italic: bool = False
    hook: str = Field(default="", max_length=160)
    alt_hook: str = Field(default="", max_length=160)
    variant: Literal["A", "B"] = "A"
    question: str = Field(default="", max_length=300)
    pivot: str = Field(default="", max_length=300, description="First words of the turning point")
    visuals: list[str] = Field(default_factory=list, max_length=24)
    wpm: int = Field(default=165, ge=100, le=220)
    focus_y: float = Field(default=0.32, ge=0, le=1)

    @field_validator("script", "title", "series", "hook", "alt_hook", "question", "pivot")
    @classmethod
    def tidy(cls, value: str) -> str:
        if any(not (ch.isprintable() or ch.isspace()) for ch in value):
            raise ValueError("Remove nonprinting characters.")
        return " ".join(value.split())

    @field_validator("visuals")
    @classmethod
    def trim_visuals(cls, values: list[str]) -> list[str]:
        if any(len(value) > 180 for value in values):
            raise ValueError("Keep each visual cue under 181 characters.")
        return [cls.tidy(value) for value in values if value]


def validate_brief(data: dict[str, Any] | Brief) -> Brief:
    try:
        return data if isinstance(data, Brief) else Brief.model_validate(data)
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        name = " ".join(map(str, issue["loc"])) or "brief"
        raise ValueError(f"Check {name}. {issue['msg']}") from None


def _phrase_index(words: list[Word], phrase: str) -> int | None:
    def normalize(value: str) -> str:
        return re.sub(r"[^\w]", "", value.casefold())

    wanted = [normalize(word) for word in tokens(phrase)]
    if not wanted:
        return None
    actual = [normalize(item["word"]) for item in words]
    return next((i for i in range(len(actual)) if actual[i:i + len(wanted)] == wanted), None)


def _shot_list(
    brief: Brief, words: list[Word], speech_s: float, pivot: int | None,
) -> list[Plan]:
    shots: list[Plan] = []

    def add(kind: str, end: float, label: str) -> None:
        start = shots[-1]["end"] if shots else 0
        end = round(end, 3)
        if end > start:
            shots.append({"kind": kind, "start": start, "end": end, "label": label})

    def montage(end: float) -> None:
        start = shots[-1]["end"]
        span = end - start
        count = max(1, round(span / 3.05), math.ceil(span / 3.7))
        for n in range(1, count + 1):
            add("broll", start + n * span / count, "")

    # Keep the full opening for a normal essay. Compress it on short camera tests.
    add("broll", min(4.5, speech_s * 0.24), "")
    if speech_s >= 6:
        add("title", min(8.0, speech_s * 0.4), brief.series or "Look into the lens")
    ending = speech_s - min(2.5, speech_s * 0.2)
    if speech_s >= 15:
        eye_length = min(1.8, speech_s * 0.1)
        earliest = shots[-1]["end"] + 2.0
        latest = ending - 2.0 - eye_length
        at = words[pivot]["start"] if pivot is not None else (speech_s + 1) * 0.51
        at = min(max(earliest, at), latest)
        montage(at)
        add("eye", at + eye_length, "Hold eye contact for the turn")
    if speech_s >= 6:
        montage(ending)
    add("close", speech_s, "Deliver the last line to camera")
    add("hold", speech_s + 1, "Stay still, then fade to black")

    # Spread supplied ideas over the montage without spending all of them in act one.
    visuals = [shot for shot in shots if shot["kind"] == "broll"]
    for i, shot in enumerate(visuals):
        if brief.visuals:
            j = round(i * (len(brief.visuals) - 1) / max(1, len(visuals) - 1))
            visual = brief.visuals[j]
            if i and visual == visuals[i - 1]["label"]:
                visual = f"Closer detail of {visual[0].lower()}{visual[1:]}"
        else:
            line = " ".join(w["word"] for w in words if shot["start"] <= w["start"] < shot["end"])
            visual = "Opening still" if not i else "Cutaway"
            if line:
                visual += f" for “{' '.join(line.split()[:7])}”"
        shot["label"] = visual
    return shots


def _checks(brief: Brief, plan: Plan, pivot: int | None) -> list[dict[str, str]]:
    result = []

    def check(level: str, title: str, message: str) -> None:
        result.append({"level": level, "title": title, "message": message})

    duration = plan["duration_s"]
    if duration < 31:
        check("tip", "Short take", f"{duration:.1f}s with the hold. Let a detail linger if the turn feels rushed.")
    elif duration > 42:
        cut = math.ceil((duration - 42) * plan["word_count"] / plan["speech_s"])
        check("warn", "Tighten the middle", f"Cut about {cut} words to reach 42s at this pace. Keep the payoff.")
    else:
        check("good", "Essay length", f"{duration:.1f}s including a one-second closing look.")

    hook = plan["hook"]
    length = len(tokens(hook))
    if length < 7 or length > 14 or len(hook) > 88:
        check("tip", "Opening card", f"{length} words. Try one specific tension in 7–14 short words.")
    elif hook.isupper():
        check("tip", "Soften the card", "Use sentence case so the first frame reads like a thought.")
    else:
        check("good", "Opening card", f"{length} words. Check that the line makes sense with the sound off.")

    spoken = " ".join(word["word"] for word in plan["words"])
    if re.match(r"""^[\s"'“‘]*(?:(hi|hey|hello)\b|welcome back|today I|in this video|I (just )?read\b)""", spoken, re.I):
        check("warn", "First three seconds", "Open on the uncomfortable moment. Move the greeting or backstory later.")
    if re.search(r"\b(?:follow (?:me|us|for)|subscribe|like (?:this|and share)|share this|comment (?:below|your)|tag (?:a|your) friend|link in (?:my )?bio)\b", spoken, re.I):
        check("warn", "Let the ending land", "Move the spoken request into the post or pinned question.")
    elif not brief.question:
        check("tip", "After the last line", "Add a question a friend could answer from experience. Keep it off the voice track.")
    else:
        check("good", "Closing line", "The conversation starter stays in the post, outside the spoken script.")
    if brief.pivot and pivot is None:
        check("warn", "Find the turn", "Copy the exact first few words of the pivot. The plan uses a midpoint beat for now.")
    elif pivot is not None:
        eye = next((shot for shot in plan["shots"] if shot["kind"] == "eye"), None)
        if not eye or abs(eye["start"] - plan["words"][pivot]["start"]) > 0.1:
            check("tip", "Pivot placement", "This line is near an edge. Pick a line in the middle for a full eye-contact beat.")
    if not brief.alt_hook or brief.alt_hook.casefold() == brief.hook.casefold():
        check("tip", "Test another opening", "Try a question and a statement. Keep the take, audience type and comparison window alike.")
    if plan["timing"] == "aligned":
        if re.sub(r"\W", "", spoken.casefold()) != re.sub(r"\W", "", brief.script.casefold()):
            check("warn", "Transcript differs", "Captions use the timed words. Check the transcript against the take before posting.")
    else:
        check("tip", "Estimated subtitles", "Review sync on a draft or supply word timestamps from this recording.")
    return result


def _build(brief: Brief, speech_s: float, aligned: list[Word] | None,
           pauses: list[tuple[float, float]] | None = None) -> Plan:
    if not math.isfinite(speech_s) or not 1 <= speech_s <= 180:
        raise ValueError("Use 1–180 seconds of speech. Split a longer take into separate reels.")
    speech_s = round(speech_s, 3)
    spoken = tokens(brief.script)
    if not spoken:
        raise ValueError("Enter the words you will say on camera.")
    if aligned and aligned[-1]["end"] > speech_s:
        raise ValueError("The final timestamp goes past the end of the spoken take.")
    words = aligned or estimate_words(spoken, speech_s, pauses)
    if brief.variant == "B" and not brief.alt_hook:
        raise ValueError("Write a second opening card before choosing B.")
    hook = brief.alt_hook if brief.variant == "B" else brief.hook
    if not hook:
        first = re.split(r"(?<=[.!?…])\s+", brief.script, maxsplit=1)[0]
        hook = " ".join(first.split()[:12])[:100].strip()
    pivot = _phrase_index(words, brief.pivot)
    shots = _shot_list(brief, words, speech_s, pivot)
    data = brief.model_dump()
    plan = {
        **data, "brief": data, "title": brief.title or "Untitled reel", "hook": hook,
        "duration_s": shots[-1]["end"], "speech_s": speech_s, "word_count": len(words),
        "hook_end_s": shots[0]["end"], "timing": "aligned" if aligned else "estimated",
        "words": words, "captions": caption_cues(words), "shots": shots,
        "post_caption": "\n\n".join(part for part in (hook, brief.question) if part),
    }
    plan["checks"] = _checks(brief, plan, pivot)
    return plan


def build_plan(data: dict[str, Any] | Brief, *, words: Any = None) -> Plan:
    """Plan from the actual word count or from supplied source timestamps."""
    brief = validate_brief(data)
    aligned = read_words(words) if words is not None else None
    seconds = aligned[-1]["end"] if aligned else 60 * len(tokens(brief.script)) / brief.wpm
    return _build(brief, max(1.0, seconds), aligned)


def retime_plan(plan: Plan, speech_s: float, *, words: list[Word] | None = None,
                pauses: list[tuple[float, float]] | None = None) -> Plan:
    """Rebuild visual beats and cues after cuts, without accumulating rounding drift."""
    brief = plan.get("brief", {k: v for k, v in plan.items() if k in Brief.model_fields})
    return _build(validate_brief(brief), speech_s, read_words(words) if words is not None else None, pauses)
