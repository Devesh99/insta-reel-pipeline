"""CLI entrypoint for insta-reel-pipeline."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .aggregator import aggregate_profile_stats
from .creator import export_video, load_words, save_plan
from .downloader import (
    create_manifest,
    default_data_dir,
    download_from_manifest,
    download_reel,
    normalize_handle,
)
from .metadata import build_metadata_summary
from .insights import compare_hooks
from .recipes import example, load_briefs, read_text
from .report import generate_profile_report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="insta-reel-pipeline",
        description="Make a reel from your recording or study a public profile. Start with studio.",
    )
    parser.add_argument("--data-dir", default="", help="Override data directory (default: ~/.insta-reel-pipeline/data)")
    sub = parser.add_subparsers(dest="command", required=True)

    studio = sub.add_parser("studio", help="Open the local visual editor in your browser")
    studio.add_argument("--port", type=int, default=0, help="Loopback port (default: choose a free one)")
    studio.add_argument("--no-browser", action="store_true", help="Print the URL without opening a browser")
    recipes = studio.add_mutually_exclusive_group()
    recipes.add_argument("--recipe", type=Path, action="append", help="Load this local Markdown recipe, JSON brief or text file")
    recipes.add_argument("--no-recipes", action="store_true", help="Open only the built-in example")

    plan = sub.add_parser("plan", help="Prepare a shoot kit with a shot list, SRT, post and brief")
    plan.add_argument("brief", type=Path, nargs="?", help="JSON brief, script.txt or recipe.md")
    render = sub.add_parser("render", help="Edit a recording and save an MP4 and matching shoot kit")
    render.add_argument("source", type=Path, help="Local talking-head recording with sound")
    render.add_argument("--brief", type=Path, help="JSON brief, script.txt or recipe.md")
    render.add_argument("--broll", type=Path, nargs="+", default=[], help="Ordered clips or photos")
    render.add_argument("--preview", action="store_true", help="Quick 360x640 draft (default: 1080x1920)")
    render.add_argument("--no-trim", action="store_true", help="Keep pre-roll and pauses")
    render.add_argument("--focus-y", type=float, help="Eye height as a fraction from the top (default: 0.32)")
    for command in (plan, render):
        command.add_argument("--demo", action="store_true", help="Use the built-in fictional script")
        command.add_argument("--script-number", type=int, default=1, help="One-based script number in a recipe")
        command.add_argument("--words", type=Path, help="Word timestamp JSON in original recording seconds")
        command.add_argument("--variant", choices=("A", "B"), help="Opening card choice")
        command.add_argument("--hook", help="First opening card text")
        command.add_argument("--alt-hook", help="Second opening card text")
        command.add_argument("--series", help="Series title")
        command.add_argument("--question", help="Question for the post")
        command.add_argument("--wpm", type=int, help="Rehearsal words per minute (100–220)")
        command.add_argument("--output", "-o", type=Path, help="Destination .zip for plan, .mp4 for render")
        command.add_argument("--overwrite", action="store_true", help="Replace an existing output and its kit")
        command.add_argument("--full", action="store_true", help="Include all timed words and captions in JSON output")

    compare = sub.add_parser("compare", help="Compare two hooks using Insights at the same age")
    compare.add_argument("results", type=Path, help="JSON with a and b results, see examples/hooks.json")
    sub.add_parser("doctor", help="Check the local video encoder and data location")

    p_man = sub.add_parser("manifest", help="Create or update reels_manifest.json from URLs")
    p_man.add_argument("profile", help="Profile handle or URL")
    p_man.add_argument("urls", nargs="+", help="One or more Instagram reel URLs")

    p_dl = sub.add_parser("download", help="Download a single reel")
    p_dl.add_argument("url", help="Instagram reel URL")
    p_dl.add_argument("--profile", required=True, help="Profile handle")
    p_dl.add_argument("--cookies-from-browser", default="", help="Browser name for yt-dlp cookies (e.g. chrome, firefox)")
    p_dl.add_argument("--overwrite", action="store_true")

    p_batch = sub.add_parser("batch", help="Batch-download from reels_manifest.json")
    p_batch.add_argument("manifest", help="Path to reels_manifest.json")
    p_batch.add_argument("--profile", default="", help="Override profile handle")
    p_batch.add_argument("--sleep", type=float, default=2.0, help="Delay between downloads (s)")
    p_batch.add_argument("--cookies-from-browser", default="", help="Browser name for yt-dlp cookies")
    p_batch.add_argument("--overwrite", action="store_true")

    p_sum = sub.add_parser("summarize", help="Build metadata_summary.json")
    p_sum.add_argument("profile", help="Profile handle")

    p_agg = sub.add_parser("aggregate", help="Compute aggregate profile stats")
    p_agg.add_argument("profile", help="Profile handle")

    p_rep = sub.add_parser("report", help="Generate a shareable Markdown scorecard report")
    p_rep.add_argument("profile", help="Profile handle")
    p_rep.add_argument("--output", default="", help="Optional output markdown path")

    return parser


def _creation(args: argparse.Namespace, root: Path) -> dict:
    words = load_words(args.words)
    if args.brief and args.demo:
        raise ValueError("Choose a brief or --demo.")
    if args.brief:
        briefs = load_briefs(args.brief.expanduser())
    elif args.demo:
        briefs = [example()]
    elif words:
        briefs = [{"script": " ".join(w["word"] for w in words), "title": args.words.stem}]
    else:
        raise ValueError("Supply a script file, --words transcript, or --demo. Use studio for the visual editor.")
    if not 1 <= args.script_number <= len(briefs):
        raise ValueError(f"Choose a script number between 1 and {len(briefs)}.")
    brief = briefs[args.script_number - 1]
    for key in ("wpm", "hook", "alt_hook", "series", "question", "variant", "focus_y"):
        value = getattr(args, key, None)
        if value is not None:
            brief[key] = value
    output = args.output.expanduser() if args.output else None
    options = dict(output=output, words=words, overwrite=args.overwrite)
    if args.command == "plan":
        result = save_plan(brief, root, **options)
    else:
        result = export_video(brief, args.source, root, broll=args.broll, preview=args.preview,
                              trim=not args.no_trim, **options)
    if not args.full:
        plan = result.pop("plan")
        for key in ("title", "variant", "duration_s", "word_count", "timing", "checks"):
            result[key] = plan[key]
    return result


def _run(args: argparse.Namespace) -> dict | None:
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    if args.command == "studio":
        from .webapp import serve

        recipe_dir = data_dir
        if not args.data_dir and not os.getenv("REEL_PIPELINE_DATA_DIR") and Path("src/insta_reel_pipeline").is_dir():
            recipe_dir = Path("data")
        recipes = args.recipe or ([] if args.no_recipes else sorted(recipe_dir.glob("*_recipe.md")))
        serve([p.expanduser() for p in recipes], port=args.port, open_browser=not args.no_browser)
        return None
    if args.command in {"plan", "render"}:
        return _creation(args, data_dir)
    if args.command == "compare":
        data = json.loads(read_text(args.results.expanduser()))
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object with two variants, a and b.")
        return compare_hooks(data.get("a"), data.get("b"))
    if args.command == "doctor":
        from .render import media_status

        status = media_status()
        return {"success": status["available"], "data_dir": str(data_dir.absolute()), "media": status}

    if args.command == "manifest":
        result = create_manifest(args.profile, args.urls, data_dir=data_dir)
    elif args.command == "download":
        result = download_reel(
            args.url,
            args.profile,
            data_dir=data_dir,
            overwrite=args.overwrite,
            cookies_from_browser=args.cookies_from_browser or None,
        )
    elif args.command == "batch":
        result = download_from_manifest(
            args.manifest,
            profile=args.profile or None,
            data_dir=data_dir,
            sleep_seconds=args.sleep,
            overwrite=args.overwrite,
            cookies_from_browser=args.cookies_from_browser or None,
        )
    elif args.command == "summarize":
        result = build_metadata_summary(normalize_handle(args.profile), data_dir=data_dir)
    elif args.command == "aggregate":
        result = aggregate_profile_stats(normalize_handle(args.profile), data_dir=data_dir)
    elif args.command == "report":
        result = generate_profile_report(
            normalize_handle(args.profile),
            data_dir=data_dir,
            output_path=Path(args.output) if args.output else None,
        )
    else:
        raise SystemExit(1)

    return result


def main(argv: list[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        result = _run(args)
    except KeyboardInterrupt:
        return
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if result is not None:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if result.get("success") is False:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
