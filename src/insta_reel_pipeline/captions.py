"""Word timing and phrase-level captions shared by rehearsal, SRT and video."""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from itertools import accumulate
from typing import Any

Word = dict[str, Any]
MAX_WORDS = 800
MAX_TIMINGS_BYTES = 2 * 1024 * 1024
_END = re.compile(r"""[.?!…।]["'’”)]*$""")
_PAUSE = re.compile(r"""[,;:—–]["'’”)]*$""")
_WEAK_END = frozenset("a an and as at by for from if in is it of on or the to with you your".split())


def tokens(text: str) -> list[str]:
    """Keep contractions and punctuation, attaching isolated dashes to their phrase."""
    parts: list[str] = []
    for token in text.split():
        if not any(c.isalnum() for c in token):
            if parts:
                parts[-1] += token
            continue
        parts.append(token)
    return parts


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 0 <= value <= 181:
        raise ValueError("Word times must be in seconds, between 0 and 181.")
    return round(float(value), 3)


def read_words(payload: Any) -> list[Word]:
    """Accept Whisper word JSON, segment JSON, or a direct list in source seconds."""
    if isinstance(payload, dict):
        if isinstance(payload.get("words"), list):
            payload = payload["words"]
        elif isinstance(payload.get("segments"), list):
            groups = payload["segments"]
            if any(not isinstance(g, dict) or not isinstance(g.get("words"), list) for g in groups):
                raise ValueError("Include word timestamps on every segment when exporting the transcript.")
            payload = [item for segment in groups for item in segment["words"]]
    if not isinstance(payload, list) or not 1 <= len(payload) <= MAX_WORDS:
        raise ValueError(f"Supply 1–{MAX_WORDS} timed words, each with word, start and end.")
    result = []
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("word"), str):
            raise ValueError("Each timestamp needs a word, start and end.")
        text = item["word"].strip()
        if not text or len(text) > 100 or len(text.split()) != 1 or not text.isprintable():
            raise ValueError("Use one nonempty word per timestamp.")
        start, end = _number(item.get("start")), _number(item.get("end"))
        if start >= end or (result and start < result[-1]["end"]):
            raise ValueError("Word timestamps must increase, have positive duration and never overlap.")
        result.append({"word": text, "start": start, "end": end})
    return result


def _speech_runs(boundaries: list[float], spoken: list[str], duration: float,
                 pauses: list[tuple[float, float]]) -> list[tuple[int, int, float, float]]:
    """Match observed pauses to nearby word breaks, preferring punctuation.

    Work on the voice-only clock to avoid drift from long silences. This cannot
    identify words, so the result is still labelled as an estimate.
    """
    gaps = [(max(0.0, a), min(duration, b)) for a, b in pauses if b - a >= 0.115]
    start, end = 0.0, duration
    if gaps and gaps[0][0] < 0.035:
        start = gaps.pop(0)[1]
    if gaps and gaps[-1][1] > duration - 0.045:
        end = gaps.pop()[0]
    voiced = end - start - sum(b - a for a, b in gaps)
    if voiced < 0.035 * len(spoken):
        return [(0, len(spoken), 0.0, duration)]
    ideal = [x * voiced / boundaries[-1] for x in boundaries]
    runs = []
    cursor, silence = 0, start
    for a, b in gaps:
        t = a - silence
        silence += b - a
        radius = 0.65 if b - a >= 0.35 else 0.38
        left = max(cursor + 1, bisect_left(ideal, t - radius))
        right = min(len(spoken), bisect_right(ideal, t + radius))
        if left >= right:
            continue

        def distance(j: int) -> float:
            word = spoken[j - 1]
            bonus = 0.32 if _END.search(word) else 0.14 if _PAUSE.search(word) else 0
            return abs(ideal[j] - t) - bonus

        boundary = min(range(left, right), key=distance)
        if (a - start < 0.07 * (boundary - cursor)
                or end - b < 0.07 * (len(spoken) - boundary)):
            continue
        runs.append((cursor, boundary, start, a))
        cursor, start = boundary, b
    runs.append((cursor, len(spoken), start, end))
    return runs


def estimate_words(spoken: list[str], speech_s: float,
                   pauses: list[tuple[float, float]] | None = None) -> list[Word]:
    """Approximate the delivery using word length, punctuation and recorded pauses."""
    def weight(word: str) -> float:
        pause = 0.65 if _END.search(word) else 0.35 if _PAUSE.search(word) else 0
        return 0.55 + min(len(word), 11) * 0.09 + pause

    boundaries = list(accumulate(map(weight, spoken), initial=0.0))
    result = []
    for i, j, start, end in _speech_runs(boundaries, spoken, speech_s, pauses or []):
        unit = (end - start) / (boundaries[j] - boundaries[i])
        t = round(start, 3)
        for k in range(i, j):
            stop = round(start + (boundaries[k + 1] - boundaries[i]) * unit, 3)
            if stop <= t:
                raise ValueError("Too little recorded speech for this script. Check your source video.")
            result.append({"start": t, "end": stop, "word": spoken[k]})
            t = stop
    return result


def _line_breaks(words: list[Word]) -> dict[int, int]:
    """Choose readable phrase breaks with a short lookahead across all valid chunks."""
    cost = {len(words): 0.0}
    breaks = {}
    for start in range(len(words) - 1, -1, -1):
        best = math.inf
        for stop in range(start + 1, min(start + 4, len(words)) + 1):
            last = words[stop - 1]
            line = " ".join(w["word"] for w in words[start:stop]).lower()
            if len(line) > 28 and stop > start + 1:
                break
            sentence = bool(_END.search(line))
            pause = bool(_PAUSE.search(line))
            gap = words[stop]["start"] - last["end"] if stop < len(words) else 0
            duration = last["end"] - words[start]["start"]
            penalty = 1.0 + abs(min(duration, 4) - 1.05)
            if stop - start == 1:
                penalty += 0.9
            if last["word"].lower() in _WEAK_END:
                penalty += 1.2
            if pause or sentence or gap > 0.22:
                penalty -= 0.85
            if penalty + cost[stop] < best:
                best = penalty + cost[stop]
                breaks[start] = stop
            if sentence or gap >= 0.4:
                break
        cost[start] = best
    return breaks


def caption_cues(words: list[Word]) -> list[dict[str, Any]]:
    """Never span a long silent beat. Split exceptionally long words to fit the frame."""
    cues = []
    breaks = _line_breaks(words)
    i = 0
    while i < len(words):
        end = breaks[i]
        text = " ".join(w["word"] for w in words[i:end]).lower()
        start_s, end_s = words[i]["start"], words[end - 1]["end"]
        pieces = [text[k:k + 28] for k in range(0, len(text), 28)]
        step = (end_s - start_s) / len(pieces)
        if step < 0.001:
            raise ValueError("The transcript is too dense for these timestamps. Check the recording length.")
        for n, piece in enumerate(pieces):
            cues.append({"start": round(start_s + n * step, 3),
                         "end": round(start_s + (n + 1) * step, 3), "text": piece})
        i = end
    return cues


def srt(captions: list[dict[str, Any]]) -> str:
    def timestamp(seconds: float) -> str:
        minutes, millis = divmod(round(seconds * 1000), 60000)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{millis // 1000:02},{millis % 1000:03}"

    return "\n".join(
        f"{i}\n{timestamp(cue['start'])} --> {timestamp(cue['end'])}\n{cue['text']}\n"
        for i, cue in enumerate(captions, 1)
    )
