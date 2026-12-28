#!/usr/bin/env python3
import argparse
import json
import pathlib
from typing import Any

from qbit import DownloadQueue, QBittorrentClient


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Submit, track, query, and manage NAS downloads")
    commands = parser.add_subparsers(dest="command", required=True)

    submit = commands.add_parser("submit")
    submit.add_argument("--source", required=True, help="URL, magnet link, or .torrent file path")
    submit.add_argument("--category", help="Optional category subdirectory under download root")
    submit.add_argument("--tag", default=QBittorrentClient.DEFAULT_TAG)

    track = commands.add_parser("track")
    track.add_argument("--task-id", required=True)
    track.add_argument("--skill", required=True, help="Consumer skill to wake on completion")
    track.add_argument("--context", help="JSON object passed through to completion payload")
    track.add_argument("--context-file", help="Path to JSON object file passed through on completion")

    untrack = commands.add_parser("untrack")
    untrack.add_argument("--task-id", required=True)

    list_cmd = commands.add_parser("list")
    list_cmd.add_argument("--filter", dest="torrent_filter", default="all")
    list_cmd.add_argument("--category")
    list_cmd.add_argument("--tag")
    list_cmd.add_argument("--name")
    list_cmd.add_argument("--limit", type=int, default=100)
    list_cmd.add_argument("--offset", type=int, default=0)

    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--task-id", required=True, action="append", dest="task_ids")
    status_cmd.add_argument("--no-wait", action="store_true")

    files_cmd = commands.add_parser("files")
    files_cmd.add_argument("--task-id", required=True)

    tag_cmd = commands.add_parser("tag")
    tag_cmd.add_argument("--task-id", required=True)
    tag_cmd.add_argument("--tag", required=True)

    commands.add_parser("transfer")

    delete_cmd = commands.add_parser("delete")
    delete_cmd.add_argument("--task-id", required=True)
    delete_cmd.add_argument("--files", action="store_true")

    args = parser.parse_args()

    if args.command == "track":
        if args.context and args.context_file:
            raise ValueError("Provide either --context or --context-file, not both")
        ctx: dict[str, Any] | None = None
        if args.context_file:
            ctx = json.loads(pathlib.Path(args.context_file).expanduser().read_text(encoding="utf-8"))
        elif args.context:
            ctx = json.loads(args.context)
        result = DownloadQueue().track(args.task_id, skill=args.skill, context=ctx)
        return ("Download tracked" if result["created"] else "Tracked download updated", result)

    if args.command == "untrack":
        return "Download untracked", DownloadQueue().untrack(args.task_id)

    if args.command == "delete":
        result = DownloadQueue().delete(args.task_id, delete_files=args.files)
        message = (
            "Download task deleted"
            + (" with payload files" if result["files_deleted"] else "")
            + ("; queue entry removed" if result["queue_removed"] else "")
        )
        return message, result

    client = QBittorrentClient()
    if args.command == "submit":
        task_id, created = client.submit(args.source, category=args.category, tag=args.tag)
        return (
            "Download task submitted" if created else "Existing task reused",
            {"task_id": task_id, "created": created},
        )
    if args.command == "list":
        filters = {
            "torrent_filter": args.torrent_filter,
            "category": args.category,
            "tag": args.tag,
        }
        rows = (
            client.find_tasks(args.name, offset=args.offset, limit=args.limit, **filters)
            if args.name
            else client.list_tasks(offset=args.offset, limit=args.limit, **filters)
        )
        tasks = [client.task_view(row) for row in rows]
        result: dict[str, Any] = {"tasks": tasks}
        if len(tasks) == args.limit:
            result["next_offset"] = args.offset + len(tasks)
        return "Download tasks listed", result
    if args.command == "status":
        tasks = [client.task_view(row) for row in client.task_rows(args.task_ids, wait=not args.no_wait)]
        if len(tasks) == 1:
            return "Status queried", tasks[0]
        return "Status queried", {"tasks": tasks}
    if args.command == "files":
        return "Files queried", {"task_id": args.task_id, "files": client.files(args.task_id)}
    if args.command == "tag":
        client.add_tag(args.task_id, args.tag)
        return "Tag added", {"task_id": args.task_id, "tag": args.tag}
    return "Transfer info queried", client.transfer_info()


if __name__ == "__main__":
    try:
        message, payload = main()
        print(json.dumps({"ok": True, "message": message, **payload}, ensure_ascii=False, indent=2))
        raise SystemExit(0)
    except Exception as exc:
        print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False, indent=2))
        raise SystemExit(1)
