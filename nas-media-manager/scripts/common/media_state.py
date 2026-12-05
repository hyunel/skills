import datetime
import hashlib
import json
import os
import pathlib
import tempfile
from contextlib import contextmanager
from typing import Any

from common.config import Config

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback for local tests
    fcntl = None  # type: ignore[assignment]


class TvManifest:
    @staticmethod
    def load(path: str | pathlib.Path) -> list[dict[str, Any]]:
        rows = json.loads(pathlib.Path(path).expanduser().read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows:
            raise ValueError("TV manifest must be a non-empty JSON array")

        items: list[dict[str, Any]] = []
        seen: set[tuple[int, int]] = set()

        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise ValueError(f"Manifest item {index} must be an object")

            source, season, episode = row.get("source"), row.get("season"), row.get("episode")
            if not isinstance(source, str) or not source:
                raise ValueError(f"Manifest item {index} is missing source")
            if (
                not isinstance(season, int)
                or isinstance(season, bool)
                or season < 0
                or not isinstance(episode, int)
                or isinstance(episode, bool)
                or episode < 1
            ):
                raise ValueError(f"Manifest item {index} has an invalid season or episode")
            if (season, episode) in seen:
                raise ValueError(f"Manifest item {index} duplicates season and episode")
            seen.add((season, episode))

            item: dict[str, Any] = {"source": source, "season": season, "episode": episode}
            if "symlink_target" in row:
                target = row["symlink_target"]
                if not isinstance(target, str) or not pathlib.PurePosixPath(target).is_absolute():
                    raise ValueError(f"Manifest item {index} has an invalid symlink_target")
                item["symlink_target"] = target

            items.append(item)

        return items

    @staticmethod
    def context(items: list[dict[str, Any]]) -> dict[str, Any]:
        seasons = sorted({item["season"] for item in items})
        return {
            "manifest": items,
            "seasons": seasons,
            "season": seasons[0] if len(seasons) == 1 else None,
            "episode": items[0]["episode"] if len(items) == 1 else None,
        }


class MediaState:
    VERSION = 3
    TERMINAL_ITEMS = frozenset({"historical", "handled"})
    NON_TRACKABLE_STATUSES = frozenset({"handled", "skipped"})
    RESETTABLE_ITEM_STATUSES = frozenset({"submitted", "downloading", "complete", "error"})
    _DOWNLOAD_TO_ITEM_STATUS = {
        "handled": "complete",
        "complete": "complete",
        "error": "error",
    }

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.subscriptions: dict[str, dict[str, Any]] = data["subscriptions"]
        self.downloads: dict[str, dict[str, Any]] = data["downloads"]

    @staticmethod
    def now() -> str:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    @staticmethod
    def atomic_write(path: pathlib.Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))

        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise

    @classmethod
    @contextmanager
    def open(cls, path: pathlib.Path | None = None, write: bool = False):
        resolved = path or (
            Config.hermes_home() / "state" / "nas-media-manager" / "subscriptions.json"
        )
        resolved.parent.mkdir(parents=True, exist_ok=True)

        with resolved.with_name(resolved.name + ".lock").open("a+") as lock:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX if write else fcntl.LOCK_SH)

            try:
                data = (
                    json.loads(resolved.read_text(encoding="utf-8"))
                    if resolved.exists()
                    else {"version": cls.VERSION, "subscriptions": {}, "downloads": {}}
                )
                if not isinstance(data, dict) or data.get("version") != cls.VERSION:
                    raise ValueError("Media state registry format is not supported")
                if not isinstance(data.get("subscriptions"), dict) or not isinstance(
                    data.get("downloads"), dict
                ):
                    raise ValueError("Media state registry is invalid")

                yield cls(data)

                if write:
                    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                    cls.atomic_write(resolved, payload)
            finally:
                if fcntl is not None:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def get_subscription(self, subscription_id: str) -> dict[str, Any]:
        subscription = self.subscriptions.get(subscription_id)
        if subscription is None:
            raise KeyError(f"Unknown subscription: {subscription_id}")
        return subscription

    def get_item(self, subscription_id: str, item_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        subscription = self.get_subscription(subscription_id)
        item = subscription["items"].get(item_id)
        if item is None:
            raise KeyError(f"Unknown subscription item: {item_id}")
        return subscription, item

    def find_download(
        self,
        subscription_id: str | None,
        item_id: str | None,
        task_id: str | None = None,
    ) -> str | None:
        matches = [
            key
            for key, record in self.downloads.items()
            if (task_id is not None and key == task_id)
            or (
                subscription_id
                and record.get("subscription_id") == subscription_id
                and record.get("item_id") == item_id
            )
        ]
        if len(matches) > 1:
            raise RuntimeError("Subscription item has multiple tracked downloads")
        return matches[0] if matches else None

    @staticmethod
    def item_tag(subscription: dict[str, Any], item_id: str) -> str:
        item = subscription["items"][item_id]
        if subscription["mode"] == "search":
            return Config.media_tag(
                f"nas-media.tmdb-{subscription['tmdb_id']}."
                f"s{item['season']:02d}e{item['episode']:02d}"
            )

        owner = hashlib.sha256(subscription["id"].encode("utf-8")).hexdigest()[:12]
        return Config.media_tag(f"nas-media.rss-{owner}.{item_id}")

    @staticmethod
    def item_context(subscription: dict[str, Any], item_id: str) -> dict[str, Any]:
        item = subscription["items"][item_id]
        season = item.get("season", subscription.get("season"))
        return {
            "title": item.get("title") or subscription["title"],
            "kind": subscription["kind"],
            "tmdb_id": subscription["tmdb_id"],
            "season": season,
            "seasons": item.get("seasons")
            or ([season] if season is not None else subscription.get("seasons")),
            "episode": item.get("episode"),
            "manifest": item.get("manifest"),
            "language": subscription.get("language", "zh-CN"),
            "media_category": subscription["category"],
            "subscription_id": subscription["id"],
            "item_id": item_id,
        }

    def sync_download(self, download: dict[str, Any]) -> None:
        subscription = self.subscriptions.get(download.get("subscription_id"))
        item_id = download.get("item_id")
        if not subscription or item_id not in subscription["items"]:
            return

        item = subscription["items"][item_id]
        if subscription["mode"] == "rss" and download.get("manifest"):
            item.update(TvManifest.context(download["manifest"]))

        item["status"] = self._DOWNLOAD_TO_ITEM_STATUS.get(download["status"], "downloading")
        if download["status"] == "error" and download.get("error"):
            item["error"] = download["error"]
        elif download["status"] != "error":
            item.pop("error", None)

        subscription["updated_at"] = download["updated_at"]

    def unlink_download(self, task_id: str) -> dict[str, Any] | None:
        download = self.downloads.pop(task_id, None)
        if download is None:
            return None

        subscription = self.subscriptions.get(download.get("subscription_id"))
        item_id = download.get("item_id")
        if subscription and item_id in subscription["items"]:
            item = subscription["items"][item_id]
            if item.get("status") in self.RESETTABLE_ITEM_STATUSES:
                item["status"] = "pending"
                item.pop("error", None)
                if subscription["mode"] == "rss":
                    for key in ("manifest", "seasons", "season", "episode"):
                        item.pop(key, None)
            subscription["updated_at"] = self.now()

        return download

    def remove_subscription(self, subscription_id: str) -> dict[str, Any]:
        if subscription_id not in self.subscriptions:
            raise KeyError(f"Unknown subscription: {subscription_id}")

        subscription = self.subscriptions.pop(subscription_id)
        timestamp = self.now()

        for download in self.downloads.values():
            if download.get("subscription_id") == subscription_id:
                download.pop("subscription_id", None)
                download.pop("item_id", None)
                download["updated_at"] = timestamp

        return subscription
