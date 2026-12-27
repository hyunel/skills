#!/usr/bin/env python3
import argparse
from typing import Any

from ebook.cli import run_cli
from ebook.download import DownloadService


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Search and download light novels and manga")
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
    dl.add_argument("--item", required=True, help="Volume filename or chapter/volume ID from `list`")
    dl.add_argument("--output", required=True, help="Destination file path or directory")
    dl.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    service = DownloadService()
    if args.command == "search":
        return "Search complete", {"results": service.search(args.query, limit=args.limit)}
    if args.command == "list":
        return "Items listed", service.list_items(args.source, args.id, lang=args.lang)
    return "Download complete", service.download(
        args.source, args.id, args.item, args.output, overwrite=args.overwrite
    )


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
