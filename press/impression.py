from __future__ import annotations

from typing import TYPE_CHECKING

from press.journal import FeedRecord, PressJournal
from press.trays import TrayStore

if TYPE_CHECKING:
    from press.queue import PressAction


class ImpressionEngine:
    def __init__(self, journal: PressJournal, trays: TrayStore):
        self.journal = journal
        self.trays = trays

    def feed(self, action: PressAction) -> FeedRecord:
        if action.state != 'queued':
            raise RuntimeError('Only a queued action can feed paper')
        record = self.journal.record_feed(action.action_id, action.kind, action.owner, action.page)
        self.trays.place(record.paper_id, action.tray, action.kind, action.owner, action.edge_tag)
        return record
