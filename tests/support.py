import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from handover.http_api import build_server


SHIFT = json.loads((Path(__file__).resolve().parents[1] / 'examples' / 'shift.json').read_text(encoding='utf-8'))


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False, sort_keys=True))


class RoomCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='print-room-tests-')
        self.addCleanup(scratch.cleanup)
        self.data_dir = scratch.name
        self.server = None
        self.addCleanup(self.stop)
        self.client = build_opener(ProxyHandler({}))
        self.reopen()

    def reopen(self, *, faults=None, sample_tray='main'):
        self.stop()
        self.server = build_server(self.data_dir, fixture=True, reply_faults=faults, sample_tray=sample_tray)
        self.base_url = f'http://127.0.0.1:{self.server.server_port}'
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.worker.start()

    def stop(self):
        if self.server is None:
            return
        self.server.shutdown()
        self.worker.join(timeout=5)
        self.server.server_close()
        self.server = None
        self.assertFalse(self.worker.is_alive(), 'HTTP thread did not stop')

    def request(self, method, path, body=None, *, status=200, error=None):
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        req = Request(self.base_url + path, data=payload, method=method,
                      headers={'Content-Type': 'application/json'})
        try:
            response = self.client.open(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            result = json.load(response)
            self.assertEqual(response.code, status, (method, path, result))
        if error is not None:
            self.assertEqual(result['error'], error)
        return result

    def draft(self, text=None, *, width=None, lines=None, **response):
        defaults = SHIFT['draft']
        return self.request('PUT', '/drafts/book', {
            'text': defaults['text'] if text is None else text,
            'width': defaults['width'] if width is None else width,
            'lines_per_page': defaults['lines_per_page'] if lines is None else lines,
        }, **({'status': 201} | response))

    def freeze(self, revision=1, **response):
        return self.request('POST', '/editions', {'draft_id': 'book', 'revision': revision},
                            **({'status': 201} | response))

    def edition(self):
        return self.freeze(self.draft()['revision'])

    def sample(self, request_id, edition_id='E1', page=2, **response):
        return self.request('POST', '/samples', {
            'request_id': request_id, 'edition_id': edition_id, 'page_number': page,
        }, **response)

    def pickup(self, paper_id, mark='page and grid checked', **response):
        return self.request('POST', f'/samples/{paper_id}/pickup', {'mark': mark}, **response)

    def order(self, order_id='J', edition_id='E1', page=2, **response):
        return self.request('POST', '/orders', {
            'order_id': order_id, 'edition_id': edition_id, 'page_number': page,
        }, **response)

    def status(self, order_id='J', **response):
        return self.request('GET', f'/orders/{order_id}', **response)

    def press(self):
        return self.request('GET', '/_press')

    def control(self, action_id, operation):
        return self.request('POST', f'/_press/actions/{action_id}/{operation}', {})

    def waiting(self):
        return self.request('GET', '/samples/waiting')

    def deliver(self, paper_id, order_id='J', **response):
        return self.request('POST', f'/orders/{order_id}/deliver', {'paper_id': paper_id}, **response)

    def receipt(self, order_id='J', **response):
        return self.request('GET', f'/orders/{order_id}/receipt', **response)
