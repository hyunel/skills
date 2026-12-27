import io
import os
import pathlib
import re
import shutil
import tempfile
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from ebook.models import BookMetadata


class BookStorage:
    CATEGORIES = frozenset({"Books", "LightNovels", "Manga", "Comics"})
    SUPPORTED_EXTS = frozenset({".epub", ".pdf", ".cbz", ".cbr", ".cb7", ".cbt"})
    OPF_NS = "http://www.idpf.org/2007/opf"
    DC_NS = "http://purl.org/dc/elements/1.1/"

    def __init__(self, root: pathlib.Path | None = None) -> None:
        if root is None:
            raw = os.environ.get("NAS_EBOOK_LIBRARY_ROOT")
            if not raw:
                raise RuntimeError("Missing environment variable NAS_EBOOK_LIBRARY_ROOT")
            root = pathlib.Path(raw)
        path = root.expanduser()
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError(f"NAS_EBOOK_LIBRARY_ROOT must be an absolute path without '..': {root}")
        self.root = path

    def _sanitize_name(self, value: str, label: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", value)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
        if not cleaned:
            raise ValueError(f"Invalid {label}: {value!r}")
        return cleaned

    def _pad_number(self, value: str | int | float, width: int) -> str:
        text = str(value).strip()
        if re.fullmatch(r"\d+", text):
            return f"{int(text):0{width}d}"
        if match := re.fullmatch(r"(\d+)\.(\d+)", text):
            return f"{int(match.group(1)):0{width}d}.{match.group(2)}"
        return self._sanitize_name(text, "number")

    def destination(
        self,
        category: str,
        series: str,
        ext: str,
        *,
        volume: str | None = None,
        chapter: str | None = None,
        special: str | None = None,
    ) -> pathlib.Path:
        cat = category.strip()
        if cat not in self.CATEGORIES:
            raise ValueError(f"Invalid category: {category!r}")
        series_name = self._sanitize_name(series, "series name")

        if special:
            label = self._sanitize_name(special, "special name")
            stem = f"{series_name} - {label}" if "SP" in label.upper() else f"{series_name} - {label} SP01"
        elif volume is not None and chapter is not None:
            stem = f"{series_name} - v{self._pad_number(volume, 2)} c{self._pad_number(chapter, 3)}"
        elif volume is not None:
            stem = f"{series_name} - v{self._pad_number(volume, 2)}"
        elif chapter is not None:
            stem = f"{series_name} - c{self._pad_number(chapter, 3)}"
        else:
            stem = series_name

        return self.root / cat / series_name / f"{stem}{ext}"

    def ensure_writable(self, dest: pathlib.Path, overwrite: bool) -> None:
        if dest.exists() and not overwrite:
            raise FileExistsError(dest)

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

    def _atomic_copy(self, src: pathlib.Path, dest: pathlib.Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        os.close(fd)
        temp_path = pathlib.Path(temp_name)
        try:
            shutil.copyfile(src, temp_path)
            os.chmod(temp_path, 0o644)
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def _rewrite_opf(
        self,
        opf_bytes: bytes,
        meta: BookMetadata,
        *,
        series: str,
        volume: str | None = None,
        title: str | None = None,
        language: str | None = None,
    ) -> tuple[bytes, str | None]:
        ET.register_namespace("", self.OPF_NS)
        ET.register_namespace("dc", self.DC_NS)
        ET.register_namespace("opf", self.OPF_NS)

        root = ET.fromstring(opf_bytes)
        metadata = root.find(f"{{{self.OPF_NS}}}metadata")
        if metadata is None:
            metadata = root.find("metadata")
        if metadata is None:
            return opf_bytes, BookMetadata.normalize_language(language or meta.language)

        def replace_dc(local_name: str, values: list[str]) -> None:
            if not values:
                return
            tag = f"{{{self.DC_NS}}}{local_name}"
            for existing in list(metadata.findall(tag)):
                metadata.remove(existing)
            for value in values:
                node = ET.SubElement(metadata, tag)
                node.text = value

        def set_meta(name: str, content: str) -> None:
            for existing in list(metadata):
                if (existing.tag.endswith("}meta") or existing.tag == "meta") and (
                    existing.attrib.get("name") == name
                ):
                    metadata.remove(existing)
            node = ET.SubElement(metadata, f"{{{self.OPF_NS}}}meta")
            node.set("name", name)
            node.set("content", content)

        existing_lang = next(
            (
                node.text.strip()
                for node in metadata.findall(f"{{{self.DC_NS}}}language")
                if node.text and node.text.strip()
            ),
            None,
        )
        lang = BookMetadata.normalize_language(language or existing_lang or meta.language)

        for child in list(metadata):
            local = child.tag.rsplit("}", 1)[-1]
            if child.tag.startswith(f"{{{self.DC_NS}}}") and local in {"rights", "source", "relation", "contributor"}:
                metadata.remove(child)
            elif local == "meta" and child.attrib.get("name") in {"calibre:title_sort", "generator"}:
                metadata.remove(child)
            elif local in {"builder", "builder_version"}:
                metadata.remove(child)

        book_title = title or (f"{series} v{volume}" if volume else series)
        replace_dc("title", [book_title])
        replace_dc("creator", meta.authors)
        replace_dc("description", [meta.summary] if meta.summary else [])
        replace_dc("publisher", [meta.publisher] if meta.publisher else [])
        replace_dc("date", [meta.published_date] if meta.published_date else [])
        replace_dc("language", [lang] if lang else [])
        replace_dc("subject", list(dict.fromkeys(meta.genres + meta.tags)))

        valid_ids = {child.attrib["id"] for child in metadata if child.attrib.get("id")}
        for child in list(metadata):
            if child.tag.rsplit("}", 1)[-1] == "meta":
                refines = (child.attrib.get("refines") or "").strip()
                if refines.startswith("#") and refines[1:] not in valid_ids:
                    metadata.remove(child)

        set_meta("calibre:series", series)
        if volume is not None:
            set_meta("calibre:series_index", str(volume))

        return ET.tostring(root, encoding="utf-8", xml_declaration=True), lang

    def write_epub(
        self,
        dest: pathlib.Path,
        data: bytes,
        *,
        meta: BookMetadata | None = None,
        series: str | None = None,
        volume: str | None = None,
        title: str | None = None,
        language: str | None = None,
    ) -> str | None:
        if not data.startswith(b"PK\x03\x04"):
            raise RuntimeError(f"File is not a valid EPUB archive: {dest.name}")
        if not series:
            self._atomic_write(dest, data)
            return BookMetadata.normalize_language(language)

        with zipfile.ZipFile(io.BytesIO(data), "r") as src:
            container = ET.fromstring(src.read("META-INF/container.xml"))
            rootfile = next(
                (
                    node
                    for node in container.iter()
                    if node.tag.rsplit("}", 1)[-1] == "rootfile" and node.attrib.get("full-path")
                ),
                None,
            )
            if rootfile is None:
                self._atomic_write(dest, data)
                return BookMetadata.normalize_language(language)

            opf_path = rootfile.attrib["full-path"]

            updated_opf, resolved_lang = self._rewrite_opf(
                src.read(opf_path),
                meta or BookMetadata(title=series),
                series=series,
                volume=volume,
                title=title,
                language=language,
            )

            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, out_temp = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
            os.close(fd)
            out_path = pathlib.Path(out_temp)
            try:
                with zipfile.ZipFile(out_path, "w") as dst:
                    infos = src.infolist()
                    if any(info.filename == "mimetype" for info in infos):
                        dst.writestr(
                            zipfile.ZipInfo("mimetype"),
                            src.read("mimetype"),
                            compress_type=zipfile.ZIP_STORED,
                        )
                    for info in infos:
                        if info.filename == "mimetype":
                            continue
                        if info.filename == opf_path:
                            dst.writestr(opf_path, updated_opf, compress_type=zipfile.ZIP_DEFLATED)
                        else:
                            dst.writestr(info, src.read(info.filename))
                os.chmod(out_path, 0o644)
                os.replace(out_path, dest)
            except Exception:
                out_path.unlink(missing_ok=True)
                raise
            return resolved_lang

    def import_file(
        self,
        source_path: str | pathlib.Path,
        *,
        category: str,
        series: str,
        meta: BookMetadata | None = None,
        volume: str | None = None,
        chapter: str | None = None,
        item_title: str | None = None,
        special: str | None = None,
        language: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        src = pathlib.Path(source_path).expanduser()
        if not src.is_file():
            raise FileNotFoundError(f"Source file not found: {src}")
        ext = src.suffix.lower()
        if ext not in self.SUPPORTED_EXTS:
            supported = ", ".join(sorted(self.SUPPORTED_EXTS))
            raise ValueError(f"Unsupported format {ext or '(none)'!r}; supported: {supported}")
        if src.stat().st_size == 0:
            raise RuntimeError(f"Source file is empty: {src.name}")
        if ext == ".pdf":
            with src.open("rb") as handle:
                if handle.read(5) != b"%PDF-":
                    raise RuntimeError(f"File is not a valid PDF document: {src.name}")
        elif ext == ".cbz" and not zipfile.is_zipfile(src):
            raise RuntimeError(f"File is not a valid CBZ archive: {src.name}")

        dest = self.destination(
            category,
            series,
            ext,
            volume=volume,
            chapter=chapter,
            special=special,
        )
        self.ensure_writable(dest, overwrite)

        if ext == ".epub":
            resolved_lang = self.write_epub(
                dest,
                src.read_bytes(),
                meta=meta,
                series=series,
                volume=volume,
                title=item_title,
                language=language,
            )
        elif ext == ".cbz":
            resolved_lang = self._import_cbz(
                src,
                dest,
                meta=meta or BookMetadata(title=series),
                category=category,
                series=series,
                volume=volume,
                chapter=chapter,
                title=item_title,
                special=special,
                language=language,
            )
        else:
            self._atomic_copy(src, dest)
            resolved_lang = BookMetadata.normalize_language(language)

        result = {
            "source_file": str(src),
            "destination": str(dest),
            "bytes": dest.stat().st_size,
            "format": ext.lstrip(".").upper(),
            "language": resolved_lang,
            "volume": volume,
            "chapter": chapter,
        }
        return {k: v for k, v in result.items() if v is not None}

    def _import_cbz(
        self,
        src: pathlib.Path,
        dest: pathlib.Path,
        *,
        meta: BookMetadata,
        category: str,
        series: str,
        volume: str | None = None,
        chapter: str | None = None,
        title: str | None = None,
        special: str | None = None,
        language: str | None = None,
    ) -> str | None:
        existing_lang: str | None = None
        entries: list[tuple[zipfile.ZipInfo, bytes]] = []
        with zipfile.ZipFile(src, "r") as zf:
            for info in zf.infolist():
                if info.filename.lower() == "comicinfo.xml":
                    try:
                        ci = ET.fromstring(zf.read(info.filename))
                        existing_lang = (ci.findtext("LanguageISO") or "").strip() or None
                    except ET.ParseError:
                        pass
                    continue
                entries.append((info, zf.read(info.filename)))

        resolved_lang = BookMetadata.normalize_language(language or existing_lang or meta.language)
        comic_info = meta.to_comic_info(
            category=category,
            series=series,
            volume=volume,
            chapter=chapter,
            title=title,
            special=special,
            language=resolved_lang,
        )

        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        os.close(fd)
        temp_path = pathlib.Path(temp_name)
        try:
            with zipfile.ZipFile(temp_path, "w") as zf:
                for info, content in entries:
                    zf.writestr(info, content)
                zf.writestr("ComicInfo.xml", comic_info, compress_type=zipfile.ZIP_DEFLATED)
            os.chmod(temp_path, 0o644)
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise
        return resolved_lang
