import os
import re
import urllib.parse
from typing import Any

from ebook.http import HttpClient
from ebook.metadata.base import MetadataProvider
from ebook.models import BookMetadata


class BangumiProvider(MetadataProvider):
    name = "bangumi"
    supports_isbn = False

    def __init__(self, token: str | None = None) -> None:
        headers = {"User-Agent": "nas-ebook-manager/1.0 (https://github.com/hyun)"}
        if resolved := (token or os.environ.get("NAS_EBOOK_BGM_API_KEY")):
            headers["Authorization"] = f"Bearer {resolved}"
        self.http = HttpClient("https://api.bgm.tv", headers=headers)

    def _parse(self, row: dict[str, Any]) -> BookMetadata:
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

        isbn_digits = re.sub(r"[^0-9Xx]", "", (info.get("ISBN") or [""])[0]).upper()
        date = row.get("date") or ""
        platform = str(row.get("platform") or "")
        tags = [str(tag["name"]).strip() for tag in (row.get("tags") or [])[:10] if tag.get("name")]
        meta_tags = [str(tag).strip() for tag in row.get("meta_tags") or [] if tag]

        kind = "book"
        if "漫画" in platform or "漫画" in meta_tags:
            kind = "manga"
        elif "轻小说" in platform or "轻小说" in meta_tags or "轻小说" in tags:
            kind = "light_novel"

        images = row.get("images") or {}
        volumes = row.get("volumes")
        if not volumes and info.get("册数"):
            if match := re.search(r"\d+", info["册数"][0]):
                volumes = int(match.group(0))

        raw_name = (row.get("name") or "").strip()
        language = "zh-Hans-CN" if ("中国" in meta_tags or "国产" in tags) else None

        return BookMetadata(
            source=self.name,
            id=subject_id,
            url=f"https://bgm.tv/subject/{subject_id}",
            title=(row.get("name_cn") or "").strip() or raw_name,
            original_title=raw_name or None,
            kind=kind,
            authors=people("作者", "原作"),
            illustrators=people("作画", "插图", "人物原案"),
            translators=people("译者"),
            publisher=(info.get("出版社") or [None])[0],
            published_date=date or None,
            year=date[:4] if len(date) >= 4 else None,
            language=language,
            isbn=isbn_digits if len(isbn_digits) in {10, 13} else None,
            genres=meta_tags[:6],
            tags=tags,
            volumes=volumes if volumes else None,
            summary=(row.get("summary") or "").strip() or None,
            cover_url=images.get("large") or images.get("common") or images.get("medium"),
        )

    def search(self, query: str, *, limit: int = 5) -> list[BookMetadata]:
        data = self.http.post(
            "/v0/search/subjects",
            params={"limit": limit, "offset": 0},
            body={"keyword": query, "sort": "match", "filter": {"type": [1]}},
        )
        return [self._parse(row) for row in (data or {}).get("data") or []]

    def lookup(self, item_id: str) -> BookMetadata:
        row = self.http.get(f"/v0/subjects/{urllib.parse.quote(item_id)}")
        return self._parse(row)
