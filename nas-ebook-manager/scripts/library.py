#!/usr/bin/env python3
import argparse
from typing import Any

from ebook.cli import run_cli
from ebook.library import LibraryClient
from ebook.metadata import MetadataService


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Query and manage the e-book library server")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("libraries")

    search = commands.add_parser("search")
    search.add_argument("--query", required=True)

    series = commands.add_parser("series")
    series.add_argument("--id", type=int, required=True)

    scan = commands.add_parser("scan")
    scan.add_argument("--library-id", type=int)
    scan.add_argument("--folder")
    scan.add_argument("--force", action="store_true")

    apply_meta = commands.add_parser("apply-metadata")
    apply_meta.add_argument("--series-id", type=int, required=True)
    apply_meta.add_argument("--meta-source", choices=MetadataService.names())
    apply_meta.add_argument("--meta-id")
    apply_meta.add_argument("--meta-file")
    apply_meta.add_argument("--language")
    apply_meta.add_argument("--cover")

    refresh = commands.add_parser("refresh")
    refresh.add_argument("--library-id", type=int, required=True)
    refresh.add_argument("--series-id", type=int, required=True)
    refresh.add_argument("--force", action="store_true")

    args = parser.parse_args()
    client = LibraryClient()

    if args.command == "libraries":
        return "Libraries listed", {"libraries": client.libraries()}
    if args.command == "search":
        return "Search complete", {"series": client.search(args.query)}
    if args.command == "series":
        return "Series loaded", {"series": client.series(args.id)}
    if args.command == "scan":
        return "Scan queued", client.scan(
            library_id=args.library_id, folder=args.folder, force=args.force
        )
    if args.command == "apply-metadata":
        meta = MetadataService().load(
            meta_source=args.meta_source,
            meta_id=args.meta_id,
            meta_file=args.meta_file,
        )
        return "Metadata applied", client.apply_metadata(
            args.series_id, meta=meta, cover_path=args.cover, language=args.language
        )
    return "Refresh queued", client.refresh(args.library_id, args.series_id, force=args.force)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
