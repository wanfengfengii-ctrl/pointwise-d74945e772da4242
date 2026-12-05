from dataclasses import dataclass

from layout.editions import EditionStore


class PageNotFound(LookupError):
    pass


@dataclass(frozen=True)
class FrozenPage:
    edition_id: str
    page_number: int
    text: str
    digest: str


class PageSource:
    def __init__(self, editions: EditionStore):
        self.editions = editions

    def resolve(self, edition_id: str, page_number: int) -> FrozenPage:
        edition = self.editions.load(edition_id)
        if type(page_number) is not int or not 1 <= page_number <= len(edition.pages):
            raise PageNotFound(f'{edition_id}/{page_number}')
        page = edition.pages[page_number - 1]
        return FrozenPage(edition.edition_id, page.number, page.text, page.digest)
