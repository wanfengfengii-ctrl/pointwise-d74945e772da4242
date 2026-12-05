import sqlite3
from dataclasses import dataclass, replace

from layout.page_source import FrozenPage
from press.impression import ImpressionEngine


class PressActionNotFound(LookupError):
    pass


@dataclass(frozen=True)
class PressAction:
    action_id: int
    kind: str
    owner: str
    page: FrozenPage
    tray: str
    edge_tag: str | None
    intent_id: int | None
    state: str
    paper_id: str | None


class PressQueue:
    columns = ('action_id, kind, owner, edition_id, page_number, page_text, digest, tray, '
               'edge_tag, intent_id, state, paper_id')

    def __init__(self, db: sqlite3.Connection, engine: ImpressionEngine):
        self.db = db
        self.engine = engine
        db.execute('''
            CREATE TABLE IF NOT EXISTS press_actions (
                action_id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('sample', 'formal')),
                owner TEXT NOT NULL,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                page_text TEXT NOT NULL,
                digest TEXT NOT NULL,
                tray TEXT NOT NULL CHECK(tray IN ('main', 'aux')),
                edge_tag TEXT,
                intent_id INTEGER UNIQUE,
                state TEXT NOT NULL CHECK(state IN ('queued', 'printed', 'retired')),
                paper_id TEXT UNIQUE,
                CHECK ((state = 'printed') = (paper_id IS NOT NULL))
            )
        ''')

    @staticmethod
    def _action(row) -> PressAction:
        return PressAction(*row[:3], FrozenPage(*row[3:7]), *row[7:])

    def enqueue(self, kind: str, owner: str, page: FrozenPage, tray: str, *,
                edge_tag: str | None = None, intent_id: int | None = None) -> PressAction:
        cursor = self.db.execute('''
            INSERT INTO press_actions(kind, owner, edition_id, page_number, page_text, digest,
                                      tray, edge_tag, intent_id, state)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued')
        ''', (kind, owner, page.edition_id, page.page_number, page.text, page.digest,
              tray, edge_tag, intent_id))
        return PressAction(cursor.lastrowid, kind, owner, page, tray, edge_tag, intent_id, 'queued', None)

    def lookup(self, action_id: int) -> PressAction:
        row = self.db.execute(
            f'SELECT {self.columns} FROM press_actions WHERE action_id = ?', (action_id,),
        ).fetchone()
        if row is None:
            raise PressActionNotFound(action_id)
        return self._action(row)

    def by_intent(self, intent_id: int) -> PressAction | None:
        row = self.db.execute(
            f'SELECT {self.columns} FROM press_actions WHERE intent_id = ?', (intent_id,),
        ).fetchone()
        return self._action(row) if row else None

    def advance(self, action_id: int) -> PressAction:
        action = self.lookup(action_id)
        if action.state != 'queued':
            return action
        record = self.engine.feed(action)
        self.db.execute(
            "UPDATE press_actions SET state = 'printed', paper_id = ? WHERE action_id = ?",
            (record.paper_id, action_id),
        )
        return replace(action, state='printed', paper_id=record.paper_id)

    def retire(self, action_id: int) -> PressAction:
        self.db.execute(
            "UPDATE press_actions SET state = 'retired' WHERE action_id = ? AND state = 'queued'",
            (action_id,),
        )
        return self.lookup(action_id)

    def actions(self) -> list[PressAction]:
        return [self._action(row) for row in self.db.execute(
            f'SELECT {self.columns} FROM press_actions ORDER BY action_id'
        )]
