import sqlite3
from dataclasses import dataclass


class PaperUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class TrayPosition:
    paper_id: str
    tray: str
    slot: int
    kind: str
    owner: str
    edge_tag: str | None
    taken: bool


class TrayStore:
    trays = ('main', 'aux')
    columns = 'paper_id, tray, slot, kind, owner, edge_tag, taken'

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS tray_positions (
                paper_id TEXT PRIMARY KEY,
                tray TEXT NOT NULL CHECK(tray IN ('main', 'aux')),
                slot INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('sample', 'formal')),
                owner TEXT NOT NULL,
                edge_tag TEXT,
                taken INTEGER NOT NULL DEFAULT 0 CHECK(taken IN (0, 1)),
                UNIQUE (tray, slot)
            )
        ''')

    @staticmethod
    def _position(row) -> TrayPosition:
        return TrayPosition(*row[:6], bool(row[6]))

    def place(self, paper_id: str, tray: str, kind: str, owner: str, edge_tag: str | None) -> TrayPosition:
        slot = self.db.execute(
            'SELECT COALESCE(MAX(slot), 0) + 1 FROM tray_positions WHERE tray = ?', (tray,),
        ).fetchone()[0]
        self.db.execute('''
            INSERT INTO tray_positions(paper_id, tray, slot, kind, owner, edge_tag)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (paper_id, tray, slot, kind, owner, edge_tag))
        return TrayPosition(paper_id, tray, slot, kind, owner, edge_tag, False)

    def inventory(self, tray: str) -> list[TrayPosition]:
        if tray not in self.trays:
            raise ValueError('Unknown tray')
        rows = self.db.execute(
            f'SELECT {self.columns} FROM tray_positions WHERE tray = ? AND taken = 0 ORDER BY slot',
            (tray,),
        )
        return [self._position(row) for row in rows]

    def find(self, paper_id: str) -> TrayPosition | None:
        row = self.db.execute(
            f'SELECT {self.columns} FROM tray_positions WHERE paper_id = ?', (paper_id,),
        ).fetchone()
        return self._position(row) if row else None

    def take_sample(self, paper_id: str, request_id: str) -> TrayPosition:
        return self._take(paper_id, 'sample', request_id)

    def take_formal(self, paper_id: str, order_id: str) -> TrayPosition:
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            return self._take(paper_id, 'formal', order_id)

    def _take(self, paper_id: str, kind: str, owner: str) -> TrayPosition:
        position = self.find(paper_id)
        if position is None or (position.kind, position.owner) != (kind, owner):
            raise PaperUnavailable(paper_id)
        if position.taken:
            return position
        # The formal trim removes the edge tag. The feed record survives pickup.
        tag = None if kind == 'formal' else position.edge_tag
        self.db.execute(
            'UPDATE tray_positions SET taken = 1, edge_tag = ? WHERE paper_id = ?', (tag, paper_id),
        )
        return TrayPosition(paper_id, position.tray, position.slot, kind, owner, tag, True)
