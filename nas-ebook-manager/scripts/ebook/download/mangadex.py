import pathlib
import time
import urllib.parse
from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient


class MangaDexSource(DownloadSource):
    name = "mangadex"
    EXT = ".cbz"
    ITEM_DELAY = (0.5, 1.5)

    def __init__(self) -> None:
        self.http = HttpClient("https://api.mangadex.org")

    def _output_stem(self, work_id: str, item: str) -> str:
        return f"mangadex_{item}"

    def _title_from(self, attrs: dict[str, Any]) -> str:
        titles = attrs.get("title") or {}
        for key in ("zh", "zh-hk", "en", "ja-ro", "ja"):
            if titles.get(key):
                return str(titles[key]).strip()
        for alt in attrs.get("altTitles") or []:
            for key in ("zh", "zh-hk", "en"):
                if alt.get(key):
                    return str(alt[key]).strip()
        return str(next(iter(titles.values()), "")).strip()

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self.http.get("/manga", params={"title": query, "limit": limit, "includes[]": "author"})
        results: list[dict[str, Any]] = []
        for row in (data or {}).get("data") or []:
            attrs = row.get("attributes") or {}
            entry = {
                "source": self.name,
                "id": row["id"],
                "kind": "manga",
                "title": self._title_from(attrs),
                "authors": [
                    rel["attributes"]["name"]
                    for rel in row.get("relationships") or []
                    if rel.get("type") == "author" and (rel.get("attributes") or {}).get("name")
                ],
                "languages": attrs.get("availableTranslatedLanguages") or [],
                "year": str(attrs["year"]) if attrs.get("year") else None,
                "format": "CBZ",
                "url": f"https://mangadex.org/title/{row['id']}",
            }
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        info = self.http.get(f"/manga/{urllib.parse.quote(work_id)}")
        title = self._title_from(((info or {}).get("data") or {}).get("attributes") or {})

        def fetch_feed(langs: list[str]) -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            offset = 0
            while True:
                if offset > 0:
                    time.sleep(0.25)
                params: list[tuple[str, Any]] = [
                    ("limit", 100),
                    ("offset", offset),
                    ("order[volume]", "asc"),
                    ("order[chapter]", "asc"),
                    ("includes[]", "scanlation_group"),
                ]
                for code in langs:
                    params.append(("translatedLanguage[]", code))
                page = self.http.get(f"/manga/{urllib.parse.quote(work_id)}/feed", params=params)
                rows = (page or {}).get("data") or []
                for row in rows:
                    attrs = row.get("attributes") or {}
                    if not int(attrs.get("pages") or 0):
                        continue
                    groups = [
                        rel["attributes"]["name"]
                        for rel in row.get("relationships") or []
                        if rel.get("type") == "scanlation_group"
                        and (rel.get("attributes") or {}).get("name")
                    ]
                    items.append(
                        {
                            "item": row["id"],
                            "language": attrs.get("translatedLanguage"),
                            "volume": attrs.get("volume"),
                            "chapter": attrs.get("chapter"),
                            "title": attrs.get("title") or None,
                            "pages": int(attrs.get("pages") or 0),
                            "group": ", ".join(groups) if groups else None,
                        }
                    )
                offset += len(rows)
                total = int((page or {}).get("total") or 0)
                if not rows or (total and offset >= total) or (not total and len(rows) < 100):
                    break
            return items

        langs = [c.strip() for c in lang.split(",") if c.strip()] if lang else ["zh", "zh-hk", "en"]
        items = fetch_feed([] if langs == ["all"] else langs)
        if not items and lang is None:
            items = fetch_feed([])

        entry = {
            "source": self.name,
            "id": work_id,
            "title": title,
            "url": f"https://mangadex.org/title/{work_id}",
            "items": items,
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def _download_to(self, work_id: str, item: str, dest: pathlib.Path) -> dict[str, Any]:
        ch_info = self.http.get(f"/chapter/{urllib.parse.quote(item)}")
        attrs = ((ch_info or {}).get("data") or {}).get("attributes") or {}
        volume = attrs.get("volume") or None
        chapter = attrs.get("chapter") or None
        item_title = attrs.get("title") or None
        translated = attrs.get("translatedLanguage")
        chapter_lang = ("zh-Hans-CN" if translated == "zh" else translated) if translated else None

        at_home = self.http.get(f"/at-home/server/{urllib.parse.quote(item)}")
        base_url = at_home["baseUrl"].rstrip("/")
        ch_data = at_home["chapter"]
        filenames = ch_data.get("data") or []
        if not filenames:
            raise RuntimeError(f"MangaDex chapter {item} has no downloadable pages")

        page_urls = [f"{base_url}/data/{ch_data['hash']}/{fname}" for fname in filenames]
        return self._save_pages_as_cbz(
            dest,
            page_urls=page_urls,
            volume=volume,
            chapter=chapter,
            item_title=item_title,
            language=chapter_lang,
        )
