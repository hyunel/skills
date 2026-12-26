#!/usr/bin/env python3
import argparse
import os
import pathlib
import stat
import uuid
from collections.abc import Callable
from typing import Any
from xml.dom import minidom

from common.cli import run_cli
from common.config import Config
from common.media_api import TmdbClient
from common.media_state import MediaState, TvManifest


class NfoBuilder:
    def __init__(self, root_tag: str, language: str = "") -> None:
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

        for key, attr_value in (attributes or {}).items():
            node.setAttribute(key, str(attr_value))

        if value is not None and value != "":
            node.appendChild(self.doc.createTextNode(str(value)))

        target.appendChild(node)
        return node

    def _cdata(self, tag: str, value: Any) -> None:
        node = self.doc.createElement(tag)
        text = str(value or "")
        node.appendChild(
            self.doc.createTextNode(text)
            if "]]>" in text
            else self.doc.createCDATASection(text)
        )
        self.root.appendChild(node)

    @staticmethod
    def _credits(metadata: dict[str, Any], kind: str) -> list[dict[str, Any]]:
        people: list[dict[str, Any]] = list(
            metadata.get("guest_stars" if kind == "cast" else "crew") or []
        )
        for key in ("credits", "aggregate_credits"):
            if container := metadata.get(key):
                people.extend(container.get(kind) or [])

        result: list[dict[str, Any]] = []
        seen: set[Any] = set()
        for person in people:
            key = person.get("id") or person.get("name")
            if key and key not in seen:
                seen.add(key)
                result.append(person)
        return result

    @staticmethod
    def _actor_role(actor: dict[str, Any]) -> str | None:
        if actor.get("character"):
            return str(actor["character"])

        roles: list[str] = []
        for entry in actor.get("roles") or []:
            for credit in entry if isinstance(entry, list) else (entry,):
                character = credit.get("character")
                if character and str(character) not in roles:
                    roles.append(str(character))
        return " / ".join(roles) or None

    def _add_people(self, metadata: dict[str, Any], include_actor_role: bool = True) -> None:
        for person in self._credits(metadata, "crew"):
            is_director = person.get("job") == "Director" or any(
                job.get("job") == "Director" for job in person.get("jobs") or []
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
                self._text("role", self._actor_role(actor), actor_node)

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
                "uniqueid", tmdb_id, attributes={"type": "tmdb", "default": "true"}
            )

        if tvdb_id := external_ids.get("tvdb_id"):
            self._text("tvdbid", tvdb_id)
            self._text("uniqueid", tvdb_id, attributes={"type": "tvdb"})

        if imdb_id := external_ids.get("imdb_id"):
            self._text("imdbid", imdb_id)
            self._text("uniqueid", imdb_id, attributes={"type": "imdb", "default": "true"})
            if tmdb_uniqueid is not None:
                tmdb_uniqueid.setAttribute("default", "false")

    @staticmethod
    def _pick_rating(
        items: list[dict[str, Any]],
        preferred_regions: list[str],
        extract: Callable[[dict[str, Any]], str | None],
    ) -> str | None:
        for region in preferred_regions:
            for item in items:
                if item.get("iso_3166_1") == region:
                    if rating := extract(item):
                        return rating
        for item in items:
            if rating := extract(item):
                return rating
        return None

    def _content_rating(self, metadata: dict[str, Any]) -> str | None:
        parts = str(self.language or "").replace("_", "-").split("-", 1)
        language_region = parts[1].upper() if len(parts) == 2 else None
        preferred_regions = [region for region in (language_region, "US") if region]

        tv_ratings = (metadata.get("content_ratings") or {}).get("results") or []
        rating = self._pick_rating(
            tv_ratings,
            preferred_regions,
            lambda item: str(item["rating"]) if item.get("rating") else None,
        )
        if rating:
            return rating

        movie_ratings = (metadata.get("release_dates") or {}).get("results") or []
        return self._pick_rating(
            movie_ratings,
            preferred_regions,
            lambda item: next(
                (
                    str(release["certification"])
                    for release in item.get("release_dates") or []
                    if release.get("certification")
                ),
                None,
            ),
        )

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
            if name := company.get("name"):
                self._text("studio", name)

        for country in metadata.get("production_countries") or []:
            if name := country.get("name"):
                self._text("country", name)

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
                "uniqueid", episode_id, attributes={"type": "tmdb", "default": "true"}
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
    @staticmethod
    def project_view(kind: str, row: dict[str, Any]) -> dict[str, Any]:
        release_date = row.get("first_air_date" if kind == "tv" else "release_date")
        view: dict[str, Any] = {
            "kind": kind,
            "id": row.get("id"),
            "title": row.get("name" if kind == "tv" else "title"),
            "original_title": row.get("original_name" if kind == "tv" else "original_title"),
            "genre_ids": row.get("genre_ids", []),
        }
        if release_date:
            view["release_date"] = release_date
            view["year"] = str(release_date)[:4]
        if lang := row.get("original_language"):
            view["original_language"] = lang
        if overview := row.get("overview"):
            view["overview"] = overview
        return view

    def search(
        self,
        kind: str | None,
        query: str,
        language: str,
        year: int | None = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for search_kind in [kind] if kind else ["tv", "movie"]:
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
            genre["id"] for genre in row.get("genres", []) if genre.get("id") is not None
        ]
        return self.project_view(kind, row)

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
    def link_media(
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
        destination_exists = dest.exists() or dest.is_symlink()

        if destination_exists:
            if cls._is_same_link(source, dest, method, symlink_target):
                return False
            if not overwrite:
                raise FileExistsError(dest)

        def create_link(target: pathlib.Path) -> None:
            if method == "hardlink":
                os.link(source, target)
            else:
                os.symlink(symlink_target or "", target)

        if not destination_exists:
            create_link(dest)
            return True

        temporary = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
        try:
            create_link(temporary)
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
            if not (path.exists() or path.is_symlink()):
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
    def _validate_title_and_year(title: Any, year: str) -> tuple[str, str]:
        if not isinstance(title, str) or not title:
            raise ValueError("TMDB metadata is missing title")
        if "/" in title or "\x00" in title or title in {".", ".."}:
            raise ValueError(f"TMDB title contains illegal path characters: {title!r}")
        if not year:
            raise ValueError("TMDB metadata is missing release year")
        return title, year

    @staticmethod
    def _artwork_paths(
        directory: pathlib.Path, metadata: dict[str, Any]
    ) -> list[tuple[pathlib.Path, str]]:
        return [
            (directory / filename, TmdbClient.image_url(image_path))
            for filename, field in (("poster.jpg", "poster_path"), ("fanart.jpg", "backdrop_path"))
            if (image_path := metadata.get(field))
        ]

    @staticmethod
    def _resolve_tv_items(args: argparse.Namespace) -> list[dict[str, Any]]:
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
        return items

    @staticmethod
    def _fetch_tv_metadata(
        tmdb_id: int,
        items: list[dict[str, Any]],
        language: str,
    ) -> tuple[dict[str, Any], dict[int, dict[str, Any]], dict[int, dict[Any, dict[str, Any]]]]:
        series = TmdbClient.get(
            f"tv/{tmdb_id}",
            {
                "language": language,
                "append_to_response": "aggregate_credits,external_ids,content_ratings",
            },
        )
        seasons = {
            number: TmdbClient.get(f"tv/{tmdb_id}/season/{number}", {"language": language})
            for number in sorted({item["season"] for item in items})
        }
        episode_indexes = {
            number: {
                row.get("episode_number"): row for row in season.get("episodes", [])
            }
            for number, season in seasons.items()
        }

        for item in items:
            if item["episode"] not in episode_indexes[item["season"]]:
                raise LookupError(
                    f"Episode S{item['season']:02d}E{item['episode']:02d} is not in TMDB metadata"
                )
        return series, seasons, episode_indexes

    def ingest(self, args: argparse.Namespace) -> dict[str, Any]:
        if args.tmdb_id < 1:
            raise ValueError("tmdb-id must be positive")
        if args.kind == "tv":
            return self._ingest_tv(args)
        if args.season is not None or args.episode is not None or args.manifest:
            raise ValueError("Movie ingest does not accept manifest, season, or episode")
        return self._ingest_movie(args)

    def _ingest_tv(self, args: argparse.Namespace) -> dict[str, Any]:
        items = self._resolve_tv_items(args)
        media_root = pathlib.Path(
            Config.category_dir("NAS_MEDIA_LIBRARY_ROOT", args.category)
        )
        series, seasons, episode_indexes = self._fetch_tv_metadata(
            args.tmdb_id, items, args.language
        )

        title, year = self._validate_title_and_year(
            series.get("name"), str(series.get("first_air_date") or "")[:4]
        )
        show_dir = media_root / f"{title} ({year})"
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

            season_dir = show_dir / f"Season {season_number}"
            dest = season_dir / f"{title} - S{season_number:02d}E{episode_number:02d}{source.suffix}"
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
            return {"title": title, "year": year, **results[0]}
        return {"title": title, "year": year, "items": results}

    def _ingest_movie(self, args: argparse.Namespace) -> dict[str, Any]:
        if not args.source:
            raise ValueError("Movie ingest requires source")

        media_root = pathlib.Path(
            Config.category_dir("NAS_MEDIA_LIBRARY_ROOT", args.category)
        )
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
        title, year = self._validate_title_and_year(
            movie.get("title"), str(movie.get("release_date") or "")[:4]
        )
        dest = media_root / f"{title} ({year})" / f"{title} ({year}){source.suffix}"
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
            "title": title,
            "year": year,
            "destination": str(dest),
            "created": created,
        }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Search metadata and ingest media")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search")
    search.add_argument("--kind", choices=["tv", "movie"])
    search.add_argument("--query", required=True)
    search.add_argument("--language", default="zh-CN")
    search.add_argument("--year", type=int)

    lookup = commands.add_parser("lookup")
    lookup.add_argument("--kind", choices=["tv", "movie"], required=True)
    lookup.add_argument("--tmdb-id", required=True, type=int)
    lookup.add_argument("--language", default="zh-CN")

    ingest = commands.add_parser("ingest")
    ingest.add_argument("--kind", choices=["tv", "movie"], required=True)
    ingest.add_argument("--source")
    ingest.add_argument("--manifest")
    ingest.add_argument("--category", required=True, type=Config.media_category)
    ingest.add_argument("--tmdb-id", required=True, type=int)
    ingest.add_argument("--season", type=int)
    ingest.add_argument("--episode", type=int)
    ingest.add_argument("--link-method", required=True, choices=["hardlink", "symlink"])
    ingest.add_argument("--symlink-target")
    ingest.add_argument("--language", default="zh-CN")
    ingest.add_argument("--overwrite", action="store_true")

    return parser


def _dispatch() -> tuple[str, dict[str, Any]]:
    args = _build_parser().parse_args()
    ingestor = MediaIngestor()

    if args.command == "search":
        return (
            "Search complete",
            {"results": ingestor.search(args.kind, args.query, args.language, args.year)},
        )
    if args.command == "lookup":
        return (
            "Lookup complete",
            {"project": ingestor.lookup(args.kind, args.tmdb_id, args.language)},
        )
    return "Ingest complete", ingestor.ingest(args)


if __name__ == "__main__":
    raise SystemExit(run_cli(_dispatch))
