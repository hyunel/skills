import html
import pathlib
import re
import urllib.parse
from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient


class WeebCentralSource(DownloadSource):
    name = "weebcentral"
    BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

    def __init__(self) -> None:
        self.http = HttpClient(
            "https://weebcentral.com",
            headers={"User-Agent": self.BROWSER_UA, "Referer": "https://weebcentral.com/"},
        )

    def _get_html(self, path: str, params: dict[str, Any] | None = None) -> str:
        raw, _ = self.http.get_bytes(path, params=params)
        return raw.decode("utf-8", errors="replace")

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        body = self._get_html("/search/data", params={"text": query, "display_mode": "Minimal Display"})
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for match in re.finditer(
            r'<a\b[^>]*href="(?:https://weebcentral\.com)?/series/([^"/]+)/([^"]*)"[^>]*>(.*?)</a>',
            body,
            flags=re.S | re.I,
        ):
            sid, slug, inner = match.group(1), match.group(2), match.group(3)
            if sid in seen:
                continue
            seen.add(sid)
            title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner))).strip()
            if not title:
                title = urllib.parse.unquote(slug).replace("-", " ").strip()
            results.append(
                {
                    "source": self.name,
                    "id": sid,
                    "kind": "manga",
                    "title": title,
                    "language": "en",
                    "format": "CBZ",
                    "url": f"https://weebcentral.com/series/{sid}",
                }
            )
            if len(results) >= limit:
                break
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        quoted = urllib.parse.quote(work_id, safe="")
        body = self._get_html(f"/series/{quoted}/full-chapter-list")
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for match in re.finditer(
            r'<a\b[^>]*href="(?:https://weebcentral\.com)?/chapters/([^"/]+)"[^>]*>(.*?)</a>',
            body,
            flags=re.S | re.I,
        ):
            cid, inner = match.group(1), match.group(2)
            if cid in seen:
                continue
            seen.add(cid)
            text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner))).strip()
            label = re.split(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b|\d{4}-\d{2}-\d{2}", text)[0]
            label = re.sub(r"\s*Last Read\s*$", "", label, flags=re.I).strip()
            ch_match = re.search(r"(\d+(?:\.\d+)?)", label)
            row = {
                "item": cid,
                "name": label or cid,
                "chapter": ch_match.group(1).lstrip("0") or "0" if ch_match else None,
            }
            items.append({k: v for k, v in row.items() if v not in (None, "", [])})
        items.reverse()
        return {
            "source": self.name,
            "id": work_id,
            "url": f"https://weebcentral.com/series/{work_id}",
            "items": items,
        }

    def download(
        self,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        quoted = urllib.parse.quote(item, safe="")
        body = self._get_html(
            f"/chapters/{quoted}/images",
            params={"is_prev": "False", "current_page": "1", "reading_style": "long_strip"},
        )
        page_urls = [
            html.unescape(url)
            for url in re.findall(r'<img\b[^>]*src="(https?://[^"]+)"', body, flags=re.I)
            if "/static/" not in url
        ]
        if not page_urls:
            raise RuntimeError(f"WeebCentral chapter {item} has no images")

        dest = self._resolve_output(output, f"weebcentral_{item}", ".cbz", overwrite=overwrite)
        return self._save_pages_as_cbz(
            dest,
            page_urls=page_urls,
            headers={"Referer": "https://weebcentral.com/"},
            language="en",
        )
