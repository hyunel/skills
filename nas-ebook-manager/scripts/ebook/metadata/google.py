import html
import os
import re
import urllib.parse
from typing import Any

from ebook.http import HttpClient
from ebook.metadata.base import MetadataProvider
from ebook.models import BookMetadata


class GoogleBooksProvider(MetadataProvider):
    name = "google"
    supports_isbn = True

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key
        self.http = HttpClient("https://www.googleapis.com/books/v1")

    def _require_key(self) -> str:
        key = self._api_key or os.environ.get("NAS_EBOOK_GOOGLE_API_KEY")
        if not key:
            raise RuntimeError("Missing environment variable NAS_EBOOK_GOOGLE_API_KEY")
        return key

    def _parse(self, row: dict[str, Any]) -> BookMetadata:
        volume_id = str(row["id"])
        info = row.get("volumeInfo") or {}
        title = (info.get("title") or "").strip()
        if subtitle := (info.get("subtitle") or "").strip():
            title = f"{title}: {subtitle}"

        isbn = None
        for ident in info.get("industryIdentifiers") or []:
            if ident.get("type") == "ISBN_13":
                isbn = ident.get("identifier")
                break
            if ident.get("type") == "ISBN_10" and not isbn:
                isbn = ident.get("identifier")

        images = info.get("imageLinks") or {}
        cover_url = (
            images.get("extraLarge")
            or images.get("large")
            or images.get("medium")
            or images.get("thumbnail")
            or images.get("smallThumbnail")
        )
        if cover_url:
            cover_url = re.sub(r"^http://", "https://", cover_url).replace("&edge=curl", "")

        raw_desc = info.get("description") or ""
        summary = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", raw_desc, flags=re.I))).strip()
        date = str(info.get("publishedDate") or "")

        return BookMetadata(
            source=self.name,
            id=volume_id,
            url=f"https://books.google.com/books?id={volume_id}",
            title=title,
            kind="book",
            authors=info.get("authors") or [],
            publisher=(info.get("publisher") or "").strip().strip('"') or None,
            published_date=date or None,
            year=date[:4] if len(date) >= 4 else None,
            language=info.get("language") or None,
            isbn=isbn,
            genres=info.get("categories") or [],
            summary=summary or None,
            cover_url=cover_url,
        )

    def search(self, query: str, *, limit: int = 5) -> list[BookMetadata]:
        key = self._require_key()
        digits = re.sub(r"[^0-9Xx]", "", query).upper()
        is_isbn = len(digits) in {10, 13}
        expr = f"isbn:{digits}" if is_isbn else f"intitle:{query}"

        def fetch(q_expr: str) -> list[BookMetadata]:
            data = self.http.get("/volumes", params={"q": q_expr, "maxResults": min(limit, 40), "key": key})
            return [self._parse(row) for row in (data or {}).get("items") or []]

        results = fetch(expr)
        if not results and not is_isbn:
            results = fetch(query)
        return results

    def lookup(self, item_id: str) -> BookMetadata:
        row = self.http.get(
            f"/volumes/{urllib.parse.quote(item_id)}",
            params={"key": self._require_key()},
        )
        return self._parse(row)
