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

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript('''
            CREATE TABLE IF NOT EXISTS print_orders (
                order_id TEXT PRIMARY KEY,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('active', 'pending', 'retryable', 'printed')),
                paper_id TEXT UNIQUE,
                CHECK ((state = 'printed') = (paper_id IS NOT NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_unresolved_order
                ON print_orders ((1)) WHERE state <> 'printed';
        ''')

    def bind(self, order_id: str, edition_id: str, page_number: int) -> OrderStatus:
        self.db.execute(
            "INSERT INTO print_orders VALUES (?, ?, ?, 'active', NULL)",
            (order_id, edition_id, page_number),
        )
        return self.require(order_id)

    def lookup(self, order_id: str) -> OrderStatus | None:
        row = self.db.execute(
            'SELECT order_id, edition_id, page_number, state, paper_id FROM print_orders WHERE order_id = ?',
            (order_id,),
        ).fetchone()
        return OrderStatus(*row) if row else None

    def require(self, order_id: str) -> OrderStatus:
        current = self.lookup(order_id)
        if current is None:
            raise OrderNotFound(order_id)
        return current

    def has_unresolved(self) -> bool:
        return self.db.execute("SELECT 1 FROM print_orders WHERE state <> 'printed' LIMIT 1").fetchone() is not None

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
