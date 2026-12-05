#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import stat
import sys
import uuid
from typing import Any
from xml.dom import minidom

from common.config import Config
from common.media_api import TmdbClient
from common.media_state import MediaState, TvManifest


class NfoBuilder:
    def __init__(self, root_tag: str, language: str = ""):
        self.language = language
        self.doc = minidom.Document()
        self.root = self.doc.createElement(root_tag)
        self.doc.appendChild(self.root)

    def _text(
        self,
        tag: str,
        value: Any,
        parent: minidom.Element | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> minidom.Element:
        target = parent or self.root
        node = self.doc.createElement(tag)

        for key, attribute_value in (attributes or {}).items():
            node.setAttribute(key, str(attribute_value))

        if value is not None and value != "":
            node.appendChild(self.doc.createTextNode(str(value)))

        target.appendChild(node)
        return node

    def _cdata(self, tag: str, value: Any) -> None:
        node = self.doc.createElement(tag)
        text = str(value or "")

        if "]]>" in text:
            node.appendChild(self.doc.createTextNode(text))
        else:
            node.appendChild(self.doc.createCDATASection(text))

        self.root.appendChild(node)

    @staticmethod
    def _credits(metadata: dict[str, Any], kind: str) -> list[dict[str, Any]]:
        people: list[Any] = []
        if kind == "cast":
            people.extend(metadata.get("guest_stars") or [])
        else:
            people.extend(metadata.get("crew") or [])

        for key in ("credits", "aggregate_credits"):
            container = metadata.get(key)
            if isinstance(container, dict):
                people.extend(container.get(kind) or [])

        result: list[dict[str, Any]] = []
        seen: set[Any] = set()

        for person in people:
            if not isinstance(person, dict):
                continue
            key = person.get("id") or person.get("name")
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(person)

        return result

    def _add_people(self, metadata: dict[str, Any], include_actor_role: bool = True) -> None:
        for person in self._credits(metadata, "crew"):
            jobs = person.get("jobs") or []
            is_director = person.get("job") == "Director" or any(
                isinstance(job, dict) and job.get("job") == "Director" for job in jobs
            )
            if is_director:
                self._text(
                    "director",
                    person.get("name") or "",
                    attributes={"tmdbid": person.get("id") or ""},
                )

        for actor in self._credits(metadata, "cast"):
            actor_node = self._text("actor", "")
            self._text("name", actor.get("name") or "", actor_node)
            self._text("type", "Actor", actor_node)

            if include_actor_role:
                role = actor.get("character")
                if not role:
                    roles: list[str] = []
                    for item in actor.get("roles") or []:
                        for credit in item if isinstance(item, list) else (item,):
                            if not isinstance(credit, dict):
                                continue
                            character = credit.get("character")
                            if character and character not in roles:
                                roles.append(str(character))
                    role = " / ".join(roles)
                self._text("role", role, actor_node)

            actor_id = actor.get("id")
            self._text("tmdbid", actor_id if actor_id is not None else "", actor_node)

            if profile_path := actor.get("profile_path"):
                self._text("thumb", TmdbClient.image_url(profile_path), actor_node)
                if actor_id is not None:
                    self._text(
                        "profile",
                        f"https://www.themoviedb.org/person/{actor_id}",
                        actor_node,
                    )

    def _add_ids(self, metadata: dict[str, Any]) -> None:
        external_ids = metadata.get("external_ids") or {}
        tmdb_id = metadata.get("id")
        tmdb_uniqueid = None

        if tmdb_id is not None:
            self._text("tmdbid", tmdb_id)
            tmdb_uniqueid = self._text(
                "uniqueid",
                tmdb_id,
                attributes={"type": "tmdb", "default": "true"},
            )

        tvdb_id = external_ids.get("tvdb_id")
        if tvdb_id:
            self._text("tvdbid", tvdb_id)
            self._text("uniqueid", tvdb_id, attributes={"type": "tvdb"})

        imdb_id = external_ids.get("imdb_id")
        if imdb_id:
            self._text("imdbid", imdb_id)
            self._text(
                "uniqueid",
                imdb_id,
                attributes={"type": "imdb", "default": "true"},
            )
            if tmdb_uniqueid is not None:
                tmdb_uniqueid.setAttribute("default", "false")

    def _content_rating(self, metadata: dict[str, Any]) -> str | None:
        parts = str(self.language or "").replace("_", "-").split("-", 1)
        language_region = parts[1].upper() if len(parts) == 2 else None
        preferred_regions = [region for region in (language_region, "US") if region]

        tv_ratings = (metadata.get("content_ratings") or {}).get("results") or []
        for region in preferred_regions:
            for item in tv_ratings:
                if item.get("iso_3166_1") == region and item.get("rating"):
                    return str(item["rating"])
        for item in tv_ratings:
            if item.get("rating"):
                return str(item["rating"])

        movie_ratings = (metadata.get("release_dates") or {}).get("results") or []
        for region in preferred_regions:
            for item in movie_ratings:
                if item.get("iso_3166_1") != region:
                    continue
                for release in item.get("release_dates") or []:
                    if release.get("certification"):
                        return str(release["certification"])
        for item in movie_ratings:
            for release in item.get("release_dates") or []:
                if release.get("certification"):
                    return str(release["certification"])

        return None

    def _add_common(self, metadata: dict[str, Any]) -> None:
        self._add_ids(metadata)
        self._cdata("plot", metadata.get("overview"))
        self._cdata("outline", metadata.get("overview"))
        self._add_people(metadata)

        for genre in metadata.get("genres") or []:
            self._text("genre", genre.get("name") if isinstance(genre, dict) else genre)

        self._text("rating", metadata.get("vote_average") or "0")
        if rating := self._content_rating(metadata):
            self._text("mpaa", rating)

        for company in metadata.get("production_companies") or []:
            if isinstance(company, dict) and company.get("name"):
                self._text("studio", company["name"])

        for country in metadata.get("production_countries") or []:
            if isinstance(country, dict) and country.get("name"):
                self._text("country", country["name"])

        runtime = metadata.get("runtime") or next(
            (value for value in metadata.get("episode_run_time") or [] if value),
            None,
        )
        if runtime:
            self._text("runtime", runtime)

    def _render(self) -> bytes:
        return self.doc.toprettyxml(indent=" ", encoding="utf-8")

    @classmethod
    def movie(cls, metadata: dict[str, Any], language: str) -> bytes:
        nfo = cls("movie", language)
        nfo._add_common(metadata)

        release_date = metadata.get("release_date") or ""
        nfo._text("title", metadata.get("title") or "")
        nfo._text("originaltitle", metadata.get("original_title") or "")
        nfo._text("premiered", release_date)
        nfo._text("year", release_date[:4])
        return nfo._render()

    @classmethod
    def tvshow(cls, metadata: dict[str, Any], language: str) -> bytes:
        nfo = cls("tvshow", language)
        nfo._add_common(metadata)

        first_air_date = metadata.get("first_air_date") or ""
        nfo._text("title", metadata.get("name") or "")
        nfo._text("originaltitle", metadata.get("original_name") or "")
        nfo._text("premiered", first_air_date)
        nfo._text("year", first_air_date[:4])
        nfo._text("season", "-1")
        nfo._text("episode", "-1")
        return nfo._render()

    @classmethod
    def season(cls, metadata: dict[str, Any]) -> bytes:
        nfo = cls("season")
        overview = metadata.get("overview") or ""
        season_number = metadata.get("season_number")
        air_date = metadata.get("air_date") or ""

        nfo._cdata("plot", overview)
        nfo._cdata("outline", overview)
        nfo._text("title", metadata.get("name") or f"季 {season_number}")
        nfo._text("premiered", air_date)
        nfo._text("releasedate", air_date)
        nfo._text("year", air_date[:4])
        nfo._text("seasonnumber", season_number)
        return nfo._render()

    @classmethod
    def episode(cls, metadata: dict[str, Any]) -> bytes:
        nfo = cls("episodedetails")
        episode_id = metadata.get("id")
        episode_number = metadata.get("episode_number")
        air_date = metadata.get("air_date") or ""

        if episode_id is not None:
            nfo._text(
                "uniqueid",
                episode_id,
                attributes={"type": "tmdb", "default": "true"},
            )
            nfo._text("tmdbid", episode_id)

        nfo._text("title", metadata.get("name") or f"第 {episode_number} 集")
        nfo._cdata("plot", metadata.get("overview"))
        nfo._cdata("outline", metadata.get("overview"))
        nfo._text("aired", air_date)
        nfo._text("year", air_date[:4])
        nfo._text("season", metadata.get("season_number"))
        nfo._text("episode", episode_number)
        nfo._text("rating", metadata.get("vote_average") or "0")
        nfo._add_people(metadata, include_actor_role=False)
        return nfo._render()


class MediaIngestor:
    TV_PATH_TEMPLATE = (
        "{title} ({year})/Season {season}/"
        "{title} - S{season:02d}E{episode:02d}{ext}"
    )
    MOVIE_PATH_TEMPLATE = "{title} ({year})/{title} ({year}){ext}"

    @staticmethod
    def project_view(kind: str, row: dict[str, Any]) -> dict[str, Any]:
        release_date = row.get("first_air_date" if kind == "tv" else "release_date")
        return {
            "kind": kind,
            "id": row.get("id"),
            "title": row.get("name" if kind == "tv" else "title"),
            "original_title": row.get("original_name" if kind == "tv" else "original_title"),
            "release_date": release_date,
            "year": str(release_date)[:4] if release_date else None,
            "original_language": row.get("original_language"),
            "genre_ids": row.get("genre_ids", []),
            "overview": row.get("overview"),
        }

    def search(
        self,
        kind: str | None,
        query: str,
        language: str,
        year: int | None = None,
    ) -> list[dict[str, Any]]:
        kinds = [kind] if kind else ["tv", "movie"]
        results: list[dict[str, Any]] = []

        for search_kind in kinds:
            params: dict[str, Any] = {
                "query": query,
                "language": language,
                "include_adult": "false",
            }
            if year:
                params["first_air_date_year" if search_kind == "tv" else "year"] = year

            data = TmdbClient.get(f"search/{search_kind}", params)
            results.extend(
                self.project_view(search_kind, row) for row in data.get("results", [])
            )

        return results

    def lookup(self, kind: str, tmdb_id: int, language: str) -> dict[str, Any]:
        if tmdb_id < 1:
            raise ValueError("tmdb-id must be positive")

        row = TmdbClient.get(f"{kind}/{tmdb_id}", {"language": language})
        row["genre_ids"] = [
            genre.get("id")
            for genre in row.get("genres", [])
            if isinstance(genre, dict) and genre.get("id") is not None
        ]
        return self.project_view(kind, row)

    @staticmethod
    def link_media(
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
        destination_exists = dest.exists() or dest.is_symlink()

        if destination_exists:
            if method == "hardlink":
                try:
                    dest_lstat = os.lstat(dest)
                except FileNotFoundError:
                    dest_lstat = None
                if dest_lstat is not None and stat.S_ISREG(dest_lstat.st_mode):
                    source_stat = os.stat(source)
                    if (
                        source_stat.st_dev == dest_lstat.st_dev
                        and source_stat.st_ino == dest_lstat.st_ino
                    ):
                        return False
            else:
                if dest.is_symlink() and os.readlink(dest) == symlink_target:
                    return False

            if not overwrite:
                raise FileExistsError(dest)

        if not destination_exists:
            if method == "hardlink":
                os.link(source, dest)
            else:
                os.symlink(symlink_target, dest)
            return True

        temporary = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
        try:
            if method == "hardlink":
                os.link(source, temporary)
            else:
                os.symlink(symlink_target, temporary)
            os.replace(temporary, dest)
            return True
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def _apply_bundle(
        self,
        source: pathlib.Path,
        dest: pathlib.Path,
        method: str,
        symlink_target: str | None,
        files: list[tuple[pathlib.Path, bytes]],
        images: list[tuple[pathlib.Path, str]],
        overwrite_destination: bool = False,
        image_cache: dict[str, bytes] | None = None,
    ) -> list[str]:
        created: list[str] = []
        if self.link_media(source, dest, method, symlink_target, overwrite_destination):
            created.append(str(dest))

        for path, data in files:
            if path.exists() or path.is_symlink():
                continue
            MediaState.atomic_write(path, data)
            created.append(str(path))

        cache = image_cache if image_cache is not None else {}
        for path, url in images:
            if path.exists() or path.is_symlink():
                continue
            data = cache.get(url)
            if data is None:
                data = TmdbClient.fetch_image(url)
                cache[url] = data
            MediaState.atomic_write(path, data)
            created.append(str(path))

        return created

    @staticmethod
    def _render_destination(
        media_root: pathlib.Path,
        template: str,
        values: dict[str, Any],
        min_depth: int,
    ) -> pathlib.Path:
        for field in ("title", "original_title"):
            if f"{{{field}}}" not in template:
                continue
            value = values.get(field)
            if not isinstance(value, str) or not value:
                raise ValueError(f"TMDB metadata is missing {field}")
            if "/" in value or "\x00" in value or value in {".", ".."}:
                raise ValueError(
                    f"TMDB {field} contains illegal path characters: {value!r}"
                )

        if "{year}" in template and not values.get("year"):
            raise ValueError("TMDB metadata is missing release year required by path template")

        relative = pathlib.PurePosixPath(template.format(**values))
        if relative.is_absolute() or ".." in relative.parts or len(relative.parts) < min_depth:
            raise ValueError(
                f"Destination path template resolves outside category root: {relative}"
            )
        return media_root.joinpath(*relative.parts)

    @staticmethod
    def _artwork_paths(
        directory: pathlib.Path, metadata: dict[str, Any]
    ) -> list[tuple[pathlib.Path, str]]:
        images: list[tuple[pathlib.Path, str]] = []
        for filename, field in (("poster.jpg", "poster_path"), ("fanart.jpg", "backdrop_path")):
            image_path = metadata.get(field)
            if image_path:
                images.append((directory / filename, TmdbClient.image_url(image_path)))
        return images

    def ingest(self, args: argparse.Namespace) -> dict[str, Any]:
        if args.tmdb_id < 1:
            raise ValueError("tmdb-id must be positive")
        if args.kind == "tv":
            return self._ingest_tv(args)
        if args.season is not None or args.episode is not None or args.manifest:
            raise ValueError("Movie ingest does not accept manifest, season, or episode")
        return self._ingest_movie(args)

    def _ingest_tv(self, args: argparse.Namespace) -> dict[str, Any]:
        if args.source and args.manifest:
            raise ValueError("TV ingest accepts source or manifest, not both")

        if args.manifest:
            if args.season is not None or args.episode is not None:
                raise ValueError("Manifest items already define season and episode")
            raw_items = TvManifest.load(args.manifest)
        else:
            if not args.source or args.season is None or args.episode is None:
                raise ValueError("TV ingest requires source, season, and episode")
            if args.season < 0 or args.episode < 1:
                raise ValueError("season must be >= 0 and episode must be >= 1")
            raw_items = [{"source": args.source, "season": args.season, "episode": args.episode}]

        media_root = pathlib.Path(Config.category_dir(Config.MEDIA_LIBRARY_ROOT, args.category))
        if args.link_method == "symlink":
            if len(raw_items) > 1 and args.symlink_target:
                raise ValueError("Multi-file manifests require a symlink_target for each item")
            if any(not (item.get("symlink_target") or args.symlink_target) for item in raw_items):
                raise ValueError("Symbolic links require a target path for each item")

        items: list[dict[str, Any]] = []
        for item in raw_items:
            source_path = pathlib.Path(item["source"]).expanduser().resolve()
            if not source_path.is_file():
                raise FileNotFoundError(source_path)
            items.append({**item, "source_path": source_path})

        series = TmdbClient.get(
            f"tv/{args.tmdb_id}",
            {
                "language": args.language,
                "append_to_response": "aggregate_credits,external_ids,content_ratings",
            },
        )
        seasons = {
            season_number: TmdbClient.get(
                f"tv/{args.tmdb_id}/season/{season_number}",
                {"language": args.language},
            )
            for season_number in sorted({item["season"] for item in items})
        }
        episode_indexes = {
            season_number: {
                row.get("episode_number"): row
                for row in season.get("episodes", [])
                if isinstance(row, dict)
            }
            for season_number, season in seasons.items()
        }

        for item in items:
            if item["episode"] not in episode_indexes[item["season"]]:
                raise LookupError(
                    f"Episode S{item['season']:02d}E{item['episode']:02d} is not in TMDB metadata"
                )

        title = series.get("name")
        original_title = series.get("original_name")
        year = str(series.get("first_air_date") or "")[:4]
        show_nfo = NfoBuilder.tvshow(series, args.language)
        season_nfos = {number: NfoBuilder.season(data) for number, data in seasons.items()}
        image_cache: dict[str, bytes] = {}
        results: list[dict[str, Any]] = []

        for item in items:
            source = item["source_path"]
            season_number = item["season"]
            episode_number = item["episode"]
            season = seasons[season_number]
            episode = episode_indexes[season_number][episode_number]

            dest = self._render_destination(
                media_root,
                args.tv_path_template,
                {
                    "title": title,
                    "original_title": original_title,
                    "year": year,
                    "season": season_number,
                    "episode": episode_number,
                    "ext": source.suffix,
                },
                min_depth=3,
            )
            season_dir = dest.parent
            show_dir = season_dir.parent
            nfo_path = (
                dest.with_suffix(".nfo")
                if source.suffix
                else dest.with_name(dest.name + ".nfo")
            )

            files = [
                (show_dir / "tvshow.nfo", show_nfo),
                (season_dir / "season.nfo", season_nfos[season_number]),
                (nfo_path, NfoBuilder.episode(episode)),
            ]
            images = self._artwork_paths(show_dir, series)
            if season.get("poster_path"):
                images.append(
                    (
                        show_dir / f"season{season_number:02d}-poster.jpg",
                        TmdbClient.image_url(season["poster_path"]),
                    )
                )

            created = self._apply_bundle(
                source,
                dest,
                args.link_method,
                item.get("symlink_target") or args.symlink_target,
                files,
                images,
                overwrite_destination=args.overwrite,
                image_cache=image_cache,
            )
            results.append(
                {
                    "season": season_number,
                    "episode": episode_number,
                    "destination": str(dest),
                    "created": created,
                }
            )

        if len(results) == 1:
            return {
                **results[0],
                "title": title,
                "original_title": original_title,
                "year": year,
            }

        return {
            "count": len(results),
            "items": results,
            "title": title,
            "original_title": original_title,
            "year": year,
        }

    def _ingest_movie(self, args: argparse.Namespace) -> dict[str, Any]:
        if not args.source:
            raise ValueError("Movie ingest requires source")

        media_root = pathlib.Path(Config.category_dir(Config.MEDIA_LIBRARY_ROOT, args.category))
        source = pathlib.Path(args.source).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(source)

        movie = TmdbClient.get(
            f"movie/{args.tmdb_id}",
            {
                "language": args.language,
                "append_to_response": "credits,external_ids,release_dates",
            },
        )
        title = movie.get("title")
        original_title = movie.get("original_title")
        year = str(movie.get("release_date") or "")[:4]

        dest = self._render_destination(
            media_root,
            args.movie_path_template,
            {
                "title": title,
                "original_title": original_title,
                "year": year,
                "ext": source.suffix,
            },
            min_depth=2,
        )
        nfo_path = (
            dest.with_suffix(".nfo")
            if source.suffix
            else dest.with_name(dest.name + ".nfo")
        )

        created = self._apply_bundle(
            source,
            dest,
            args.link_method,
            args.symlink_target,
            [(nfo_path, NfoBuilder.movie(movie, args.language))],
            self._artwork_paths(dest.parent, movie),
            overwrite_destination=args.overwrite,
        )
        return {
            "destination": str(dest),
            "created": created,
            "title": title,
            "original_title": original_title,
            "year": year,
        }


def main() -> int:
    ap = argparse.ArgumentParser(description="Search metadata and ingest media")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search")
    p.add_argument("--kind", choices=["tv", "movie"])
    p.add_argument("--query", required=True)
    p.add_argument("--language", default="zh-CN")
    p.add_argument("--year", type=int)

    p = sub.add_parser("lookup")
    p.add_argument("--kind", choices=["tv", "movie"], required=True)
    p.add_argument("--tmdb-id", required=True, type=int)
    p.add_argument("--language", default="zh-CN")

    p = sub.add_parser("ingest")
    p.add_argument("--kind", choices=["tv", "movie"], required=True)
    p.add_argument("--source")
    p.add_argument("--manifest", help="JSON array of TV source, season, and episode items")
    p.add_argument("--category", required=True, type=Config.media_category)
    p.add_argument("--tmdb-id", required=True, type=int)
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.add_argument("--link-method", required=True, choices=["hardlink", "symlink"])
    p.add_argument("--symlink-target")
    p.add_argument(
        "--tv-path-template",
        default=MediaIngestor.TV_PATH_TEMPLATE,
        help="Relative TV destination path template, including the media filename",
    )
    p.add_argument(
        "--movie-path-template",
        default=MediaIngestor.MOVIE_PATH_TEMPLATE,
        help="Relative movie destination path template, including the media filename",
    )
    p.add_argument("--language", default="zh-CN")
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing transferred media file or link",
    )

    args = ap.parse_args()
    ingestor = MediaIngestor()

    if args.command == "search":
        code = "SEARCH_OK"
        message = "Search complete"
        result = {"results": ingestor.search(args.kind, args.query, args.language, args.year)}
    elif args.command == "lookup":
        code = "LOOKUP_OK"
        message = "Lookup complete"
        result = {"project": ingestor.lookup(args.kind, args.tmdb_id, args.language)}
    else:
        code = "INGEST_OK"
        message = "Ingest complete"
        result = ingestor.ingest(args)

    print(
        json.dumps(
            {"ok": True, "code": code, "message": message, **result},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "ERROR",
                    "message": str(exc),
                    "error_type": type(exc).__name__,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(1)
