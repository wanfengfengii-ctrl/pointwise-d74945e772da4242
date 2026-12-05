from orders.dispatch import OrderDispatcher
from orders.status import OrderStatus


class OrderResumer:
    def __init__(self, dispatcher: OrderDispatcher):
        self.dispatcher = dispatcher

    def resume(self, order_id: str) -> OrderStatus:
        dispatch = self.dispatcher
        with dispatch.orders.db:
            dispatch.orders.db.execute('BEGIN')
            current = dispatch.orders.require(order_id)
            attempt = dispatch.attempts.find_open(order_id) if current.state == 'pending' else None
        if current.state == 'pending':
            if attempt is None:
                raise RuntimeError('Pending order has no open attempt')
            page = dispatch.pages.resolve(current.edition_id, current.page_number)
            report = dispatch.press.inspect(attempt.attempt_id, order_id, page)
            current = dispatch.record_report(order_id, attempt.attempt_id, report)
        if current.state in ('active', 'retryable'):
            return dispatch.dispatch(order_id)
        return current
