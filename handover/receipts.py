import sqlite3
from dataclasses import dataclass

from handover.checks import VerifiedDelivery


@dataclass(frozen=True)
class Receipt:
    order_id: str
    paper_id: str
    edition_id: str
    page_number: int
    receipt_id: str


class ReceiptStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute('''
            CREATE TABLE IF NOT EXISTS receipts (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL UNIQUE REFERENCES print_orders(order_id),
                paper_id TEXT NOT NULL UNIQUE,
                edition_id TEXT NOT NULL,
                page_number INTEGER NOT NULL
            )
        ''')

    def put_first(self, delivery: VerifiedDelivery) -> Receipt:
        with self.db:
            self.db.execute('''
                INSERT INTO receipts(order_id, paper_id, edition_id, page_number) VALUES (?, ?, ?, ?)
                ON CONFLICT(order_id) DO NOTHING
            ''', (delivery.order_id, delivery.paper_id, delivery.edition_id, delivery.page_number))
            receipt = self.find(delivery.order_id)
            if (receipt.paper_id, receipt.edition_id, receipt.page_number) != (
                delivery.paper_id, delivery.edition_id, delivery.page_number,
            ):
                raise RuntimeError('Receipt disagrees with verified delivery')
            return receipt

    def find(self, order_id: str) -> Receipt | None:
        row = self.db.execute('''
            SELECT order_id, paper_id, edition_id, page_number, sequence
            FROM receipts WHERE order_id = ?
        ''', (order_id,)).fetchone()
        return Receipt(*row[:4], f'R{row[4]}') if row else None
