import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class DispatchAttempt:
    attempt_id: int
    order_id: str
    ordinal: int
    outcome: str
    lost_reply: bool


class AttemptStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript('''
            CREATE TABLE IF NOT EXISTS dispatch_attempts (
                attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL REFERENCES print_orders(order_id),
                ordinal INTEGER NOT NULL,
                outcome TEXT NOT NULL CHECK(outcome IN ('open', 'printed', 'unprinted')),
                lost_reply INTEGER NOT NULL DEFAULT 0 CHECK(lost_reply IN (0, 1)),
                UNIQUE (order_id, ordinal)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_open_attempt
                ON dispatch_attempts(order_id) WHERE outcome = 'open';
        ''')

    def begin(self, order_id: str) -> DispatchAttempt:
        ordinal = self.db.execute(
            'SELECT COALESCE(MAX(ordinal), 0) + 1 FROM dispatch_attempts WHERE order_id = ?',
            (order_id,),
        ).fetchone()[0]
        cursor = self.db.execute(
            "INSERT INTO dispatch_attempts(order_id, ordinal, outcome) VALUES (?, ?, 'open')",
            (order_id, ordinal),
        )
        return DispatchAttempt(cursor.lastrowid, order_id, ordinal, 'open', False)

    def find_open(self, order_id: str) -> DispatchAttempt | None:
        row = self.db.execute('''
            SELECT attempt_id, order_id, ordinal, outcome, lost_reply
            FROM dispatch_attempts WHERE order_id = ? AND outcome = 'open'
        ''', (order_id,)).fetchone()
        if row is None:
            return None
        return DispatchAttempt(*row[:4], bool(row[4]))

    def mark_lost(self, attempt_id: int) -> None:
        self.db.execute(
            "UPDATE dispatch_attempts SET lost_reply = 1 WHERE attempt_id = ? AND outcome = 'open'",
            (attempt_id,),
        )

    def retire(self, attempt_id: int) -> None:
        self.db.execute(
            "UPDATE dispatch_attempts SET outcome = 'unprinted' "
            "WHERE attempt_id = ? AND outcome = 'open'",
            (attempt_id,),
        )

    def settle(self, attempt_id: int, outcome: str) -> None:
        if outcome not in ('printed', 'unprinted'):
            raise ValueError('An attempt requires a terminal outcome')
        changed = self.db.execute(
            "UPDATE dispatch_attempts SET outcome = ? WHERE attempt_id = ? AND outcome = 'open'",
            (outcome, attempt_id),
        )
        if changed.rowcount != 1:
            raise RuntimeError('Attempt is no longer open')
