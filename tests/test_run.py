from tests.support import RoomCase, scenario


class TestRun(RoomCase):
    def test_normal_mix(self):
        self.edition()
        early = self.sample('S1')
        formal = self.order()
        self.reopen(sample_tray='aux')
        late = self.sample('S2')
        self.assertEqual([early['paper_id'], formal['paper_id'], late['paper_id']], ['P1', 'P2', 'P3'])
        self.assertEqual(self.status(), formal)
        self.assertEqual(formal['state'], 'printed')
        bench = self.press()
        self.assertEqual([(feed['paper_id'], feed['kind'], feed['owner']) for feed in bench['feeds']],
                         [('P1', 'sample', 'S1'), ('P2', 'formal', 'J'), ('P3', 'sample', 'S2')])
        self.assertEqual({feed['text'] for feed in bench['feeds']}, {'庚辛壬\n癸'})
        self.assertEqual([pos['paper_id'] for pos in bench['trays']['main']], ['P1', 'P2'])
        self.assertEqual([pos['paper_id'] for pos in bench['trays']['aux']], ['P3'])
        self.assertIsNotNone(bench['trays']['main'][1]['edge_tag'])
        self.assertEqual(self.waiting(), [early, late])
        self.pickup('P2', status=409, error='paper_unavailable')
        self.assertEqual(self.press(), bench)
        late_mark = self.pickup('P3', 'line spacing')
        self.assertEqual((late_mark['paper_id'], late_mark['request_id'], late_mark['mark']),
                         ('P3', 'S2', 'line spacing'))
        self.assertEqual(self.waiting(), [early])
        early_mark = self.pickup('P1', 'page break')
        self.assertEqual((early_mark['paper_id'], early_mark['request_id'], early_mark['mark']),
                         ('P1', 'S1', 'page break'))
        self.assertEqual(self.waiting(), [])
        self.assertEqual([pos['paper_id'] for pos in self.press()['trays']['main']], ['P2'])
        self.assertEqual(self.press()['trays']['aux'], [])
        self.assertEqual(self.order(), formal)
        self.assertEqual(self.sample('S2')['state'], 'collected')
        self.assertEqual(self.press()['count'], 3)

    def test_changed_order(self):
        self.edition()
        self.freeze(self.draft('新稿甲乙丙\n新稿庚辛壬')['revision'])
        self.status('missing', status=404, error='order_not_found')
        before = self.press()
        self.order('bad', page=9, status=404, error='page_not_found')
        self.assertEqual(self.press(), before)
        current = self.order()
        before = self.press()
        for edition, page in (('E2', 2), ('E1', 1)):
            with self.subTest(edition=edition, page=page):
                self.order(edition_id=edition, page=page, status=409, error='order_parameters_changed')
                self.assertEqual(self.status(), current)
                self.assertEqual(self.press(), before)

    def test_loss_after_impression(self):
        self.edition()
        self.reopen(faults={'J': 'after'})
        lost = self.order()
        self.assertEqual((lost['state'], lost['paper_id']), ('pending', None))
        first_bench = self.press()
        self.assertEqual(first_bench['count'], 1)
        original = first_bench['feeds'][0]
        self.assertEqual((original['kind'], original['owner'], original['paper_id']), ('formal', 'J', 'P1'))
        self.assertEqual(self.sample('S1')['paper_id'], 'P2')
        self.pickup('P2')
        self.assertEqual(self.waiting(), [])
        self.receipt(status=404, error='receipt_not_found')
        before = self.press()
        self.assertEqual(before['count'], 2)
        self.assertEqual({feed['text'] for feed in before['feeds']}, {'庚辛壬\n癸'})
        self.reopen()
        resumed = self.order()
        self.assertEqual((resumed['state'], resumed['paper_id']), ('printed', original['paper_id']))
        self.assertEqual(self.press(), before)
        signed = self.deliver(resumed['paper_id'])
        self.assertEqual(signed['paper_id'], original['paper_id'])
        self.assertEqual(self.receipt(), signed)
        self.assertEqual(self.press()['count'], 2)
        self._record_recovery('v5.original_paper', 'after', before, resumed, signed, 'P1', 0)

    def test_loss_before_impression(self):
        self.edition()
        self.reopen(faults={'J': 'before'})
        lost = self.order()
        self.assertEqual((lost['state'], lost['paper_id']), ('pending', None))
        first_bench = self.press()
        self.assertEqual(first_bench['count'], 0)
        self.assertEqual(len(first_bench['actions']), 1)
        stale = first_bench['actions'][0]['action_id']
        self.assertEqual(first_bench['actions'][0]['state'], 'queued')
        for number in (1, 2):
            sample = self.sample(f'S{number}')
            self.assertEqual(sample['paper_id'], f'P{number}')
            self.assertEqual(self.pickup(sample['paper_id'])['request_id'], f'S{number}')
            self.assertEqual(self.status(), lost)
        self.assertEqual(self.waiting(), [])
        self.order('K', status=409, error='press_busy')
        self.deliver('P2', status=409, error='delivery_rejected')
        self.receipt(status=404, error='receipt_not_found')
        before = self.press()
        self.assertEqual(before['count'], 2)
        self.assertEqual([(feed['kind'], feed['text']) for feed in before['feeds']],
                         [('sample', '庚辛壬\n癸'), ('sample', '庚辛壬\n癸')])
        self.reopen()
        self.assertEqual(self.order(), lost)
        self.assertEqual(self.press(), before)
        self.receipt(status=404, error='receipt_not_found')
        retired = self.control(stale, 'retire')
        self.assertEqual((retired['state'], retired['paper_id']), ('retired', None))
        self.assertEqual(self.press()['count'], 2)
        resumed = self.order()
        self.assertEqual((resumed['state'], resumed['paper_id']), ('printed', 'P3'))
        after = self.press()
        self.assertEqual(after['count'], 3)
        self.assertEqual([(feed['paper_id'], feed['owner']) for feed in after['feeds'] if feed['kind'] == 'formal'],
                         [('P3', 'J')])
        self.assertEqual(self.control(stale, 'advance'), retired)
        self.assertEqual(self.press(), after)
        self.assertEqual(self.order(), resumed)
        signed = self.deliver('P3')
        self.assertEqual(self.receipt(), signed)
        self.assertEqual(self.press()['count'], 3)
        self._record_recovery('v6.safe_retry', 'before', before, resumed, signed, 'P3', 1)

    def _record_recovery(self, case_id, fault, before, resumed, signed, expected_paper, expected_extra):
        expected = {'before_feeds': 2, 'state': 'printed', 'paper_id': expected_paper,
                    'extra_feeds': expected_extra, 'formal_feeds': 1}
        after = self.press()
        actual = {'before_feeds': before['count'], 'state': resumed['state'], 'paper_id': resumed['paper_id'],
                  'extra_feeds': after['count'] - before['count'],
                  'formal_feeds': sum(feed['kind'] == 'formal' for feed in after['feeds'])}
        want_receipt = {'order_id': 'J', 'paper_id': expected_paper, 'edition_id': 'E1',
                        'page_number': 2, 'receipt_id': 'R1'}
        self.assertEqual(actual, expected)
        self.assertEqual(signed, want_receipt)
        scenario(case_id, {'order_id': 'J', 'edition_id': 'E1', 'page_number': 2, 'lost_reply': fault},
                 expected, actual, want_receipt, signed,
                 ['orders/dispatch.py', 'orders/resume.py', 'press/queue.py', 'press/settlement.py', 'handover/release.py'],
                 'Count paper in the prescribed two-feed history; P1 is the original in the after case, P3 the first formal feed in the before case')
