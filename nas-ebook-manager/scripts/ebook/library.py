import base64
import os
import pathlib
from typing import Any

from ebook.http import HttpClient
from ebook.models import BookMetadata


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
    VOLUME_SENTINELS = {-100000: "standalone", 100000: "special"}

    def __init__(self, base_url: str | None = None, api_key: str | None = None) -> None:
        url = base_url or os.environ.get("NAS_EBOOK_SERVER_URL")
        if not url:
            raise RuntimeError("Missing environment variable NAS_EBOOK_SERVER_URL")
        key = api_key or os.environ.get("NAS_EBOOK_SERVER_API_KEY")
        if not key:
            raise RuntimeError("Missing environment variable NAS_EBOOK_SERVER_API_KEY")
        self.api_key = key
        self.http = HttpClient(url, headers={"x-api-key": key})

    def libraries(self) -> list[dict[str, Any]]:
        rows = self.http.get("/api/Library/libraries") or []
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
        data = self.http.get(
            "/api/Search/search",
            params={"queryString": cleaned, "includeChapterAndFiles": "false"},
        )
        results: list[dict[str, Any]] = []
        for row in (data or {}).get("series") or []:
            entry = {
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
            results.append({k: v for k, v in entry.items() if v not in (None, "", [])})
        return results

    def series(self, series_id: int) -> dict[str, Any]:
        info = self.http.get(f"/api/Series/{series_id}")
        meta = self.http.get("/api/Series/metadata", params={"seriesId": series_id}) or {}
        volumes_raw = self.http.get("/api/Series/volumes", params={"seriesId": series_id}) or []

        def names(field: str, key: str = "name") -> list[str]:
            return [entry[key] for entry in meta.get(field) or [] if entry.get(key)]

        volumes: list[dict[str, Any]] = []
        for vol in volumes_raw:
            chapters: list[dict[str, Any]] = []
            for ch in vol.get("chapters") or []:
                num = str(ch.get("number") or "")
                title = ch.get("titleName") or ("" if str(ch.get("title") or "") == "-100000" else ch.get("title"))
                chapter_row = {
                    "number": None if num == "-100000" else num,
                    "title": title,
                    "is_special": True if ch.get("isSpecial") else None,
                    "pages": ch.get("pages") or None,
                    "files": [f["filePath"] for f in ch.get("files") or [] if f.get("filePath")],
                }
                chapters.append({k: v for k, v in chapter_row.items() if v not in (None, "", [])})
            label = self.VOLUME_SENTINELS.get(vol.get("minNumber"), str(vol.get("name") or vol.get("minNumber")))
            volumes.append({"volume": label, "pages": vol.get("pages") or 0, "chapters": chapters})

        meta_summary = {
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
        payload = {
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
            "metadata": {k: v for k, v in meta_summary.items() if v not in (None, "", [])},
            "volumes": volumes,
        }
        return {k: v for k, v in payload.items() if v not in (None, "", [])}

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
            self.http.post("/api/Library/scan", params={"libraryId": library_id, "force": str(force).lower()})
            return {"scope": "library", "library_id": library_id, "force": force}

        if folder:
            self.http.post("/api/Library/scan-folder", body={"folderPath": folder, "apiKey": self.api_key})
            return {"scope": "folder", "folder": folder}

        self.http.post("/api/Library/scan-all", params={"force": str(force).lower()})
        return {"scope": "all", "force": force}

    def apply_metadata(
        self,
        series_id: int,
        *,
        meta: BookMetadata | None = None,
        cover_path: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        if not meta and not cover_path and not language:
            raise ValueError("Provide metadata (--meta-source/--meta-id or --meta-file), --language, or --cover")

        metadata_updated = False
        if meta or language:
            current = self.http.get("/api/Series/metadata", params={"seriesId": series_id})

            if meta:
                if meta.summary:
                    current["summary"] = meta.summary
                    current["summaryLocked"] = True

                year_raw = meta.year or (meta.published_date or "")[:4]
                if str(year_raw).isdigit():
                    current["releaseYear"] = int(year_raw)
                    current["releaseYearLocked"] = True

                if meta.authors:
                    current["writers"] = [{"id": 0, "name": name, "role": 3} for name in meta.authors]
                    current["writerLocked"] = True

                if meta.illustrators:
                    current["pencillers"] = [{"id": 0, "name": name, "role": 4} for name in meta.illustrators]
                    current["pencillerLocked"] = True
                    current["coverArtists"] = [{"id": 0, "name": name, "role": 8} for name in meta.illustrators]
                    current["coverArtistLocked"] = True

                if meta.translators:
                    current["translators"] = [{"id": 0, "name": name, "role": 12} for name in meta.translators]
                    current["translatorLocked"] = True

                if meta.publisher:
                    current["publishers"] = [{"id": 0, "name": meta.publisher, "role": 10}]
                    current["publisherLocked"] = True

                if meta.genres:
                    current["genres"] = [{"id": 0, "title": title} for title in meta.genres]
                    current["genresLocked"] = True

                if meta.tags:
                    current["tags"] = [{"id": 0, "title": title} for title in meta.tags]
                    current["tagsLocked"] = True

                if meta.url:
                    links = [link.strip() for link in str(current.get("webLinks") or "").split(",") if link.strip()]
                    if meta.url not in links:
                        links.append(meta.url)
                    current["webLinks"] = ",".join(links)

            existing_lang = (current.get("language") or "").strip()
            target_lang = BookMetadata.normalize_language(
                language or existing_lang or (meta.language if meta else None)
            )
            if target_lang and (language or target_lang != existing_lang):
                current["language"] = target_lang
                current["languageLocked"] = True

            self.http.post("/api/Series/metadata", body={"seriesMetadata": current})
            metadata_updated = True

            if meta and meta.original_title and meta.original_title != meta.title:
                series_dto = self.http.get(f"/api/Series/{series_id}")
                series_dto["localizedName"] = meta.original_title
                series_dto["localizedNameLocked"] = True
                self.http.post("/api/Series/update", body=series_dto)

        cover_bytes: bytes | None = None
        if cover_path:
            cover_bytes = pathlib.Path(cover_path).expanduser().read_bytes()
        elif meta and meta.cover_url:
            cover_bytes, _ = HttpClient(timeout=45).get_bytes(meta.cover_url)

        cover_updated = False
        if cover_bytes:
            self.http.post(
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
        self.http.post(
            "/api/Series/refresh-metadata",
            body={
                "libraryId": library_id,
                "seriesId": series_id,
                "forceUpdate": force,
                "forceColorscape": force,
            },
        )
        return {"library_id": library_id, "series_id": series_id, "force": force}
