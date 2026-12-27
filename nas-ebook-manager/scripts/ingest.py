#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import re
import stat
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any
from xml.dom import minidom

from common.cli import run_cli
from common.config import Config
from metadata import MetadataClient


class ComicInfoBuilder:
    @staticmethod
    def build(
        meta: dict[str, Any],
        *,
        category: str,
        series: str,
        volume: str | None = None,
        chapter: str | None = None,
        title: str | None = None,
        special: str | None = None,
    ) -> bytes:
        doc = minidom.Document()
        root = doc.createElement("ComicInfo")
        root.setAttribute("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")
        root.setAttribute("xmlns:xsd", "http://www.w3.org/2001/XMLSchema")
        doc.appendChild(root)

        def add(tag: str, value: Any) -> None:
            if value is None or value == "":
                return
            node = doc.createElement(tag)
            node.appendChild(doc.createTextNode(str(value)))
            root.appendChild(node)

        add("Title", title or special)
        add("Series", series)
        original = meta.get("original_title")
        if original and original != series:
            add("LocalizedSeries", original)
        add("Number", chapter)
        add("Volume", volume)
        add("Count", meta.get("volumes"))
        add("Summary", meta.get("summary"))

        date = str(meta.get("published_date") or "")
        parts = date.split("-")
        if len(parts) >= 1 and parts[0].isdigit():
            add("Year", int(parts[0]))
        if len(parts) >= 2 and parts[1].isdigit():
            add("Month", int(parts[1]))
        if len(parts) >= 3 and parts[2].isdigit():
            add("Day", int(parts[2]))

        if authors := meta.get("authors"):
            add("Writer", ", ".join(authors))
        if illustrators := meta.get("illustrators"):
            joined = ", ".join(illustrators)
            add("Penciller", joined)
            add("CoverArtist", joined)
        if translators := meta.get("translators"):
            add("Translator", ", ".join(translators))

        add("Publisher", meta.get("publisher"))
        if genres := meta.get("genres"):
            add("Genre", ", ".join(genres))
        if tags := meta.get("tags"):
            add("Tags", ", ".join(tags))
        add("LanguageISO", meta.get("language"))
        add("Web", meta.get("url"))

        if category == "Manga":
            add("Manga", "YesAndRightToLeft")
        elif category == "Comics":
            add("Manga", "No")
        if special:
            add("Format", "Special")

        return doc.toprettyxml(indent="  ", encoding="utf-8")


