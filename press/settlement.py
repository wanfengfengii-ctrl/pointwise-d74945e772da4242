from dataclasses import dataclass

from layout.page_source import FrozenPage
from press.journal import PressJournal
from press.queue import PressAction, PressQueue
from press.trays import TrayStore


@dataclass(frozen=True)
class PressReport:
    outcome: str
    paper_id: str | None = None


class PressSettlement:
    def __init__(self, queue: PressQueue, journal: PressJournal, trays: TrayStore,
                 reply_faults: dict[str, str] | None = None):
        self.queue = queue
        self.journal = journal
        self.trays = trays
        self.reply_faults = dict(reply_faults or {})
        if any(mode not in ('before', 'after') for mode in self.reply_faults.values()):
            raise ValueError('Invalid press reply fixture')
        queue.db.execute('''
            CREATE TABLE IF NOT EXISTS withdrawn_press_editions (
                edition_id TEXT PRIMARY KEY
            )
        ''')

    def edition_withdrawn(self, edition_id: str) -> bool:
        return self.queue.db.execute(
            'SELECT 1 FROM withdrawn_press_editions WHERE edition_id = ?', (edition_id,)
        ).fetchone() is not None

    def report(self, intent_id: int, order_id: str, page: FrozenPage) -> PressReport | None:
        # A late or replayed dispatch may never draw paper from a withdrawn edition,
        # nor write that edition's body back into the press library.
        if self.edition_withdrawn(page.edition_id):
            return PressReport('pending')
        # The device commits independently before the caller sees any reply.
        with self.queue.db:
            self.queue.db.execute('BEGIN IMMEDIATE')
            action = self.queue.by_intent(intent_id)
            if action is not None:
                return self._inspect(action, order_id, page)
            action = self.queue.enqueue(
                'formal', order_id, page, 'main', edge_tag=f'formal:{intent_id}', intent_id=intent_id,
            )
            fault = self.reply_faults.get(order_id)
            if fault != 'before':
                action = self.queue.advance(action.action_id)
            result = None if fault else self._inspect(action, order_id, page)
        if fault:
            del self.reply_faults[order_id]
        return result

    def inspect(self, intent_id: int, order_id: str, page: FrozenPage) -> PressReport:
        with self.queue.db:
            self.queue.db.execute('BEGIN')
            action = self.queue.by_intent(intent_id)
            if action is None:
                return PressReport('pending')
            return self._inspect(action, order_id, page)

    def withdraw_edition(self, edition_id: str) -> None:
        """Forget one edition's body and bar any late or replayed dispatch."""
        self.queue.db.execute(
            'INSERT INTO withdrawn_press_editions(edition_id) VALUES (?) '
            'ON CONFLICT(edition_id) DO NOTHING', (edition_id,),
        )
        self.queue.db.execute(
            "UPDATE press_actions SET page_text = '' WHERE edition_id = ?", (edition_id,),
        )
        self.queue.db.execute(
            "UPDATE press_actions SET state = 'retired' "
            "WHERE edition_id = ? AND state = 'queued'", (edition_id,),
        )
        self.journal.db.execute(
            "UPDATE feeds SET page_text = '' WHERE edition_id = ?", (edition_id,),
        )

    def sample_output(self, action: PressAction) -> str:
        if action.kind != 'sample' or not self._evidence_matches(action):
            raise RuntimeError('Sample output has no matching device evidence')
        return action.paper_id

    def _inspect(self, action: PressAction, order_id: str, page: FrozenPage) -> PressReport:
        if (action.kind, action.owner, action.page) != ('formal', order_id, page):
            return PressReport('pending')
        if action.state == 'retired':
            return PressReport('unprinted')
        if self._evidence_matches(action):
            return PressReport('printed', action.paper_id)
        return PressReport('pending')

    def _evidence_matches(self, action: PressAction) -> bool:
        if action.state != 'printed' or action.paper_id is None:
            return False
        record = self.journal.find_sheet(action.paper_id)
        position = self.trays.find(action.paper_id)
        page = action.page
        return (
            record is not None and position is not None
            and (record.action_id, record.kind, record.owner) == (action.action_id, action.kind, action.owner)
            and (record.edition_id, record.page_number, record.text, record.digest)
            == (page.edition_id, page.page_number, page.text, page.digest)
            and (position.kind, position.owner, position.tray) == (action.kind, action.owner, action.tray)
            and not position.taken and position.edge_tag == action.edge_tag
        )
