import pathlib
import re
import urllib.parse
from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient


class NoveliaSource(DownloadSource):
    name = "novelia"

    def __init__(self) -> None:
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

    def download(
        self,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        dest = self._resolve_output(output, item, ".epub", overwrite=overwrite)
        path = (
            f"/files-wenku/{urllib.parse.quote(work_id, safe='')}/"
            f"{urllib.parse.quote(item, safe='')}"
        )
        raw, _ = self.http.get_bytes(path, timeout=120)
        if not raw.startswith(b"PK\x03\x04"):
            raise RuntimeError(f"Downloaded file is not a valid EPUB archive: {item}")
        self._atomic_write(dest, raw)
        return {
            "source": self.name,
            "path": str(dest),
            "bytes": dest.stat().st_size,
            "format": "EPUB",
            "language": "zh-Hans-CN",
        }
