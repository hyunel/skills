from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient
from ebook.models import DownloadRequest
from ebook.storage import BookStorage


class KomiicSource(DownloadSource):
    name = "komiic"
    BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

    def __init__(self, storage: BookStorage | None = None) -> None:
        super().__init__(storage)
        self.http = HttpClient(
            "https://komiic.com",
            headers={
                "Origin": "https://komiic.com",
                "Referer": "https://komiic.com/",
                "User-Agent": self.BROWSER_UA,
            },
        )

    def _query(self, operation: str, query: str, variables: dict[str, Any]) -> Any:
        data = self.http.post(
            "/api/query",
            body={"operationName": operation, "variables": variables, "query": query},
        )
        if errors := (data or {}).get("errors"):
            raise RuntimeError(f"Komiic API error: {errors[0].get('message', errors)}")
        return (data or {}).get("data") or {}

    def _quota(self) -> dict[str, int]:
        info = (
            self._query(
                "getImageLimit",
                "query getImageLimit { getImageLimit { limit usage resetInSeconds } }",
                {},
            ).get("getImageLimit")
            or {}
        )
        limit = int(info.get("limit") or 0)
        usage = int(info.get("usage") or 0)
        return {"limit": limit, "used": usage, "remaining": max(limit - usage, 0)}

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self._query(
            "searchComicAndAuthorQuery",
            "query searchComicAndAuthorQuery($keyword: String!) { "
            "searchComicsAndAuthors(keyword: $keyword) { "
            "comics { id title status authors { name } } } }",
            {"keyword": query},
        )
        comics = ((data.get("searchComicsAndAuthors") or {}).get("comics") or [])[:limit]
        results: list[dict[str, Any]] = []
        for row in comics:
            entry = {
                "source": self.name,
                "id": str(row["id"]),
                "kind": "manga",
                "title": row["title"],
                "authors": [a["name"] for a in row.get("authors") or [] if a.get("name")],
                "status": row.get("status"),
                "format": "CBZ",
                "url": f"https://komiic.com/comic/{row['id']}",
            }
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        data = self._query(
            "chapterByComicId",
            "query chapterByComicId($comicId: ID!) { "
            "comicById(comicId: $comicId) { id title } "
            "chaptersByComicId(comicId: $comicId) { id serial type size dateUpdated } }",
            {"comicId": str(work_id)},
        )
        comic = data.get("comicById") or {}
        items = [
            {
                "item": str(row["id"]),
                "kind": "volume" if row.get("type") == "book" else "chapter",
                "serial": str(row.get("serial") or ""),
                "pages": int(row.get("size") or 0),
            }
            for row in data.get("chaptersByComicId") or []
        ]
        entry = {
            "source": self.name,
            "id": str(work_id),
            "title": comic.get("title"),
            "url": f"https://komiic.com/comic/{work_id}",
            "image_quota": self._quota(),
            "items": items,
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def download(self, request: DownloadRequest) -> dict[str, Any]:
        volume, chapter = request.volume, request.chapter
        if volume is None and chapter is None and not request.special:
            listing = self.list_items(request.work_id)
            match = next(
                (row for row in listing.get("items") or [] if row["item"] == str(request.item)),
                None,
            )
            if match and match["serial"]:
                if match["kind"] == "volume":
                    volume = match["serial"]
                else:
                    chapter = match["serial"]

        dest = self.storage.destination(
            request.category,
            request.series,
            ".cbz",
            volume=volume,
            chapter=chapter,
            special=request.special,
        )
        self.storage.ensure_writable(dest, request.overwrite)

        images = (
            self._query(
                "imagesByChapterId",
                "query imagesByChapterId($chapterId: ID!) { "
                "imagesByChapterId(chapterId: $chapterId) { id kid } }",
                {"chapterId": str(request.item)},
            ).get("imagesByChapterId")
            or []
        )
        if not images:
            raise RuntimeError(f"Komiic chapter {request.item} has no images")

        quota = self._quota()
        if quota["limit"] and quota["remaining"] < len(images):
            raise RuntimeError(
                f"Komiic daily image quota insufficient: need {len(images)}, remaining {quota['remaining']}"
            )

        page_urls = [f"https://komiic.com/api/image/{row['kid']}" for row in images]
        return self._save_pages_as_cbz(
            request,
            page_urls=page_urls,
            headers={"Referer": f"https://komiic.com/comic/{request.work_id}/chapter/{request.item}/images/all"},
            volume=volume,
            chapter=chapter,
            language="zh-Hant-TW",
        )
