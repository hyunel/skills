#!/usr/bin/env python3
import argparse
from typing import Any

from ebook.cli import run_cli
from ebook.download import DownloadService
from ebook.metadata import MetadataService
from ebook.models import DownloadRequest
from ebook.storage import BookStorage


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(
        description="Search and download light novels and manga directly to the library"
    )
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
    dl.add_argument("--category", required=True, choices=sorted(BookStorage.CATEGORIES))
    dl.add_argument("--meta-source", choices=MetadataService.names())
    dl.add_argument("--meta-id")
    dl.add_argument("--meta-file")
    dl.add_argument("--title", help="Override or supply series title")
    dl.add_argument("--volume")
    dl.add_argument("--chapter")
    dl.add_argument("--item-title")
    dl.add_argument("--special")
    dl.add_argument("--language")
    dl.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    service = DownloadService()
    if args.command == "search":
        return "Search complete", {"results": service.search(args.query, limit=args.limit)}
    if args.command == "list":
        return "Items listed", service.list_items(args.source, args.id, lang=args.lang)

    series, meta = MetadataService().resolve(
        meta_source=args.meta_source,
        meta_id=args.meta_id,
        meta_file=args.meta_file,
        title=args.title,
    )
    request = DownloadRequest(
        work_id=args.id,
        item=args.item,
        category=args.category,
        series=series,
        meta=meta,
        volume=args.volume,
        chapter=args.chapter,
        item_title=args.item_title,
        special=args.special,
        language=args.language,
        overwrite=args.overwrite,
    )
    return "Download complete", service.download(args.source, request)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
