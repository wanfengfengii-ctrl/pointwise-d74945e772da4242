import argparse
import json
import re
import sqlite3
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from handover.checks import DeliveryRejected, HandoverCheck
from handover.history import ReceiptHistory, ReceiptNotFound
from handover.receipts import ReceiptStore
from handover.release import HandoverRelease
from layout.drafts import (
    DraftEditsClosed,
    DraftNotFound,
    DraftStore,
    DraftWithdrawn,
)
from layout.editions import (
    EditionWithdrawn,
    EditionNotFound,
    EditionStore,
)
from layout.page_source import PageNotFound, PageSource
from layout.pagination import InvalidPageLayout, PageLayout
from layout.proofs import BlankProof, preview_proof
from orders.attempts import AttemptStore
from orders.dispatch import OrderDispatcher
from orders.intake import OrderIntake, OrderParameterMismatch, PressBusy
from orders.resume import OrderResumer
from orders.status import OrderNotFound, OrderStore
from press.impression import ImpressionEngine
from press.journal import PressJournal
from press.queue import PressActionNotFound, PressQueue
from press.settlement import PressSettlement
from press.trays import PaperUnavailable, TrayStore
from proofs.jobs import SampleJobs
from proofs.marks import MarkStore
from proofs.pending import PendingSamples, SampleParameterMismatch
from proofs.pickup import SamplePickup
from withdrawals.errors import (
    WithdrawalClosed,
    WithdrawalNotFound,
    WithdrawalParameterMismatch,
)
from withdrawals.service import WithdrawalService
from withdrawals.store import WithdrawalStore


class BadRequest(ValueError):
    pass


class RouteNotFound(LookupError):
    pass


ERRORS = {
    BadRequest: (400, 'bad_request'),
    InvalidPageLayout: (400, 'invalid_box'),
    BlankProof: (422, 'blank_proof'),
    DraftNotFound: (404, 'draft_not_found'),
    EditionNotFound: (404, 'edition_not_found'),
    PageNotFound: (404, 'page_not_found'),
    OrderNotFound: (404, 'order_not_found'),
    ReceiptNotFound: (404, 'receipt_not_found'),
    PressActionNotFound: (404, 'press_action_not_found'),
    RouteNotFound: (404, 'route_not_found'),
    WithdrawalNotFound: (404, 'withdrawal_not_found'),
    DraftWithdrawn: (410, 'draft_withdrawn'),
    WithdrawalClosed: (409, 'withdrawal_in_progress'),
    EditionWithdrawn: (409, 'edition_withdrawn'),
    DraftEditsClosed: (409, 'draft_withdrawn'),
    OrderParameterMismatch: (409, 'order_parameters_changed'),
    SampleParameterMismatch: (409, 'sample_parameters_changed'),
    WithdrawalParameterMismatch: (409, 'withdrawal_parameters_changed'),
    PressBusy: (409, 'press_busy'),
    DeliveryRejected: (409, 'delivery_rejected'),
    PaperUnavailable: (409, 'paper_unavailable'),
}
CLIENT_ERRORS = tuple(ERRORS)
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
MAX_BODY = 1024 * 1024


def identifier(value: object) -> str:
    if not isinstance(value, str) or IDENTIFIER.fullmatch(value) is None:
        raise BadRequest('Invalid identifier')
    return value


def positive(value: object) -> int:
    if type(value) is not int or value < 1:
        raise BadRequest('Expected a positive integer')
    return value


def path_number(value: str) -> int:
    if not value.isascii() or not value.isdigit() or len(value) > 19:
        raise BadRequest('Invalid number in path')
    number = positive(int(value))
    if number >= 2**63:
        raise BadRequest('Number in path is out of range')
    return number


def text_field(body: dict, key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str):
        raise BadRequest(f'{key} must be a string')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise BadRequest(f'{key} must contain valid Unicode') from exc
    return value


def show_pages(proof) -> dict:
    result = asdict(proof)
    result['pages'] = [{**asdict(page), 'text': page.text} for page in proof.pages]
    return result


