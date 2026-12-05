#!/usr/bin/env python3
import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from downloader import DownloadTracker, QBittorrentAdapter
from common.config import Config
from common.media_api import TmdbClient
from common.media_state import MediaState


class MediaSubscriptions:
    def __init__(self, path: pathlib.Path | None = None, downloader=QBittorrentAdapter):
        self.path = path
        self.downloader = downloader
        self.downloads = DownloadTracker(path, downloader)

    def add(self, args: argparse.Namespace) -> dict[str, Any]:
        title = (args.title or "").strip()
        if not title:
            raise ValueError("Subscription title must not be empty")

        seasons = sorted(set(args.season or []))
        if args.tmdb_id < 1:
            raise ValueError("tmdb-id must be positive")
        if args.kind == "movie" and args.season is not None:
            raise ValueError("Movie subscriptions do not accept season")
        if any(season < 0 for season in seasons):
            raise ValueError("season must not be negative")

        if args.mode == "search":
            if args.kind != "tv" or not seasons:
                raise ValueError("Search subscriptions require TV seasons")
            if args.feed_url:
                raise ValueError("Search subscriptions do not accept feed-url")
        elif not args.feed_url:
            raise ValueError("RSS subscriptions require feed-url")

        identifier = (
            re.sub(r"[^a-z0-9]+", "-", (args.id or title).casefold()).strip("-")
            or f"tmdb-{args.tmdb_id}"
        )

        if args.mode == "search":
            episodes = [
                item
                for season in seasons
                for item in self._episodes(args.tmdb_id, season, args.language)
            ]
            items = {
                item["item_id"]: {
                    **item,
                    "status": "historical" if self._aired(item) else "pending",
                }
                for item in episodes
            }
            rss = None
        else:
            feed_url = Config.validate_http_url(args.feed_url, "RSS URL")
            feed = self._rss_items(feed_url)
            items = {
                item["item_id"]: {**item, "status": "historical"}
                for item in feed
            }
            rss = {
                "url": feed_url,
                "title_filter": args.title_filter or title,
                "group_filter": args.group_filter,
            }

        current = MediaState.now()
        subscription = {
            "id": identifier,
            "title": title,
            "mode": args.mode,
            "kind": args.kind,
            "tmdb_id": args.tmdb_id,
            "season": seasons[0] if len(seasons) == 1 else None,
            "seasons": seasons or None,
            "language": args.language,
            "preference": (args.preference or "").strip() or None,
            "status": "active",
            "rss": rss,
            "category": args.category,
            "items": items,
            "created_at": current,
            "updated_at": current,
        }

        with MediaState.open(self.path, write=True) as state:
            if identifier in state.subscriptions:
                raise ValueError("Subscription already exists")
            state.subscriptions[identifier] = subscription
            self._update_subscription(subscription)

        return {"subscription": self._summary(subscription)}

    def remove(self, identifier: str) -> dict[str, Any]:
        with MediaState.open(self.path, write=True) as state:
            subscription = state.remove_subscription(identifier)
        return {"id": identifier, "title": subscription["title"]}

    def update(self, args: argparse.Namespace) -> dict[str, Any]:
        changed: dict[str, Any] = {}

        with MediaState.open(self.path, write=True) as state:
            subscription = state.get_subscription(args.id)
            if subscription["mode"] != "rss" and any(
                value is not None
                for value in (args.feed_url, args.title_filter, args.group_filter)
            ):
                raise ValueError("RSS options cannot be updated on a search subscription")

            if args.title is not None:
                title = args.title.strip()
                if not title:
                    raise ValueError("Subscription title must not be empty")
                if title != subscription.get("title"):
                    subscription["title"] = title
                    changed["title"] = title

            if args.language is not None and args.language != subscription.get("language"):
                subscription["language"] = args.language
                changed["language"] = args.language

            if args.category is not None and args.category != subscription.get("category"):
                subscription["category"] = args.category
                changed["category"] = args.category

            if subscription["mode"] == "rss":
                rss = subscription.setdefault("rss", {})
                if args.feed_url is not None:
                    feed_url = Config.validate_http_url(args.feed_url, "RSS URL")
                    if feed_url != rss.get("url"):
                        rss["url"] = feed_url
                        changed["feed_url"] = feed_url
                if args.title_filter is not None and args.title_filter != rss.get("title_filter"):
                    rss["title_filter"] = args.title_filter
                    changed["title_filter"] = args.title_filter
                if args.group_filter is not None and args.group_filter != rss.get("group_filter"):
                    rss["group_filter"] = args.group_filter
                    changed["group_filter"] = args.group_filter

            if args.preference is not None:
                preference = args.preference.strip() or None
                if preference != subscription.get("preference"):
                    subscription["preference"] = preference
                    changed["preference"] = preference

            if not changed:
                raise ValueError("No subscription field changed")

            subscription["updated_at"] = MediaState.now()
            summary = self._summary(subscription)

        return {"id": summary["id"], "subscription": summary, "changed": changed}

    def status(self, identifier: str | None, refresh: bool, details: bool) -> dict[str, Any]:
        with MediaState.open(self.path, write=refresh) as state:
            selected = (
                [(identifier, state.get_subscription(identifier))]
                if identifier
                else sorted(state.subscriptions.items())
            )
            changes = [self._sync(state, item) for _, item in selected] if refresh else []
            subscriptions = [self._summary(item, details) for _, item in selected]

        return {"subscriptions": subscriptions, "changes": changes}

    def acknowledge_item(self, identifier: str, item_id: str) -> dict[str, Any]:
        with MediaState.open(self.path, write=True) as state:
            subscription, item = state.get_item(identifier, item_id)
            already = item.get("status") == "handled"

            if not already:
                tracked_id = state.find_download(identifier, item_id)
                download = state.downloads.get(tracked_id) if tracked_id else None
                if download and download.get("status") != "handled":
                    raise ValueError("Subscription download is not ready")

                if subscription["mode"] == "rss" and item.get("status") != "complete":
                    raise ValueError("Only completed RSS downloads can be acknowledged")
                if subscription["mode"] == "search" and item.get("status") not in {
                    "pending",
                    "complete",
                }:
                    raise ValueError("Search item is not ready to be acknowledged")

                item.pop("error", None)
                item["status"] = "handled"
                subscription["updated_at"] = MediaState.now()
                completed = self._update_subscription(subscription)
            else:
                completed = subscription.get("status") == "completed"

        return {
            "id": identifier,
            "item_id": item_id,
            "already_handled": already,
            "subscription_completed": completed,
        }

    def skip_item(self, identifier: str, item_id: str, reason: str) -> dict[str, Any]:
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValueError("Skipping an RSS item requires a reason")

        with MediaState.open(self.path, write=True) as state:
            subscription, item = state.get_item(identifier, item_id)
            if subscription["mode"] != "rss":
                raise ValueError("Only RSS items can be skipped")

            already = item.get("status") == "skipped"
            if not already:
                if item.get("status") != "pending":
                    raise ValueError("Only pending RSS items can be skipped")

                if state.find_download(identifier, item_id) or self.downloader().task_by_tag(
                    state.item_tag(subscription, item_id)
                ):
                    raise ValueError("RSS item already has a download task")

                item.update(status="skipped", skip_reason=cleaned_reason)
                subscription["updated_at"] = MediaState.now()

            final_reason = item["skip_reason"]

        return {
            "id": identifier,
            "item_id": item_id,
            "already_skipped": already,
            "skip_reason": final_reason,
        }

    def scan_subscriptions(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "rss_items": [],
            "search_items": [],
            "pending_downloads": 0,
            "errors": [],
        }

        with MediaState.open(self.path, write=True) as state:
            for identifier, subscription in sorted(state.subscriptions.items()):
                try:
                    changes = self._sync(state, subscription)
                    for key in ("rss_items", "search_items", "errors"):
                        result[key].extend(changes.get(key, []))
                    result["pending_downloads"] += changes.get("pending_downloads", 0)
                except Exception as exc:
                    result["errors"].append(
                        {
                            "subscription_id": identifier,
                            "title": subscription.get("title"),
                            "error_type": type(exc).__name__,
                            "error": str(exc),
                        }
                    )

        return result

    def _sync(self, state: MediaState, subscription: dict[str, Any]) -> dict[str, Any]:
        return (
            self._sync_rss(state, subscription)
            if subscription["mode"] == "rss"
            else self._sync_search(state, subscription)
        )

    def _sync_rss(self, state: MediaState, subscription: dict[str, Any]) -> dict[str, Any]:
        rss = subscription["rss"]

        for item in self._rss_items(rss["url"]):
            previous = subscription["items"].get(item["item_id"])
            if previous is None:
                subscription["items"][item["item_id"]] = {**item, "status": "pending"}
            elif previous.get("status") == "pending":
                previous.update(item)

        subscription["updated_at"] = MediaState.now()

        return {
            "rss_items": [
                {
                    **item,
                    **state.item_context(subscription, item_id),
                    "subscription_title": subscription["title"],
                    "rss": rss,
                    "preference": subscription.get("preference"),
                    "download_tag": state.item_tag(subscription, item_id),
                }
                for item_id, item in subscription["items"].items()
                if item.get("status") == "pending"
            ],
            "search_items": [],
            "pending_downloads": 0,
            "errors": [],
        }

    def _sync_search(self, state: MediaState, subscription: dict[str, Any]) -> dict[str, Any]:
        seasons = subscription.get("seasons")
        if seasons is None:
            seasons = [subscription["season"]] if subscription.get("season") is not None else []

        previous = subscription["items"]
        subscription["items"] = {
            item["item_id"]: {
                **previous.get(item["item_id"], {}),
                **item,
                "status": previous.get(item["item_id"], {}).get("status", "pending"),
            }
            for season in seasons
            for item in self._episodes(
                subscription["tmdb_id"],
                season,
                subscription.get("language", "zh-CN"),
            )
        }

        client = None
        search_items: list[dict[str, Any]] = []
        pending = 0
        waiting = 0

        for item_id, item in subscription["items"].items():
            if item.get("status") in MediaState.TERMINAL_ITEMS | {"error"}:
                continue

            if not self._aired(item):
                item["status"] = "pending"
                waiting += 1
                continue

            tracked_id = state.find_download(subscription["id"], item_id)
            queued = state.downloads.get(tracked_id) if tracked_id else None
            if queued:
                state.sync_download(queued)
                if queued.get("status") not in {"handled", "error"}:
                    pending += 1
                continue

            if client is None:
                client = self.downloader()

            task = client.task_by_tag(state.item_tag(subscription, item_id))
            if task:
                registered, _ = self.downloads.register(
                    state,
                    task,
                    state.item_context(subscription, item_id),
                )
                if registered.get("status") not in {"handled", "error"}:
                    pending += 1
                continue

            item["status"] = "pending"
            search_items.append(
                {
                    **state.item_context(subscription, item_id),
                    "air_date": item.get("air_date"),
                    "preference": subscription.get("preference"),
                }
            )

        self._update_subscription(subscription)
        subscription["updated_at"] = MediaState.now()

        return {
            "rss_items": [],
            "search_items": search_items,
            "pending_downloads": pending,
            "waiting_air": waiting,
            "errors": [],
        }

    @staticmethod
    def _aired(item: dict[str, Any]) -> bool:
        air_date = item.get("air_date")
        if not air_date:
            return False

        try:
            return datetime.date.fromisoformat(str(air_date)) <= datetime.date.today()
        except ValueError:
            return False

    def _update_subscription(self, subscription: dict[str, Any]) -> bool:
        if subscription["mode"] != "search":
            subscription["status"] = "active"
            return False

        items = subscription["items"].values()
        complete = bool(subscription["items"]) and all(
            self._aired(item) and item.get("status") in MediaState.TERMINAL_ITEMS
            for item in items
        )
        subscription["status"] = "completed" if complete else "active"

        if complete:
            subscription.setdefault("completed_at", MediaState.now())
        else:
            subscription.pop("completed_at", None)

        return complete

    @staticmethod
    def _summary(subscription: dict[str, Any], details: bool = False) -> dict[str, Any]:
        items = subscription["items"]
        progress = {
            "total": len(items),
            "historical": 0,
            "waiting_air": 0,
            "pending": 0,
            "downloading": 0,
            "complete": 0,
            "handled": 0,
            "skipped": 0,
            "error": 0,
        }

        for item in items.values():
            status = item.get("status", "pending")
            if status in {"submitted", "downloading"}:
                status = "downloading"
            elif (
                status == "pending"
                and subscription["mode"] == "search"
                and not MediaSubscriptions._aired(item)
            ):
                status = "waiting_air"

            if status in progress:
                progress[status] += 1

        result: dict[str, Any] = {
            "id": subscription["id"],
            "title": subscription["title"],
            "mode": subscription["mode"],
            "kind": subscription["kind"],
            "tmdb_id": subscription["tmdb_id"],
            "season": subscription.get("season"),
            "seasons": subscription.get("seasons")
            or ([subscription["season"]] if subscription.get("season") is not None else None),
            "preference": subscription.get("preference"),
            "status": subscription.get("status", "active"),
            "progress": progress,
            "updated_at": subscription.get("updated_at"),
        }
        if details:
            result["items"] = [
                {"item_id": item_id, **item} for item_id, item in items.items()
            ]
        return result

    @staticmethod
    def _episodes(tmdb_id: int, season: int, language: str) -> list[dict[str, Any]]:
        data = TmdbClient.get(f"tv/{tmdb_id}/season/{season}", {"language": language})
        result: list[dict[str, Any]] = []

        for row in data.get("episodes", []):
            if not isinstance(row, dict):
                continue

            number = row.get("episode_number")
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                continue

            name = str(row.get("name") or "")
            result.append(
                {
                    "item_id": f"s{season:02d}e{number:02d}",
                    "title": f"S{season:02d}E{number:02d}" + (f" {name}" if name else ""),
                    "name": name or None,
                    "season": season,
                    "episode": number,
                    "air_date": row.get("air_date") or None,
                }
            )

        return result

    @staticmethod
    def _rss_items(url: str) -> list[dict[str, Any]]:
        validated_url = Config.validate_http_url(url, "RSS URL")
        request = urllib.request.Request(
            validated_url, headers={"User-Agent": Config.USER_AGENT}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            root = ET.fromstring(response.read())

        wanted = {"title", "pubdate", "published", "updated", "guid", "id"}
        result: list[dict[str, Any]] = []

        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1].lower() not in {"item", "entry"}:
                continue

            values: dict[str, str] = {}
            source: str | None = None
            page_url: str | None = None

            # Prefer direct children so nested metadata (e.g. <author><id>) does not
            # shadow entry-level fields.
            for child in list(node):
                name = child.tag.rsplit("}", 1)[-1].lower()
                value = (child.text or "").strip()
                if name in wanted and value:
                    values.setdefault(name, value)

                rel = (child.attrib.get("rel") or "").strip().lower()
                if source is None and (
                    name == "enclosure" or (name == "link" and rel == "enclosure")
                ):
                    source = (
                        child.attrib.get("url") or child.attrib.get("href") or ""
                    ).strip() or None
                elif source is None and name in {"magneturi", "torrent"} and value:
                    source = value

                if page_url is None and name == "link" and rel in {"", "alternate"}:
                    page_url = (child.attrib.get("href") or value).strip() or None

            if source is None:
                for desc in node.iter():
                    if desc is node:
                        continue
                    name = desc.tag.rsplit("}", 1)[-1].lower()
                    value = (desc.text or "").strip()
                    if name == "enclosure":
                        source = (
                            desc.attrib.get("url") or desc.attrib.get("href") or ""
                        ).strip() or None
                    elif name in {"magneturi", "torrent"} and value:
                        source = value
                    if source is not None:
                        break

            title = values.get("title", "")
            published = (
                values.get("pubdate")
                or values.get("published")
                or values.get("updated", "")
            )
            identity = values.get("guid") or values.get("id") or source or page_url
            if not identity:
                raise ValueError("RSS item has no stable ID, enclosure URL, or page URL")

            result.append(
                {
                    "item_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
                    "title": title,
                    "published": published,
                    "source": source,
                    "page_url": page_url,
                    "entry_xml": ET.tostring(node, encoding="unicode"),
                }
            )

        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage media subscriptions")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add")
    add.add_argument("--id")
    add.add_argument("--title", required=True)
    add.add_argument("--mode", choices=["rss", "search"], required=True)
    add.add_argument("--kind", choices=["tv", "movie"], required=True)
    add.add_argument("--tmdb-id", required=True, type=int)
    add.add_argument("--season", type=int, action="append", help="Repeat for multiple seasons")
    add.add_argument("--language", default="zh-CN")
    add.add_argument("--preference", default="")
    add.add_argument("--feed-url")
    add.add_argument("--title-filter", default="")
    add.add_argument("--group-filter", default="")
    add.add_argument("--category", required=True, type=Config.media_category)

    remove = commands.add_parser("remove")
    remove.add_argument("--id", required=True)

    update = commands.add_parser("update")
    update.add_argument("--id", required=True)
    update.add_argument("--title")
    update.add_argument("--preference")
    update.add_argument("--language")
    update.add_argument("--category", type=Config.media_category)
    update.add_argument("--feed-url")
    update.add_argument("--title-filter")
    update.add_argument("--group-filter")

    status = commands.add_parser("status")
    status.add_argument("--id")
    status.add_argument("--refresh", action="store_true")
    status.add_argument("--details", action="store_true")

    commands.add_parser("list")

    ack = commands.add_parser("ack")
    ack.add_argument("--id", required=True)
    ack.add_argument("--item-id", required=True)

    skip = commands.add_parser("skip")
    skip.add_argument("--id", required=True)
    skip.add_argument("--item-id", required=True)
    skip.add_argument("--reason", required=True)

    args = parser.parse_args()
    manager = MediaSubscriptions()

    if args.command == "add":
        code, message, result = "SUBSCRIPTION_ADDED", "Subscription added", manager.add(args)
    elif args.command == "remove":
        code, message, result = (
            "SUBSCRIPTION_REMOVED",
            "Subscription removed; downloads and media were not changed",
            manager.remove(args.id),
        )
    elif args.command == "update":
        code, message, result = (
            "SUBSCRIPTION_UPDATED",
            "Subscription updated",
            manager.update(args),
        )
    elif args.command == "list":
        items = manager.status(None, False, False)["subscriptions"]
        code, message, result = "SUBSCRIPTIONS", "Subscription list", {
            "subscriptions": items,
            "count": len(items),
        }
    elif args.command == "status":
        result = manager.status(args.id, args.refresh, args.details)
        result["count"] = len(result["subscriptions"])
        code, message = "SUBSCRIPTION_STATUS", "Subscription status"
    elif args.command == "skip":
        result = manager.skip_item(args.id, args.item_id, args.reason)
        code, message = (
            "ITEM_ALREADY_SKIPPED" if result.pop("already_skipped") else "ITEM_SKIPPED",
            "RSS item skipped",
        )
    else:
        result = manager.acknowledge_item(args.id, args.item_id)
        code, message = (
            "ITEM_ALREADY_ACKED" if result.pop("already_handled") else "ITEM_ACKED",
            "Subscription item acknowledged",
        )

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
