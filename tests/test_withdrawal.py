import sqlite3
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from press.settlement import PressSettlement
from tests.support import RoomCase


class TestWithdrawal(RoomCase):
    def issue(self, draft_id='D', text='入口甲', width=12, lines=1):
        draft = self.request('PUT', f'/drafts/{draft_id}', {
            'text': text, 'width': width, 'lines_per_page': lines,
        }, status=201)
        return self.request('POST', '/editions', {
            'draft_id': draft_id, 'revision': draft['revision'],
        }, status=201)

    def withdraw(self, withdrawal_id='W', draft_id='D', status=200, error=None):
        return self.request('POST', '/withdrawals', {
            'withdrawal_id': withdrawal_id, 'draft_id': draft_id,
        }, status=status, error=error)

    @contextmanager
    def hold_dispatch(self, order_id):
        held = []
        report = PressSettlement.report

        def intercept(settlement, intent_id, owner, *args, **kwargs):
            if owner == order_id and not held:
                held.append(((intent_id, owner, *args), kwargs))
                return None
            return report(settlement, intent_id, owner, *args, **kwargs)

        with patch.object(PressSettlement, 'report', intercept):
            yield held

    @contextmanager
    def device_unavailable(self):
        device = self.server.room.device
        old_timeout = device.execute('PRAGMA busy_timeout').fetchone()[0]
        lock = sqlite3.connect(Path(self.data_dir) / 'press.sqlite3', timeout=1)
        try:
            lock.execute('BEGIN EXCLUSIVE')
            device.execute('PRAGMA busy_timeout = 50')
            yield
        finally:
            lock.close()
            device.execute(f'PRAGMA busy_timeout = {old_timeout}')

    def test_held_dispatch_is_stopped(self):
        edition = self.issue()
        with self.hold_dispatch('J') as held:
            order = self.request('POST', '/orders', {
                'order_id': 'J', 'edition_id': edition['edition_id'], 'page_number': 1,
            })
        self.assertEqual(order['state'], 'pending')
        self.assertEqual(self.press()['actions'], [])
        withdrawn = self.withdraw()
        self.assertEqual(withdrawn['state'], 'withdrawn')
        stopped = self.status()
        self.assertEqual((stopped['state'], stopped['paper_id']), ('stopped', None))
        self.reopen()
        self.assertEqual(self.status(), stopped)
        self.assertEqual(self.request('GET', '/drafts/D', status=410)['error'], 'draft_withdrawn')
        self.assertEqual(self.request('GET', '/drafts/D/revisions/1/preview',
                                      status=410)['error'], 'draft_withdrawn')
        frozen = self.request('GET', f"/editions/{edition['edition_id']}")
        self.assertEqual((frozen['edition_id'], frozen['draft_id'], frozen['revision']),
                         (edition['edition_id'], 'D', 1))
        self.assertEqual([set(page) for page in frozen['pages']], [{'number', 'digest'}])
        self.assertEqual(frozen['pages'][0]['number'], edition['pages'][0]['number'])
        self.assertEqual(frozen['pages'][0]['digest'], edition['pages'][0]['digest'])
        self.request('POST', '/orders', {
            'order_id': 'J', 'edition_id': edition['edition_id'], 'page_number': 1,
        }, status=200)
        self.assertEqual(self.status(), stopped)
        self.request('POST', '/orders', {
            'order_id': 'J', 'edition_id': edition['edition_id'], 'page_number': 2,
        }, status=409, error='order_parameters_changed')
        self.request('POST', '/samples', {
            'request_id': 'S', 'edition_id': edition['edition_id'], 'page_number': 1,
        }, status=409, error='edition_withdrawn')
        self.request('POST', '/orders', {
            'order_id': 'K', 'edition_id': edition['edition_id'], 'page_number': 1,
        }, status=409, error='edition_withdrawn')
        self.request('GET', '/orders/J/receipt', status=404, error='receipt_not_found')
        # The late replay must not lay down any paper or body.
        args, kwargs = held[0]
        reply = self.server.room.resume.dispatcher.press.report(*args, **kwargs)
        self.assertEqual(reply.outcome, 'pending')
        self.assertEqual(self.press()['count'], 0)
        self.assertEqual(self.press()['actions'], [])
        self.assertEqual(self.status(), stopped)
        # A stopped order frees the unresolved slot for another draft's order.
        other = self.issue('K2', '异稿文')
        self.assertEqual(self.request('POST', '/orders', {
            'order_id': 'M', 'edition_id': other['edition_id'], 'page_number': 1,
        })['state'], 'printed')

    def test_printed_before_withdrawal_stays_deliverable(self):
        edition = self.issue()
        sample = self.request('POST', '/samples', {
            'request_id': 'S', 'edition_id': edition['edition_id'], 'page_number': 1,
        })
        order = self.request('POST', '/orders', {
            'order_id': 'J', 'edition_id': edition['edition_id'], 'page_number': 1,
        })
        receipt = self.request('POST', '/orders/J/deliver', {'paper_id': order['paper_id']})
        withdrawn = self.withdraw()
        self.assertEqual(withdrawn['state'], 'withdrawn')
        self.assertEqual(self.status(), order)
        self.assertEqual(self.request('POST', '/orders/J/deliver',
                                      {'paper_id': order['paper_id']}), receipt)
        self.assertEqual(self.receipt(), receipt)
        self.assertEqual(self.waiting(), [sample])
        self.assertEqual(self.pickup(sample['paper_id'])['request_id'], 'S')
        self.assertEqual(self.press()['count'], 2)
        self.assertEqual({feed['text'] for feed in self.press()['feeds']}, {''})

    def test_device_unavailable_defers(self):
        self.issue()
        with self.device_unavailable():
            self.assertEqual(self.withdraw(status=202)['state'], 'pending')
            self.assertEqual(self.request('GET', '/withdrawals/W', status=202)['state'], 'pending')
            self.assertEqual(self.request('GET', '/withdrawals/W', status=202)['state'], 'pending')
            self.assertEqual(self.request('GET', '/drafts/D')['draft_id'], 'D')
            self.request('PUT', '/drafts/D', {'text': 'x', 'width': 5, 'lines_per_page': 1},
                         status=409, error='draft_withdrawn')
        self.assertEqual(self.withdraw()['state'], 'withdrawn')
        self.request('GET', '/withdrawals/W')
        self.request('GET', '/drafts/D', status=410, error='draft_withdrawn')

    def test_withdrawal_identity_and_format(self):
        self.issue()
        self.request('GET', '/withdrawals/NOPE', status=404, error='withdrawal_not_found')
        self.request('POST', '/withdrawals', {'withdrawal_id': '', 'draft_id': 'D'},
                     status=400, error='bad_request')
        self.request('POST', '/withdrawals', {'withdrawal_id': 'W', 'draft_id': 'MISSING'},
                     status=404, error='withdrawal_not_found')
        self.assertEqual(self.withdraw()['state'], 'withdrawn')
        self.assertEqual(self.withdraw()['state'], 'withdrawn')
        self.withdraw(draft_id='OTHER', status=409, error='withdrawal_parameters_changed')
