import base64
import datetime
import hashlib
import hmac
import os
import pathlib
import random
import re
import string
import time
import urllib.error
import urllib.parse
import uuid
from typing import Any

from ebook.download.base import DownloadSource, RateLimitError
from ebook.http import HttpClient


class CopyMangaSource(DownloadSource):
    name = "copymanga"
    EXT = ".cbz"
    PAGE_CONCURRENCY = 2
    PAGE_DELAY = (0.15, 0.4)
    ITEM_DELAY = (3.0, 6.0)
    API_DELAY = (1.0, 2.0)
    DEFAULT_DOMAINS = ("api.mangacopy.com", "api.copy202601.com", "api.2026copy.com")
    APP_VERSION = "3.0.6"
    HMAC_SECRET = base64.b64decode("M2FmMDg1OTAzMTEwMzJlZmUwNjYwNTUwYTA1NjNhNTM=")
    UMSTRING = "b4c89ca4104ea9a97750314d791520ac"

    def __init__(self, domain: str | None = None) -> None:
        custom = (domain or os.environ.get("NAS_EBOOK_COPYMANGA_DOMAIN") or "").strip()
        domains = list(dict.fromkeys([d for d in (custom, *self.DEFAULT_DOMAINS) if d]))
        self._clients = [HttpClient(f"https://{d}") for d in domains]
        self.http = HttpClient(headers={"User-Agent": f"COPY/{self.APP_VERSION}"})
        rng = random.Random(hashlib.sha256(f"copymanga:{uuid.getnode()}".encode("utf-8")).digest())
        self._deviceinfo = f"{rng.randint(1000000, 9999999)}V-{rng.randint(1000, 9999)}"
        self._device = (
            f"{rng.choice(string.ascii_uppercase)}{rng.choice(string.ascii_uppercase)}"
            f"{rng.choice(string.digits)}{rng.choice(string.ascii_uppercase)}."
            f"{''.join(rng.choice(string.digits) for _ in range(6))}."
            f"{''.join(rng.choice(string.digits) for _ in range(3))}"
        )
        self._pseudoid = "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(16))
        self._last_api_at = 0.0

    def _signed_headers(self) -> dict[str, str]:
        ts = str(int(time.time()))
        sig = hmac.new(self.HMAC_SECRET, ts.encode("utf-8"), hashlib.sha256).hexdigest()
        dt = datetime.datetime.now().strftime("%Y.%m.%d")
        return {
            "User-Agent": f"COPY/{self.APP_VERSION}",
            "source": "copyApp",
            "deviceinfo": self._deviceinfo,
            "dt": dt,
            "platform": "3",
            "referer": f"com.copymanga.app-{self.APP_VERSION}",
            "version": self.APP_VERSION,
            "device": self._device,
            "pseudoid": self._pseudoid,
            "Accept": "application/json",
            "region": "0",
            "authorization": "Token",
            "umstring": self.UMSTRING,
            "x-auth-timestamp": ts,
            "x-auth-signature": sig,
        }

    def _pace_api(self) -> None:
        if self._last_api_at > 0:
            wait = random.uniform(*self.API_DELAY) - (time.monotonic() - self._last_api_at)
            if wait > 0:
                time.sleep(wait)
        self._last_api_at = time.monotonic()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        last_err: Exception | None = None
        for idx, client in enumerate(list(self._clients)):
            for attempt in range(3):
                try:
                    self._pace_api()
                    data = client.get(path, params=params, headers=self._signed_headers())
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    last_err = exc
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
                    break

                if isinstance(data, dict) and data.get("code") == 200:
                    if idx > 0:
                        self._clients.remove(client)
                        self._clients.insert(0, client)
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

    def _serial_from(self, text: str) -> str | None:
        match = re.search(r"\d+(?:\.\d+)?", text or "")
        return match.group(0).lstrip("0") or "0" if match else None

    def _hd_url(self, url: str) -> str:
        return re.sub(r"([./])c\d+x\.[a-zA-Z]+$", r"\1c1500x.webp", url)

    def _output_stem(self, work_id: str, item: str) -> str:
        return f"copymanga_{work_id}_{item[:8]}"

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        data = self._get(
            "/api/v3/search/comic",
            params={"q": query, "limit": limit, "offset": 0, "q_type": "", "platform": 3},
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
                "url": f"https://www.copy20.com/comic/{pw}",
            }
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        quoted = urllib.parse.quote(work_id, safe="")
        detail = self._get(
            f"/api/v3/comic2/{quoted}",
            params={"in_mainland": "true", "request_id": "", "platform": 3},
        )
        comic = detail.get("comic") or {}
        groups = detail.get("groups") or {}

        items: list[dict[str, Any]] = []
        for ginfo in groups.values():
            gpw = str(ginfo.get("path_word") or "default")
            gname = str(ginfo.get("name") or gpw)
            offset = 0
            while True:
                page = self._get(
                    f"/api/v3/comic/{quoted}/group/{urllib.parse.quote(gpw, safe='')}/chapters",
                    params={"limit": 100, "offset": offset, "in_mainland": "true", "request_id": ""},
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
                if not rows or (total and offset >= total) or (not total and len(rows) < 100):
                    break

        entry = {
            "source": self.name,
            "id": work_id,
            "title": comic.get("name"),
            "url": f"https://www.copy20.com/comic/{work_id}",
            "items": items,
        }
        return {k: v for k, v in entry.items() if v not in (None, "", [])}

    def _download_to(self, work_id: str, item: str, dest: pathlib.Path) -> dict[str, Any]:
        quoted_work = urllib.parse.quote(work_id, safe="")
        quoted_item = urllib.parse.quote(item, safe="")
        data = self._get(
            f"/api/v3/comic/{quoted_work}/chapter2/{quoted_item}",
            params={"in_mainland": "true", "request_id": ""},
        )
        ch = data.get("chapter") or {}
        contents = ch.get("contents") or []
        if not contents:
            raise RuntimeError(f"CopyManga chapter {item} has no images")

        words = ch.get("words") or []
        if len(words) == len(contents):
            page_urls = [
                self._hd_url(entry["url"])
                for _, entry in sorted(zip(words, contents), key=lambda pair: pair[0])
            ]
        else:
            page_urls = [self._hd_url(entry["url"]) for entry in contents]

        name = str(ch.get("name") or "").strip()
        serial = self._serial_from(name)
        ctype = ch.get("type")
        volume = serial if ctype == 2 else None
        chapter = serial if ctype != 2 else None

        return self._save_pages_as_cbz(
            dest,
            page_urls=page_urls,
            volume=volume,
            chapter=chapter,
            item_title=name or None,
            language="zh",
        )
