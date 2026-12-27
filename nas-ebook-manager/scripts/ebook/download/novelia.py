import re
import urllib.parse
from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient
from ebook.models import DownloadRequest
from ebook.storage import BookStorage


class NoveliaSource(DownloadSource):
    name = "novelia"

    def __init__(self, storage: BookStorage | None = None) -> None:
        super().__init__(storage)
        self.http = HttpClient("https://n.novelia.cc")

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self.http.get("/api/wenku", params={"query": query, "page": 0, "pageSize": limit})
        results: list[dict[str, Any]] = []
        for row in (data or {}).get("items") or []:
            novel_id = str(row["id"])
            entry = {
                "source": self.name,
                "id": novel_id,
                "kind": "light_novel",
                "title": (row.get("titleZh") or "").strip() or (row.get("title") or "").strip(),
                "original_title": (row.get("title") or "").strip(),
                "format": "EPUB",
                "url": f"https://n.novelia.cc/wenku/{novel_id}",
            }
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        data = self.http.get(f"/api/wenku/{urllib.parse.quote(work_id)}") or {}
        volumes = sorted(
            data.get("volumeZh") or [],
            key=lambda text: [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", text)],
        )
        entry = {
            "source": self.name,
            "id": work_id,
            "title": (data.get("titleZh") or "").strip() or (data.get("title") or "").strip(),
            "authors": data.get("authors") or [],
            "url": f"https://n.novelia.cc/wenku/{work_id}",
            "items": [{"item": name, "format": "EPUB"} for name in volumes],
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def download(self, request: DownloadRequest) -> dict[str, Any]:
        dest = self.storage.destination(
            request.category,
            request.series,
            ".epub",
            volume=request.volume,
            chapter=request.chapter,
            special=request.special,
        )
        self.storage.ensure_writable(dest, request.overwrite)

        path = (
            f"/files-wenku/{urllib.parse.quote(request.work_id, safe='')}/"
            f"{urllib.parse.quote(request.item, safe='')}"
        )
        lang = request.meta.normalize_language(request.language or "zh-Hans-CN")
        raw, _ = self.http.get_bytes(path, timeout=120)
        self.storage.write_epub(
            dest,
            raw,
            meta=request.meta,
            series=request.series,
            volume=request.volume,
            title=request.item_title,
            language=lang,
        )
        result = {
            "source": self.name,
            "destination": str(dest),
            "bytes": dest.stat().st_size,
            "format": "EPUB",
            "language": lang,
            "volume": request.volume,
            "chapter": request.chapter,
        }
        return {k: v for k, v in result.items() if v is not None}
