from tests.support import RoomCase, SHIFT


class TestHandover(RoomCase):
    def test_proof_rejected(self):
        self.edition()
        sample = self.sample('S1')
        mine = self.order()
        other = self.order('K')
        before = self.press()
        self.assertEqual({feed['text'] for feed in before['feeds']}, {'庚辛壬\n癸'})
        for wrong in (sample['paper_id'], other['paper_id']):
            with self.subTest(paper_id=wrong):
                self.deliver(wrong, status=409, error='delivery_rejected')
                self.receipt(status=404, error='receipt_not_found')
                self.assertEqual(self.press(), before)
                self.assertEqual(self.status(), mine)
        receipt = self.deliver(mine['paper_id'])
        self.assertEqual((receipt['paper_id'], receipt['order_id']), (mine['paper_id'], 'J'))
        self.assertEqual(self.receipt(), receipt)
        remaining = self.press()['trays']['main']
        self.assertEqual([item['paper_id'] for item in remaining], [sample['paper_id'], other['paper_id']])
        self.assertEqual(self.press()['count'], 3)

    def test_frozen_receipt(self):
        old = self.edition()
        formal = self.order()
        self.receipt(status=404, error='receipt_not_found')
        original = self.deliver(formal['paper_id'])
        self.assertEqual(original, {'order_id': 'J', 'paper_id': 'P1', 'edition_id': 'E1',
                                    'page_number': 2, 'receipt_id': 'R1'})
        draft = self.draft(SHIFT['revised_text'])
        new = self.freeze(draft['revision'])
        self.assertNotEqual(new['edition_id'], old['edition_id'])
        self.assertNotEqual(new['pages'][1]['digest'], old['pages'][1]['digest'])
        old_device = self.press()
        self.reopen()
        self.assertEqual(self.request('GET', '/drafts/book'), draft)
        self.assertEqual(self.request('GET', '/editions/E1'), old)
        self.assertEqual(self.request('GET', '/editions/E2'), new)
        self.assertEqual(self.status(), formal)
        self.assertEqual(self.receipt(), original)
        self.assertEqual(self.deliver(formal['paper_id']), original)
        self.assertEqual(self.order(), formal)
        self.deliver('P9', status=409, error='delivery_rejected')
        self.assertEqual(self.receipt(), original)
        self.assertEqual(self.press(), old_device)
