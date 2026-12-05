import sqlite3
from dataclasses import dataclass


class SampleParameterMismatch(ValueError):
    pass


@dataclass(frozen=True)
class PendingSample:
    request_id: str
    edition_id: str
    page_number: int
    paper_id: str | None
    state: str


class PendingSamples:
    columns = 'request_id, edition_id, page_number, paper_id, state'

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS samples (
                request_id TEXT PRIMARY KEY,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                paper_id TEXT UNIQUE,
                state TEXT NOT NULL CHECK(state IN ('active', 'waiting', 'collected')),
                CHECK ((state = 'active') = (paper_id IS NULL))
            )
        ''')

    def register_request(self, request_id: str, edition_id: str, page_number: int) -> PendingSample:
        self.db.execute('''
            INSERT INTO samples VALUES (?, ?, ?, NULL, 'active')
            ON CONFLICT(request_id) DO NOTHING
        ''', (request_id, edition_id, page_number))
        current = self._by_request(request_id)
        if (current.edition_id, current.page_number) != (edition_id, page_number):
            raise SampleParameterMismatch(request_id)
        return current

    def register_output(self, request_id: str, paper_id: str) -> PendingSample:
        updated = self.db.execute('''
            UPDATE samples SET paper_id = ?, state = 'waiting'
            WHERE request_id = ? AND state = 'active'
        ''', (paper_id, request_id))
        if updated.rowcount != 1:
            raise RuntimeError('Sample request cannot accept a new output')
        return self._by_request(request_id)

    def _by_request(self, request_id: str) -> PendingSample:
        row = self.db.execute(f'SELECT {self.columns} FROM samples WHERE request_id = ?', (request_id,)).fetchone()
        return PendingSample(*row)

    def known(self, request_id: str) -> bool:
        return self.db.execute(
            'SELECT 1 FROM samples WHERE request_id = ?', (request_id,)
        ).fetchone() is not None

    def find_by_sheet(self, paper_id: str) -> PendingSample | None:
        row = self.db.execute(f'SELECT {self.columns} FROM samples WHERE paper_id = ?', (paper_id,)).fetchone()
        return PendingSample(*row) if row else None

    def list_waiting(self) -> list[PendingSample]:
        rows = self.db.execute(f"SELECT {self.columns} FROM samples WHERE state = 'waiting' ORDER BY rowid")
        return [PendingSample(*row) for row in rows]

    def complete_pickup(self, paper_id: str) -> None:
        updated = self.db.execute(
            "UPDATE samples SET state = 'collected' WHERE paper_id = ? AND state = 'waiting'", (paper_id,),
        )
        if updated.rowcount != 1:
            raise RuntimeError('Sample was not waiting for pickup')
