import html
import json
import os
import pathlib
import random
import re
import time
import urllib.error
import urllib.parse
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ebook.download.base import DownloadSource, RateLimitError
from ebook.http import HttpClient


class CopyMangaSource(DownloadSource):
    name = "copymanga"
    EXT = ".cbz"
    PAGE_CONCURRENCY = 3
    PAGE_DELAY = (0.05, 0.2)
    ITEM_DELAY = (1.5, 3.0)
    API_DELAY = (0.5, 1.0)
    API_DOMAINS = ("api.copy4000.com", "api.copy5000.com", "api.mangacopy.com", "api.copy202601.com", "api.2026copy.com")
    WEB_DOMAINS = ("www.mangacopy.com", "www.copy5000.com", "www.copy4000.com", "www.2026copy.com")
    WEB_VERSION = "2026.10.16"
    CHAPTER_PAGE_SIZE = 500
    MOBILE_UA = (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
    )
    DESKTOP_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(self, domain: str | None = None) -> None:
        custom = (domain or os.environ.get("NAS_EBOOK_COPYMANGA_DOMAIN") or "").strip()
        api_domains = list(dict.fromkeys([d for d in (custom, *self.API_DOMAINS) if d]))
        api_headers = {
            "User-Agent": self.MOBILE_UA,
            "Accept": "application/json",
            "platform": "1",
            "version": self.WEB_VERSION,
        }
        self._api_clients = [HttpClient(f"https://{d}", headers=api_headers) for d in api_domains]
        self._web_clients = [HttpClient(f"https://{d}", headers={"User-Agent": self.DESKTOP_UA}) for d in self.WEB_DOMAINS]
        self.http = HttpClient(headers={"User-Agent": self.DESKTOP_UA})
        self._last_api_at = 0.0

    def _pace_api(self) -> None:
        if self._last_api_at > 0:
            wait = random.uniform(*self.API_DELAY) - (time.monotonic() - self._last_api_at)
            if wait > 0:
                time.sleep(wait)
        self._last_api_at = time.monotonic()

    def _get_api(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        last_err: Exception | None = None
        for idx, client in enumerate(list(self._api_clients)):
            for attempt in range(3):
                try:
                    self._pace_api()
                    data = client.get(path, params=params)
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    last_err = exc
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
                    break

                if isinstance(data, dict) and data.get("code") == 200:
                    if idx > 0:
                        self._api_clients.remove(client)
                        self._api_clients.insert(0, client)
                    return data.get("results") or {}

                code = data.get("code") if isinstance(data, dict) else None
                msg = str(data.get("message") or "") if isinstance(data, dict) else str(data)
                if code == 210:
                    wait_match = re.search(r"(\d+)\s*seconds", msg, re.I)
                    if wait_match and attempt < 2:
                        time.sleep(min(int(wait_match.group(1)) + 1, 45))
                        continue
                    raise RateLimitError(f"CopyManga rate limited ({code}): {msg or data}")
                raise RuntimeError(f"CopyManga API error ({code}): {msg or data}")
        raise last_err or RuntimeError("CopyManga API request failed")

    def _get_web_html(self, path: str) -> str:
        last_err: Exception | None = None
        for idx, client in enumerate(list(self._web_clients)):
            for attempt in range(2):
                try:
                    self._pace_api()
                    raw, _ = client.get_bytes(path)
                    body = raw.decode("utf-8", errors="replace")
                    if idx > 0:
                        self._web_clients.remove(client)
                        self._web_clients.insert(0, client)
                    return body
                except Exception as exc:
                    last_err = exc
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
                    break
        raise last_err or RuntimeError("CopyManga web page request failed")

    def _decrypt_content(self, key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
        decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        padded = decryptor.update(ciphertext) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(padded) + unpadder.finalize()

    def _hd_url(self, url: str) -> str:
        return re.sub(r"([./])c\d+x\.([a-zA-Z]+)$", r"\1c1500x.\2", url)

    def _output_stem(self, work_id: str, item: str) -> str:
        return f"copymanga_{work_id}_{item[:8]}"

    def _web_url(self, work_id: str) -> str:
        return f"{self._web_clients[0].base_url}/comic/{work_id}"

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self._get_api(
            "/api/v3/search/comic",
            params={"platform": 1, "q": query, "q_type": "", "limit": limit, "offset": 0},
        )
        results: list[dict[str, Any]] = []
        for row in data.get("list") or []:
            pw = str(row.get("path_word") or "").strip()
            if not pw:
                continue
            entry = {
                "source": self.name,
                "id": pw,
                "kind": "manga",
                "title": (row.get("name") or "").strip(),
                "authors": [a["name"] for a in row.get("author") or [] if a.get("name")],
                "format": "CBZ",
                "url": self._web_url(pw),
            }
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        quoted = urllib.parse.quote(work_id, safe="")
        detail = self._get_api(f"/api/v3/comic2/{quoted}", params={"platform": 1})
        comic = detail.get("comic") or {}
        groups = detail.get("groups") or {}

        ordered_groups = sorted(
            groups.values(),
            key=lambda g: (0 if str(g.get("path_word") or "") == "tankobon" or "单行本" in str(g.get("name") or "") else 1),
        )

        items: list[dict[str, Any]] = []
        for ginfo in ordered_groups:
            gpw = str(ginfo.get("path_word") or "default")
            gname = str(ginfo.get("name") or gpw)
            offset = 0
            while True:
                page = self._get_api(
                    f"/api/v3/comic/{quoted}/group/{urllib.parse.quote(gpw, safe='')}/chapters",
                    params={"limit": self.CHAPTER_PAGE_SIZE, "offset": offset},
                )
                rows = page.get("list") or []
                for row in rows:
                    ctype = row.get("type")
                    kind = "volume" if ctype == 2 else ("special" if ctype == 3 else "chapter")
                    name = str(row.get("name") or "").strip()
                    items.append(
                        {
                            "item": str(row["uuid"]),
                            "group": gname,
                            "kind": kind,
                            "name": name,
                            "serial": self._serial_from(name),
                            "pages": int(row.get("size") or 0) or None,
                        }
                    )
                offset += len(rows)
                total = int(page.get("total") or 0)
                if not rows or (total and offset >= total) or (not total and len(rows) < self.CHAPTER_PAGE_SIZE):
                    break

        entry = {
            "source": self.name,
            "id": work_id,
            "title": comic.get("name"),
            "url": self._web_url(work_id),
            "items": items,
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def _chapter_title_from_html(self, body: str) -> str:
        h4 = re.search(r'<h4[^>]*class="header"[^>]*>(.*?)</h4>', body, flags=re.S | re.I)
        if h4:
            text = html.unescape(re.sub(r"<[^>]+>", "", h4.group(1))).strip()
            if "/" in text:
                return text.rsplit("/", 1)[-1].strip()
            if text:
                return text
        title = re.search(r"<title>(.*?)</title>", body, flags=re.S | re.I)
        if title:
            parts = [p.strip() for p in html.unescape(title.group(1)).split(" - ") if p.strip()]
            if len(parts) >= 2:
                return parts[1]
        return ""

    def _download_to(self, work_id: str, item: str, dest: pathlib.Path) -> dict[str, Any]:
        quoted_work = urllib.parse.quote(work_id, safe="")
        quoted_item = urllib.parse.quote(item, safe="")
        body = self._get_web_html(f"/comic/{quoted_work}/chapter/{quoted_item}")

        key_match = re.search(r"var\s+cct\s*=\s*'([^']*)'", body)
        ck_match = re.search(r"var\s+contentKey\s*=\s*'([^']*)'", body)
        if not key_match or not ck_match or not ck_match.group(1):
            raise RuntimeError(f"CopyManga chapter {item} has no readable image payload")

        content_key = ck_match.group(1)
        decrypted = self._decrypt_content(
            key_match.group(1).encode("utf-8"),
            content_key[:16].encode("utf-8"),
            bytes.fromhex(content_key[16:]),
        )
        rows = json.loads(decrypted.decode("utf-8"))
        page_urls = [self._hd_url(entry["url"]) for entry in rows if isinstance(entry, dict) and entry.get("url")]
        if not page_urls:
            raise RuntimeError(f"CopyManga chapter {item} has no images")

        name = self._chapter_title_from_html(body)
        serial = self._serial_from(name)
        is_vol = "卷" in name and not any(k in name for k in ("番外", "附录", "附錄", "特典", "插画", "插畫"))
        volume = serial if is_vol else None
        chapter = serial if not is_vol else None

        return self._save_pages_as_cbz(
            dest,
            page_urls=page_urls,
            volume=volume,
            chapter=chapter,
            item_title=name or None,
            language="zh",
        )
