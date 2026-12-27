from abc import ABC, abstractmethod

from ebook.models import BookMetadata


class MetadataProvider(ABC):
    name: str
    supports_isbn: bool = False

    @abstractmethod
    def search(self, query: str, *, limit: int = 5) -> list[BookMetadata]:
        raise NotImplementedError

    @abstractmethod
    def lookup(self, item_id: str) -> BookMetadata:
        raise NotImplementedError
