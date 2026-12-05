import json
import urllib.parse
import urllib.request
from typing import Any

from common.config import Config


class TmdbClient:
    API_ROOT = "https://api.themoviedb.org/3/"
    IMAGE_ROOT = "https://image.tmdb.org/t/p/original"
    API_TIMEOUT = 30
    IMAGE_TIMEOUT = 45

    @classmethod
    def get(cls, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        credential = Config.env("NAS_METADATA_API_KEY", required=True)
        assert credential is not None

        headers = {"Accept": "application/json", "User-Agent": Config.USER_AGENT}
        query = dict(params or {})
        if len(credential) == 32 and all(c in "0123456789abcdefABCDEF" for c in credential):
            query["api_key"] = credential
        else:
            headers["Authorization"] = f"Bearer {credential}"

        url = cls.API_ROOT + endpoint.lstrip("/")
        filtered = {key: value for key, value in query.items() if value is not None}
        if filtered:
            url += "?" + urllib.parse.urlencode(filtered)

        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=cls.API_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))

        if not isinstance(data, dict):
            raise TypeError("TMDB response is not an object")
        return data

    @classmethod
    def image_url(cls, image_path: str) -> str:
        return cls.IMAGE_ROOT + image_path

    @classmethod
    def fetch_image(cls, url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": Config.USER_AGENT})
        with urllib.request.urlopen(request, timeout=cls.IMAGE_TIMEOUT) as response:
            return response.read()
