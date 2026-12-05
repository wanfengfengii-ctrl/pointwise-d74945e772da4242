from handover.receipts import Receipt, ReceiptStore


class ReceiptNotFound(LookupError):
    pass


class ReceiptHistory:
    def __init__(self, receipts: ReceiptStore):
        self.receipts = receipts

    def lookup(self, order_id: str) -> Receipt:
        receipt = self.receipts.find(order_id)
        if receipt is None:
            raise ReceiptNotFound(order_id)
        return receipt
