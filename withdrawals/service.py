import sqlite3

from withdrawals.errors import WithdrawalNotFound, WithdrawalParameterMismatch
from withdrawals.store import Withdrawal, WithdrawalStore


class WithdrawalService:
    """Carry out a withdrawal across both the office and the press libraries.

    The office library registers the withdrawal first, so edits, freezes and
    fresh formal orders stop immediately. The press library is settled in its
    own transaction; if it is locked out the withdrawal stays pending and the
    office body is left untouched for a later resubmission.
    """

    def __init__(self, drafts, editions, orders, attempts, press, store):
        self.drafts = drafts
        self.editions = editions
        self.orders = orders
        self.attempts = attempts
        self.press = press
        self.store = store

    def request(self, withdrawal_id: str, draft_id: str) -> tuple[Withdrawal, int]:
        with self.orders.db:
            self.orders.db.execute('BEGIN IMMEDIATE')
            existing = self.store.lookup(withdrawal_id)
            if existing is not None:
                if existing.draft_id != draft_id:
                    raise WithdrawalParameterMismatch(withdrawal_id)
                withdrawal = existing
            else:
                if self.store.for_draft(draft_id) is not None:
                    raise WithdrawalParameterMismatch(draft_id)
                if not self.drafts.known(draft_id):
                    raise WithdrawalNotFound(draft_id)
                self.drafts.mark_withheld(draft_id)
                withdrawal = self.store.insert(withdrawal_id, draft_id)
            if withdrawal.state == 'withdrawn':
                return withdrawal, 200
        withdrawal = self._complete(withdrawal.withdrawal_id)
        return withdrawal, 200 if withdrawal.state == 'withdrawn' else 202

    def lookup(self, withdrawal_id: str) -> tuple[Withdrawal, int]:
        withdrawal = self.store.require(withdrawal_id)
        return withdrawal, 200 if withdrawal.state == 'withdrawn' else 202

    def _complete(self, withdrawal_id: str) -> Withdrawal:
        current = self.store.require(withdrawal_id)
        if current.state == 'withdrawn':
            return current
        draft_id = current.draft_id
        edition_ids = self.editions.find_for_draft(draft_id)
        orders = self.orders.for_editions(edition_ids)

        try:
            printed = self._settle_device(edition_ids, orders)
        except sqlite3.OperationalError:
            # The device library is locked out. The registered withdrawal stays
            # pending and no office body is purged yet.
            return current

        with self.orders.db:
            self.orders.db.execute('BEGIN IMMEDIATE')
            fresh = self.store.require(withdrawal_id)
            for order in self.orders.for_editions(self.editions.find_for_draft(draft_id)):
                attempt = self.attempts.find_open(order.order_id)
                if order.state == 'printed':
                    if attempt is not None:
                        self.attempts.settle(attempt.attempt_id, 'printed')
                    continue
                paper_id = printed.get(order.order_id)
                if paper_id is not None:
                    if order.state in ('active', 'pending'):
                        self.orders.apply_status(order, 'printed', paper_id)
                    if attempt is not None:
                        self.attempts.settle(attempt.attempt_id, 'printed')
                    continue
                self.orders.stop_unprinted(order.order_id)
                if attempt is not None:
                    self.attempts.retire(attempt.attempt_id)
            for edition_id in self.editions.find_for_draft(draft_id):
                self.editions.purge_body(edition_id)
            self.orders.db.execute(
                'DELETE FROM draft_revisions WHERE draft_id = ?', (draft_id,)
            )
            self.drafts.mark_withdrawn(draft_id)
            return self.store.finish(fresh.withdrawal_id)

    def _settle_device(self, edition_ids, orders) -> dict[str, str]:
        printed: dict[str, str] = {}
        with self.press.queue.db:
            self.press.queue.db.execute('BEGIN IMMEDIATE')
            # Probe the device library before any office body is discarded.
            self.press.queue.db.execute('SELECT 1 FROM press_actions LIMIT 1').fetchone()
            for order in orders:
                if order.state == 'printed':
                    continue
                attempt = self.attempts.find_open(order.order_id)
                if attempt is None:
                    continue
                action = self.press.queue.by_intent(attempt.attempt_id)
                paper_id = self._printed_paper(action, order)
                if paper_id is not None:
                    printed[order.order_id] = paper_id
            for edition_id in edition_ids:
                self.press.withdraw_edition(edition_id)
        return printed

    def _printed_paper(self, action, order) -> str | None:
        if action is None or action.state != 'printed' or action.paper_id is None:
            return None
        if (action.kind, action.owner) != ('formal', order.order_id):
            return None
        record = self.press.journal.find_sheet(action.paper_id)
        position = self.press.trays.find(action.paper_id)
        if record is None or position is None:
            return None
        if (record.kind, record.owner, record.edition_id, record.page_number) != (
            'formal', order.order_id, order.edition_id, order.page_number,
        ):
            return None
        if (position.kind, position.owner) != ('formal', order.order_id):
            return None
        return action.paper_id
