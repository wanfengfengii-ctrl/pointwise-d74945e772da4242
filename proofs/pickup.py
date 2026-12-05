from press.trays import PaperUnavailable, TrayStore
from proofs.marks import InspectionMark, MarkStore
from proofs.pending import PendingSamples


class SamplePickup:
    def __init__(self, pending: PendingSamples, marks: MarkStore, trays: TrayStore):
        self.pending = pending
        self.marks = marks
        self.trays = trays

    def collect(self, paper_id: str, mark: str) -> InspectionMark:
        with self.pending.db:
            self.pending.db.execute('BEGIN IMMEDIATE')
            sample = self.pending.find_by_sheet(paper_id)
            if sample is None:
                raise PaperUnavailable(paper_id)
            if sample.state == 'collected':
                inspection = self.marks.read(paper_id)
                if inspection is None:
                    raise RuntimeError('Collected sample has no inspection')
                return inspection
            position = self.trays.take_sample(paper_id, sample.request_id)
            inspection = self.marks.record(InspectionMark(
                position.paper_id, sample.request_id, sample.edition_id, sample.page_number, mark,
            ))
            self.pending.complete_pickup(position.paper_id)
            return inspection
