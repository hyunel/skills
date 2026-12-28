import base64
import html
import json
import pathlib
import re
import urllib.parse
from typing import Any

from ebook.download.base import DownloadSource
from ebook.http import HttpClient


class GoDaSource(DownloadSource):
    name = "goda"
    EXT = ".cbz"
    ITEM_DELAY = (0.5, 1.5)
    WEB_URL = "https://godamh.com"
    API_URL = "https://v2.apikk.top/api/v2"
    IMAGE_URL = "https://c-nd3-1.6wm.top"
    BROWSER_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    _STD = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    _CUSTOM = "_-9876543210abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    _TRANS = str.maketrans(_CUSTOM, _STD)

    def __init__(self) -> None:
        headers = {"User-Agent": self.BROWSER_UA, "Referer": f"{self.WEB_URL}/"}
        self.http = HttpClient(self.WEB_URL, headers=headers)
        self._api = HttpClient(self.API_URL, headers=headers)

    def _output_stem(self, work_id: str, item: str) -> str:
        slug = self._clean_slug(work_id)
        return f"goda_{slug}_{item.replace('@', '_')}"

    def _clean_slug(self, work_id: str) -> str:
        return re.sub(r"^/?manga/", "", work_id.strip()).strip("/")

    def _get_html(self, path: str, params: dict[str, Any] | None = None) -> str:
        raw, _ = self.http.get_bytes(path, params=params)
        return raw.decode("utf-8", errors="replace")

    def _decode_images(self, raw: Any) -> list[dict[str, Any]]:
        if isinstance(raw, list):
            return raw
        if not isinstance(raw, str) or not raw.startswith("J7r") or not raw.endswith("nQ"):
            raise RuntimeError("Unexpected GoDa chapter image payload")
        body = raw[3:-2]
        payload_len = len(body) - 5
        if payload_len <= 0:
            raise RuntimeError("Invalid GoDa chapter image payload length")

        a_len = payload_len // 3
        b_len = (payload_len - a_len) // 2
        c_len = payload_len - a_len - b_len

        p1 = body[:b_len]
        m1 = body[b_len : b_len + 2]
        p2 = body[b_len + 2 : b_len + 2 + c_len]
        m2 = body[b_len + 2 + c_len : b_len + 2 + c_len + 3]
        p3 = body[b_len + 2 + c_len + 3 :]
        if m1 != "kD" or m2 != "W4s" or len(p3) != a_len:
            raise RuntimeError("Invalid GoDa chapter image payload markers")

        reordered = p3 + p1 + p2
        unzigzagged = "".join(
            chunk[::-1] if block % 2 == 1 else chunk
            for block, chunk in enumerate(
                reordered[i : i + 7] for i in range(0, len(reordered), 7)
            )
        )
        standard = unzigzagged.translate(self._TRANS)
        padding = "=" * (-len(standard) % 4)
        return json.loads(base64.urlsafe_b64decode(standard + padding).decode("utf-8"))

    def _classify_name(self, name: str) -> str:
        if any(k in name for k in ("番外", "附录", "附錄", "特典", "插画", "插畫", "访谈", "訪談", "后记", "後記", "预告", "預告")):
            return "special"
        if "卷" in name:
            return "volume"
        return "chapter"

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        encoded = urllib.parse.quote(query, safe="")
        body = self._get_html(f"/s/{encoded}", params={"page": 1})
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for match in re.finditer(
            r'<a\b[^>]*href="/manga/([^"/]+)"[^>]*>.*?<h3[^>]*>(.*?)</h3>',
            body,
            flags=re.S | re.I,
        ):
            slug, raw_title = match.group(1), match.group(2)
            if slug in seen:
                continue
            seen.add(slug)
            title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_title))).strip()
            results.append(
                {
                    "source": self.name,
                    "id": slug,
                    "kind": "manga",
                    "title": title,
                    "language": "zh",
                    "format": "CBZ",
                    "url": f"{self.WEB_URL}/manga/{slug}",
                }
            )
            if len(results) >= limit:
                break
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        slug = self._clean_slug(work_id)
        body = self._get_html(f"/manga/{urllib.parse.quote(slug, safe='')}")

        mid_match = re.search(r'data-mid="(\d+)"', body)
        if not mid_match:
            raise RuntimeError(f"Could not resolve GoDa manga ID for {slug}")
        mid = mid_match.group(1)

        title = None
        h1_match = re.search(r"<h1[^>]*>(.*?)</h1>", body, flags=re.S | re.I)
        if h1_match:
            cleaned = re.sub(r"<span\b[^>]*>.*?</span>", "", h1_match.group(1), flags=re.S | re.I)
            title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cleaned))).strip() or None

        data = self._api.get("/manga/get", params={"mid": mid, "mode": "all"})
        chapters = ((data or {}).get("data") or {}).get("chapters") or []
        items: list[dict[str, Any]] = []
        for ch in chapters:
            ch_id = str(ch.get("id") or "").strip()
            attrs = ch.get("attributes") or {}
            name = str(attrs.get("title") or "").strip()
            if not ch_id:
                continue
            items.append(
                {
                    "item": f"{mid}@{ch_id}",
                    "kind": self._classify_name(name),
                    "name": name,
                    "serial": self._serial_from(name),
                }
            )

        entry = {
            "source": self.name,
            "id": slug,
            "title": title,
            "url": f"{self.WEB_URL}/manga/{slug}",
            "items": items,
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def _download_to(self, work_id: str, item: str, dest: pathlib.Path) -> dict[str, Any]:
        if "@" not in item:
            raise ValueError(f"GoDa item must be '<mid>@<chapter_id>' from `list`, got: {item!r}")
        mid, ch_id = item.split("@", 1)
        data = self._api.get("/chapter/getinfo", params={"m": mid, "c": ch_id})
        info = ((data or {}).get("data") or {}).get("info") or {}
        images_raw = (info.get("images") or {}).get("images")
        if not images_raw:
            raise RuntimeError(f"GoDa chapter {item} has no images")

        decoded = self._decode_images(images_raw)
        if all(isinstance(row, dict) and "order" in row for row in decoded):
            decoded = sorted(decoded, key=lambda row: row["order"])
        page_urls = [
            row["url"] if str(row["url"]).startswith(("http://", "https://")) else f"{self.IMAGE_URL}{row['url']}"
            for row in decoded
            if isinstance(row, dict) and row.get("url")
        ]
        if not page_urls:
            raise RuntimeError(f"GoDa chapter {item} decoded zero image URLs")

        name = str(info.get("title") or "").strip()
        serial = self._serial_from(name)
        kind = self._classify_name(name)
        volume = serial if kind == "volume" else None
        chapter = serial if kind != "volume" else None

        return self._save_pages_as_cbz(
            dest,
            page_urls=page_urls,
            headers={"Referer": f"{self.WEB_URL}/"},
            volume=volume,
            chapter=chapter,
            item_title=name or None,
            language="zh",
        )
