import concurrent.futures
import itertools
import json
import pathlib
import re

from ebook.metadata.bangumi import BangumiProvider
from ebook.metadata.base import MetadataProvider
from ebook.metadata.google import GoogleBooksProvider
from ebook.models import BookMetadata


class MetadataService:
    PROVIDERS: tuple[type[MetadataProvider], ...] = (
        BangumiProvider,
        GoogleBooksProvider,
    )

    def __init__(self, providers: list[MetadataProvider] | None = None) -> None:
        instances = providers if providers is not None else [cls() for cls in self.PROVIDERS]
        self._providers: dict[str, MetadataProvider] = {p.name: p for p in instances}

    @classmethod
    def names(cls) -> list[str]:
        return [provider.name for provider in cls.PROVIDERS]

    def get(self, name: str) -> MetadataProvider:
        if provider := self._providers.get(name):
            return provider
        raise ValueError(f"Unsupported metadata source: {name!r}")

    def search(self, query: str, *, limit: int = 5) -> list[BookMetadata]:
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Search query is empty")

        targets = list(self._providers.values())
        digits = re.sub(r"[^0-9Xx]", "", cleaned)
        if len(digits) in {10, 13}:
            targets = [p for p in targets if p.supports_isbn]

        if len(targets) == 1:
            return targets[0].search(cleaned, limit=limit)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(targets)) as pool:
            futures = [pool.submit(p.search, cleaned, limit=limit) for p in targets]
            groups = [fut.result() for fut in futures]

        return [
            item
            for pair in itertools.zip_longest(*groups)
            for item in pair
            if item is not None
        ]

    def lookup(self, source: str, item_id: str) -> BookMetadata:
        return self.get(source).lookup(item_id)

    def load(
        self,
        *,
        meta_source: str | None = None,
        meta_id: str | None = None,
        meta_file: str | None = None,
    ) -> BookMetadata | None:
        if meta_file:
            return BookMetadata.from_dict(
                json.loads(pathlib.Path(meta_file).expanduser().read_text(encoding="utf-8"))
            )
        if meta_source and meta_id:
            return self.lookup(meta_source, meta_id)
        if meta_source or meta_id:
            raise ValueError("--meta-source and --meta-id must be provided together")
        return None

    def resolve(
        self,
        *,
        meta_source: str | None = None,
        meta_id: str | None = None,
        meta_file: str | None = None,
        title: str | None = None,
    ) -> tuple[str, BookMetadata]:
        meta = (
            self.load(meta_source=meta_source, meta_id=meta_id, meta_file=meta_file)
            or BookMetadata(title="")
        )
        if title:
            meta.title = title.strip()
        series = meta.title.strip()
        if not series:
            raise ValueError(
                "Series title is required via --title, --meta-file, or --meta-source/--meta-id"
            )
        return series, meta


__all__ = ["MetadataProvider", "MetadataService", "BangumiProvider", "GoogleBooksProvider"]
