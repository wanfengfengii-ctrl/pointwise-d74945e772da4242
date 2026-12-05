from layout.page_source import PageSource
from orders.attempts import AttemptStore
from orders.status import OrderStatus, OrderStore
from press.settlement import PressReport, PressSettlement


class OrderDispatcher:
    def __init__(self, pages: PageSource, orders: OrderStore, attempts: AttemptStore, press: PressSettlement):
        self.pages = pages
        self.orders = orders
        self.attempts = attempts
        self.press = press

    def dispatch(self, order_id: str) -> OrderStatus:
        with self.orders.db:
            self.orders.db.execute('BEGIN IMMEDIATE')
            current = self.orders.require(order_id)
            if current.state not in ('active', 'retryable'):
                return current
            if current.state == 'retryable':
                current = self.orders.apply_status(current, 'active')
            attempt = self.attempts.find_open(order_id) or self.attempts.begin(order_id)
            page = self.pages.resolve(current.edition_id, current.page_number)
        result = self.press.report(attempt.attempt_id, order_id, page)
        return self.record_report(order_id, attempt.attempt_id, result)

    def record_report(self, order_id: str, attempt_id: int, report: PressReport | None) -> OrderStatus:
        with self.orders.db:
            self.orders.db.execute('BEGIN IMMEDIATE')
            current = self.orders.require(order_id)
            attempt = self.attempts.find_open(order_id)
            if attempt is None or attempt.attempt_id != attempt_id:
                return current
            if report is None:
                self.attempts.mark_lost(attempt_id)
            if report is None or report.outcome == 'pending':
                if current.state == 'active':
                    return self.orders.apply_status(current, 'pending')
                return current
            self.attempts.settle(attempt_id, report.outcome)
            if report.outcome == 'printed':
                return self.orders.apply_status(current, 'printed', report.paper_id)
            return self.orders.apply_status(current, 'retryable')
