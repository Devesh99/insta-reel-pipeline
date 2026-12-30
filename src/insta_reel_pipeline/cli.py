"""CLI entrypoint for insta-reel-pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .aggregator import aggregate_profile_stats
from .downloader import (
    create_manifest,
    default_data_dir,
    download_from_manifest,
    download_reel,
    normalize_handle,
)
from .metadata import build_metadata_summary
from .report import generate_profile_report


def main() -> None:
    parser = argparse.ArgumentParser(description="API-key-free Instagram Reels pipeline")
    parser.add_argument("--data-dir", default="", help="Override data directory (default: ~/.insta-reel-pipeline/data)")
    sub = parser.add_subparsers(dest="command", required=True)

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

    args = parser.parse_args()
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()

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

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
