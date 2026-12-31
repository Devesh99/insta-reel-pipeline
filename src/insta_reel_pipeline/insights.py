"""Compare two recorded openings with measurements from the creator's own Insights."""

from __future__ import annotations

import math
from typing import Any


def _variant(label: str, values: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise ValueError(f"Variant {label} must be an object containing Insights metrics.")

    def metric(name: str, *, count: bool = False, positive: bool = False) -> int | float:
        value = values.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (float, int))
            or not 0 <= value <= 2**53 - 1
            or (count and not float(value).is_integer())
            or (positive and value == 0)
        ):
            kind = "whole number" if count else "number"
            lower = "positive" if positive else "nonnegative"
            raise ValueError(f"{label}.{name} must be a {lower} {kind}.")
        return int(value) if count else float(value)

    reach = metric("reach", count=True, positive=True)
    length = metric("duration_s", positive=True)
    watch = metric("avg_watch_s")
    watch_pct = 100 * watch / length
    if not math.isfinite(watch_pct):
        raise ValueError(f"Check {label}.duration_s and {label}.avg_watch_s.")
    result = {
        "reach": reach,
        "duration_s": length,
        "avg_watch_s": watch,
        "avg_watch_pct": watch_pct,
        "window_hours": metric("window_hours", positive=True)
        if values.get("window_hours") is not None
        else None,
    }
    for name in ("likes", "sends"):
        count = metric(name, count=True) if values.get(name) is not None else None
        result[name] = count
        result[f"{name}_per_1000_reached"] = 1000 * count / reach if count is not None else None
    return result


def compare_hooks(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Compare two variants descriptively using the number of unique accounts reached.

    Both inputs require reach, duration_s and avg_watch_s. Optional likes, sends
    and window_hours represent counts and the age of the post when measured.
    Omit a hidden metric. A reported zero is a valid measurement.
    """
    first, second = _variant("a", a), _variant("b", b)
    delta = {}
    for name in ("avg_watch_s", "avg_watch_pct", "likes_per_1000_reached", "sends_per_1000_reached"):
        key = "avg_watch_percentage_points" if name == "avg_watch_pct" else name
        delta[key] = (
            round(second[name] - first[name], 2)
            if first[name] is not None and second[name] is not None
            else None
        )

    warnings = []
    window_a, window_b = first["window_hours"], second["window_hours"]
    if window_a is None or window_b is None:
        warnings.append("Record window_hours for both versions to check they had equal time to circulate.")
    elif window_a != window_b:
        warnings.append(f"The snapshots cover different windows ({window_a:g} h vs {window_b:g} h).")
    different_lengths = not math.isclose(first["duration_s"], second["duration_s"], abs_tol=1 / 30)
    if different_lengths:
        warnings.append("Lengths differ. Compare watch percentage alongside seconds and match lengths next time.")
    if max(first["avg_watch_pct"], second["avg_watch_pct"]) > 100:
        warnings.append("Repeat plays can lift average watch above 100%. Check the units if this looks unexpected.")
    if any(row["likes"] is not None and row["likes"] > row["reach"] for row in (first, second)):
        warnings.append("Likes exceed reach. Double-check that both measures cover the same accounts and period.")
    for name in ("likes", "sends"):
        if delta[f"{name}_per_1000_reached"] is None:
            warnings.append(f"No {name} comparison. A count is missing for at least one version.")

    # The warning illustrates a one-event change of more than ten per thousand.
    smaller_reach = min(first["reach"], second["reach"])
    if smaller_reach < 100:
        warnings.append(
            f"At {smaller_reach} accounts reached, a single action moves a rate by "
            f"{1000 / smaller_reach:g} per 1,000. Collect more observations before choosing."
        )

    watch_change = delta["avg_watch_s"]
    sends_change = delta["sends_per_1000_reached"]
    if window_a is None or window_b is None or window_a != window_b:
        next_step = "Compare both versions at the same age, for example 48 hours after posting each one."
    elif smaller_reach < 100:
        next_step = "Repeat the opening test on a new story before picking a format."
    elif different_lengths:
        next_step = "Match the two cut lengths and repeat the comparison so only the opening changes."
    elif not watch_change:
        next_step = "Average watch time is tied to the nearest hundredth. Try a more distinct opening sentence."
    elif sends_change is not None and watch_change * sends_change < 0:
        next_step = (
            "Watch time and sends per 1,000 point in different directions. Choose one goal before "
            "repeating the test with the same story and two new openings."
        )
    else:
        version = "B" if watch_change > 0 else "A"
        next_step = (
            f"{version} had {abs(watch_change):g} s longer average watch time. Test that opening style "
            "again on a different story, keeping the body, length and edit fixed across versions."
        )

    def rounded(values: dict[str, Any]) -> dict[str, Any]:
        return {
            key: round(value, 2) if value is not None and key.endswith(("_pct", "_reached")) else value
            for key, value in values.items()
        }

    return {
        "success": True,
        "a": rounded(first),
        "b": rounded(second),
        "delta_b_minus_a": delta,
        "warnings": warnings,
        "next_step": next_step,
        "interpretation": (
            "Average watch percentage divides average seconds watched by reel length. "
            "It cannot tell how many viewers finished. Different audiences or posting times "
            "can also explain these gaps. Two posts cannot isolate the effect of a hook."
        ),
    }
