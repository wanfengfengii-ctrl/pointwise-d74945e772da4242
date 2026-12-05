from dataclasses import dataclass

from orders.status import OrderStore
from press.journal import PressJournal
from press.trays import TrayStore


class DeliveryRejected(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedDelivery:
    order_id: str
    paper_id: str
    edition_id: str
    page_number: int


class HandoverCheck:
    def __init__(self, orders: OrderStore, journal: PressJournal, trays: TrayStore):
        self.orders = orders
        self.journal = journal
        self.trays = trays

    def verify(self, order_id: str, paper_id: str) -> VerifiedDelivery:
        order = self.orders.require(order_id)
        if order.state != 'printed' or order.paper_id != paper_id:
            raise DeliveryRejected('The order has not confirmed this sheet')
        record = self.journal.find_sheet(paper_id)
        position = self.trays.find(paper_id)
        if (
            record is None or position is None
            or (record.kind, record.owner, record.edition_id, record.page_number)
            != ('formal', order_id, order.edition_id, order.page_number)
            or (position.kind, position.owner) != ('formal', order_id)
        ):
            raise DeliveryRejected('Device evidence does not match the formal order')
        return VerifiedDelivery(order_id, paper_id, order.edition_id, order.page_number)
