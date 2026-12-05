import hashlib

from tests.support import RoomCase, SHIFT, scenario


class TestProof(RoomCase):
    def test_frozen_pagination(self):
        draft = self.draft()
        preview = self.request('GET', '/drafts/book/revisions/1/preview')
        expected_lines = [['甲乙丙', '丁戊己'], ['庚辛壬', '癸'], ['子丑寅', '卯']]
        expected_pages = [
            {'number': number, 'lines': lines, 'text': '\n'.join(lines),
             'digest': hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()}
            for number, lines in enumerate(expected_lines, 1)
        ]
        self.assertEqual(preview['revision'], draft['revision'])
        self.assertEqual(preview['pages'], expected_pages)
        self.assertNotIn('edition_id', preview)
        edited = self.draft(SHIFT['revised_text'])
        old = self.freeze(draft['revision'])
        new = self.freeze(edited['revision'])
        self.assertEqual(old['pages'], expected_pages)
        self.assertNotEqual(new['pages'][1]['text'], old['pages'][1]['text'])
        self.assertEqual(self.request('GET', f"/editions/{old['edition_id']}"), old)

        before = self.press()
        self.sample('bad', edition_id=old['edition_id'], page=9, status=404, error='page_not_found')
        self.sample('bad', edition_id='E99', status=404, error='edition_not_found')
        self.assertEqual(self.press(), before)
        self.assertEqual(self.waiting(), [])
        sample = self.sample('S1', edition_id=old['edition_id'])
        self.assertEqual(self.waiting(), [sample])
        feed = self.press()['feeds'][0]
        downstream = {key: feed[key] for key in ('paper_id', 'edition_id', 'page_number', 'text', 'digest')}
        expected_feed = {'paper_id': 'P1', 'edition_id': 'E1', 'page_number': 2,
                         'text': '庚辛壬\n癸', 'digest': expected_pages[1]['digest']}
        self.assertEqual(downstream, expected_feed)
        mark = self.pickup(sample['paper_id'], 'correct page break')
        self.assertEqual(mark, {'paper_id': 'P1', 'request_id': 'S1', 'edition_id': 'E1',
                                'page_number': 2, 'mark': 'correct page break'})
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.press()['trays']['main'], [])
        self.assertEqual(self.pickup('P1', 'repeat pickup'), mark)
        self.assertEqual(self.press()['count'], 1)
        scenario('v1.frozen_source', {'draft': SHIFT['draft'], 'revision': 1, 'sample_page': 2},
                 expected_pages, old['pages'], expected_feed, downstream,
                 ['layout/pagination.py', 'layout/editions.py', 'layout/page_source.py', 'proofs/jobs.py', 'press/journal.py'],
                 'Hand-split three source lines at three code points, grouped two per page; independent hashlib on known page text')

    def test_blank_edition(self):
        for text in ('', ' \t\r\n \r\n\t'):
            with self.subTest(text=text):
                draft = self.draft(text)
                revision = draft['revision']
                self.request('GET', f'/drafts/book/revisions/{revision}/preview',
                             status=422, error='blank_proof')
                self.freeze(revision, status=422, error='blank_proof')
        for box in ({'width': 0}, {'lines': 0}, {'width': True}, {'lines': 1.5}):
            with self.subTest(box=box):
                self.draft('正文', **box, status=400, error='invalid_box')
        self.request('GET', '/editions/E1', status=404, error='edition_not_found')
        self.assertEqual(self.press()['count'], 0)
        self.assertEqual(self.waiting(), [])
        draft = self.draft('\r\n\r\n 甲\t乙\r\n\r丙', width=4, lines=2)
        valid = self.freeze(draft['revision'])
        self.assertEqual(valid['edition_id'], 'E1')
        self.assertEqual([page['lines'] for page in valid['pages']], [[' 甲 乙', ''], ['丙']])
        self.assertEqual([page['number'] for page in valid['pages']], [1, 2])
        self.assertEqual(valid['pages'][0]['text'], ' 甲 乙\n')
