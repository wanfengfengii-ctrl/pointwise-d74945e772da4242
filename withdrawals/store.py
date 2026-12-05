import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Withdrawal:
    withdrawal_id: str
    draft_id: str
    state: str


class WithdrawalStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS withdrawals (
                withdrawal_id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending', 'withdrawn')),
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        db.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS one_withdrawal_per_draft
            ON withdrawals(draft_id)
        ''')

    def _withdrawal(self, row) -> Withdrawal:
        return Withdrawal(row[0], row[1], row[2])

    def lookup(self, withdrawal_id: str) -> Withdrawal | None:
        row = self.db.execute(
            'SELECT withdrawal_id, draft_id, state FROM withdrawals WHERE withdrawal_id = ?',
            (withdrawal_id,),
        ).fetchone()
        return self._withdrawal(row) if row else None

    def require(self, withdrawal_id: str) -> Withdrawal:
        current = self.lookup(withdrawal_id)
        if current is None:
            from withdrawals.errors import WithdrawalNotFound
            raise WithdrawalNotFound(withdrawal_id)
        return current

    def for_draft(self, draft_id: str) -> Withdrawal | None:
        row = self.db.execute(
            'SELECT withdrawal_id, draft_id, state FROM withdrawals WHERE draft_id = ?',
            (draft_id,),
        ).fetchone()
        return self._withdrawal(row) if row else None

    def insert(self, withdrawal_id: str, draft_id: str) -> Withdrawal:
        self.db.execute(
            "INSERT INTO withdrawals(withdrawal_id, draft_id, state) VALUES (?, ?, 'pending')",
            (withdrawal_id, draft_id),
        )
        return self.require(withdrawal_id)

    def finish(self, withdrawal_id: str) -> Withdrawal:
        self.db.execute(
            "UPDATE withdrawals SET state = 'withdrawn' WHERE withdrawal_id = ? AND state = 'pending'",
            (withdrawal_id,),
        )
        return self.require(withdrawal_id)
