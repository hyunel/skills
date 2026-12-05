import os
import pathlib
import urllib.parse


class Config:
    USER_AGENT = "nas-media-manager/1.6"
    DOWNLOAD_ROOT = "NAS_DOWNLOADER_DOWNLOAD_ROOT"
    MOUNT_ROOT = "NAS_DOWNLOAD_MOUNT_ROOT"
    MEDIA_LIBRARY_ROOT = "NAS_MEDIA_LIBRARY_ROOT"

    @staticmethod
    def env(name: str, required: bool = False) -> str | None:
        value = os.environ.get(name)
        if value:
            return value

        if required:
            raise RuntimeError(f"Missing environment variable {name}")
        return None

    @staticmethod
    def hermes_home() -> pathlib.Path:
        raw = os.environ.get("HERMES_HOME")
        return pathlib.Path(raw) if raw else pathlib.Path.home() / ".hermes"

    @classmethod
    def root(cls, name: str) -> pathlib.PurePosixPath:
        value = pathlib.PurePosixPath(cls.env(name, True))
        if not value.is_absolute() or ".." in value.parts:
            raise ValueError(f"{name} must be an absolute path without '..'")
        return value

    @staticmethod
    def media_category(value: str | None) -> str:
        category = (value or "").strip()
        if (
            not category
            or "/" in category
            or "\\" in category
            or "\x00" in category
            or category.startswith(".")
        ):
            raise ValueError(f"Media category is empty or invalid: {value!r}")
        return category

    @staticmethod
    def media_tag(value: str) -> str:
        tag = value.strip()
        if not tag or len(tag) > 128 or "," in tag or any(char.isspace() for char in tag):
            raise ValueError(f"Media tag is empty or invalid: {value!r}")
        return tag

    @classmethod
    def category_dir(cls, name: str, category: str | None) -> pathlib.PurePosixPath:
        return cls.root(name) / cls.media_category(category)

    @classmethod
    def mounted(cls, source: str | None, *relative: str) -> pathlib.Path | None:
        if not source:
            return None

        base = pathlib.PurePosixPath(source)
        if not base.is_absolute() or ".." in base.parts:
            return None

        for part in relative:
            segment = pathlib.PurePosixPath(part)
            if segment.is_absolute() or ".." in segment.parts:
                return None
            base = base / segment

        try:
            remainder = base.relative_to(cls.root(cls.DOWNLOAD_ROOT))
        except ValueError:
            return None

        return pathlib.Path(cls.root(cls.MOUNT_ROOT), *remainder.parts)

    @staticmethod
    def validate_http_url(url: str, label: str = "URL") -> str:
        cleaned = (url or "").strip()
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"{label} must use HTTP or HTTPS: {url!r}")
        return cleaned
