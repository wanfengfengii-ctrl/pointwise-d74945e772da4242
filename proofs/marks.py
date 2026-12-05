import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class InspectionMark:
    paper_id: str
    request_id: str
    edition_id: str
    page_number: int
    mark: str


class MarkStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS sample_marks (
                paper_id TEXT PRIMARY KEY REFERENCES samples(paper_id),
                request_id TEXT NOT NULL,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                mark TEXT NOT NULL
            )
        ''')

    def record(self, inspection: InspectionMark) -> InspectionMark:
        self.db.execute('''
            INSERT INTO sample_marks VALUES (?, ?, ?, ?, ?) ON CONFLICT(paper_id) DO NOTHING
        ''', (inspection.paper_id, inspection.request_id, inspection.edition_id,
              inspection.page_number, inspection.mark))
        return self.read(inspection.paper_id)

    def read(self, paper_id: str) -> InspectionMark | None:
        row = self.db.execute('''
            SELECT paper_id, request_id, edition_id, page_number, mark
            FROM sample_marks WHERE paper_id = ?
        ''', (paper_id,)).fetchone()
        return InspectionMark(*row) if row else None