class EpubWriter:
    OPF_NS = "http://www.idpf.org/2007/opf"
    DC_NS = "http://purl.org/dc/elements/1.1/"

    @classmethod
    def _update_opf(
        cls,
        opf_bytes: bytes,
        meta: dict[str, Any],
        *,
        series: str,
        volume: str | None = None,
        title: str | None = None,
    ) -> bytes:
        ET.register_namespace("", cls.OPF_NS)
        ET.register_namespace("dc", cls.DC_NS)
        ET.register_namespace("opf", cls.OPF_NS)

        root = ET.fromstring(opf_bytes)
        metadata = root.find(f"{{{cls.OPF_NS}}}metadata")
        if metadata is None:
            metadata = root.find("metadata")
        if metadata is None:
            raise ValueError("EPUB OPF file is missing <metadata>")

        def replace_dc(
            local_name: str, values: list[str], attrib: dict[str, str] | None = None
        ) -> None:
            if not values:
                return
            tag = f"{{{cls.DC_NS}}}{local_name}"
            for existing in list(metadata.findall(tag)):
                if attrib is None or all(existing.attrib.get(k) == v for k, v in attrib.items()):
                    metadata.remove(existing)
            for value in values:
                node = ET.SubElement(metadata, tag, attrib or {})
                node.text = value

        def set_meta(name: str, content: str) -> None:
            for existing in list(metadata):
                if (existing.tag.endswith("}meta") or existing.tag == "meta") and (
                    existing.attrib.get("name") == name
                ):
                    metadata.remove(existing)
            node = ET.SubElement(metadata, f"{{{cls.OPF_NS}}}meta")
            node.set("name", name)
            node.set("content", content)

        book_title = title or (f"{series} v{volume}" if volume else series)
        replace_dc("title", [book_title])
        replace_dc("creator", meta.get("authors") or [])
        replace_dc("description", [meta["summary"]] if meta.get("summary") else [])
        replace_dc("publisher", [meta["publisher"]] if meta.get("publisher") else [])
        replace_dc("date", [meta["published_date"]] if meta.get("published_date") else [])
        replace_dc("language", [meta["language"]] if meta.get("language") else [])

        subjects = list(dict.fromkeys((meta.get("genres") or []) + (meta.get("tags") or [])))
        replace_dc("subject", subjects)

        if isbn := meta.get("isbn"):
            replace_dc("identifier", [isbn], {f"{{{cls.OPF_NS}}}scheme": "ISBN"})

        if volume is not None or series != book_title:
            set_meta("calibre:series", series)
            if volume is not None:
                set_meta("calibre:series_index", str(volume))

        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    @classmethod
    def embed(
        cls,
        source: pathlib.Path,
        dest: pathlib.Path,
        meta: dict[str, Any],
        *,
        series: str,
        volume: str | None = None,
        title: str | None = None,
    ) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        os.close(fd)
        temp_path = pathlib.Path(temp_name)

        try:
            with zipfile.ZipFile(source, "r") as src:
                container = ET.fromstring(src.read("META-INF/container.xml"))
                rootfile = next(
                    (
                        node
                        for node in container.iter()
                        if node.tag.rsplit("}", 1)[-1] == "rootfile"
                        and node.attrib.get("full-path")
                    ),
                    None,
                )
                if rootfile is None:
                    raise ValueError("EPUB container.xml has no OPF rootfile")
                opf_path = rootfile.attrib["full-path"]
                updated_opf = cls._update_opf(
                    src.read(opf_path), meta, series=series, volume=volume, title=title
                )

                with zipfile.ZipFile(temp_path, "w") as dst:
                    infos = src.infolist()
                    if any(i.filename == "mimetype" for i in infos):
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

            os.chmod(temp_path, 0o644)
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise


