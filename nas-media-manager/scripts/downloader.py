#!/usr/bin/env python3
import argparse
import base64
import binascii
import hashlib
import http.cookiejar
import json
import pathlib
import string
import sys
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

from common.config import Config
from common.media_state import MediaState, TvManifest


class QBittorrentAdapter:
    REQUEST_TIMEOUT = 20
    TASK_LOOKUP_ATTEMPTS = 12
    TASK_LOOKUP_DELAY = 0.5
    ERROR_STATES = frozenset({"error", "missingFiles", "unknown"})

    def __init__(self):
        self.base = Config.validate_http_url(
            Config.env("NAS_DOWNLOADER_BASE_URL", required=True) or "",
            "Downloader API base URL",
        ).rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        self.origin = f"{parsed.scheme}://{parsed.netloc}"

        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.headers = {
            "User-Agent": Config.USER_AGENT,
            "Origin": self.origin,
            "Referer": self.origin + "/",
        }
        self.timeout = self.REQUEST_TIMEOUT
        self._authenticated = False

    def authenticate(self) -> None:
        if self._authenticated:
            return

        api_key = Config.env("NAS_DOWNLOADER_API_KEY")
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
            self._authenticated = True
            return

        username = Config.env("NAS_DOWNLOADER_USERNAME", required=True)
        password = Config.env("NAS_DOWNLOADER_PASSWORD", required=True)
        data = urllib.parse.urlencode(
            {"username": username, "password": password}
        ).encode("utf-8")

        raw = self._request(
            "POST",
            "/api/v2/auth/login",
            data=data,
            content_type="application/x-www-form-urlencoded",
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

        req = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        with self.opener.open(req, timeout=self.timeout) as resp:
            return resp.read()

    def _json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = {key: value for key, value in (params or {}).items() if value is not None}
        if query:
            path += "?" + urllib.parse.urlencode(query)

        raw = self._request("GET", path)
        return json.loads(raw.decode("utf-8"))

    def list_tasks(
        self,
        *,
        torrent_filter: str = "all",
        category: str | None = None,
        tag: str | None = None,
        sort: str = "added_on",
        reverse: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        if limit < 1 or offset < 0:
            raise ValueError("Task paging parameters are invalid")

        rows = self._json(
            "/api/v2/torrents/info",
            {
                "filter": torrent_filter,
                "category": category,
                "tag": tag,
                "sort": sort,
                "reverse": "true" if reverse else "false",
                "limit": limit,
                "offset": offset,
            },
        )
        if not isinstance(rows, list):
            raise TypeError("Downloader task list is not an array")
        return rows

    def find_tasks(
        self,
        name: str,
        *,
        start_offset: int = 0,
        scan_all: bool = False,
        limit: int = 100,
        **filters: Any,
    ) -> tuple[list[dict[str, Any]], int, bool]:
        needle = name.strip().casefold()
        if not needle:
            raise ValueError("Task name search text is empty")

        offset = start_offset
        scanned = 0
        matches: list[dict[str, Any]] = []

        while True:
            rows = self.list_tasks(**filters, limit=limit, offset=offset)
            scanned += len(rows)
            matches.extend(
                row for row in rows if needle in str(row.get("name") or "").casefold()
            )
            if not scan_all or len(rows) < limit:
                return matches, scanned, len(rows) < limit
            offset += len(rows)

    def task_rows(self, task_ids: list[str], *, wait: bool = True) -> list[dict[str, Any]]:
        ids: list[str] = []
        for value in task_ids:
            for task_id in value.split(","):
                task_id = task_id.strip().lower()
                if task_id and task_id not in ids:
                    ids.append(task_id)
        if not ids:
            raise ValueError("Task ID is empty")

        attempts = self.TASK_LOOKUP_ATTEMPTS if wait else 1
        missing = ids

        for attempt in range(attempts):
            rows = self._json("/api/v2/torrents/info", {"hashes": "|".join(ids)})
            if not isinstance(rows, list):
                raise TypeError("Downloader task query is not an array")

            by_id = {
                str(row.get("hash", "")).lower(): row
                for row in rows
                if isinstance(row, dict) and row.get("hash")
            }
            missing = [task_id for task_id in ids if task_id not in by_id]
            if not missing:
                return [by_id[task_id] for task_id in ids]

            if attempt + 1 < attempts:
                time.sleep(self.TASK_LOOKUP_DELAY)

        raise KeyError(f"Could not find task ID(s): {missing}")

    def task_by_tag(self, tag: str) -> dict[str, Any] | None:
        rows = self.list_tasks(tag=Config.media_tag(tag), limit=2)
        if len(rows) > 1:
            raise RuntimeError(f"Multiple download tasks use media tag {tag!r}")
        return self.task_view(rows[0]) if rows else None

    def task_by_hash(self, task_id: str) -> dict[str, Any] | None:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")

        rows = self._json("/api/v2/torrents/info", {"hashes": normalized})
        if not isinstance(rows, list):
            raise TypeError("Downloader task query is not an array")
        return self.task_view(rows[0]) if rows else None

    @classmethod
    def task_view(cls, row: dict[str, Any]) -> dict[str, Any]:
        progress = float(row.get("progress") or 0.0)
        state = str(row.get("state") or "")
        content = Config.mounted(row.get("content_path"))

        return {
            "task_id": str(row.get("hash") or "").lower(),
            "name": row.get("name"),
            "state": state,
            "progress": progress,
            "complete": progress >= 0.999999 and state not in cls.ERROR_STATES,
            "size": int(row.get("size") or 0),
            "downloaded": int(row.get("downloaded") or 0),
            "remaining": int(row.get("amount_left") or 0),
            "download_speed": int(row.get("dlspeed") or 0),
            "upload_speed": int(row.get("upspeed") or 0),
            "eta": int(row.get("eta") or 0),
            "ratio": float(row.get("ratio") or 0.0),
            "category": row.get("category"),
            "tags": [
                tag.strip()
                for tag in str(row.get("tags") or "").split(",")
                if tag.strip()
            ],
            "save_path": row.get("save_path"),
            "content_path": row.get("content_path"),
            "mounted_content_path": str(content) if content else None,
            "added_on": int(row.get("added_on") or 0),
            "completion_on": int(row.get("completion_on") or 0),
        }

    def status(self, task_id: str, *, wait: bool = True) -> dict[str, Any]:
        return self.task_view(self.task_rows([task_id], wait=wait)[0])

    def files(self, task_id: str) -> list[dict[str, Any]]:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")

        save_path = self.task_rows([normalized])[0].get("save_path")
        rows = self._json("/api/v2/torrents/files", {"hash": normalized})
        if not isinstance(rows, list):
            raise TypeError("Downloader file list is not an array")

        files: list[dict[str, Any]] = []
        for row in rows:
            name = row.get("name") or ""
            path = Config.mounted(save_path, name)
            files.append(
                {
                    "name": name,
                    "mounted_path": str(path) if path else None,
                    "size": row.get("size"),
                    "progress": row.get("progress"),
                }
            )
        return files

    def transfer_info(self) -> dict[str, Any]:
        data = self._json("/api/v2/transfer/info")
        if not isinstance(data, dict):
            raise TypeError("Downloader transfer info is not an object")
        return data

    def add_tag(self, task_id: str, tag: str) -> None:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")

        data = urllib.parse.urlencode(
            {"hashes": normalized, "tags": Config.media_tag(tag)}
        ).encode("utf-8")
        self._request(
            "POST",
            "/api/v2/torrents/addTags",
            data=data,
            content_type="application/x-www-form-urlencoded",
        )

    def delete(self, task_id: str, delete_files: bool = False) -> None:
        # Unknown hashes are silently ignored by the downloader.
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")

        data = urllib.parse.urlencode(
            {
                "hashes": normalized,
                "deleteFiles": "true" if delete_files else "false",
            }
        ).encode("utf-8")
        self._request(
            "POST",
            "/api/v2/torrents/delete",
            data=data,
            content_type="application/x-www-form-urlencoded",
        )

    def submit(
        self,
        source: str,
        category: str,
        tag: str = "",
        torrent_file: bool = False,
    ) -> tuple[str, bool]:
        normalized_tag = Config.media_tag(tag) if tag else ""

        if torrent_file:
            content = pathlib.Path(source).expanduser().read_bytes()
            expected = self.torrent_hash(content)
        else:
            content = None
            expected = self.magnet_hash(source)
            if expected is None:
                # A .torrent URL carries no hash locally; fetch once over HTTP(S)
                # so the task is identified by hash rather than by scanning tasks.
                url = Config.validate_http_url(source, "Torrent source URL")
                request = urllib.request.Request(
                    url, headers={"User-Agent": Config.USER_AGENT}
                )
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    content = response.read()
                expected = self.torrent_hash(content)

        existing = (
            self.task_by_tag(normalized_tag) if normalized_tag else None
        ) or self.task_by_hash(expected)
        if existing:
            if existing["state"] in self.ERROR_STATES:
                raise RuntimeError(f"Existing task is in state {existing['state']!r}")
            if normalized_tag and normalized_tag not in existing["tags"]:
                self.add_tag(existing["task_id"], normalized_tag)
            return existing["task_id"], False

        directory = Config.category_dir(Config.DOWNLOAD_ROOT, category)
        fields = {"savepath": str(directory), "category": directory.name}
        if content is None:
            fields["urls"] = source
        if normalized_tag:
            fields["tags"] = normalized_tag

        body, ctype = self.multipart(fields, content)
        raw = self._request("POST", "/api/v2/torrents/add", data=body, content_type=ctype)
        reply = raw.decode("utf-8", "replace").strip()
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
                    raise ValueError(
                        "Magnet link has an invalid base32 BitTorrent infohash"
                    ) from exc
                if len(decoded) == 20:
                    return decoded.hex()

        raise ValueError("Magnet link has no valid BitTorrent v1 infohash")

    @staticmethod
    def torrent_hash(data: bytes) -> str:
        length = len(data)

        def end(start: int) -> int:
            if start >= length:
                raise ValueError("Unexpected end of bencoded torrent data")

            marker = data[start : start + 1]
            if marker in {b"d", b"l"}:
                cursor = start + 1
                while cursor < length and data[cursor : cursor + 1] != b"e":
                    if marker == b"d":
                        cursor = end(cursor)
                    cursor = end(cursor)
                if cursor >= length or data[cursor : cursor + 1] != b"e":
                    raise ValueError("Unterminated bencoded container")
                return cursor + 1

            if marker == b"i":
                end_idx = data.find(b"e", start + 1)
                if end_idx == -1 or end_idx == start + 1:
                    raise ValueError("Invalid bencoded integer")
                return end_idx + 1

            if not marker.isdigit():
                raise ValueError(f"Invalid bencode token at offset {start}")

            colon = data.find(b":", start)
            if colon == -1:
                raise ValueError("Invalid bencoded byte string")

            byte_len = int(data[start:colon])
            if byte_len < 0 or colon + 1 + byte_len > length:
                raise ValueError("Invalid or truncated bencoded byte string")
            return colon + 1 + byte_len

        if not data.startswith(b"d"):
            raise ValueError("Torrent contents must start with a bencoded dictionary")

        cursor = 1
        while cursor < length and data[cursor : cursor + 1] != b"e":
            key_end = end(cursor)
            value_end = end(key_end)
            if data[cursor:key_end] == b"4:info":
                return hashlib.sha1(data[key_end:value_end]).hexdigest()
            cursor = value_end

        raise ValueError("Torrent contents have no info dictionary")


class DownloadTracker:
    ERROR_STATES = QBittorrentAdapter.ERROR_STATES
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
    ):
        self.path = path
        self.adapter = adapter

    def submit(
        self,
        source: str,
        category: str,
        *,
        subscription_id: str | None = None,
        item_id: str | None = None,
        torrent_file: bool = False,
    ) -> dict[str, Any]:
        if bool(subscription_id) != bool(item_id):
            raise ValueError("subscription-id and item-id must be provided together")

        tag = ""
        if subscription_id and item_id:
            with MediaState.open(self.path) as state:
                subscription, item = state.get_item(subscription_id, item_id)
                if item.get("status") in MediaState.NON_TRACKABLE_STATUSES:
                    raise ValueError("Subscription item is already handled or skipped")
                tag = state.item_tag(subscription, item_id)

        task_id, created = self.adapter().submit(
            source, category, tag, torrent_file=torrent_file
        )

        result: dict[str, Any] = {"task_id": task_id, "created": created}
        if subscription_id and item_id:
            result.update(subscription_id=subscription_id, item_id=item_id)
        return result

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
            paths = {
                pathlib.Path(row["mounted_path"]).resolve(): row["mounted_path"]
                for row in client.files(task["task_id"])
                if row.get("mounted_path")
            }
            for item in manifest:
                source = pathlib.Path(item["source"]).expanduser().resolve()
                if source not in paths:
                    raise ValueError(
                        f"Manifest source is not a file in this download: {source}"
                    )
                item["source"] = paths[source]

        with MediaState.open(self.path, write=True) as state:
            if args.subscription_id:
                subscription, item = state.get_item(args.subscription_id, args.item_id)
                if item.get("status") in MediaState.NON_TRACKABLE_STATUSES:
                    raise ValueError(
                        f"Subscription item {args.item_id} is already handled or skipped"
                    )
                if item.get("status") == "historical" and not task.get("complete"):
                    raise ValueError(
                        f"Historical item {args.item_id} can only be backfilled "
                        "with a completed download"
                    )

                linked = state.find_download(args.subscription_id, args.item_id)
                if (
                    linked
                    and task["task_id"] != linked
                    and not task.get("complete")
                    and state.downloads.get(linked, {}).get("status") != "error"
                ):
                    raise ValueError(
                        f"Subscription item {args.item_id} already has an "
                        "incomplete download"
                    )

                tag = state.item_tag(subscription, args.item_id)
                context = state.item_context(subscription, args.item_id)
            else:
                tag = None
                if not args.kind or not args.tmdb_id:
                    raise ValueError("Direct downloads require kind and tmdb-id")
                if args.kind == "movie" and (
                    args.season is not None or args.episode is not None
                ):
                    raise ValueError("Movie downloads do not accept season or episode")
                if args.kind == "tv" and args.season is None and not manifest:
                    raise ValueError("TV downloads require season or manifest")
                if args.tmdb_id < 1:
                    raise ValueError("Media identifiers are invalid")

                context = {
                    "title": args.title or task.get("name"),
                    "kind": args.kind,
                    "tmdb_id": args.tmdb_id,
                    "season": args.season,
                    "episode": args.episode,
                    "language": args.language,
                    "media_category": Config.media_category(
                        args.category or task.get("category")
                    ),
                }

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
            if tag and tag not in task.get("tags", []):
                client.add_tag(task["task_id"], tag)

        return {"download": download, "created": created}

    def delete(self, task_id: str, files: bool = False) -> dict[str, Any]:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")

        self.adapter().delete(normalized, delete_files=files)
        with MediaState.open(self.path, write=True) as state:
            removed = state.unlink_download(normalized)

        return {
            "task_id": normalized,
            "files_deleted": files,
            "queue_removed": removed is not None,
        }

    def scan_downloads(self) -> dict[str, Any]:
        completed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        pending = 0
        client = None

        with MediaState.open(self.path, write=True) as state:
            for task_id, download in sorted(state.downloads.items()):
                if download.get("status") in {"handled", "error"}:
                    continue

                try:
                    if client is None:
                        client = self.adapter()

                    task = (
                        client.status(task_id, wait=False)
                        if isinstance(client, QBittorrentAdapter)
                        else client.status(task_id)
                    )
                    if task.get("state") in self.ERROR_STATES:
                        raise RuntimeError(
                            f"Download is in state {task.get('state')!r}"
                        )

                    if not task.get("complete"):
                        download.update(status="pending", updated_at=MediaState.now())
                        state.sync_download(download)
                        pending += 1
                        continue

                    if not task.get("mounted_content_path"):
                        raise ValueError(
                            f"Completed download is outside {Config.DOWNLOAD_ROOT}: "
                            f"{task.get('content_path')}"
                        )

                    content = pathlib.Path(task["mounted_content_path"])
                    if not content.exists():
                        raise FileNotFoundError(
                            f"Mapped download path does not exist: {content}"
                        )

                    download.update(status="handled", updated_at=MediaState.now())
                    state.sync_download(download)

                    payload = {
                        key: download[key]
                        for key in self.COMPLETED_FIELDS
                        if download.get(key) is not None
                    }
                    payload["task_id"] = task_id
                    payload["mounted_content_path"] = str(content)
                    completed.append(payload)
                except Exception as exc:
                    download.update(
                        status="error", error=str(exc), updated_at=MediaState.now()
                    )
                    state.sync_download(download)
                    errors.append(
                        {
                            "task_id": task_id,
                            "title": download.get("title"),
                            "error_type": type(exc).__name__,
                            "error": str(exc),
                        }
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
        task_id = str(task.get("task_id") or "").strip().lower()
        if not task_id:
            raise ValueError("Download task ID is empty")

        old_id = state.find_download(
            context.get("subscription_id"), context.get("item_id"), task_id
        )
        old = state.downloads.get(old_id, {}) if old_id else {}
        replacing = bool(old_id and old_id != task_id)

        if not replacing:
            if (
                old.get("manifest") is not None
                and context.get("manifest") is not None
                and old["manifest"] != context["manifest"]
            ):
                raise ValueError(f"Tracked download {old_id} has a conflicting manifest")
            identity_keys = (
                "kind",
                "tmdb_id",
                "season",
                "episode",
                "subscription_id",
                "item_id",
            )
        else:
            identity_keys = ("kind", "tmdb_id", "subscription_id", "item_id")

        for key in identity_keys:
            if old.get(key) is not None and context.get(key) not in {None, old[key]}:
                raise ValueError(f"Tracked download {old_id} has conflicting {key}")

        status = (
            "error"
            if task.get("state") in self.ERROR_STATES
            else "complete"
            if task.get("complete")
            else "pending"
        )
        current = MediaState.now()
        base = {} if replacing else dict(old)

        record: dict[str, Any] = {
            **base,
            **{key: value for key, value in context.items() if value is not None},
            "status": (
                old["status"]
                if not reset and not replacing and old.get("status") in {"handled", "error"}
                else status
            ),
            "updated_at": current,
        }
        if record.get("manifest"):
            record.update(TvManifest.context(record["manifest"]))
        if reset or replacing:
            record.pop("error", None)
        record.setdefault("created_at", current)

        if replacing and old_id:
            del state.downloads[old_id]
        state.downloads[task_id] = record
        state.sync_download(record)

        return {"task_id": task_id, **record}, not bool(old)


def main() -> int:
    ap = argparse.ArgumentParser(description="Manage download tasks and query task details")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("submit-url")
    p.add_argument("--source", required=True)
    p.add_argument("--category", required=True, type=Config.media_category)
    p.add_argument("--subscription-id")
    p.add_argument("--item-id")

    p = sub.add_parser("submit-file")
    p.add_argument("--file", required=True)
    p.add_argument("--category", required=True, type=Config.media_category)
    p.add_argument("--subscription-id")
    p.add_argument("--item-id")

    p = sub.add_parser("list", help="List a bounded page of download tasks")
    p.add_argument("--filter", dest="torrent_filter", default="all")
    p.add_argument("--category")
    p.add_argument("--tag")
    p.add_argument("--name", help="Case-insensitive substring search across task names")
    p.add_argument("--scan-all", action="store_true", help="Scan every page for --name")
    p.add_argument("--sort", default="added_on")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--offset", type=int, default=0)

    p = sub.add_parser("status")
    p.add_argument("--task-id", required=True, action="append", dest="task_ids")

    p = sub.add_parser("files")
    p.add_argument("--task-id", required=True)

    sub.add_parser("transfer", help="Query global transfer information")

    p = sub.add_parser("track")
    p.add_argument("--task-id", required=True)
    p.add_argument("--subscription-id")
    p.add_argument("--item-id")
    p.add_argument("--title")
    p.add_argument("--kind", choices=["tv", "movie"])
    p.add_argument("--tmdb-id", type=int)
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.add_argument("--manifest", help="JSON array of mapped TV sources, seasons, and episodes")
    p.add_argument("--category", type=Config.media_category)
    p.add_argument("--language", default="zh-CN")

    p = sub.add_parser("delete")
    p.add_argument("--task-id", required=True)
    p.add_argument(
        "--files",
        action="store_true",
        help="Also delete the downloaded payload files",
    )

    args = ap.parse_args()
    tracker = DownloadTracker()

    if args.command == "track":
        result = tracker.track(args)
        code = "DOWNLOAD_TRACKED"
        message = "Download tracked" if result["created"] else "Tracked download updated"
    elif args.command == "delete":
        result = tracker.delete(args.task_id, files=args.files)
        code = "DOWNLOAD_DELETED"
        message = (
            "Download task deleted"
            + (" with payload files" if result["files_deleted"] else "")
            + ("; queue entry removed" if result["queue_removed"] else "")
        )
    elif args.command in {"submit-url", "submit-file"}:
        result = tracker.submit(
            args.source if args.command == "submit-url" else args.file,
            args.category,
            subscription_id=args.subscription_id,
            item_id=args.item_id,
            torrent_file=args.command == "submit-file",
        )
        code = "SUBMITTED"
        message = "Download task submitted" if result["created"] else "Existing task reused"
    else:
        client = QBittorrentAdapter()

        if args.command == "list":
            filters = {
                "torrent_filter": args.torrent_filter,
                "category": args.category,
                "tag": args.tag,
                "sort": args.sort,
                "reverse": args.reverse,
                "limit": args.limit,
            }
            scanned = None
            complete_scan = True

            if args.name:
                rows, scanned, complete_scan = client.find_tasks(
                    args.name,
                    start_offset=args.offset,
                    scan_all=args.scan_all,
                    **filters,
                )
            else:
                rows = client.list_tasks(offset=args.offset, **filters)

            tasks = [client.task_view(row) for row in rows]
            next_offset = (
                (None if complete_scan else args.offset + scanned)
                if args.name
                else (args.offset + len(tasks) if len(tasks) == args.limit else None)
            )
            result = {
                "tasks": tasks,
                "count": len(tasks),
                "offset": args.offset,
                "limit": args.limit,
                "next_offset": next_offset,
            }
            if scanned is not None:
                result["scanned"] = scanned
                result["complete_scan"] = complete_scan

            code = "TASK_SEARCH" if args.name else "TASKS"
            message = "Download task names searched" if args.name else "Download tasks listed"
        elif args.command == "status":
            tasks = [client.task_view(row) for row in client.task_rows(args.task_ids)]
            code = "STATUS"
            if len(tasks) == 1:
                message = "Status queried by task ID"
                result = tasks[0]
            else:
                message = "Status queried by task IDs"
                result = {"tasks": tasks, "count": len(tasks)}
        elif args.command == "transfer":
            code = "TRANSFER"
            message = "Global transfer information queried"
            result = {"transfer": client.transfer_info()}
        else:
            code = "FILES"
            message = "File list queried by task ID"
            result = {"task_id": args.task_id, "files": client.files(args.task_id)}

    print(
        json.dumps(
            {"ok": True, "code": code, "message": message, **result},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "ERROR",
                    "message": str(exc),
                    "error_type": type(exc).__name__,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(1)
