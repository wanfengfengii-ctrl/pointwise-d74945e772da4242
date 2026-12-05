from handover.checks import HandoverCheck
from handover.receipts import Receipt, ReceiptStore
from press.trays import TrayStore


class HandoverRelease:
    def __init__(self, check: HandoverCheck, receipts: ReceiptStore, trays: TrayStore):
        self.check = check
        self.receipts = receipts
        self.trays = trays

    def deliver(self, order_id: str, paper_id: str) -> Receipt:
        verified = self.check.verify(order_id, paper_id)
        original = self.receipts.find(order_id)
        if original is not None:
            return original
        # A retry after device pickup can recover the same take and finish signing.
        self.trays.take_formal(verified.paper_id, verified.order_id)
        return self.receipts.put_first(verified)
