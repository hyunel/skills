#!/usr/bin/env python3
import argparse
from typing import Any

from ebook.cli import run_cli
from ebook.download import DownloadService


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Search and download manga from online readers")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=5)

    listing = commands.add_parser("list")
    listing.add_argument("--source", choices=DownloadService.names(), required=True)
    listing.add_argument("--id", required=True)
    listing.add_argument("--lang", help="Language filter (e.g. zh,zh-hk,en or all)")

    dl = commands.add_parser("download")
    dl.add_argument("--source", choices=DownloadService.names(), required=True)
    dl.add_argument("--id", required=True, help="Work ID on the source site")
    dl.add_argument(
        "--item",
        dest="items",
        action="append",
        required=True,
        help="Volume filename or chapter/volume ID from `list` (repeatable for batch download)",
    )
    dl.add_argument("--output", required=True, help="Destination file path or directory")
    dl.add_argument("--overwrite", action="store_true")
    dl.add_argument("--skip-existing", action="store_true", help="Skip already-downloaded valid files")
    dl.add_argument("--delay", type=float, help="Seconds to wait between items in batch mode")

    args = parser.parse_args()
    service = DownloadService()
    if args.command == "search":
        return "Search complete", {"results": service.search(args.query, limit=args.limit)}
    if args.command == "list":
        return "Items listed", service.list_items(args.source, args.id, lang=args.lang)
    if len(args.items) == 1:
        return "Download complete", service.download(
            args.source,
            args.id,
            args.items[0],
            args.output,
            overwrite=args.overwrite,
            skip_existing=args.skip_existing,
        )
    summary = service.download_batch(
        args.source,
        args.id,
        args.items,
        args.output,
        overwrite=args.overwrite,
        skip_existing=args.skip_existing,
        delay=args.delay,
    )
    message = "Batch download complete" if summary["ok"] else "Batch download completed with failures"
    return message, summary


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
