import sqlite3
from dataclasses import dataclass

from layout.pagination import PageLayout


class DraftNotFound(LookupError):
    pass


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

    def save_revision(self, draft_id: str, text: str, box: PageLayout) -> Draft:
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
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
