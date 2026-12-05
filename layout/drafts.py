import sqlite3
from dataclasses import dataclass

from layout.pagination import PageLayout


class DraftNotFound(LookupError):
    """The draft id has never held a revision."""


class DraftWithdrawn(LookupError):
    """The draft's revisions are gone after a completed withdrawal."""


class DraftEditsClosed(ValueError):
    """The draft is under withdrawal, so revisions cannot be added."""


@dataclass(frozen=True)
class Draft:
    draft_id: str
    revision: int
    text: str
    box: PageLayout


class DraftStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS draft_revisions (
                draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                body TEXT NOT NULL,
                grid_width TEXT NOT NULL,
                page_lines TEXT NOT NULL,
                PRIMARY KEY (draft_id, revision)
            )
        ''')
        db.execute('''
            CREATE TABLE IF NOT EXISTS draft_marks (
                draft_id TEXT PRIMARY KEY,
                withheld INTEGER NOT NULL DEFAULT 0 CHECK(withheld IN (0, 1)),
                withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0, 1))
            )
        ''')

    def _mark(self, draft_id: str):
        return self.db.execute(
            'SELECT withheld, withdrawn FROM draft_marks WHERE draft_id = ?', (draft_id,)
        ).fetchone()

    def known(self, draft_id: str) -> bool:
        if self._mark(draft_id) is not None:
            return True
        return self.db.execute(
            'SELECT 1 FROM draft_revisions WHERE draft_id = ? LIMIT 1', (draft_id,)
        ).fetchone() is not None

    def withheld(self, draft_id: str) -> bool:
        mark = self._mark(draft_id)
        return mark is not None and bool(mark[0])

    def withdrawn(self, draft_id: str) -> bool:
        mark = self._mark(draft_id)
        return mark is not None and bool(mark[1])

    def mark_withheld(self, draft_id: str) -> None:
        self.db.execute('''
            INSERT INTO draft_marks(draft_id, withheld, withdrawn) VALUES (?, 1, 0)
            ON CONFLICT(draft_id) DO UPDATE SET withheld = 1
        ''', (draft_id,))

    def mark_withdrawn(self, draft_id: str) -> None:
        self.db.execute('''
            INSERT INTO draft_marks(draft_id, withheld, withdrawn) VALUES (?, 1, 1)
            ON CONFLICT(draft_id) DO UPDATE SET withheld = 1, withdrawn = 1
        ''', (draft_id,))

    def save_revision(self, draft_id: str, text: str, box: PageLayout) -> Draft:
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            mark = self._mark(draft_id)
            if mark is not None and (mark[0] or mark[1]):
                raise DraftEditsClosed(draft_id)
            revision = self.db.execute(
                'SELECT COALESCE(MAX(revision), 0) + 1 FROM draft_revisions WHERE draft_id = ?',
                (draft_id,),
            ).fetchone()[0]
            self.db.execute(
                'INSERT INTO draft_revisions VALUES (?, ?, ?, ?, ?)',
                (draft_id, revision, text, str(box.width), str(box.lines_per_page)),
            )
        return Draft(draft_id, revision, text, box)

    def load_revision(self, draft_id: str, revision: int | None = None) -> Draft:
        if self.withdrawn(draft_id):
            raise DraftWithdrawn(draft_id)
        sql = 'SELECT revision, body, grid_width, page_lines FROM draft_revisions WHERE draft_id = ?'
        if revision is None:
            row = self.db.execute(sql + ' ORDER BY revision DESC LIMIT 1', (draft_id,)).fetchone()
        elif 0 < revision < 2**63:
            row = self.db.execute(sql + ' AND revision = ?', (draft_id, revision)).fetchone()
        else:
            row = None
        if row is None:
            raise DraftNotFound(draft_id)
        number, body, width, page_lines = row
        return Draft(draft_id, number, body, PageLayout(int(width), int(page_lines)))
