from dataclasses import dataclass

from layout.editions import EditionWithdrawn
from layout.page_source import PageSource
from press.queue import PressQueue
from press.settlement import PressSettlement
from press.trays import TrayStore
from proofs.pending import PendingSamples


@dataclass(frozen=True)
class SampleJob:
    request_id: str
    edition_id: str
    page_number: int
    paper_id: str
    state: str


class SampleJobs:
    def __init__(self, pages: PageSource, queue: PressQueue, settlement: PressSettlement,
                 pending: PendingSamples, tray: str = 'main'):
        if tray not in TrayStore.trays:
            raise ValueError('Unknown sample tray')
        self.pages = pages
        self.queue = queue
        self.settlement = settlement
        self.pending = pending
        self.tray = tray

    def print_sample(self, request_id: str, edition_id: str, page_number: int) -> SampleJob:
        # An existing sample request is read back as-is; only a fresh one may not
        # draw from a draft under withdrawal.
        if not self.pending.known(request_id) and self.pages.editions.edition_blocked(edition_id):
            raise EditionWithdrawn(edition_id)
        # A sample's synchronous device action and waiting record commit together.
        with self.queue.db:
            self.queue.db.execute('BEGIN IMMEDIATE')
            sample = self.pending.register_request(request_id, edition_id, page_number)
            if sample.paper_id is None:
                page = self.pages.resolve(edition_id, page_number)
                action = self.queue.enqueue('sample', request_id, page, self.tray)
                result = self.queue.advance(action.action_id)
                paper_id = self.settlement.sample_output(result)
                sample = self.pending.register_output(request_id, paper_id)
            return SampleJob(sample.request_id, sample.edition_id, sample.page_number,
                             sample.paper_id, sample.state)
