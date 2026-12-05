from dataclasses import dataclass
from hashlib import sha256


class InvalidPageLayout(ValueError):
    pass


@dataclass(frozen=True)
class PageLayout:
    width: int
    lines_per_page: int

    def __post_init__(self):
        if any(type(value) is not int or value < 1 for value in (self.width, self.lines_per_page)):
            raise InvalidPageLayout('Both dimensions must be positive integers')


@dataclass(frozen=True)
class PrintPage:
    number: int
    lines: tuple[str, ...]
    digest: str

    @property
    def text(self) -> str:
        return '\n'.join(self.lines)


def page_digest(text: str) -> str:
    return sha256(text.encode('utf-8')).hexdigest()


def paginate(text: str, box: PageLayout) -> tuple[PrintPage, ...]:
    normalized = text.replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
    lines = []
    for line in normalized.split('\n'):
        if not line:
            lines.append('')
            continue
        lines.extend(line[start:start + box.width] for start in range(0, len(line), box.width))

    pages = []
    for start in range(0, len(lines), box.lines_per_page):
        group = tuple(lines[start:start + box.lines_per_page])
        if any(line.strip() for line in group):
            pages.append(PrintPage(len(pages) + 1, group, page_digest('\n'.join(group))))
    return tuple(pages)
