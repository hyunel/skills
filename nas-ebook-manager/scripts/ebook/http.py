import json
import pathlib
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class HttpClient:
    USER_AGENT = "nas-ebook-manager/1.0"
    IMAGE_EXTS = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
    }

    def __init__(
        self,
        base_url: str = "",
        *,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> None:
        cleaned = base_url.strip().rstrip("/")
        if cleaned:
            parsed = urllib.parse.urlsplit(cleaned)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"URL must use HTTP or HTTPS: {base_url!r}")
        self.base_url = cleaned
        self.headers = {"User-Agent": self.USER_AGENT, **(headers or {})}
        self.timeout = timeout

    def _resolve(self, path_or_url: str, params: dict[str, Any] | list[tuple[str, Any]] | None = None) -> str:
        url = path_or_url if path_or_url.startswith(("http://", "https://")) else f"{self.base_url}{path_or_url}"
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"URL must use HTTP or HTTPS: {url!r}")
        return f"{url}?{urllib.parse.urlencode(params)}" if params else url

    def get_bytes(
        self,
        path_or_url: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> tuple[bytes, str]:
        url = self._resolve(path_or_url, params)
        req_headers = {**self.headers, **(headers or {})}
        request = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return response.read(), response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()[:200]
            raise RuntimeError(f"HTTP {exc.code} for {url}: {detail or exc.reason}") from exc

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        url = self._resolve(path_or_url, params)
        req_headers = {"Accept": "application/json", **self.headers, **(headers or {})}
        raw_body: bytes | None = None
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif method == "POST":
            raw_body = b""

        request = urllib.request.Request(url, data=raw_body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                text = response.read().decode("utf-8", errors="replace").strip()
                if not text:
                    return None
                return json.loads(text) if text[0] in '{["' else text
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()[:200]
            raise RuntimeError(f"HTTP {exc.code} for {url}: {detail or exc.reason}") from exc

    def get(
        self,
        path_or_url: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        return self.request("GET", path_or_url, params=params, headers=headers, timeout=timeout)

    def post(
        self,
        path_or_url: str,
        *,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: int | None = None,
    ) -> Any:
        return self.request("POST", path_or_url, params=params, body=body, headers=headers, timeout=timeout)

    def image_ext(self, url: str, content_type: str) -> str:
        ct = content_type.split(";", 1)[0].strip().lower()
        if ct in self.IMAGE_EXTS:
            return self.IMAGE_EXTS[ct]
        suffix = pathlib.PurePosixPath(urllib.parse.urlsplit(url).path).suffix.lower()
        return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"} else ".jpg"
