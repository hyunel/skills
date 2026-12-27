#!/usr/bin/env python3
import argparse
import base64
import json
import pathlib
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from common.cli import run_cli
from common.config import Config
from metadata import MetadataClient


class LibraryClient:
    LIBRARY_TYPES = {
        0: "Manga",
        1: "Comic",
        2: "Book",
        3: "Images",
        4: "LightNovel",
        5: "ComicVine",
    }
    FORMATS = {
        0: "Image",
        1: "Archive",
        2: "Unknown",
        3: "EPUB",
        4: "PDF",
    }

    def __init__(self, base_url: str | None = None, api_key: str | None = None) -> None:
        raw_url = base_url or Config.env("NAS_EBOOK_SERVER_URL", required=True) or ""
        self.base_url = Config.validate_http_url(raw_url, "NAS_EBOOK_SERVER_URL").rstrip("/")
        self.api_key = api_key or Config.env("NAS_EBOOK_SERVER_API_KEY", required=True) or ""

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        headers = {
            "Accept": "application/json",
            "User-Agent": Config.USER_AGENT,
            "x-api-key": self.api_key,
        }
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method == "POST":
            data = b""

        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8", errors="replace").strip()
                if not raw:
                    return None
                if raw[0] in "{[\"":
                    return json.loads(raw)
                return raw
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Library API {method} {path} failed ({exc.code}): {detail or exc.reason}") from exc

    @staticmethod
    def _compact(data: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in data.items() if value not in (None, "", [])}

    @staticmethod
    def _volume_label(volume: dict[str, Any]) -> str:
        num = volume.get("minNumber")
        if num == -100000:
            return "standalone"
        if num == 100000:
            return "special"
        return str(volume.get("name") or num)

    def libraries(self) -> list[dict[str, Any]]:
        rows = self._request("GET", "/api/Library/libraries") or []
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "type": self.LIBRARY_TYPES.get(row.get("type"), str(row.get("type"))),
                "folders": row.get("folders") or [],
            }
            for row in rows
        ]

    def search(self, query: str) -> list[dict[str, Any]]:
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Search query is empty")
        data = self._request(
            "GET",
            "/api/Search/search",
            params={"queryString": cleaned, "includeChapterAndFiles": "false"},
        )
        results: list[dict[str, Any]] = []
        for row in (data or {}).get("series") or []:
            results.append(
                self._compact(
                    {
                        "series_id": row["seriesId"],
                        "name": row["name"],
                        "localized_name": row.get("localizedName"),
                        "format": self.FORMATS.get(row.get("format"), str(row.get("format"))),
                        "library_id": row["libraryId"],
                        "library_name": row.get("libraryName"),
                        "release_year": row.get("releaseYear") or None,
                        "volume_count": row.get("volumeCount") or None,
                        "chapter_count": row.get("chapterCount") or None,
                    }
                )
            )
        return results

    def series(self, series_id: int) -> dict[str, Any]:
        info = self._request("GET", f"/api/Series/{series_id}")
        meta = self._request("GET", "/api/Series/metadata", params={"seriesId": series_id}) or {}
        volumes_raw = self._request("GET", "/api/Series/volumes", params={"seriesId": series_id}) or []

        def names(field: str, key: str = "name") -> list[str]:
            return [entry[key] for entry in meta.get(field) or [] if entry.get(key)]

        volumes: list[dict[str, Any]] = []
        for vol in volumes_raw:
            chapters: list[dict[str, Any]] = []
            for ch in vol.get("chapters") or []:
                files = [f["filePath"] for f in ch.get("files") or [] if f.get("filePath")]
                num = str(ch.get("number") or "")
                title = ch.get("titleName") or (
                    "" if str(ch.get("title") or "") == "-100000" else ch.get("title")
                )
                chapters.append(
                    self._compact(
                        {
                            "number": None if num == "-100000" else num,
                            "title": title,
                            "is_special": True if ch.get("isSpecial") else None,
                            "pages": ch.get("pages") or None,
                            "files": files,
                        }
                    )
                )
            volumes.append(
                {
                    "volume": self._volume_label(vol),
                    "pages": vol.get("pages") or 0,
                    "chapters": chapters,
                }
            )

        return self._compact(
            {
                "id": info["id"],
                "name": info["name"],
                "localized_name": info.get("localizedName"),
                "library_id": info["libraryId"],
                "library_name": info.get("libraryName"),
                "format": self.FORMATS.get(info.get("format"), str(info.get("format"))),
                "folder_path": info.get("folderPath"),
                "pages": info.get("pages") or 0,
                "has_cover": bool(info.get("hasCoverImage")),
                "cover_locked": bool(info.get("coverImageLocked")),
                "metadata": self._compact(
                    {
                        "summary": meta.get("summary"),
                        "release_year": meta.get("releaseYear") or None,
                        "language": meta.get("language"),
                        "writers": names("writers"),
                        "pencillers": names("pencillers"),
                        "cover_artists": names("coverArtists"),
                        "publishers": names("publishers"),
                        "translators": names("translators"),
                        "genres": names("genres", "title"),
                        "tags": names("tags", "title"),
                        "web_links": meta.get("webLinks"),
                    }
                ),
                "volumes": volumes,
            }
        )

    def scan(
        self,
        *,
        library_id: int | None = None,
        folder: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        if library_id is not None and folder:
            raise ValueError("Provide either --library-id or --folder, not both")

        if library_id is not None:
            self._request(
                "POST",
                "/api/Library/scan",
                params={"libraryId": library_id, "force": str(force).lower()},
            )
            return {"scope": "library", "library_id": library_id, "force": force}

        if folder:
            self._request(
                "POST",
                "/api/Library/scan-folder",
                body={"folderPath": folder, "apiKey": self.api_key},
            )
            return {"scope": "folder", "folder": folder}

        self._request(
            "POST",
            "/api/Library/scan-all",
            params={"force": str(force).lower()},
        )
        return {"scope": "all", "force": force}

    def apply_metadata(
        self,
        series_id: int,
        *,
        meta: dict[str, Any] | None = None,
        cover_path: str | None = None,
    ) -> dict[str, Any]:
        if not meta and not cover_path:
            raise ValueError("Provide metadata (--meta-source/--meta-id or --meta-file) or --cover")

        metadata_updated = False
        if meta:
            current = self._request("GET", "/api/Series/metadata", params={"seriesId": series_id})

            if summary := meta.get("summary"):
                current["summary"] = summary
                current["summaryLocked"] = True

            year_raw = meta.get("year") or str(meta.get("published_date") or "")[:4]
            if str(year_raw).isdigit():
                current["releaseYear"] = int(year_raw)
                current["releaseYearLocked"] = True

            if language := meta.get("language"):
                current["language"] = language
                current["languageLocked"] = True

            if authors := meta.get("authors"):
                current["writers"] = [{"id": 0, "name": name, "role": 3} for name in authors]
                current["writerLocked"] = True

            if illustrators := meta.get("illustrators"):
                current["pencillers"] = [{"id": 0, "name": name, "role": 4} for name in illustrators]
                current["pencillerLocked"] = True
                current["coverArtists"] = [{"id": 0, "name": name, "role": 8} for name in illustrators]
                current["coverArtistLocked"] = True

            if translators := meta.get("translators"):
                current["translators"] = [{"id": 0, "name": name, "role": 12} for name in translators]
                current["translatorLocked"] = True

            if publisher := meta.get("publisher"):
                current["publishers"] = [{"id": 0, "name": publisher, "role": 10}]
                current["publisherLocked"] = True

            if genres := meta.get("genres"):
                current["genres"] = [{"id": 0, "title": title} for title in genres]
                current["genresLocked"] = True

            if tags := meta.get("tags"):
                current["tags"] = [{"id": 0, "title": title} for title in tags]
                current["tagsLocked"] = True

            if url := meta.get("url"):
                existing_links = [
                    link.strip()
                    for link in str(current.get("webLinks") or "").split(",")
                    if link.strip()
                ]
                if url not in existing_links:
                    existing_links.append(url)
                current["webLinks"] = ",".join(existing_links)

            self._request("POST", "/api/Series/metadata", body={"seriesMetadata": current})
            metadata_updated = True

            original = (meta.get("original_title") or "").strip()
            if original and original != (meta.get("title") or "").strip():
                series_dto = self._request("GET", f"/api/Series/{series_id}")
                series_dto["localizedName"] = original
                series_dto["localizedNameLocked"] = True
                self._request("POST", "/api/Series/update", body=series_dto)

        cover_bytes: bytes | None = None
        if cover_path:
            cover_bytes = pathlib.Path(cover_path).expanduser().read_bytes()
        elif meta and meta.get("cover_url"):
            cover_bytes = MetadataClient.fetch_cover(meta["cover_url"])

        cover_updated = False
        if cover_bytes:
            self._request(
                "POST",
                "/api/Upload/series",
                body={
                    "id": series_id,
                    "url": base64.b64encode(cover_bytes).decode("ascii"),
                    "lockCover": True,
                },
            )
            cover_updated = True

        return {
            "series_id": series_id,
            "metadata_updated": metadata_updated,
            "cover_updated": cover_updated,
        }

    def refresh(self, library_id: int, series_id: int, *, force: bool = False) -> dict[str, Any]:
        self._request(
            "POST",
            "/api/Series/refresh-metadata",
            body={
                "libraryId": library_id,
                "seriesId": series_id,
                "forceUpdate": force,
                "forceColorscape": force,
            },
        )
        return {"library_id": library_id, "series_id": series_id, "force": force}


def main() -> tuple[str, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Query and manage the e-book library server")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("libraries")

    search = commands.add_parser("search")
    search.add_argument("--query", required=True)

    series = commands.add_parser("series")
    series.add_argument("--id", type=int, required=True)

    scan = commands.add_parser("scan")
    scan.add_argument("--library-id", type=int)
    scan.add_argument("--folder")
    scan.add_argument("--force", action="store_true")

    apply_meta = commands.add_parser("apply-metadata")
    apply_meta.add_argument("--series-id", type=int, required=True)
    apply_meta.add_argument("--meta-source", choices=["bangumi", "google"])
    apply_meta.add_argument("--meta-id")
    apply_meta.add_argument("--meta-file")
    apply_meta.add_argument("--cover")

    refresh = commands.add_parser("refresh")
    refresh.add_argument("--library-id", type=int, required=True)
    refresh.add_argument("--series-id", type=int, required=True)
    refresh.add_argument("--force", action="store_true")

    args = parser.parse_args()
    client = LibraryClient()

    if args.command == "libraries":
        return "Libraries listed", {"libraries": client.libraries()}
    if args.command == "search":
        return "Search complete", {"series": client.search(args.query)}
    if args.command == "series":
        return "Series loaded", {"series": client.series(args.id)}
    if args.command == "scan":
        return "Scan queued", client.scan(
            library_id=args.library_id, folder=args.folder, force=args.force
        )
    if args.command == "apply-metadata":
        meta: dict[str, Any] | None = None
        if args.meta_file:
            meta = json.loads(pathlib.Path(args.meta_file).expanduser().read_text(encoding="utf-8"))
        elif args.meta_source and args.meta_id:
            meta = MetadataClient().lookup(args.meta_source, args.meta_id)
        elif args.meta_source or args.meta_id:
            raise ValueError("--meta-source and --meta-id must be provided together")
        return "Metadata applied", client.apply_metadata(
            args.series_id, meta=meta, cover_path=args.cover
        )
    return "Refresh queued", client.refresh(args.library_id, args.series_id, force=args.force)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
