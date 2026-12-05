from layout.editions import EditionWithdrawn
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
            # A fresh order may not draw from a draft under withdrawal, whether or
            # not its page body has already been purged.
            if self.pages.editions.edition_blocked(edition_id):
                raise EditionWithdrawn(edition_id)
            # A fresh order may also not draw from a withdrawn edition: PageSource
            # raises EditionWithdrawn (409); unknown editions raise 404.
            self.pages.resolve(edition_id, page_number)
            if self.orders.has_unresolved():
                raise PressBusy('Another formal order is still being resolved')
            return self.orders.bind(order_id, edition_id, page_number)
