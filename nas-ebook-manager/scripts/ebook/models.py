from dataclasses import asdict, dataclass, field
from typing import Any
from xml.dom import minidom


@dataclass
class BookMetadata:
    LANGUAGE_MAP = {
        "zh-cn": "zh-Hans-CN",
        "zh-sg": "zh-Hans-SG",
        "zh-tw": "zh-Hant-TW",
        "zh-hk": "zh-Hant-HK",
        "zh-mo": "zh-Hant-MO",
        "zh-hans": "zh-Hans",
        "zh-hant": "zh-Hant",
    }

    title: str
    source: str | None = None
    id: str | None = None
    url: str | None = None
    original_title: str | None = None
    kind: str | None = None
    authors: list[str] = field(default_factory=list)
    illustrators: list[str] = field(default_factory=list)
    translators: list[str] = field(default_factory=list)
    publisher: str | None = None
    published_date: str | None = None
    year: str | None = None
    language: str | None = None
    isbn: str | None = None
    genres: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    volumes: int | None = None
    summary: str | None = None
    cover_url: str | None = None

    @classmethod
    def normalize_language(cls, value: str | None) -> str | None:
        if not value:
            return None
        cleaned = value.strip().replace("_", "-")
        return cls.LANGUAGE_MAP.get(cleaned.lower(), cleaned) or None

    def __post_init__(self) -> None:
        self.language = self.normalize_language(self.language)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BookMetadata":
        fields = cls.__dataclass_fields__
        return cls(**{key: value for key, value in data.items() if key in fields})

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value not in (None, "", [])}

    def to_comic_info(
        self,
        *,
        category: str,
        series: str,
        volume: str | None = None,
        chapter: str | None = None,
        title: str | None = None,
        special: str | None = None,
        language: str | None = None,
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
        if self.original_title and self.original_title != series:
            add("LocalizedSeries", self.original_title)
        add("Number", chapter)
        add("Volume", volume)
        add("Count", self.volumes)
        add("Summary", self.summary)

        parts = (self.published_date or "").split("-")
        if len(parts) >= 1 and parts[0].isdigit():
            add("Year", int(parts[0]))
        if len(parts) >= 2 and parts[1].isdigit():
            add("Month", int(parts[1]))
        if len(parts) >= 3 and parts[2].isdigit():
            add("Day", int(parts[2]))

        if self.authors:
            add("Writer", ", ".join(self.authors))
        if self.illustrators:
            joined = ", ".join(self.illustrators)
            add("Penciller", joined)
            add("CoverArtist", joined)
        if self.translators:
            add("Translator", ", ".join(self.translators))

        add("Publisher", self.publisher)
        if self.genres:
            add("Genre", ", ".join(self.genres))
        if self.tags:
            add("Tags", ", ".join(self.tags))

        add("LanguageISO", self.normalize_language(language or self.language))
        add("Web", self.url)

        if category == "Manga":
            add("Manga", "YesAndRightToLeft")
        elif category == "Comics":
            add("Manga", "No")
        if special:
            add("Format", "Special")

        return doc.toprettyxml(indent="  ", encoding="utf-8")


@dataclass(frozen=True)
class DownloadRequest:
    work_id: str
    item: str
    category: str
    series: str
    meta: BookMetadata
    volume: str | None = None
    chapter: str | None = None
    item_title: str | None = None
    special: str | None = None
    language: str | None = None
    overwrite: bool = False
