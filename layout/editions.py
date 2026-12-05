import sqlite3
from dataclasses import dataclass

from layout.pagination import PrintPage
from layout.proofs import BlankProof, ProofPreview


class EditionNotFound(LookupError):
    pass


@dataclass(frozen=True)
class FrozenEdition:
    edition_id: str
    draft_id: str
    revision: int
    pages: tuple[PrintPage, ...]


class EditionStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript('''
            CREATE TABLE IF NOT EXISTS editions (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                FOREIGN KEY (draft_id, revision) REFERENCES draft_revisions(draft_id, revision)
            );
            CREATE TABLE IF NOT EXISTS edition_pages (
                edition_sequence INTEGER NOT NULL REFERENCES editions(sequence),
                page_number INTEGER NOT NULL,
                page_text TEXT NOT NULL,
                digest TEXT NOT NULL,
                PRIMARY KEY (edition_sequence, page_number)
            );
        ''')

    def freeze(self, preview: ProofPreview) -> FrozenEdition:
        if not preview.pages:
            raise BlankProof('The proof has no printable pages')
        with self.db:
            cursor = self.db.execute(
                'INSERT INTO editions(draft_id, revision) VALUES (?, ?)',
                (preview.draft_id, preview.revision),
            )
            sequence = cursor.lastrowid
            self.db.executemany(
                'INSERT INTO edition_pages VALUES (?, ?, ?, ?)',
                ((sequence, page.number, page.text, page.digest) for page in preview.pages),
            )
        return FrozenEdition(f'E{sequence}', preview.draft_id, preview.revision, preview.pages)

    def load(self, edition_id: str) -> FrozenEdition:
        row = self.db.execute(
            "SELECT sequence, draft_id, revision FROM editions WHERE sequence = ? AND 'E' || sequence = ?",
            (edition_id[1:], edition_id),
        ).fetchone()
        if row is None:
            raise EditionNotFound(edition_id)
        sequence, draft_id, revision = row
        pages = self.db.execute(
            'SELECT page_number, page_text, digest FROM edition_pages WHERE edition_sequence = ? ORDER BY page_number',
            (sequence,),
        )
        return FrozenEdition(
            edition_id, draft_id, revision,
            tuple(PrintPage(number, tuple(text.split('\n')), digest) for number, text, digest in pages),
        )
