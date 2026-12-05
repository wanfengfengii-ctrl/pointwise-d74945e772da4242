import sqlite3
from dataclasses import dataclass

from layout.drafts import DraftEditsClosed
from layout.pagination import PrintPage
from layout.proofs import BlankProof, ProofPreview


class EditionNotFound(LookupError):
    """No edition with this id has ever been frozen."""


class EditionWithdrawn(LookupError):
    """The edition survives, but its page body has been withdrawn."""


@dataclass(frozen=True)
class FrozenEdition:
    edition_id: str
    draft_id: str
    revision: int
    pages: tuple[PrintPage, ...]


@dataclass(frozen=True)
class EditionPageMeta:
    number: int
    digest: str


@dataclass(frozen=True)
class MaterializedEdition:
    edition_id: str
    draft_id: str
    revision: int
    pages: tuple[EditionPageMeta, ...]


class EditionStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self._migrate_editions()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS editions (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL
            );
        ''')
        self._migrate_pages()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS edition_pages (
                edition_sequence INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                page_text TEXT,
                digest TEXT NOT NULL,
                PRIMARY KEY (edition_sequence, page_number)
            );
            CREATE TABLE IF NOT EXISTS withdrawn_editions (
                edition_id TEXT PRIMARY KEY
            );
        ''')

    def _migrate_editions(self) -> None:
        row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'editions'"
        ).fetchone()
        if row is None or 'FOREIGN KEY' not in (row[0] or ''):
            return
        # The old table pointed editions at draft_revisions; a completed withdrawal
        # empties those revisions, so rebuild it without that constraint.
        self._rebuild('''
            CREATE TABLE editions_new (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL
            );
            INSERT INTO editions_new SELECT sequence, draft_id, revision FROM editions;
            DROP TABLE editions;
            ALTER TABLE editions_new RENAME TO editions;
        ''')

    def _migrate_pages(self) -> None:
        row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'edition_pages'"
        ).fetchone()
        if row is None or 'page_text TEXT NOT NULL' not in (row[0] or ''):
            return
        self._rebuild('''
            CREATE TABLE edition_pages_new (
                edition_sequence INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                page_text TEXT,
                digest TEXT NOT NULL,
                PRIMARY KEY (edition_sequence, page_number)
            );
            INSERT INTO edition_pages_new
                SELECT edition_sequence, page_number, page_text, digest FROM edition_pages;
            DROP TABLE edition_pages;
            ALTER TABLE edition_pages_new RENAME TO edition_pages;
        ''')

    def _rebuild(self, script: str) -> None:
        was_on = self.db.execute('PRAGMA foreign_keys').fetchone()[0]
        self.db.execute('PRAGMA foreign_keys = OFF')
        try:
            self.db.executescript(script)
        finally:
            self.db.execute(f'PRAGMA foreign_keys = {1 if was_on else 0}')

    def freeze(self, preview: ProofPreview) -> FrozenEdition:
        if not preview.pages:
            raise BlankProof('The proof has no printable pages')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.draft_blocked(preview.draft_id):
                raise DraftEditsClosed(preview.draft_id)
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

    def draft_blocked(self, draft_id: str) -> bool:
        row = self.db.execute(
            'SELECT withheld, withdrawn FROM draft_marks WHERE draft_id = ?', (draft_id,)
        ).fetchone()
        return row is not None and bool(row[0] or row[1])

    def edition_blocked(self, edition_id: str) -> bool:
        """The edition's page body is withdrawn or its draft is under withdrawal."""
        if self.withdrawn(edition_id):
            return True
        row = self.db.execute(
            "SELECT draft_id FROM editions WHERE sequence = ? AND 'E' || sequence = ?",
            (edition_id[1:], edition_id),
        ).fetchone()
        return row is not None and self.draft_blocked(row[0])

    def _row(self, edition_id: str):
        row = self.db.execute(
            "SELECT sequence, draft_id, revision FROM editions "
            "WHERE sequence = ? AND 'E' || sequence = ?",
            (edition_id[1:], edition_id),
        ).fetchone()
        if row is None:
            raise EditionNotFound(edition_id)
        return row

    def present(self, edition_id: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM editions WHERE sequence = ? AND 'E' || sequence = ?",
            (edition_id[1:], edition_id),
        ).fetchone() is not None

    def withdrawn(self, edition_id: str) -> bool:
        return self.db.execute(
            'SELECT 1 FROM withdrawn_editions WHERE edition_id = ?', (edition_id,)
        ).fetchone() is not None

    def load(self, edition_id: str) -> FrozenEdition:
        sequence, draft_id, revision = self._row(edition_id)
        if self.withdrawn(edition_id):
            raise EditionWithdrawn(edition_id)
        rows = self.db.execute(
            'SELECT page_number, page_text, digest FROM edition_pages '
            'WHERE edition_sequence = ? ORDER BY page_number',
            (sequence,),
        ).fetchall()
        pages = []
        for number, text, digest in rows:
            if text is None:
                raise EditionWithdrawn(edition_id)
            pages.append(PrintPage(number, tuple(text.split('\n')), digest))
        return FrozenEdition(edition_id, draft_id, revision, tuple(pages))

    def load_metadata(self, edition_id: str) -> MaterializedEdition:
        sequence, draft_id, revision = self._row(edition_id)
        rows = self.db.execute(
            'SELECT page_number, digest FROM edition_pages '
            'WHERE edition_sequence = ? ORDER BY page_number',
            (sequence,),
        )
        return MaterializedEdition(
            edition_id, draft_id, revision,
            tuple(EditionPageMeta(number, digest) for number, digest in rows),
        )

    def find_for_draft(self, draft_id: str) -> list[str]:
        rows = self.db.execute(
            'SELECT sequence FROM editions WHERE draft_id = ? ORDER BY sequence', (draft_id,),
        )
        return [f'E{sequence}' for sequence, in rows]

    def purge_body(self, edition_id: str) -> None:
        """Discard the page body; ids, revisions, page numbers and digests stay."""
        sequence = int(edition_id[1:])
        self.db.execute(
            'UPDATE edition_pages SET page_text = NULL WHERE edition_sequence = ?', (sequence,)
        )
        self.db.execute(
            'INSERT INTO withdrawn_editions(edition_id) VALUES (?) '
            'ON CONFLICT(edition_id) DO NOTHING', (edition_id,),
        )
