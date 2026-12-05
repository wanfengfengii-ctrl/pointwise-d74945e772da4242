import sqlite3
from dataclasses import dataclass


class OrderNotFound(LookupError):
    pass


@dataclass(frozen=True)
class OrderStatus:
    order_id: str
    edition_id: str
    page_number: int
    state: str
    paper_id: str | None


class OrderStore:
    transitions = frozenset({
        ('active', 'pending'), ('active', 'printed'), ('active', 'retryable'),
        ('pending', 'printed'), ('pending', 'retryable'), ('retryable', 'active'),
    })
    states = ('active', 'pending', 'retryable', 'printed', 'stopped')

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'print_orders'"
        ).fetchone()
        if row is None:
            db.execute('''
                CREATE TABLE print_orders (
                    order_id TEXT PRIMARY KEY,
                    edition_id TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('active', 'pending', 'retryable', 'printed', 'stopped')),
                    paper_id TEXT UNIQUE,
                    CHECK ((state = 'printed') = (paper_id IS NOT NULL))
                )
            ''')
        elif "'stopped'" not in (row[0] or ''):
            # Older stores predate the stopped state; rebuild the table so the
            # check accepts it while keeping every existing order.
            self._rebuild()
        db.execute('DROP INDEX IF EXISTS one_unresolved_order')
        # A stopped order no longer occupies the single unresolved slot.
        db.execute('''
            CREATE UNIQUE INDEX one_unresolved_order
            ON print_orders ((1)) WHERE state IN ('active', 'pending', 'retryable')
        ''')

    def _rebuild(self) -> None:
        was_on = self.db.execute('PRAGMA foreign_keys').fetchone()[0]
        self.db.execute('PRAGMA foreign_keys = OFF')
        try:
            self.db.executescript('''
                CREATE TABLE print_orders_new (
                    order_id TEXT PRIMARY KEY,
                    edition_id TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('active', 'pending', 'retryable', 'printed', 'stopped')),
                    paper_id TEXT UNIQUE,
                    CHECK ((state = 'printed') = (paper_id IS NOT NULL))
                );
                INSERT INTO print_orders_new
                    SELECT order_id, edition_id, page_number, state, paper_id FROM print_orders;
                DROP TABLE print_orders;
                ALTER TABLE print_orders_new RENAME TO print_orders;
            ''')
        finally:
            self.db.execute(f'PRAGMA foreign_keys = {1 if was_on else 0}')

    def bind(self, order_id: str, edition_id: str, page_number: int) -> OrderStatus:
        self.db.execute(
            "INSERT INTO print_orders VALUES (?, ?, ?, 'active', NULL)",
            (order_id, edition_id, page_number),
        )
        return self.require(order_id)

    def _status(self, row) -> OrderStatus:
        return OrderStatus(*row)

    def lookup(self, order_id: str) -> OrderStatus | None:
        row = self.db.execute(
            'SELECT order_id, edition_id, page_number, state, paper_id '
            'FROM print_orders WHERE order_id = ?',
            (order_id,),
        ).fetchone()
        return self._status(row) if row else None

    def require(self, order_id: str) -> OrderStatus:
        current = self.lookup(order_id)
        if current is None:
            raise OrderNotFound(order_id)
        return current

    def has_unresolved(self) -> bool:
        return self.db.execute(
            "SELECT 1 FROM print_orders WHERE state IN ('active', 'pending', 'retryable') LIMIT 1"
        ).fetchone() is not None

    def for_editions(self, edition_ids) -> list[OrderStatus]:
        ids = list(edition_ids)
        if not ids:
            return []
        placeholders = ', '.join('?' for _ in ids)
        rows = self.db.execute(
            f'SELECT order_id, edition_id, page_number, state, paper_id '
            f'FROM print_orders WHERE edition_id IN ({placeholders}) ORDER BY order_id',
            ids,
        ).fetchall()
        return [self._status(row) for row in rows]

    def stop_unprinted(self, order_id: str) -> None:
        self.db.execute(
            "UPDATE print_orders SET state = 'stopped', paper_id = NULL "
            "WHERE order_id = ? AND state <> 'printed'",
            (order_id,),
        )

    def apply_status(self, current: OrderStatus, state: str, paper_id: str | None = None) -> OrderStatus:
        if (current.state, state) not in self.transitions:
            raise RuntimeError(f'Invalid order transition {current.state} to {state}')
        updated = self.db.execute(
            'UPDATE print_orders SET state = ?, paper_id = ? WHERE order_id = ? AND state = ?',
            (state, paper_id, current.order_id, current.state),
        )
        if updated.rowcount != 1:
            raise RuntimeError('Order changed during transition')
        return self.require(current.order_id)