class EbookIngestor:
    IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"})
    SUPPORTED_EXTS = frozenset(
        {".epub", ".pdf", ".cbz", ".zip", ".cbr", ".rar", ".cb7", ".7z", ".cbt"}
    )

    @staticmethod
    def _format_num(value: str | int | float, width: int) -> str:
        text = str(value).strip()
        if re.fullmatch(r"\d+", text):
            return f"{int(text):0{width}d}"
        if match := re.fullmatch(r"(\d+)\.(\d+)", text):
            return f"{int(match.group(1)):0{width}d}.{match.group(2)}"
        return text

    @staticmethod
    def _validate_name(value: str, label: str) -> str:
        cleaned = value.strip()
        if (
            not cleaned
            or "/" in cleaned
            or "\\" in cleaned
            or "\x00" in cleaned
            or cleaned in {".", ".."}
        ):
            raise ValueError(f"Invalid {label}: {value!r}")
        return cleaned

    @classmethod
    def _destination(
        cls,
        category_dir: pathlib.Path,
        series: str,
        ext: str,
        *,
        volume: str | None = None,
        chapter: str | None = None,
        special: str | None = None,
    ) -> pathlib.Path:
        series_name = cls._validate_name(series, "series name")
        series_dir = category_dir / series_name

        if special:
            label = cls._validate_name(special, "special name")
            stem = (
                f"{series_name} - {label}"
                if "SP" in label.upper()
                else f"{series_name} - {label} SP01"
            )
        elif volume is not None and chapter is not None:
            stem = (
                f"{series_name} - v{cls._format_num(volume, 2)} "
                f"c{cls._format_num(chapter, 3)}"
            )
        elif volume is not None:
            stem = f"{series_name} - v{cls._format_num(volume, 2)}"
        elif chapter is not None:
            stem = f"{series_name} - c{cls._format_num(chapter, 3)}"
        else:
            stem = series_name

        return series_dir / f"{stem}{ext}"

    @staticmethod
    def _is_same_link(
        source: pathlib.Path,
        dest: pathlib.Path,
        method: str,
        symlink_target: str | None,
    ) -> bool:
        if method == "symlink":
            return dest.is_symlink() and os.readlink(dest) == symlink_target

        try:
            dest_lstat = os.lstat(dest)
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(dest_lstat.st_mode):
            return False
        source_stat = os.stat(source)
        return source_stat.st_dev == dest_lstat.st_dev and source_stat.st_ino == dest_lstat.st_ino

    @classmethod
    def link_file(
        cls,
        source: pathlib.Path,
        dest: pathlib.Path,
        method: str,
        symlink_target: str | None,
        overwrite: bool = False,
    ) -> bool:
        if method == "symlink":
            if not symlink_target or not pathlib.PurePosixPath(symlink_target).is_absolute():
                raise ValueError("Symbolic link mode requires an absolute target path")
        elif method != "hardlink":
            raise ValueError(f"Unsupported link method: {method!r}")

        dest.parent.mkdir(parents=True, exist_ok=True)
        exists = dest.exists() or dest.is_symlink()
        if exists:
            if cls._is_same_link(source, dest, method, symlink_target):
                return False
            if not overwrite:
                raise FileExistsError(dest)

        def create(target: pathlib.Path) -> None:
            if method == "hardlink":
                os.link(source, target)
            else:
                os.symlink(symlink_target or "", target)

        if not exists:
            create(dest)
            return True

        temporary = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
        try:
            create(temporary)
            os.replace(temporary, dest)
            return True
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def _write_cbz(
        cls,
        source: pathlib.Path,
        dest: pathlib.Path,
        comic_info: bytes,
    ) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        os.close(fd)
        temp_path = pathlib.Path(temp_name)

        try:
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as dst:
                if source.is_dir():
                    images = sorted(
                        (
                            p
                            for p in source.iterdir()
                            if p.is_file() and p.suffix.lower() in cls.IMAGE_EXTS
                        ),
                        key=lambda p: [
                            int(tok) if tok.isdigit() else tok.casefold()
                            for tok in re.split(r"(\d+)", p.name)
                        ],
                    )
                    if not images:
                        raise ValueError(f"No supported images found in directory: {source}")
                    for image in images:
                        dst.write(image, arcname=image.name)
                else:
                    with zipfile.ZipFile(source, "r") as src:
                        for info in src.infolist():
                            if info.filename.lower() == "comicinfo.xml":
                                continue
                            dst.writestr(info, src.read(info.filename))

                dst.writestr("ComicInfo.xml", comic_info, compress_type=zipfile.ZIP_DEFLATED)

            os.chmod(temp_path, 0o644)
            os.replace(temp_path, dest)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _load_metadata(args: argparse.Namespace) -> dict[str, Any]:
        if args.meta_file:
            meta = json.loads(pathlib.Path(args.meta_file).expanduser().read_text(encoding="utf-8"))
        elif args.meta_source and args.meta_id:
            meta = MetadataClient().lookup(args.meta_source, args.meta_id)
        elif args.meta_source or args.meta_id:
            raise ValueError("--meta-source and --meta-id must be provided together")
        else:
            meta = {}

        if args.title:
            meta["title"] = args.title.strip()
        if args.language and not meta.get("language"):
            meta["language"] = args.language
        if not meta.get("title"):
            raise ValueError("Series title is required via metadata lookup, --meta-file, or --title")
        return meta

    @staticmethod
    def _load_items(args: argparse.Namespace) -> list[dict[str, Any]]:
        if args.source and args.manifest:
            raise ValueError("Provide either --source or --manifest, not both")

        if args.manifest:
            rows = json.loads(pathlib.Path(args.manifest).expanduser().read_text(encoding="utf-8"))
            if not isinstance(rows, list) or not rows:
                raise ValueError("Manifest must be a non-empty JSON array")
            return rows

        if not args.source:
            raise ValueError("Ingest requires --source or --manifest")
        return [
            {
                "source": args.source,
                "volume": args.volume,
                "chapter": args.chapter,
                "title": args.item_title,
                "special": args.special,
                "symlink_target": args.symlink_target,
            }
        ]

    def ingest(self, args: argparse.Namespace) -> dict[str, Any]:
        meta = self._load_metadata(args)
        items = self._load_items(args)
        category_dir = Config.category_dir(args.category)
        series = str(meta["title"]).strip()
        series_dir = category_dir / self._validate_name(series, "series name")

        if args.link_method == "symlink" and not args.embed and len(items) > 1 and args.symlink_target:
            raise ValueError("Multi-file manifests require a symlink_target for each item")

        results: list[dict[str, Any]] = []
        for entry in items:
            source = pathlib.Path(entry["source"]).expanduser().resolve()
            if not source.exists():
                raise FileNotFoundError(source)

            volume = str(entry["volume"]) if entry.get("volume") is not None else None
            chapter = str(entry["chapter"]) if entry.get("chapter") is not None else None
            item_title = entry.get("title")
            special = entry.get("special")
            symlink_target = entry.get("symlink_target") or args.symlink_target

            if source.is_dir():
                target_ext = ".cbz"
            else:
                suffix = source.suffix.lower()
                if suffix not in self.SUPPORTED_EXTS:
                    raise ValueError(f"Unsupported e-book format: {source.name}")
                target_ext = ".cbz" if suffix == ".zip" else suffix

            dest = self._destination(
                category_dir,
                series,
                target_ext,
                volume=volume,
                chapter=chapter,
                special=special,
            )

            embed_now = source.is_dir() or (args.embed and target_ext in {".epub", ".cbz"})
            if embed_now:
                if (dest.exists() or dest.is_symlink()) and not args.overwrite:
                    raise FileExistsError(dest)
                if target_ext == ".epub":
                    EpubWriter.embed(
                        source, dest, meta, series=series, volume=volume, title=item_title
                    )
                else:
                    comic_info = ComicInfoBuilder.build(
                        meta,
                        category=args.category,
                        series=series,
                        volume=volume,
                        chapter=chapter,
                        title=item_title,
                        special=special,
                    )
                    self._write_cbz(source, dest, comic_info)
                written = True
            else:
                written = self.link_file(
                    source, dest, args.link_method, symlink_target, args.overwrite
                )

            record: dict[str, Any] = {
                "destination": str(dest),
                "written": written,
                "metadata_embedded": embed_now,
            }
            if volume is not None:
                record["volume"] = volume
            if chapter is not None:
                record["chapter"] = chapter
            if special:
                record["special"] = special
            results.append(record)

        summary: dict[str, Any] = {
            "series": series,
            "category": args.category,
            "series_dir": str(series_dir),
        }
        if len(results) == 1:
            return {**summary, **results[0]}
        return {**summary, "items": results}


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Ingest e-books and manga into library")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest")
    ingest.add_argument("--source", help="E-book file or loose image folder")
    ingest.add_argument("--manifest", help="JSON array for multi-volume/chapter ingest")
    ingest.add_argument("--category", required=True, choices=sorted(Config.CATEGORIES))
    ingest.add_argument("--link-method", required=True, choices=["hardlink", "symlink"])
    ingest.add_argument("--symlink-target")
    ingest.add_argument("--embed", action="store_true", help="Write a copy with embedded OPF/ComicInfo metadata")
    ingest.add_argument("--meta-source", choices=["bangumi", "google"])
    ingest.add_argument("--meta-id")
    ingest.add_argument("--meta-file", help="Path to local normalized metadata JSON")
    ingest.add_argument("--title", help="Override or supply series title")
    ingest.add_argument("--volume")
    ingest.add_argument("--chapter")
    ingest.add_argument("--item-title", help="Optional volume/chapter display title")
    ingest.add_argument("--special", help="Special/extra label")
    ingest.add_argument("--language", default="zh-CN")
    ingest.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    return "Ingest complete", EbookIngestor().ingest(args)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
