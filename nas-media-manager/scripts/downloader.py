#!/usr/bin/env python3
import argparse
import base64
import binascii
import hashlib
import http.cookiejar
import json
import pathlib
import string
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

from common.cli import run_cli
from common.config import Config
from common.media_state import MediaState, TvManifest


def _normalize_task_id(task_id: str) -> str:
    normalized = task_id.strip().lower()
    if not normalized:
        raise ValueError("Task ID is empty")
    return normalized


class QBittorrentAdapter:
    TAG = "nas-media-manager"
    ERROR_STATES = frozenset({"error", "missingFiles", "unknown"})

    def __init__(self) -> None:
        self.base = Config.validate_http_url(
            Config.env("NAS_DOWNLOADER_BASE_URL", required=True) or "",
            "Downloader API base URL",
        ).rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        origin = f"{parsed.scheme}://{parsed.netloc}"

        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.headers = {
            "User-Agent": Config.USER_AGENT,
            "Origin": origin,
            "Referer": origin + "/",
        }
        self._authenticated = False

    def authenticate(self) -> None:
        if self._authenticated:
            return

        api_key = Config.env("NAS_DOWNLOADER_API_KEY")
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
            self._authenticated = True
            return

        raw = self._post_form(
            "/api/v2/auth/login",
            {
                "username": Config.env("NAS_DOWNLOADER_USERNAME", required=True) or "",
                "password": Config.env("NAS_DOWNLOADER_PASSWORD", required=True) or "",
            },
            authenticate=False,
        )
        if raw.decode("utf-8", "replace").strip() != "Ok.":
            raise RuntimeError("Downloader authentication failed")

        self._authenticated = True

    def _request(
        self,
        method: str,
        path: str,
        *,
        data: bytes | None = None,
        content_type: str | None = None,
        authenticate: bool = True,
    ) -> bytes:
        if authenticate:
            self.authenticate()

        headers = dict(self.headers)
        if content_type:
            headers["Content-Type"] = content_type

        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        with self.opener.open(request, timeout=20) as response:
            return response.read()

    def _post_form(
        self,
        path: str,
        fields: dict[str, str],
        *,
        authenticate: bool = True,
    ) -> bytes:
        return self._request(
            "POST",
            path,
            data=urllib.parse.urlencode(fields).encode("utf-8"),
            content_type="application/x-www-form-urlencoded",
            authenticate=authenticate,
        )

    def _json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = {key: value for key, value in (params or {}).items() if value is not None}
        if query:
            path += "?" + urllib.parse.urlencode(query)
        return json.loads(self._request("GET", path).decode("utf-8"))

    def list_tasks(
        self,
        *,
        torrent_filter: str = "all",
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        if limit < 1 or offset < 0:
            raise ValueError("Task paging parameters are invalid")

        return self._json(
            "/api/v2/torrents/info",
            {
                "filter": torrent_filter,
                "category": category,
                "sort": "added_on",
                "reverse": "true",
                "limit": limit,
                "offset": offset,
            },
        )

    def find_tasks(
        self,
        name: str,
        *,
        offset: int = 0,
        limit: int = 100,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        needle = name.strip().casefold()
        if not needle:
            raise ValueError("Task name search text is empty")

        cursor = 0
        matches: list[dict[str, Any]] = []
        while True:
            rows = self.list_tasks(**filters, limit=100, offset=cursor)
            matches.extend(
                row for row in rows if needle in str(row.get("name") or "").casefold()
            )
            if len(rows) < 100 or len(matches) >= offset + limit:
                return matches[offset : offset + limit]
            cursor += len(rows)

    def task_rows(self, task_ids: list[str], *, wait: bool = True) -> list[dict[str, Any]]:
        ids = list(
            dict.fromkeys(
                item.strip().lower()
                for value in task_ids
                for item in value.split(",")
                if item.strip()
            )
        )
        if not ids:
            raise ValueError("Task ID is empty")

        attempts = 12 if wait else 1
        missing = ids

        for attempt in range(attempts):
            rows = self._json("/api/v2/torrents/info", {"hashes": "|".join(ids)})
            by_id = {str(row["hash"]).lower(): row for row in rows if row.get("hash")}
            missing = [task_id for task_id in ids if task_id not in by_id]
            if not missing:
                return [by_id[task_id] for task_id in ids]
            if attempt + 1 < attempts:
                time.sleep(0.5)

        raise KeyError(f"Could not find task ID(s): {missing}")

    def task_by_hash(self, task_id: str) -> dict[str, Any] | None:
        rows = self._json("/api/v2/torrents/info", {"hashes": _normalize_task_id(task_id)})
        return self.task_view(rows[0]) if rows else None

    @classmethod
    def task_view(cls, row: dict[str, Any]) -> dict[str, Any]:
        progress = float(row.get("progress") or 0.0)
        state = str(row.get("state") or "")
        complete = progress >= 0.999999 and state not in cls.ERROR_STATES
        content = Config.mounted(row.get("content_path"))

        view: dict[str, Any] = {
            "task_id": str(row.get("hash") or "").lower(),
            "name": row.get("name"),
            "state": state,
            "progress": round(progress, 4),
            "complete": complete,
            "size": int(row.get("size") or 0),
            "category": row.get("category"),
            "mounted_content_path": str(content) if content else None,
        }
        if speed := int(row.get("dlspeed") or 0):
            view["download_speed"] = speed
        eta = int(row.get("eta") or 0)
        if not complete and 0 < eta < 8640000:
            view["eta"] = eta
        tags = [tag.strip() for tag in str(row.get("tags") or "").split(",") if tag.strip()]
        if tags:
            view["tags"] = tags
        return view

    def status(self, task_id: str, *, wait: bool = True) -> dict[str, Any]:
        return self.task_view(self.task_rows([task_id], wait=wait)[0])

    def files(self, task_id: str) -> list[dict[str, Any]]:
        normalized = _normalize_task_id(task_id)
        save_path = self.task_rows([normalized])[0].get("save_path")
        rows = self._json("/api/v2/torrents/files", {"hash": normalized})
        return [
            {
                "name": name,
                "mounted_path": str(path) if path else None,
                "size": item.get("size"),
                "progress": round(float(item.get("progress") or 0.0), 4),
            }
            for item in rows
            for name in (item.get("name") or "",)
            for path in (Config.mounted(save_path, name),)
        ]

    def transfer_info(self) -> dict[str, Any]:
        data = self._json("/api/v2/transfer/info")
        return {
            "download_speed": int(data.get("dl_info_speed") or 0),
            "upload_speed": int(data.get("up_info_speed") or 0),
            "downloaded": int(data.get("dl_info_data") or 0),
            "uploaded": int(data.get("up_info_data") or 0),
            "connection_status": data.get("connection_status"),
        }

    def add_tag(self, task_id: str, tag: str = TAG) -> None:
        self._post_form(
            "/api/v2/torrents/addTags",
            {"hashes": _normalize_task_id(task_id), "tags": tag},
        )

    def delete(self, task_id: str, delete_files: bool = False) -> None:
        self._post_form(
            "/api/v2/torrents/delete",
            {
                "hashes": _normalize_task_id(task_id),
                "deleteFiles": "true" if delete_files else "false",
            },
        )

    def _resolve_payload(self, source: str) -> tuple[bytes | None, str]:
        expected = self.magnet_hash(source)
        if expected is not None:
            return None, expected

        lowered = source.strip().lower()
        if lowered.startswith(("http://", "https://")):
            url = Config.validate_http_url(source, "Torrent source URL")
            request = urllib.request.Request(url, headers={"User-Agent": Config.USER_AGENT})
            with urllib.request.urlopen(request, timeout=20) as response:
                content = response.read()
        else:
            content = pathlib.Path(source).expanduser().read_bytes()

        return content, self.torrent_hash(content)

    def submit(self, source: str, category: str) -> tuple[str, bool]:
        content, expected = self._resolve_payload(source)

        existing = self.task_by_hash(expected)
        if existing:
            if existing["state"] in self.ERROR_STATES:
                raise RuntimeError(f"Existing task is in state {existing['state']!r}")
            if self.TAG not in existing.get("tags", []):
                self.add_tag(existing["task_id"])
            return existing["task_id"], False

        directory = Config.category_dir("NAS_DOWNLOADER_DOWNLOAD_ROOT", category)
        fields = {
            "savepath": str(directory),
            "category": directory.name,
            "tags": self.TAG,
        }
        if content is None:
            fields["urls"] = source

        body, content_type = self.multipart(fields, content)
        reply = (
            self._request(
                "POST", "/api/v2/torrents/add", data=body, content_type=content_type
            )
            .decode("utf-8", "replace")
            .strip()
        )
        if reply not in {"Ok.", ""}:
            raise RuntimeError(f"Downloader rejected the task submission: {reply!r}")

        return expected, True

    @staticmethod
    def multipart(fields: dict[str, str], torrent: bytes | None) -> tuple[bytes, str]:
        boundary = "----nas-media-" + uuid.uuid4().hex
        body = bytearray()

        for key, value in fields.items():
            body.extend(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n".encode("utf-8")
            )

        if torrent is not None:
            body.extend(
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="torrents"; filename="task.torrent"\r\n'
                "Content-Type: application/x-bittorrent\r\n\r\n".encode("utf-8")
            )
            body.extend(torrent)
            body.extend(b"\r\n")

        body.extend(f"--{boundary}--\r\n".encode("utf-8"))
        return bytes(body), f"multipart/form-data; boundary={boundary}"

    @staticmethod
    def magnet_hash(source: str) -> str | None:
        parsed = urllib.parse.urlsplit(source)
        if parsed.scheme.lower() != "magnet":
            return None

        for key, value in urllib.parse.parse_qsl(parsed.query):
            if key.lower() != "xt" or not value.lower().startswith("urn:btih:"):
                continue

            digest = value.rsplit(":", 1)[-1].strip()
            if len(digest) == 40 and all(char in string.hexdigits for char in digest):
                return digest.lower()

            if len(digest) == 32:
                try:
                    decoded = base64.b32decode(digest.upper(), casefold=False)
                except binascii.Error as exc:
                    raise ValueError("Invalid base32 BitTorrent infohash") from exc
                if len(decoded) == 20:
                    return decoded.hex()

        raise ValueError("Magnet link has no valid BitTorrent v1 infohash")

    @staticmethod
    def torrent_hash(data: bytes) -> str:
        length = len(data)

        def end(start: int) -> int:
            marker = data[start : start + 1]
            if marker in {b"d", b"l"}:
                cursor = start + 1
                while cursor < length and data[cursor : cursor + 1] != b"e":
                    if marker == b"d":
                        cursor = end(cursor)
                    cursor = end(cursor)
                if cursor >= length:
                    raise ValueError("Unterminated bencoded container")
                return cursor + 1

            if marker == b"i":
                end_idx = data.find(b"e", start + 1)
                if end_idx in {-1, start + 1}:
                    raise ValueError("Invalid bencoded integer")
                return end_idx + 1

            colon = data.find(b":", start)
            if not marker.isdigit() or colon == -1:
                raise ValueError(f"Invalid bencode token at offset {start}")

            byte_len = int(data[start:colon])
            if byte_len < 0 or colon + 1 + byte_len > length:
                raise ValueError("Truncated bencoded byte string")
            return colon + 1 + byte_len

        if not data.startswith(b"d"):
            raise ValueError("Invalid torrent file")

        cursor = 1
        while cursor < length and data[cursor : cursor + 1] != b"e":
            key_end = end(cursor)
            value_end = end(key_end)
            if data[cursor:key_end] == b"4:info":
                return hashlib.sha1(data[key_end:value_end]).hexdigest()
            cursor = value_end

        raise ValueError("Torrent contents have no info dictionary")


class DownloadTracker:
    COMPLETED_FIELDS = (
        "title",
        "kind",
        "tmdb_id",
        "season",
        "seasons",
        "episode",
        "manifest",
        "language",
        "media_category",
        "subscription_id",
        "item_id",
    )

    def __init__(
        self,
        path: pathlib.Path | None = None,
        adapter=QBittorrentAdapter,
    ) -> None:
        self.path = path
        self.adapter = adapter

    @staticmethod
    def _validate_manifest_files(
        client: Any,
        task_id: str,
        manifest: list[dict[str, Any]],
    ) -> None:
        paths = {
            pathlib.Path(row["mounted_path"]).resolve(): row["mounted_path"]
            for row in client.files(task_id)
            if row.get("mounted_path")
        }
        for item in manifest:
            source = pathlib.Path(item["source"]).expanduser().resolve()
            if source not in paths:
                raise ValueError(
                    f"Manifest source is not a file in this download: {source}"
                )
            item["source"] = paths[source]

    @staticmethod
    def _build_direct_context(
        args: argparse.Namespace,
        task: dict[str, Any],
        manifest: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        if not args.kind or not args.tmdb_id or args.tmdb_id < 1:
            raise ValueError("Direct downloads require valid kind and tmdb-id")
        if args.kind == "movie" and (args.season is not None or args.episode is not None):
            raise ValueError("Movie downloads do not accept season or episode")
        if args.kind == "tv" and args.season is None and not manifest:
            raise ValueError("TV downloads require season or manifest")

        return {
            "title": args.title or task.get("name"),
            "kind": args.kind,
            "tmdb_id": args.tmdb_id,
            "season": args.season,
            "episode": args.episode,
            "language": args.language,
            "media_category": Config.media_category(args.category or task.get("category")),
        }

    def track(self, args: argparse.Namespace) -> dict[str, Any]:
        if bool(args.subscription_id) != bool(args.item_id):
            raise ValueError("subscription-id and item-id must be provided together")

        manifest = TvManifest.load(args.manifest) if args.manifest else None
        if manifest and (args.season is not None or args.episode is not None):
            raise ValueError("Manifest items already define season and episode")
        if args.season is not None and args.season < 0:
            raise ValueError("season must not be negative")
        if args.episode is not None and args.episode < 1:
            raise ValueError("episode must be positive")

        client = self.adapter()
        task = client.status(args.task_id)
        if manifest:
            self._validate_manifest_files(client, task["task_id"], manifest)

        with MediaState.open(self.path, write=True) as state:
            if args.subscription_id:
                subscription, item = state.get_item(args.subscription_id, args.item_id)
                if item.get("status") in {"handled", "skipped"}:
                    raise ValueError(
                        f"Subscription item {args.item_id} is already handled or skipped"
                    )
                if item.get("status") == "historical" and not task.get("complete"):
                    raise ValueError(
                        f"Historical item {args.item_id} requires a completed download"
                    )

                linked = state.find_download(args.subscription_id, args.item_id)
                linked_status = state.downloads.get(linked, {}).get("status") if linked else None
                if (
                    linked
                    and task["task_id"] != linked
                    and not task.get("complete")
                    and linked_status not in {"error", "dispatched"}
                ):
                    raise ValueError(
                        f"Subscription item {args.item_id} already has an active download"
                    )

                context = state.item_context(subscription, args.item_id)
            else:
                context = self._build_direct_context(args, task, manifest)

            if manifest:
                if context["kind"] != "tv":
                    raise ValueError("Movie downloads do not accept a TV manifest")
                context.update(TvManifest.context(manifest))

            if (
                context["kind"] == "tv"
                and context.get("season") is None
                and not context.get("manifest")
            ):
                raise ValueError("Multi-season downloads require a manifest")

            download, created = self.register(state, task, context, reset=True)

        if QBittorrentAdapter.TAG not in task.get("tags", []):
            client.add_tag(task["task_id"], QBittorrentAdapter.TAG)

        return {"download": download, "created": created}

    def delete(self, task_id: str, files: bool = False) -> dict[str, Any]:
        normalized = _normalize_task_id(task_id)
        self.adapter().delete(normalized, delete_files=files)

        with MediaState.open(self.path, write=True) as state:
            removed = state.unlink_download(normalized)

        return {
            "task_id": normalized,
            "files_deleted": files,
            "queue_removed": removed is not None,
        }

    @staticmethod
    def _probe_download(client: Any, task_id: str) -> tuple[str, Any]:
        try:
            task = client.status(task_id, wait=False)
            if task.get("state") in QBittorrentAdapter.ERROR_STATES:
                raise RuntimeError(f"Download is in state {task.get('state')!r}")
            if not task.get("complete"):
                return "pending", None

            mounted = task.get("mounted_content_path")
            if not mounted:
                raise ValueError("Completed download is outside download root")

            content = pathlib.Path(mounted)
            if not content.exists():
                raise FileNotFoundError(f"Mapped download path does not exist: {content}")

            return "ready", str(content)
        except Exception as exc:
            return "error", str(exc)

    def scan_downloads(self) -> dict[str, Any]:
        with MediaState.open(self.path) as state:
            active_ids = [
                task_id
                for task_id, download in sorted(state.downloads.items())
                if download.get("status") not in MediaState.SETTLED_DOWNLOADS
            ]

        if not active_ids:
            return {"completed_downloads": [], "pending_downloads": 0, "errors": []}

        client = self.adapter()
        probes = [(task_id, self._probe_download(client, task_id)) for task_id in active_ids]

        completed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        pending = 0

        with MediaState.open(self.path, write=True) as state:
            for task_id, (outcome, detail) in probes:
                download = state.downloads.get(task_id)
                if download is None or download.get("status") in MediaState.SETTLED_DOWNLOADS:
                    continue

                if outcome == "pending":
                    download.update(status="pending", updated_at=MediaState.now())
                    state.sync_download(download)
                    pending += 1
                elif outcome == "ready":
                    download.update(status="dispatched", updated_at=MediaState.now())
                    state.sync_download(download)
                    payload = {
                        key: download[key]
                        for key in self.COMPLETED_FIELDS
                        if download.get(key) is not None
                    }
                    payload["task_id"] = task_id
                    payload["mounted_content_path"] = detail
                    completed.append(payload)
                else:
                    download.update(status="error", error=detail, updated_at=MediaState.now())
                    state.sync_download(download)
                    errors.append(
                        {"task_id": task_id, "title": download.get("title"), "error": detail}
                    )

        return {
            "completed_downloads": completed,
            "pending_downloads": pending,
            "errors": errors,
        }

    def register(
        self,
        state: MediaState,
        task: dict[str, Any],
        context: dict[str, Any],
        reset: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        task_id = _normalize_task_id(str(task.get("task_id") or ""))
        sub_id = context.get("subscription_id")
        item_id = context.get("item_id")

        by_task = state.downloads.get(task_id)
        by_item_id = state.find_download(sub_id, item_id)

        if by_task:
            if sub_id and (
                by_task.get("subscription_id") not in {None, sub_id}
                or by_task.get("item_id") not in {None, item_id}
            ):
                raise ValueError(
                    f"Tracked download {task_id} belongs to another subscription item"
                )
            for key in ("kind", "tmdb_id"):
                if by_task.get(key) is not None and context.get(key) not in {None, by_task[key]}:
                    raise ValueError(f"Tracked download {task_id} has conflicting {key}")

        replacing_id = by_item_id if by_item_id and by_item_id != task_id else None
        status = (
            "error"
            if task.get("state") in QBittorrentAdapter.ERROR_STATES
            else "complete"
            if task.get("complete")
            else "pending"
        )
        current = MediaState.now()
        preserve_settled = (
            not reset
            and not replacing_id
            and by_task is not None
            and by_task.get("status") in MediaState.SETTLED_DOWNLOADS
        )

        record: dict[str, Any] = {
            **(dict(by_task) if by_task else {}),
            **{key: value for key, value in context.items() if value is not None},
            "status": by_task["status"] if preserve_settled and by_task else status,
            "updated_at": current,
        }
        if record.get("manifest"):
            record.update(TvManifest.context(record["manifest"]))
        if reset or replacing_id:
            record.pop("error", None)
        record.setdefault("created_at", current)

        if replacing_id:
            del state.downloads[replacing_id]
        state.downloads[task_id] = record
        state.sync_download(record)

        return {"task_id": task_id, **record}, by_task is None and replacing_id is None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage download tasks and query task details"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    submit = commands.add_parser("submit")
    submit.add_argument("--source", required=True, help="URL, magnet link, or local .torrent path")
    submit.add_argument("--category", required=True, type=Config.media_category)

    list_cmd = commands.add_parser("list")
    list_cmd.add_argument("--filter", dest="torrent_filter", default="all")
    list_cmd.add_argument("--category")
    list_cmd.add_argument("--name")
    list_cmd.add_argument("--limit", type=int, default=100)
    list_cmd.add_argument("--offset", type=int, default=0)

    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--task-id", required=True, action="append", dest="task_ids")

    files_cmd = commands.add_parser("files")
    files_cmd.add_argument("--task-id", required=True)

    commands.add_parser("transfer")

    track_cmd = commands.add_parser("track")
    track_cmd.add_argument("--task-id", required=True)
    track_cmd.add_argument("--subscription-id")
    track_cmd.add_argument("--item-id")
    track_cmd.add_argument("--title")
    track_cmd.add_argument("--kind", choices=["tv", "movie"])
    track_cmd.add_argument("--tmdb-id", type=int)
    track_cmd.add_argument("--season", type=int)
    track_cmd.add_argument("--episode", type=int)
    track_cmd.add_argument("--manifest")
    track_cmd.add_argument("--category", type=Config.media_category)
    track_cmd.add_argument("--language", default="zh-CN")

    delete_cmd = commands.add_parser("delete")
    delete_cmd.add_argument("--task-id", required=True)
    delete_cmd.add_argument("--files", action="store_true")

    return parser


def _dispatch() -> tuple[str, dict[str, Any]]:
    args = _build_parser().parse_args()
    tracker = DownloadTracker()

    if args.command == "track":
        result = tracker.track(args)
        return (
            "Download tracked" if result["created"] else "Tracked download updated",
            result,
        )
    if args.command == "delete":
        result = tracker.delete(args.task_id, files=args.files)
        message = (
            "Download task deleted"
            + (" with payload files" if result["files_deleted"] else "")
            + ("; queue entry removed" if result["queue_removed"] else "")
        )
        return message, result

    client = QBittorrentAdapter()
    if args.command == "submit":
        task_id, created = client.submit(args.source, args.category)
        return (
            "Download task submitted" if created else "Existing task reused",
            {"task_id": task_id, "created": created},
        )
    if args.command == "list":
        filters = {
            "torrent_filter": args.torrent_filter,
            "category": args.category,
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
        tasks = [client.task_view(row) for row in client.task_rows(args.task_ids)]
        if len(tasks) == 1:
            return "Status queried", tasks[0]
        return "Status queried", {"tasks": tasks}
    if args.command == "files":
        return "Files queried", {"task_id": args.task_id, "files": client.files(args.task_id)}

    return "Transfer info queried", client.transfer_info()


if __name__ == "__main__":
    raise SystemExit(run_cli(_dispatch))
