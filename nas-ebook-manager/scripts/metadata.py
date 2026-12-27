#!/usr/bin/env python3
import argparse
import concurrent.futures
import html
import itertools
import json
import re
import urllib.parse
import urllib.request
from typing import Any

from common.cli import run_cli
from common.config import Config


class MetadataClient:
    @staticmethod
    def _request_json(
        url: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        req_headers = {"Accept": "application/json", "User-Agent": Config.USER_AGENT}
        if headers:
            req_headers.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    @staticmethod
    def fetch_cover(url: str) -> bytes:
        validated = Config.validate_http_url(url, "Cover URL")
        request = urllib.request.Request(validated, headers={"User-Agent": Config.USER_AGENT})
        with urllib.request.urlopen(request, timeout=45) as response:
            return response.read()

    @staticmethod
    def _clean_isbn(value: str) -> str | None:
        digits = re.sub(r"[^0-9Xx]", "", value)
        return digits.upper() if len(digits) in {10, 13} else None

    @staticmethod
    def _clean_html(text: str | None) -> str:
        if not text:
            return ""
        stripped = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
        stripped = re.sub(r"<[^>]+>", "", stripped)
        return html.unescape(stripped).strip()

    @staticmethod
    def _compact(data: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in data.items() if value not in (None, "", [])}

    # --- Bangumi ---

    @staticmethod
    def _bangumi_headers() -> dict[str, str]:
        headers = {"User-Agent": "nas-ebook-manager/1.0 (https://github.com/hyun)"}
        if token := Config.env("NAS_EBOOK_BGM_API_KEY"):
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @classmethod
    def _parse_bangumi(cls, row: dict[str, Any]) -> dict[str, Any]:
        subject_id = str(row["id"])
        info: dict[str, list[str]] = {}
        for entry in row.get("infobox") or []:
            key = str(entry.get("key") or "").strip()
            raw = entry.get("value")
            if not key or raw is None:
                continue
            values = (
                [str(item.get("v") or "").strip() for item in raw if item.get("v")]
                if isinstance(raw, list)
                else [str(raw).strip()]
            )
            cleaned = [value for value in values if value]
            if cleaned:
                info.setdefault(key, []).extend(cleaned)

        def people(*keys: str) -> list[str]:
            seen: list[str] = []
            for key in keys:
                for raw in info.get(key, []):
                    for name in re.split(r"[/／、,，;；]+", raw):
                        stripped = name.strip()
                        if stripped and stripped not in seen:
                            seen.append(stripped)
            return seen

        publisher = (info.get("出版社") or [None])[0]
        isbn = cls._clean_isbn((info.get("ISBN") or [""])[0])
        date = row.get("date") or ""
        platform = str(row.get("platform") or "")
        tags = [
            str(tag["name"]).strip()
            for tag in (row.get("tags") or [])[:10]
            if tag.get("name")
        ]
        meta_tags = [str(tag).strip() for tag in row.get("meta_tags") or [] if tag]

        kind = "book"
        if "漫画" in platform or "漫画" in meta_tags:
            kind = "manga"
        elif "轻小说" in platform or "轻小说" in meta_tags or "轻小说" in tags:
            kind = "light_novel"

        images = row.get("images") or {}
        cover_url = images.get("large") or images.get("common") or images.get("medium")
        title = (row.get("name_cn") or "").strip() or (row.get("name") or "").strip()
        original_title = (row.get("name") or "").strip()

        volumes = row.get("volumes")
        if not volumes and info.get("册数"):
            if match := re.search(r"\d+", info["册数"][0]):
                volumes = int(match.group(0))

        return cls._compact(
            {
                "source": "bangumi",
                "id": subject_id,
                "url": f"https://bgm.tv/subject/{subject_id}",
                "title": title,
                "original_title": original_title,
                "kind": kind,
                "authors": people("作者", "原作"),
                "illustrators": people("作画", "插图", "人物原案"),
                "translators": people("译者"),
                "publisher": publisher,
                "published_date": date,
                "year": date[:4] if len(date) >= 4 else None,
                "language": "zh-CN" if row.get("name_cn") else "ja",
                "isbn": isbn,
                "genres": meta_tags[:6],
                "tags": tags,
                "volumes": volumes if volumes else None,
                "summary": (row.get("summary") or "").strip(),
                "cover_url": cover_url,
            }
        )

    def search_bangumi(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self._request_json(
            f"https://api.bgm.tv/v0/search/subjects?limit={limit}&offset=0",
            method="POST",
            body={"keyword": query, "sort": "match", "filter": {"type": [1]}},
            headers=self._bangumi_headers(),
        )
        return [self._parse_bangumi(row) for row in data.get("data") or []]

    def lookup_bangumi(self, subject_id: str) -> dict[str, Any]:
        row = self._request_json(
            f"https://api.bgm.tv/v0/subjects/{urllib.parse.quote(subject_id)}",
            headers=self._bangumi_headers(),
        )
        return self._parse_bangumi(row)

    # --- Google Books ---

    @staticmethod
    def _google_api_key() -> str:
        return Config.env("NAS_EBOOK_GOOGLE_API_KEY", required=True) or ""

    @classmethod
    def _parse_google(cls, row: dict[str, Any]) -> dict[str, Any]:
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

        date = str(info.get("publishedDate") or "")
        return cls._compact(
            {
                "source": "google",
                "id": volume_id,
                "url": f"https://books.google.com/books?id={volume_id}",
                "title": title,
                "kind": "book",
                "authors": info.get("authors") or [],
                "publisher": (info.get("publisher") or "").strip().strip('"') or None,
                "published_date": date,
                "year": date[:4] if len(date) >= 4 else None,
                "language": info.get("language"),
                "isbn": isbn,
                "genres": info.get("categories") or [],
                "summary": cls._clean_html(info.get("description")),
                "cover_url": cover_url,
            }
        )

    def search_google(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        api_key = self._google_api_key()
        isbn = self._clean_isbn(query)
        q_expr = f"isbn:{isbn}" if isbn else f"intitle:{query}"

        def fetch(expr: str) -> list[dict[str, Any]]:
            url = "https://www.googleapis.com/books/v1/volumes?" + urllib.parse.urlencode(
                {"q": expr, "maxResults": min(limit, 40), "key": api_key}
            )
            data = self._request_json(url)
            return [self._parse_google(row) for row in data.get("items") or []]

        results = fetch(q_expr)
        if not results and not isbn:
            results = fetch(query)
        return results

    def lookup_google(self, volume_id: str) -> dict[str, Any]:
        params = urllib.parse.urlencode({"key": self._google_api_key()})
        url = f"https://www.googleapis.com/books/v1/volumes/{urllib.parse.quote(volume_id)}?{params}"
        return self._parse_google(self._request_json(url))

    # --- Unified entrypoints ---

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Search query is empty")
        if self._clean_isbn(cleaned):
            return self.search_google(cleaned, limit=limit)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            bgm_future = pool.submit(self.search_bangumi, cleaned, limit=limit)
            google_future = pool.submit(self.search_google, cleaned, limit=limit)
            bgm_rows = bgm_future.result()
            google_rows = google_future.result()

        return [
            item
            for pair in itertools.zip_longest(bgm_rows, google_rows)
            for item in pair
            if item is not None
        ]

    def lookup(self, source: str, item_id: str) -> dict[str, Any]:
        if source == "bangumi":
            return self.lookup_bangumi(item_id)
        if source == "google":
            return self.lookup_google(item_id)
        raise ValueError(f"Unsupported metadata source: {source!r}")


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Search and fetch e-book metadata")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=5)

    lookup = commands.add_parser("lookup")
    lookup.add_argument("--source", choices=["bangumi", "google"], required=True)
    lookup.add_argument("--id", required=True)

    args = parser.parse_args()
    client = MetadataClient()
    if args.command == "search":
        return "Search complete", {"results": client.search(args.query, limit=args.limit)}
    return "Lookup complete", {"item": client.lookup(args.source, args.id)}


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
