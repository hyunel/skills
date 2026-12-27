#!/usr/bin/env python3
import argparse
from typing import Any

from ebook.cli import run_cli
from ebook.metadata import MetadataService


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Search and fetch e-book metadata")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=5)

    lookup = commands.add_parser("lookup")
    lookup.add_argument("--source", choices=MetadataService.names(), required=True)
    lookup.add_argument("--id", required=True)

    args = parser.parse_args()
    service = MetadataService()
    if args.command == "search":
        results = [item.to_dict() for item in service.search(args.query, limit=args.limit)]
        return "Search complete", {"results": results}
    return "Lookup complete", {"item": service.lookup(args.source, args.id).to_dict()}


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
