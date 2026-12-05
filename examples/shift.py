import json
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from handover.http_api import build_server


@contextmanager
def open_shift(directory):
    with build_server(directory, fixture=True) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        client = build_opener(ProxyHandler({}))
        address = f'http://127.0.0.1:{server.server_port}'

        def request(method, path, body=None):
            payload = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
            req = Request(address + path, data=payload, method=method,
                          headers={'Content-Type': 'application/json'})
            with client.open(req, timeout=5) as response:
                return json.load(response)

        try:
            yield request
        finally:
            server.shutdown()
            thread.join()


def main():
    example = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='print-room-demo-') as directory:
        with open_shift(directory) as request:
            draft = request('PUT', '/drafts/book', example['draft'])
            preview = request('GET', f"/drafts/book/revisions/{draft['revision']}/preview")
            edition = request('POST', '/editions', {'draft_id': 'book', 'revision': draft['revision']})
            source = {'edition_id': edition['edition_id']}
            sample = request('POST', '/samples', source | example['proof_request'])
            mark = request('POST', f"/samples/{sample['paper_id']}/pickup", {'mark': example['inspection_mark']})
            order = request('POST', '/orders', source | example['print_request'])
            receipt_path = f"/orders/{order['order_id']}"
            signed = request('POST', receipt_path + '/deliver', {'paper_id': order['paper_id']})
            bench = request('GET', '/_press')
            draft_after = request('PUT', '/drafts/book', example['draft'] | {'text': example['revised_text']})
            request('POST', '/editions', {'draft_id': 'book', 'revision': draft_after['revision']})
        with open_shift(directory) as request:
            recovered = request('GET', receipt_path + '/receipt')
            unchanged = request('GET', '/_press')
    expected = ['甲乙丙\n丁戊己', '庚辛壬\n癸', '子丑寅\n卯']
    actual = [page['text'] for page in edition['pages']]
    expected_delivery = {'sample_text': '庚辛壬\n癸', 'formal_text': '庚辛壬\n癸',
                         'receipt': {'order_id': 'J', 'paper_id': 'P2', 'edition_id': 'E1',
                                     'page_number': 2, 'receipt_id': 'R1'}, 'feeds': 2}
    sample_feed, formal_feed = bench['feeds']
    actual_delivery = {'sample_text': sample_feed['text'], 'formal_text': formal_feed['text'],
                       'receipt': recovered, 'feeds': unchanged['count']}
    if actual != expected or preview['pages'] != edition['pages'] or actual_delivery != expected_delivery:
        raise RuntimeError('Shift output did not match the printed example')
    if (mark['paper_id'], mark['mark']) != (sample_feed['paper_id'], example['inspection_mark']):
        raise RuntimeError('Inspection was not attached to the sample paper')
    if signed != recovered or bench != unchanged:
        raise RuntimeError('Reopening changed the signed delivery or device history')
    print(json.dumps({'edition': edition, 'sample_inspection': mark, 'receipt': recovered}, ensure_ascii=False))
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v1.grid_wrap', 'input': example['draft'], 'expected': expected, 'actual': actual,
        'downstream_expected': expected_delivery, 'downstream_actual': actual_delivery,
        'code_paths': ['layout/pagination.py', 'layout/editions.py', 'proofs/jobs.py',
                       'orders/dispatch.py', 'press/journal.py', 'handover/history.py'],
        'oracle': 'Split the three written lines in groups of three code points and count one sample feed and one formal feed',
    }, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
