import os
import pathlib
import tempfile
import urllib.parse


class Config:
    USER_AGENT = "nas-ebook-manager/1.0"
    CATEGORIES = frozenset({"Books", "LightNovels", "Manga", "Comics"})

    @staticmethod
    def env(name: str, required: bool = False) -> str | None:
        value = os.environ.get(name)
        if value:
            return value
        if required:
            raise RuntimeError(f"Missing environment variable {name}")
        return None

    @classmethod
    def root(cls, name: str) -> pathlib.Path:
        raw = cls.env(name, required=True) or ""
        path = pathlib.Path(raw).expanduser()
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError(f"{name} must be an absolute path without '..'")
        return path

    @staticmethod
    def category(value: str | None) -> str:
        name = (value or "").strip()
        if (
            not name
            or "/" in name
            or "\\" in name
            or "\x00" in name
            or name.startswith(".")
        ):
            raise ValueError(f"Invalid category: {value!r}")
        return name

    @classmethod
    def category_dir(cls, category: str) -> pathlib.Path:
        return cls.root("NAS_EBOOK_LIBRARY_ROOT") / cls.category(category)

    @staticmethod
    def validate_http_url(url: str, label: str = "URL") -> str:
        cleaned = (url or "").strip()
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"{label} must use HTTP or HTTPS: {url!r}")
        return cleaned

    @staticmethod
    def atomic_write(path: pathlib.Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
