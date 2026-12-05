from dataclasses import dataclass

from layout.drafts import Draft
from layout.pagination import PrintPage, paginate


class BlankProof(ValueError):
    pass


@dataclass(frozen=True)
class ProofPreview:
    draft_id: str
    revision: int
    pages: tuple[PrintPage, ...]


def preview_proof(draft: Draft) -> ProofPreview:
    pages = paginate(draft.text, draft.box)
    if not pages:
        raise BlankProof('The proof has no printable pages')
    return ProofPreview(draft.draft_id, draft.revision, pages)
