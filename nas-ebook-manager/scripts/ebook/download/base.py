from abc import ABC, abstractmethod
import concurrent.futures
from typing import Any

from ebook.http import HttpClient
from ebook.models import DownloadRequest
from ebook.storage import BookStorage


class DownloadSource(ABC):
    name: str
    http: HttpClient

    def __init__(self, storage: BookStorage | None = None) -> None:
        self._storage = storage

    @property
    def storage(self) -> BookStorage:
        if self._storage is None:
            self._storage = BookStorage()
        return self._storage

    @abstractmethod
    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def download(self, request: DownloadRequest) -> dict[str, Any]:
        raise NotImplementedError

    def _save_pages_as_cbz(
        self,
        request: DownloadRequest,
        *,
        page_urls: list[str],
        headers: dict[str, str] | None = None,
        volume: str | None = None,
        chapter: str | None = None,
        item_title: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        vol = request.volume if request.volume is not None else volume
        ch = request.chapter if request.chapter is not None else chapter
        title = request.item_title or item_title

        dest = self.storage.destination(
            request.category,
            request.series,
            ".cbz",
            volume=vol,
            chapter=ch,
            special=request.special,
        )
        self.storage.ensure_writable(dest, request.overwrite)

        def fetch_page(index_url: tuple[int, str]) -> tuple[int, str, bytes]:
            idx, url = index_url
            for attempt in range(3):
                try:
                    content, ct = self.http.get_bytes(url, headers=headers, timeout=60)
                    ext = self.http.image_ext(url, ct)
                    return idx, f"{idx:04d}{ext}", content
                except Exception:
                    if attempt == 2:
                        raise
            raise RuntimeError(f"Failed to download page {idx}: {url}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            fetched = sorted(
                pool.map(fetch_page, enumerate(page_urls, start=1)),
                key=lambda item: item[0],
            )

        resolved_lang = request.meta.normalize_language(
            request.language or language or request.meta.language
        )

        pages = [(name, content) for _, name, content in fetched]
        comic_info = request.meta.to_comic_info(
            category=request.category,
            series=request.series,
            volume=vol,
            chapter=ch,
            title=title,
            special=request.special,
            language=resolved_lang,
        )
        self.storage.write_cbz(dest, pages, comic_info)
        result = {
            "source": self.name,
            "destination": str(dest),
            "pages": len(pages),
            "bytes": dest.stat().st_size,
            "format": "CBZ",
            "language": resolved_lang,
            "volume": vol,
            "chapter": ch,
        }
        return {k: v for k, v in result.items() if v is not None}
