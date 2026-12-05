from layout.page_source import PageSource
from orders.status import OrderStatus, OrderStore


class OrderParameterMismatch(ValueError):
    pass


class PressBusy(ValueError):
    pass


class OrderIntake:
    def __init__(self, pages: PageSource, orders: OrderStore):
        self.pages = pages
        self.orders = orders

    def accept(self, order_id: str, edition_id: str, page_number: int) -> OrderStatus:
        with self.orders.db:
            self.orders.db.execute('BEGIN IMMEDIATE')
            current = self.orders.lookup(order_id)
            if current is not None:
                if (current.edition_id, current.page_number) != (edition_id, page_number):
                    raise OrderParameterMismatch(order_id)
                return current
            self.pages.resolve(edition_id, page_number)
            if self.orders.has_unresolved():
                raise PressBusy('Another formal order is still being resolved')
            return self.orders.bind(order_id, edition_id, page_number)
