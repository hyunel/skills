#!/usr/bin/env python3
import argparse
import datetime
import hashlib
import pathlib
import re
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from common.cli import run_cli
from common.config import Config
from common.media_api import TmdbClient
from common.media_state import MediaState


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _normalized_seasons(subscription: dict[str, Any]) -> list[int]:
    seasons = subscription.get("seasons")
    if seasons is not None:
        return sorted(seasons)
    season = subscription.get("season")
    return [season] if season is not None else []


class MediaSubscriptions:
    def __init__(self, path: pathlib.Path | None = None) -> None:
        self.path = path

    @staticmethod
    def _build_identifier(
        args: argparse.Namespace,
        seasons: list[int],
        feed_url: str | None,
        existing: dict[str, dict[str, Any]],
    ) -> str:
        group_key = (args.group_filter or "").strip().casefold()
        for current in existing.values():
            if (
                current.get("mode") != args.mode
                or current.get("kind") != args.kind
                or current.get("tmdb_id") != args.tmdb_id
                or _normalized_seasons(current) != seasons
            ):
                continue
            if args.mode == "search":
                raise ValueError("Subscription already exists")
            current_rss = current.get("rss") or {}
            if (
                current_rss.get("url") == feed_url
                and (current_rss.get("group_filter") or "").strip().casefold() == group_key
            ):
                raise ValueError("Subscription already exists")

        title_slug = _slug(args.title)
        if re.search(r"[a-z]", title_slug):
            base = title_slug
        else:
            season_suffix = (
                "-" + "-".join(f"s{season:02d}" for season in seasons) if seasons else ""
            )
            base = f"{args.kind}-{args.tmdb_id}{season_suffix}"

        if base not in existing:
            return base

        if args.mode == "rss" and args.group_filter:
            group_slug = _slug(args.group_filter)
            if re.search(r"[a-z]", group_slug) and f"{base}-{group_slug}" not in existing:
                return f"{base}-{group_slug}"

        index = 2
        while f"{base}-{index}" in existing:
            index += 1
        return f"{base}-{index}"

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
            feed_url = None
            episodes = [
                item
                for season in seasons
                for item in self._episodes(args.tmdb_id, season, args.language)
            ]
            items = {
                item["item_id"]: {
                    **item,
                    "status": "historical" if self._aired(item, strict=True) else "pending",
                }
                for item in episodes
            }
            rss = None
        else:
            if not args.feed_url:
                raise ValueError("RSS subscriptions require feed-url")
            feed_url = Config.validate_http_url(args.feed_url, "RSS URL")
            items = {
                item["item_id"]: {
                    **{k: v for k, v in item.items() if k != "entry_xml"},
                    "status": "historical",
                }
                for item in self._rss_items(feed_url)
            }
            rss = {
                "url": feed_url,
                "title_filter": args.title_filter or title,
                "group_filter": args.group_filter,
            }

        with MediaState.open(self.path, write=True) as state:
            identifier = self._build_identifier(args, seasons, feed_url, state.subscriptions)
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
            state.subscriptions[identifier] = subscription
            self._update_subscription(subscription)
            view = self._view(subscription)

        return {"subscription": view}

    def remove(self, identifier: str) -> dict[str, Any]:
        with MediaState.open(self.path, write=True) as state:
            subscription = state.remove_subscription(identifier)
        return {"id": identifier, "title": subscription["title"]}

    def update(self, args: argparse.Namespace) -> dict[str, Any]:
        has_rss_args = any(
            value is not None
            for value in (args.feed_url, args.title_filter, args.group_filter)
        )
        new_feed_url = (
            Config.validate_http_url(args.feed_url, "RSS URL")
            if args.feed_url is not None
            else None
        )
        baseline_feed: list[dict[str, Any]] | None = None

        with MediaState.open(self.path) as state:
            current_sub = state.get_subscription(args.id)
            if current_sub["mode"] != "rss" and has_rss_args:
                raise ValueError("RSS options cannot be updated on a search subscription")
            need_fetch = (
                new_feed_url is not None
                and new_feed_url != (current_sub.get("rss") or {}).get("url")
            )

        if need_fetch and new_feed_url is not None:
            baseline_feed = self._rss_items(new_feed_url)

        changed: dict[str, Any] = {}
        with MediaState.open(self.path, write=True) as state:
            subscription = state.get_subscription(args.id)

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
                if new_feed_url is not None and new_feed_url != rss.get("url"):
                    rss["url"] = new_feed_url
                    changed["feed_url"] = new_feed_url
                    for entry in baseline_feed or []:
                        subscription["items"].setdefault(
                            entry["item_id"],
                            {
                                **{k: v for k, v in entry.items() if k != "entry_xml"},
                                "status": "historical",
                            },
                        )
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

            if changed:
                subscription["updated_at"] = MediaState.now()
            view = self._view(subscription)

        return {"subscription": view, "changed": changed}

    def list_subscriptions(
        self, identifier: str | None = None, refresh: bool = False
    ) -> dict[str, Any]:
        if refresh:
            self._refresh([identifier] if identifier else None, collect_errors=False)

        with MediaState.open(self.path) as state:
            if identifier:
                return {"subscription": self._view(state.get_subscription(identifier))}
            return {
                "subscriptions": [
                    self._view(item) for _, item in sorted(state.subscriptions.items())
                ]
            }

    def mark_item(
        self,
        identifier: str,
        item_id: str,
        status: str,
        *,
        task_id: str | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        with MediaState.open(self.path, write=True) as state:
            subscription, item = state.get_item(identifier, item_id)
            current = item.get("status")
            if current in {"handled", "skipped"}:
                raise ValueError(f"Subscription item {item_id} is already {current}")
            if status == "pending" and current == "historical":
                raise ValueError(f"Historical item {item_id} cannot be reset to pending")

            item["status"] = status
            if status == "downloading":
                item.pop("error", None)
                if task_id and task_id.strip():
                    item["task_id"] = task_id.strip().lower()
            elif status == "pending":
                item.pop("task_id", None)
                item.pop("error", None)
            elif status == "error":
                if error and error.strip():
                    item["error"] = error.strip()
            subscription["updated_at"] = MediaState.now()

        result: dict[str, Any] = {"id": identifier, "item_id": item_id, "status": status}
        if item.get("task_id"):
            result["task_id"] = item["task_id"]
        if item.get("error"):
            result["error"] = item["error"]
        return result

    def acknowledge_item(self, identifier: str, item_id: str) -> dict[str, Any]:
        with MediaState.open(self.path, write=True) as state:
            subscription, item = state.get_item(identifier, item_id)
            already = item.get("status") == "handled"

            if not already:
                if item.get("status") == "skipped":
                    raise ValueError("Skipped item cannot be acknowledged")

                now = MediaState.now()
                item.pop("error", None)
                item.pop("task_id", None)
                item.pop("entry_xml", None)
                item["status"] = "handled"
                subscription["updated_at"] = now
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

            if item.get("status") == "skipped":
                return {
                    "id": identifier,
                    "item_id": item_id,
                    "already_skipped": True,
                    "skip_reason": item["skip_reason"],
                }

            if item.get("status") != "pending":
                raise ValueError("Only pending RSS items can be skipped")

            item.pop("entry_xml", None)
            item.update(status="skipped", skip_reason=cleaned_reason)
            subscription["updated_at"] = MediaState.now()

        return {
            "id": identifier,
            "item_id": item_id,
            "already_skipped": False,
            "skip_reason": cleaned_reason,
        }

    def scan_subscriptions(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "rss_items": [],
            "search_items": [],
            "errors": [],
        }
        for change in self._refresh(None, collect_errors=True):
            for key in ("rss_items", "search_items", "errors"):
                result[key].extend(change.get(key, []))
        return result

    def _snapshot_targets(self, identifiers: list[str] | None) -> list[dict[str, Any]]:
        with MediaState.open(self.path) as state:
            selected = (
                [(identifier, state.get_subscription(identifier)) for identifier in identifiers]
                if identifiers is not None
                else sorted(state.subscriptions.items())
            )
            return [
                {
                    "id": identifier,
                    "title": subscription.get("title"),
                    "mode": subscription["mode"],
                    "tmdb_id": subscription["tmdb_id"],
                    "seasons": _normalized_seasons(subscription),
                    "language": subscription.get("language", "zh-CN"),
                    "rss_url": (subscription.get("rss") or {}).get("url"),
                }
                for identifier, subscription in selected
            ]

    def _fetch_target(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        if snapshot["mode"] == "rss":
            return {"mode": "rss", "feed": self._rss_items(snapshot["rss_url"])}

        episodes = [
            item
            for season in snapshot["seasons"]
            for item in self._episodes(snapshot["tmdb_id"], season, snapshot["language"])
        ]
        return {"mode": "search", "episodes": episodes}

    def _refresh(
        self,
        identifiers: list[str] | None,
        *,
        collect_errors: bool,
    ) -> list[dict[str, Any]]:
        snapshots = self._snapshot_targets(identifiers)
        fetched: list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]] = []

        for snapshot in snapshots:
            try:
                fetched.append((snapshot, self._fetch_target(snapshot), None))
            except Exception as exc:
                if not collect_errors:
                    raise
                fetched.append(
                    (
                        snapshot,
                        None,
                        {
                            "subscription_id": snapshot["id"],
                            "title": snapshot["title"],
                            "error": str(exc),
                        },
                    )
                )

        changes: list[dict[str, Any]] = []
        with MediaState.open(self.path, write=True) as state:
            for snapshot, data, error in fetched:
                if error is not None:
                    changes.append({"rss_items": [], "search_items": [], "errors": [error]})
                    continue

                subscription = state.subscriptions.get(snapshot["id"])
                if subscription is None or data is None:
                    continue

                if data["mode"] == "rss":
                    changes.append(self._commit_rss(state, subscription, data["feed"]))
                else:
                    changes.append(self._commit_search(state, subscription, data["episodes"]))

        return changes

    @staticmethod
    def _commit_rss(
        state: MediaState,
        subscription: dict[str, Any],
        feed: list[dict[str, Any]],
    ) -> dict[str, Any]:
        rss = subscription["rss"]

        for item in feed:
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
                }
                for item_id, item in subscription["items"].items()
                if item.get("status") == "pending"
            ],
            "search_items": [],
            "errors": [],
        }

    def _commit_search(
        self,
        state: MediaState,
        subscription: dict[str, Any],
        episodes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        previous = subscription["items"]
        subscription["items"] = {
            item["item_id"]: {
                **previous.get(item["item_id"], {}),
                **item,
                "status": previous.get(item["item_id"], {}).get("status", "pending"),
            }
            for item in episodes
        }

        search_items: list[dict[str, Any]] = []
        waiting = 0

        for item_id, item in subscription["items"].items():
            if item.get("status") in MediaState.TERMINAL_ITEMS | {"downloading", "error"}:
                continue

            if not self._aired(item):
                item["status"] = "pending"
                waiting += 1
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
            "waiting_air": waiting,
            "errors": [],
        }

    @staticmethod
    def _aired(item: dict[str, Any], *, strict: bool = False) -> bool:
        air_date = item.get("air_date")
        if not air_date:
            return False
        try:
            parsed = datetime.date.fromisoformat(str(air_date))
        except ValueError:
            return False
        today = datetime.date.today()
        return parsed < today if strict else parsed <= today

    def _update_subscription(self, subscription: dict[str, Any]) -> bool:
        if subscription["mode"] != "search":
            subscription["status"] = "active"
            return False

        items = list(subscription["items"].values())
        complete = (
            bool(items)
            and any(item.get("status") == "handled" for item in items)
            and all(
                self._aired(item) and item.get("status") in MediaState.TERMINAL_ITEMS
                for item in items
            )
        )
        subscription["status"] = "completed" if complete else "active"
        if complete:
            subscription.setdefault("completed_at", MediaState.now())
        else:
            subscription.pop("completed_at", None)
        return complete

    @classmethod
    def _view(cls, subscription: dict[str, Any]) -> dict[str, Any]:
        progress = {
            "total": len(subscription["items"]),
            "historical": 0,
            "waiting_air": 0,
            "pending": 0,
            "downloading": 0,
            "handled": 0,
            "skipped": 0,
            "error": 0,
        }
        active_items: list[dict[str, Any]] = []

        for item_id, item in subscription["items"].items():
            status = item.get("status", "pending")
            if (
                status == "pending"
                and subscription["mode"] == "search"
                and not cls._aired(item)
            ):
                status = "waiting_air"

            if status in progress:
                progress[status] += 1

            if status == "historical":
                continue

            entry: dict[str, Any] = {
                "item_id": item_id,
                "title": item.get("title"),
                "status": status,
            }
            for field in ("air_date", "published", "source", "page_url", "task_id", "skip_reason", "error"):
                if item.get(field):
                    entry[field] = item[field]
            active_items.append(entry)

        result: dict[str, Any] = {
            "id": subscription["id"],
            "title": subscription["title"],
            "mode": subscription["mode"],
            "kind": subscription["kind"],
            "tmdb_id": subscription["tmdb_id"],
            "category": subscription.get("category"),
            "language": subscription.get("language"),
            "status": subscription.get("status", "active"),
            "progress": progress,
        }
        if seasons := _normalized_seasons(subscription):
            result["seasons"] = seasons
        if preference := subscription.get("preference"):
            result["preference"] = preference
        if subscription["mode"] == "rss" and subscription.get("rss"):
            result["rss"] = subscription["rss"]
        if active_items:
            result["items"] = active_items
        return result

    @staticmethod
    def _episodes(tmdb_id: int, season: int, language: str) -> list[dict[str, Any]]:
        data = TmdbClient.get(f"tv/{tmdb_id}/season/{season}", {"language": language})
        result: list[dict[str, Any]] = []

        for row in data.get("episodes", []):
            number = row.get("episode_number")
            if type(number) is not int or number < 1:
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
        date_tags = {"pubdate", "published", "updated"}
        result: list[dict[str, Any]] = []

        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1].lower() not in {"item", "entry"}:
                continue

            values: dict[str, str] = {}
            source: str | None = None
            page_url: str | None = None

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

            published = (
                values.get("pubdate")
                or values.get("published")
                or values.get("updated", "")
            )

            if source is None or not published:
                for desc in node.iter():
                    if desc is node:
                        continue
                    name = desc.tag.rsplit("}", 1)[-1].lower()
                    value = (desc.text or "").strip()
                    if source is None:
                        if name == "enclosure":
                            source = (
                                desc.attrib.get("url") or desc.attrib.get("href") or ""
                            ).strip() or None
                        elif name in {"magneturi", "torrent"} and value:
                            source = value
                    if not published and name in date_tags and value:
                        published = value
                    if source is not None and published:
                        break

            identity = values.get("guid") or values.get("id") or source or page_url
            if not identity:
                raise ValueError("RSS item has no stable ID, enclosure URL, or page URL")

            result.append(
                {
                    "item_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
                    "title": values.get("title", ""),
                    "published": published,
                    "source": source,
                    "page_url": page_url,
                    "entry_xml": ET.tostring(node, encoding="unicode"),
                }
            )

        return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage media subscriptions")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add")
    add.add_argument("--title", required=True)
    add.add_argument("--mode", choices=["rss", "search"], required=True)
    add.add_argument("--kind", choices=["tv", "movie"], required=True)
    add.add_argument("--tmdb-id", required=True, type=int)
    add.add_argument("--season", type=int, action="append")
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

    list_cmd = commands.add_parser("list")
    list_cmd.add_argument("--id")
    list_cmd.add_argument("--refresh", action="store_true")

    mark = commands.add_parser("mark")
    mark.add_argument("--id", required=True)
    mark.add_argument("--item-id", required=True)
    mark.add_argument("--status", choices=["downloading", "pending", "error"], required=True)
    mark.add_argument("--task-id")
    mark.add_argument("--error")

    ack = commands.add_parser("ack")
    ack.add_argument("--id", required=True)
    ack.add_argument("--item-id", required=True)

    skip = commands.add_parser("skip")
    skip.add_argument("--id", required=True)
    skip.add_argument("--item-id", required=True)
    skip.add_argument("--reason", required=True)

    return parser


def _dispatch() -> tuple[str, dict[str, Any]]:
    args = _build_parser().parse_args()
    manager = MediaSubscriptions()

    if args.command == "add":
        return "Subscription added", manager.add(args)
    if args.command == "remove":
        return (
            "Subscription removed; downloads and media were not changed",
            manager.remove(args.id),
        )
    if args.command == "update":
        result = manager.update(args)
        return "Subscription updated" if result["changed"] else "No changes", result
    if args.command == "list":
        return "Subscription list", manager.list_subscriptions(args.id, args.refresh)
    if args.command == "mark":
        return (
            f"Subscription item marked as {args.status}",
            manager.mark_item(
                args.id,
                args.item_id,
                args.status,
                task_id=args.task_id,
                error=args.error,
            ),
        )
    if args.command == "skip":
        result = manager.skip_item(args.id, args.item_id, args.reason)
        message = (
            "RSS item already skipped" if result.pop("already_skipped") else "RSS item skipped"
        )
        return message, result

    result = manager.acknowledge_item(args.id, args.item_id)
    message = (
        "Subscription item already acknowledged"
        if result.pop("already_handled")
        else "Subscription item acknowledged"
    )
    return message, result


if __name__ == "__main__":
    raise SystemExit(run_cli(_dispatch))
