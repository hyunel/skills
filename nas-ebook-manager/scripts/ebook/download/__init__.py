import concurrent.futures
import itertools
import pathlib
from typing import Any

from ebook.download.base import DownloadSource, RateLimitError
from ebook.download.copymanga import CopyMangaSource
from ebook.download.goda import GoDaSource
from ebook.download.mangadex import MangaDexSource
from ebook.download.weebcentral import WeebCentralSource


class DownloadService:
    SOURCES: tuple[type[DownloadSource], ...] = (
        CopyMangaSource,
        GoDaSource,
        MangaDexSource,
        WeebCentralSource,
    )

    def __init__(self, sources: list[DownloadSource] | None = None) -> None:
        instances = sources if sources is not None else [cls() for cls in self.SOURCES]
        self._sources: dict[str, DownloadSource] = {s.name: s for s in instances}

    @classmethod
    def names(cls) -> list[str]:
        return [source.name for source in cls.SOURCES]

    def get(self, name: str) -> DownloadSource:
        if source := self._sources.get(name):
            return source
        raise ValueError(f"Unsupported download source: {name!r}")

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Search query is empty")

        targets = list(self._sources.values())
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(targets)) as pool:
            futures = [pool.submit(s.search, cleaned, limit=limit) for s in targets]
            groups: list[list[dict[str, Any]]] = []
            errors: list[Exception] = []
            for fut in futures:
                try:
                    groups.append(fut.result())
                except Exception as exc:
                    errors.append(exc)
            if not groups and errors:
                raise errors[0]

        return [
            item
            for pair in itertools.zip_longest(*groups)
            for item in pair
            if item is not None
        ]

    def list_items(self, source: str, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        result = self.get(source).list_items(work_id, lang=lang)
        items = result.get("items") or []
        groups: dict[str, dict[str, Any]] = {}
        for item in items:
            gname = str(item.get("group") or item.get("language") or "default")
            entry = groups.setdefault(gname, {"group": gname, "count": 0, "kinds": {}, "first": None, "last": None})
            entry["count"] += 1
            kind = str(item.get("kind") or ("volume" if item.get("volume") and not item.get("chapter") else "chapter"))
            entry["kinds"][kind] = entry["kinds"].get(kind, 0) + 1
            label = item.get("name") or item.get("chapter") or item.get("title") or item.get("item")
            if entry["first"] is None:
                entry["first"] = label
            entry["last"] = label
        summary = {"total": len(items), "groups": list(groups.values())}
        ordered = {k: v for k, v in result.items() if k != "items"}
        ordered["summary"] = summary
        ordered["items"] = items
        return ordered

    def download(
        self,
        source: str,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
        skip_existing: bool = False,
    ) -> dict[str, Any]:
        return self.get(source).download(
            work_id,
            item,
            output,
            overwrite=overwrite,
            skip_existing=skip_existing,
        )

    def download_batch(
        self,
        source: str,
        work_id: str,
        items: list[str],
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
        skip_existing: bool = False,
        delay: float | None = None,
    ) -> dict[str, Any]:
        return self.get(source).download_batch(
            work_id,
            items,
            output,
            overwrite=overwrite,
            skip_existing=skip_existing,
            delay=delay,
        )


__all__ = [
    "DownloadSource",
    "DownloadService",
    "RateLimitError",
    "CopyMangaSource",
    "GoDaSource",
    "MangaDexSource",
    "WeebCentralSource",
]
