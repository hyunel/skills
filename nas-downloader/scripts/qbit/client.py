import base64
import binascii
import hashlib
import http.cookiejar
import json
import os
import pathlib
import string
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any


class QBittorrentClient:
    USER_AGENT = "nas-downloader/1.0"
    DEFAULT_TAG = "nas-downloader"
    ERROR_STATES = frozenset({"error", "missingFiles", "unknown"})

    def __init__(self) -> None:
        base_url = self._env("NAS_DOWNLOADER_BASE_URL", required=True) or ""
        self.base = self._validate_http_url(base_url, "Downloader API base URL").rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        origin = f"{parsed.scheme}://{parsed.netloc}"

        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies)
        )
        self.headers = {
            "User-Agent": self.USER_AGENT,
            "Origin": origin,
            "Referer": origin + "/",
        }
        self._authenticated = False

    def _env(self, name: str, *, required: bool = False) -> str | None:
        value = os.environ.get(name)
        if value:
            return value
        if required:
            raise RuntimeError(f"Missing environment variable {name}")
        return None

    def _download_root(self) -> pathlib.PurePosixPath:
        value = pathlib.PurePosixPath(self._env("NAS_DOWNLOADER_DOWNLOAD_ROOT", required=True) or "")
        if not value.is_absolute() or ".." in value.parts:
            raise ValueError("NAS_DOWNLOADER_DOWNLOAD_ROOT must be an absolute path without '..'")
        return value

    def _mount_root(self) -> pathlib.Path:
        value = pathlib.Path(self._env("NAS_DOWNLOAD_MOUNT_ROOT", required=True) or "").expanduser()
        if not value.is_absolute() or ".." in value.parts:
            raise ValueError("NAS_DOWNLOAD_MOUNT_ROOT must be an absolute path without '..'")
        return value

    def _validate_http_url(self, url: str, label: str = "URL") -> str:
        cleaned = (url or "").strip()
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"{label} must use HTTP or HTTPS: {url!r}")
        return cleaned

    def normalize_task_id(self, task_id: str) -> str:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")
        return normalized

    def _safe_category(self, category: str) -> str:
        cleaned = category.strip()
        if not cleaned or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned or cleaned.startswith("."):
            raise ValueError(f"Invalid category: {category!r}")
        return cleaned

    def mounted(self, source: str | None, *relative: str) -> pathlib.Path | None:
        if not source:
            return None
        base = pathlib.PurePosixPath(source)
        if not base.is_absolute() or ".." in base.parts:
            return None
        for part in relative:
            segment = pathlib.PurePosixPath(part)
            if segment.is_absolute() or ".." in segment.parts:
                return None
            base /= segment
        try:
            remainder = base.relative_to(self._download_root())
        except ValueError:
            return None
        return self._mount_root().joinpath(*remainder.parts)

    def authenticate(self) -> None:
        if self._authenticated:
            return
        if api_key := self._env("NAS_DOWNLOADER_API_KEY"):
            self.headers["Authorization"] = f"Bearer {api_key}"
            self._authenticated = True
            return

        raw = self._post_form(
            "/api/v2/auth/login",
            {
                "username": self._env("NAS_DOWNLOADER_USERNAME", required=True) or "",
                "password": self._env("NAS_DOWNLOADER_PASSWORD", required=True) or "",
            },
            authenticate=False,
        )
        reply = raw.decode("utf-8", "replace").strip()
        if reply != "Ok." and not (reply == "" and len(self.cookies) > 0):
            raise RuntimeError(f"Downloader authentication failed: {reply!r}")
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
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        with self.opener.open(request, timeout=20) as response:
            return response.read()

    def _post_form(self, path: str, fields: dict[str, str], *, authenticate: bool = True) -> bytes:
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

    def task_view(self, row: dict[str, Any]) -> dict[str, Any]:
        progress = float(row.get("progress") or 0.0)
        state = str(row.get("state") or "")
        complete = progress >= 0.999999 and state not in self.ERROR_STATES
        content = self.mounted(row.get("content_path"))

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

    def list_tasks(
        self,
        *,
        torrent_filter: str = "all",
        category: str | None = None,
        tag: str | None = None,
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
                "tag": tag,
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
            matches.extend(row for row in rows if needle in str(row.get("name") or "").casefold())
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
        rows = self._json("/api/v2/torrents/info", {"hashes": self.normalize_task_id(task_id)})
        return self.task_view(rows[0]) if rows else None

    def status(self, task_id: str, *, wait: bool = True) -> dict[str, Any]:
        return self.task_view(self.task_rows([task_id], wait=wait)[0])

    def files(self, task_id: str) -> list[dict[str, Any]]:
        normalized = self.normalize_task_id(task_id)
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
            for path in (self.mounted(save_path, name),)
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

    def add_tag(self, task_id: str, tag: str) -> None:
        cleaned = tag.strip()
        if not cleaned:
            raise ValueError("Tag is empty")
        self._post_form(
            "/api/v2/torrents/addTags",
            {"hashes": self.normalize_task_id(task_id), "tags": cleaned},
        )

    def delete(self, task_id: str, *, delete_files: bool = False) -> None:
        self._post_form(
            "/api/v2/torrents/delete",
            {
                "hashes": self.normalize_task_id(task_id),
                "deleteFiles": "true" if delete_files else "false",
            },
        )

    def _magnet_hash(self, source: str) -> str | None:
        parsed = urllib.parse.urlsplit(source)
        if parsed.scheme.lower() != "magnet":
            return None
        for key, value in urllib.parse.parse_qsl(parsed.query):
            if key.lower() != "xt" or not value.lower().startswith("urn:btih:"):
                continue
            digest = value.rsplit(":", 1)[-1].strip()
            if len(digest) == 40 and all(ch in string.hexdigits for ch in digest):
                return digest.lower()
            if len(digest) == 32:
                try:
                    decoded = base64.b32decode(digest.upper(), casefold=False)
                except binascii.Error as exc:
                    raise ValueError("Invalid base32 BitTorrent infohash") from exc
                if len(decoded) == 20:
                    return decoded.hex()
        raise ValueError("Magnet link has no valid BitTorrent v1 infohash")

    def _torrent_hash(self, data: bytes) -> str:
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

    def _resolve_payload(self, source: str) -> tuple[bytes | None, str]:
        if expected := self._magnet_hash(source):
            return None, expected
        lowered = source.strip().lower()
        if lowered.startswith(("http://", "https://")):
            url = self._validate_http_url(source, "Torrent source URL")
            request = urllib.request.Request(url, headers={"User-Agent": self.USER_AGENT})
            with urllib.request.urlopen(request, timeout=20) as response:
                content = response.read()
        else:
            content = pathlib.Path(source).expanduser().read_bytes()
        return content, self._torrent_hash(content)

    def _multipart(self, fields: dict[str, str], torrent: bytes | None) -> tuple[bytes, str]:
        boundary = "----nas-downloader-" + uuid.uuid4().hex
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

    def submit(
        self,
        source: str,
        *,
        category: str | None = None,
        tag: str | None = None,
    ) -> tuple[str, bool]:
        content, expected = self._resolve_payload(source)
        resolved_tag = (tag or self.DEFAULT_TAG).strip() or self.DEFAULT_TAG

        existing = self.task_by_hash(expected)
        if existing:
            if existing["state"] in self.ERROR_STATES:
                raise RuntimeError(f"Existing task is in state {existing['state']!r}")
            if resolved_tag not in existing.get("tags", []):
                self.add_tag(existing["task_id"], resolved_tag)
            return existing["task_id"], False

        root = self._download_root()
        fields: dict[str, str] = {"tags": resolved_tag}
        if category:
            safe_cat = self._safe_category(category)
            fields["savepath"] = str(root / safe_cat)
            fields["category"] = safe_cat
        else:
            fields["savepath"] = str(root)
        if content is None:
            fields["urls"] = source

        body, content_type = self._multipart(fields, content)
        reply = (
            self._request("POST", "/api/v2/torrents/add", data=body, content_type=content_type)
            .decode("utf-8", "replace")
            .strip()
        )
        if reply not in {"Ok.", ""}:
            try:
                result = json.loads(reply)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Downloader rejected the task submission: {reply!r}") from exc
            if (
                not isinstance(result, dict)
                or int(result.get("failure_count") or 0) > 0
                or int(result.get("success_count") or 0) + int(result.get("pending_count") or 0) < 1
            ):
                raise RuntimeError(f"Downloader rejected the task submission: {reply!r}")
        return expected, True
