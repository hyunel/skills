import json
import urllib.parse
import urllib.request
from typing import Any

from common.config import Config


class TmdbClient:
    @staticmethod
    def get(endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        credential = Config.env("NAS_METADATA_API_KEY", required=True) or ""
        headers = {"Accept": "application/json", "User-Agent": Config.USER_AGENT}
        query = {key: value for key, value in (params or {}).items() if value is not None}

        if len(credential) == 32 and all(
            char in "0123456789abcdefABCDEF" for char in credential
        ):
            query["api_key"] = credential
        else:
            headers["Authorization"] = f"Bearer {credential}"

        url = "https://api.themoviedb.org/3/" + endpoint.lstrip("/")
        if query:
            url += "?" + urllib.parse.urlencode(query)

        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    @staticmethod
    def image_url(image_path: str) -> str:
        return "https://image.tmdb.org/t/p/original" + image_path

    @staticmethod
    def fetch_image(url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": Config.USER_AGENT})
        with urllib.request.urlopen(request, timeout=45) as response:
            return response.read()