class PrintRoom:
    def __init__(self, office, device, sample_tray, reply_faults, fixture):
        self.office = office
        self.device = device
        self.fixture = fixture
        self.drafts = DraftStore(office)
        self.editions = EditionStore(office)
        pages = PageSource(self.editions)
        self.orders = OrderStore(office)
        self.attempts = AttemptStore(office)
        self.journal = PressJournal(device)
        self.trays = TrayStore(device)
        self.queue = PressQueue(device, ImpressionEngine(self.journal, self.trays))
        self.settlement = PressSettlement(self.queue, self.journal, self.trays, reply_faults)
        self.pending = PendingSamples(device)
        self.samples = SampleJobs(pages, self.queue, self.settlement, self.pending, sample_tray)
        self.pickup = SamplePickup(self.pending, MarkStore(device), self.trays)
        self.intake = OrderIntake(pages, self.orders)
        self.resume = OrderResumer(OrderDispatcher(pages, self.orders, self.attempts, self.settlement))
        receipts = ReceiptStore(office)
        self.release = HandoverRelease(HandoverCheck(self.orders, self.journal, self.trays), receipts, self.trays)
        self.history = ReceiptHistory(receipts)
        self.withdrawals = WithdrawalService(
            self.drafts, self.editions, self.orders, self.attempts,
            self.settlement, WithdrawalStore(office),
        )

    def close(self):
        try:
            self.office.close()
        finally:
            self.device.close()

    def select_proof(self, draft_id, revision):
        if self.drafts.withdrawn(draft_id):
            raise DraftWithdrawn(draft_id)
        return preview_proof(self.drafts.load_revision(draft_id, revision))

    def read_edition(self, edition_id):
        if not self.editions.withdrawn(edition_id):
            return show_pages(self.editions.load(identifier(edition_id)))
        materialized = self.editions.load_metadata(identifier(edition_id))
        return {
            'edition_id': materialized.edition_id,
            'draft_id': materialized.draft_id,
            'revision': materialized.revision,
            'pages': [asdict(page) for page in materialized.pages]
        }

    def freeze(self, draft_id, revision):
        if self.drafts.withdrawn(draft_id):
            raise DraftEditsClosed(draft_id)
        proof = self.select_proof(draft_id, revision)
        return show_pages(self.editions.freeze(proof))

    def read_press(self):
        with self.device:
            self.device.execute('BEGIN')
            return {
                'count': self.journal.count_feeds(),
                'actions': [asdict(action) for action in self.queue.actions()],
                'feeds': [{**asdict(feed), 'paper_id': feed.paper_id} for feed in self.journal.records()],
                'trays': {tray: [asdict(position) for position in self.trays.inventory(tray)]
                          for tray in self.trays.trays},
            }

    def control_press(self, action_id, operation):
        if operation not in ('advance', 'retire'):
            raise RouteNotFound(operation)
        with self.device:
            self.device.execute('BEGIN IMMEDIATE')
            if operation == 'advance':
                return self.queue.advance(action_id)
            return self.queue.retire(action_id)


class PrintRoomHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle('GET')

    def do_PUT(self):
        self._handle('PUT')

    def do_POST(self):
        self._handle('POST')

    def log_message(self, format, *args):
        if not self.server.room.fixture:
            super().log_message(format, *args)

    def _handle(self, method):
        try:
            path = urlsplit(self.path)
        except ValueError:
            self._send(400, {'error': 'bad_request', 'message': 'Invalid request target'})
            return
        parts = tuple(unquote(part) for part in path.path.strip('/').split('/'))
        try:
            body = self._read_body() if method in ('POST', 'PUT') else {}
            status, data = self._route(method, parts, body)
        except CLIENT_ERRORS as exc:
            status, error = ERRORS[type(exc)]
            data = {'error': error, 'message': str(exc)}
        self._send(status, data)

    def _read_body(self):
        if self.headers.get('Transfer-Encoding') is not None:
            raise BadRequest('Expected a JSON body with Content-Length')
        length = self.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,10}', length) or not 0 < int(length) <= MAX_BODY:
            raise BadRequest('Invalid JSON body length')
        if self.headers.get_content_type() != 'application/json':
            raise BadRequest('Expected application/json')
        try:
            body = json.loads(self.rfile.read(int(length)).decode('utf-8'))
        except (ValueError, RecursionError) as exc:
            raise BadRequest('Invalid JSON body') from exc
        if not isinstance(body, dict):
            raise BadRequest('Expected a JSON object')
        return body

    def _send(self, status, data):
        payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _route(self, method, parts, body):
        room = self.server.room
        match method, parts:
            case 'PUT', ('drafts', draft_id):
                box = PageLayout(body.get('width'), body.get('lines_per_page'))
                draft = room.drafts.save_revision(identifier(draft_id), text_field(body, 'text'), box)
                return 201, asdict(draft)
            case 'GET', ('drafts', draft_id):
                return 200, asdict(room.drafts.load_revision(identifier(draft_id)))
            case 'GET', ('drafts', draft_id, 'revisions', revision, 'preview'):
                proof = room.select_proof(identifier(draft_id), path_number(revision))
                return 200, show_pages(proof)
            case 'POST', ('editions',):
                proof = room.freeze(identifier(body.get('draft_id')), positive(body.get('revision')))
                return 201, proof
            case 'GET', ('editions', edition_id):
                return 200, room.read_edition(edition_id)
            case 'POST', ('samples',):
                sample = room.samples.print_sample(identifier(body.get('request_id')),
                                                   identifier(body.get('edition_id')),
                                                   positive(body.get('page_number')))
                return 200, asdict(sample)
            case 'GET', ('samples', 'waiting'):
                return 200, [asdict(item) for item in room.pending.list_waiting()]
            case 'POST', ('samples', paper_id, 'pickup'):
                mark = text_field(body, 'mark')
                if not mark.strip():
                    raise BadRequest('A pickup requires a nonblank mark')
                return 200, asdict(room.pickup.collect(identifier(paper_id), mark))
            case 'POST', ('orders',):
                order = room.intake.accept(identifier(body.get('order_id')),
                                          identifier(body.get('edition_id')),
                                          positive(body.get('page_number')))
                return 200, asdict(room.resume.resume(order.order_id))
            case 'GET', ('orders', order_id):
                return 200, asdict(room.orders.require(identifier(order_id)))
            case 'POST', ('orders', order_id, 'deliver'):
                receipt = room.release.deliver(identifier(order_id), identifier(body.get('paper_id')))
                return 200, asdict(receipt)
            case 'GET', ('orders', order_id, 'receipt'):
                return 200, asdict(room.history.lookup(identifier(order_id)))
            case 'POST', ('withdrawals',):
                withdrawal, status = room.withdrawals.request(
                    identifier(body.get('withdrawal_id')), identifier(body.get('draft_id')))
                return status, asdict(withdrawal)
            case 'GET', ('withdrawals', withdrawal_id):
                withdrawal, status = room.withdrawals.lookup(identifier(withdrawal_id))
                return status, asdict(withdrawal)
            case 'GET', ('_press',) if room.fixture:
                return 200, room.read_press()
            case 'POST', ('_press', 'actions', action_id, operation) if room.fixture:
                return 200, asdict(room.control_press(path_number(action_id), operation))
        raise RouteNotFound(self.path)


class PrintRoomServer(HTTPServer):
    def __init__(self, address, room):
        self.room = room
        super().__init__(address, PrintRoomHandler)

    def server_close(self):
        try:
            super().server_close()
        finally:
            self.room.close()


def build_server(data_dir, host='127.0.0.1', port=0, *, sample_tray='main',
                 fixture=False, reply_faults=None):
    if reply_faults and not fixture:
        raise ValueError('Reply faults require fixture mode')
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    office = sqlite3.connect(root / 'office.sqlite3', check_same_thread=False)
    device = None
    try:
        device = sqlite3.connect(root / 'press.sqlite3', check_same_thread=False)
        for db in (office, device):
            db.execute('PRAGMA foreign_keys = ON')
        room = PrintRoom(office, device, sample_tray, reply_faults, fixture)
    except BaseException:
        office.close()
        if device is not None:
            device.close()
        raise
    return PrintRoomServer((host, port), room)


def serve():
    parser = argparse.ArgumentParser(description='Community print room JSON service')
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--sample-tray', choices=TrayStore.trays, default='main')
    args = parser.parse_args()
    with build_server(args.data_dir, port=args.port, sample_tray=args.sample_tray) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    serve()
