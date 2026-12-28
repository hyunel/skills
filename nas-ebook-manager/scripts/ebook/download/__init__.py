import concurrent.futures
import itertools
import pathlib
from typing import Any

from ebook.download.base import DownloadSource, RateLimitError
from ebook.download.copymanga import CopyMangaSource
from ebook.download.mangadex import MangaDexSource
from ebook.download.novelia import NoveliaSource
from ebook.download.weebcentral import WeebCentralSource


class DownloadService:
    SOURCES: tuple[type[DownloadSource], ...] = (
        NoveliaSource,
        CopyMangaSource,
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
        return self.get(source).list_items(work_id, lang=lang)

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
    "NoveliaSource",
    "CopyMangaSource",
    "MangaDexSource",
    "WeebCentralSource",
]
