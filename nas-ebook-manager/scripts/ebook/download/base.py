from abc import ABC, abstractmethod
import concurrent.futures
import os
import pathlib
import random
import re
import sys
import tempfile
import time
from typing import Any
from xml.dom import minidom
import xml.etree.ElementTree as ET
import zipfile

from ebook.http import HttpClient
from ebook.models import BookMetadata


class RateLimitError(RuntimeError):
    pass


class DownloadSource(ABC):
    name: str
    EXT: str = ".cbz"
    PAGE_CONCURRENCY: int = 4
    PAGE_DELAY: tuple[float, float] = (0.0, 0.0)
    ITEM_DELAY: tuple[float, float] = (0.0, 0.0)
    http: HttpClient

    @abstractmethod
    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def list_items(self, work_id: str, *, lang: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def _output_stem(self, work_id: str, item: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def _download_to(self, work_id: str, item: str, dest: pathlib.Path) -> dict[str, Any]:
        raise NotImplementedError

    def _sleep_range(self, bounds: tuple[float, float]) -> None:
        low, high = bounds
        if high > 0:
            time.sleep(random.uniform(max(0.0, low), high))

    def _serial_from(self, text: str | None) -> str | None:
        match = re.search(r"\d+(?:\.\d+)?", text or "")
        return match.group(0).lstrip("0") or "0" if match else None

    def output_path(
        self,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        as_dir: bool = False,
    ) -> pathlib.Path:
        raw = str(output)
        target = pathlib.Path(raw).expanduser()
        is_dir = as_dir or raw.endswith(("/", "\\")) or (target.exists() and target.is_dir())
        if is_dir:
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", self._output_stem(work_id, item)).strip(" ._") or self.name
            return target / (safe if safe.lower().endswith(self.EXT.lower()) else f"{safe}{self.EXT}")
        return target if target.suffix else target.with_suffix(self.EXT)

    def _existing_result(self, dest: pathlib.Path) -> dict[str, Any] | None:
        if not dest.is_file() or dest.stat().st_size == 0:
            return None
        ext = dest.suffix.lower()
        if ext in {".cbz", ".epub"} and not zipfile.is_zipfile(dest):
            return None

        result: dict[str, Any] = {
            "source": self.name,
            "path": str(dest),
            "bytes": dest.stat().st_size,
            "format": ext.lstrip(".").upper(),
            "skipped": True,
        }
        if ext == ".cbz":
            with zipfile.ZipFile(dest, "r") as zf:
                names = [n for n in zf.namelist() if not n.endswith("/")]
                result["pages"] = sum(1 for n in names if n.lower() != "comicinfo.xml")
                ci_name = next((n for n in names if n.lower() == "comicinfo.xml"), None)
                if ci_name:
                    try:
                        ci = ET.fromstring(zf.read(ci_name))
                        for tag, key in (
                            ("LanguageISO", "language"),
                            ("Volume", "volume"),
                            ("Number", "chapter"),
                            ("Title", "title"),
                        ):
                            val = (ci.findtext(tag) or "").strip()
                            if val:
                                result[key] = val
                    except ET.ParseError:
                        pass
        return result

    def download(
        self,
        work_id: str,
        item: str,
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
        skip_existing: bool = False,
    ) -> dict[str, Any]:
        if overwrite and skip_existing:
            raise ValueError("Cannot combine --overwrite and --skip-existing")
        dest = self.output_path(work_id, item, output)
        if skip_existing:
            if existing := self._existing_result(dest):
                return existing
        elif dest.exists() and not overwrite:
            raise FileExistsError(dest)
        return self._download_to(work_id, item, dest)

    def download_batch(
        self,
        work_id: str,
        items: list[str],
        output: str | pathlib.Path,
        *,
        overwrite: bool = False,
        skip_existing: bool = False,
        delay: float | None = None,
    ) -> dict[str, Any]:
        if overwrite and skip_existing:
            raise ValueError("Cannot combine --overwrite and --skip-existing")
        if delay is not None and delay < 0:
            raise ValueError("--delay must be non-negative")

        out_dir = pathlib.Path(str(output)).expanduser()
        if out_dir.exists() and not out_dir.is_dir():
            raise ValueError(f"Batch download requires --output to be a directory: {out_dir}")
        if not out_dir.exists() and out_dir.suffix.lower() in {".cbz", ".epub", ".pdf", ".cbr", ".cb7", ".cbt"}:
            raise ValueError(f"Batch download requires --output to be a directory, got file path: {out_dir}")
        out_dir.mkdir(parents=True, exist_ok=True)

        unique_items = list(dict.fromkeys(items))
        downloaded: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        remaining: list[str] = []
        total = len(unique_items)
        fetched_any = False

        for idx, item in enumerate(unique_items, start=1):
            dest = self.output_path(work_id, item, out_dir, as_dir=True)
            if skip_existing:
                if existing := self._existing_result(dest):
                    entry = {"item": item, **existing}
                    skipped.append(entry)
                    print(f"[{idx}/{total}] skipped {dest.name}", file=sys.stderr, flush=True)
                    continue
            elif dest.exists() and not overwrite:
                failed.append({"item": item, "error": f"File already exists: {dest}"})
                print(f"[{idx}/{total}] exists {dest.name}", file=sys.stderr, flush=True)
                continue

            if fetched_any:
                if delay is not None:
                    if delay > 0:
                        time.sleep(delay)
                else:
                    self._sleep_range(self.ITEM_DELAY)

            try:
                res = self._download_to(work_id, item, dest)
                fetched_any = True
                entry = {"item": item, **res}
                downloaded.append(entry)
                label = res.get("title") or dest.name
                print(f"[{idx}/{total}] downloaded {label} -> {dest.name}", file=sys.stderr, flush=True)
            except RateLimitError as exc:
                failed.append({"item": item, "error": str(exc)})
                remaining = unique_items[idx:]
                print(f"[{idx}/{total}] halted ({exc})", file=sys.stderr, flush=True)
                break
            except Exception as exc:
                fetched_any = True
                failed.append({"item": item, "error": str(exc)})
                print(f"[{idx}/{total}] failed {item}: {exc}", file=sys.stderr, flush=True)

        summary: dict[str, Any] = {
            "ok": not failed,
            "source": self.name,
            "id": work_id,
            "output": str(out_dir),
            "downloaded": downloaded,
            "skipped": skipped,
            "failed": failed,
        }
        if remaining:
            summary["remaining"] = remaining
        return summary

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
            if idx > 1:
                self._sleep_range(self.PAGE_DELAY)
            for attempt in range(3):
                try:
                    content, ct = self.http.get_bytes(url, headers=headers, timeout=60)
                    ext = self.http.image_ext(url, ct)
                    return idx, f"{idx:04d}{ext}", content
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(1.0 + attempt)
            raise RuntimeError(f"Failed to download page {idx}: {url}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.PAGE_CONCURRENCY) as pool:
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
