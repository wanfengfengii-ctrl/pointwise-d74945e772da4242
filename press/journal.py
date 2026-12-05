import sqlite3
from dataclasses import dataclass

from layout.page_source import FrozenPage


@dataclass(frozen=True)
class FeedRecord:
    sequence: int
    action_id: int
    kind: str
    owner: str
    edition_id: str
    page_number: int
    text: str
    digest: str

    @property
    def paper_id(self) -> str:
        return f'P{self.sequence}'


class PressJournal:
    columns = 'sequence, action_id, kind, owner, edition_id, page_number, page_text, digest'

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS feeds (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                action_id INTEGER NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN ('sample', 'formal')),
                owner TEXT NOT NULL,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                page_text TEXT NOT NULL,
                digest TEXT NOT NULL
            )
        ''')

    def record_feed(self, action_id: int, kind: str, owner: str, page: FrozenPage) -> FeedRecord:
        cursor = self.db.execute('''
            INSERT INTO feeds(action_id, kind, owner, edition_id, page_number, page_text, digest)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (action_id, kind, owner, page.edition_id, page.page_number, page.text, page.digest))
        return FeedRecord(cursor.lastrowid, action_id, kind, owner,
                          page.edition_id, page.page_number, page.text, page.digest)

    def find_sheet(self, paper_id: str) -> FeedRecord | None:
        row = self.db.execute(
            f"SELECT {self.columns} FROM feeds WHERE sequence = ? AND 'P' || sequence = ?",
            (paper_id[1:], paper_id),
        ).fetchone()
        return FeedRecord(*row) if row else None

    def count_feeds(self) -> int:
        return self.db.execute('SELECT COUNT(*) FROM feeds').fetchone()[0]

    def records(self) -> list[FeedRecord]:
        rows = self.db.execute(f'SELECT {self.columns} FROM feeds ORDER BY sequence')
        return [FeedRecord(*row) for row in rows]
