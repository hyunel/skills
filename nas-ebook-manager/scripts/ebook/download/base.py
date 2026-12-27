from abc import ABC, abstractmethod
import concurrent.futures
import os
import pathlib
import re
import tempfile
from typing import Any
from xml.dom import minidom
import zipfile

from ebook.http import HttpClient
from ebook.models import BookMetadata


class DownloadSource(ABC):
    name: str
    http: HttpClient

    @abstractmethod
    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def download(
        self,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _resolve_output(
        self,
        output: str | pathlib.Path,
        default_stem: str,
        ext: str,
        *,
        overwrite: bool = False,
    ) -> pathlib.Path:
        raw = str(output)
        target = pathlib.Path(raw).expanduser()
        if raw.endswith(("/", "\\")) or (target.exists() and target.is_dir()):
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", default_stem).strip(" ._") or self.name
            if safe.lower().endswith(ext.lower()):
                dest = target / safe
            else:
                dest = target / f"{safe}{ext}"
        else:
            dest = target if target.suffix else target.with_suffix(ext)

        if dest.exists() and not overwrite:
            raise FileExistsError(dest)
        return dest

    def _atomic_write(self, dest: pathlib.Path, data: bytes) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, 0o644)
            os.replace(temp_name, dest)
        except Exception:
            pathlib.Path(temp_name).unlink(missing_ok=True)
            raise

    def _minimal_comic_info(
        self,
        *,
        language: str | None = None,
        volume: str | None = None,
        chapter: str | None = None,
        title: str | None = None,
    ) -> bytes | None:
        fields = [
            ("Title", title),
            ("Volume", volume),
            ("Number", chapter),
            ("LanguageISO", BookMetadata.normalize_language(language)),
        ]
        present = [(k, v) for k, v in fields if v not in (None, "")]
        if not present:
            return None
        doc = minidom.Document()
        root = doc.createElement("ComicInfo")
        doc.appendChild(root)
        for tag, value in present:
            node = doc.createElement(tag)
            node.appendChild(doc.createTextNode(str(value)))
            root.appendChild(node)
        return doc.toprettyxml(indent="  ", encoding="utf-8")

    def _save_pages_as_cbz(
        self,
        dest: pathlib.Path,
        *,
        page_urls: list[str],
        headers: dict[str, str] | None = None,
        volume: str | None = None,
        chapter: str | None = None,
        item_title: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        def fetch_page(index_url: tuple[int, str]) -> tuple[int, str, bytes]:
            idx, url = index_url
            for attempt in range(3):
                try:
                    content, ct = self.http.get_bytes(url, headers=headers, timeout=60)
                    ext = self.http.image_ext(url, ct)
                    return idx, f"{idx:04d}{ext}", content
                except Exception:
                    if attempt == 2:
                        raise
            raise RuntimeError(f"Failed to download page {idx}: {url}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            fetched = sorted(
                pool.map(fetch_page, enumerate(page_urls, start=1)),
                key=lambda item: item[0],
            )

        resolved_lang = BookMetadata.normalize_language(language)
        comic_info = self._minimal_comic_info(
            language=resolved_lang,
            volume=volume,
            chapter=chapter,
            title=item_title,
        )

        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        os.close(fd)
        temp_path = pathlib.Path(temp_name)
        try:
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for _, filename, content in fetched:
                    zf.writestr(filename, content)
                if comic_info is not None:
                    zf.writestr("ComicInfo.xml", comic_info, compress_type=zipfile.ZIP_DEFLATED)
            os.chmod(temp_path, 0o644)
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

        result = {
            "source": self.name,
            "path": str(dest),
            "pages": len(fetched),
            "bytes": dest.stat().st_size,
            "format": "CBZ",
            "language": resolved_lang,
            "volume": volume,
            "chapter": chapter,
            "title": item_title,
        }
        return {k: v for k, v in result.items() if v is not None}
