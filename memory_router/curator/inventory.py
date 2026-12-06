"""Read-side inventory over the Hindsight gateway (scout contract §2–§4).

``load_candidates`` resolves the conventional base document and the optional
CONTRADICTION alt document (404 → ``None``). ``find_related`` wraps recall
(budget ``low``) and drops observations, which Hindsight returns with
``document_id: null``. ``known_ids`` pages ``list_documents`` to collect every
id in the bank.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from memory_router.curator.types import ExistingDoc
from memory_router.hindsight import HindsightGateway

# list_documents caps at 1000 (scout contract §3); page until ``total`` is covered.
_LIST_PAGE_LIMIT = 1000


@dataclass(frozen=True)
class RecallHit:
    document_id: str | None
    text: str
    metadata: dict[str, str]
    score: float | None


def _existing_doc_from_payload(payload: dict[str, Any]) -> ExistingDoc:
    raw_metadata = payload.get("document_metadata")
    metadata = {
        key: value
        for key, value in (raw_metadata or {}).items()
        if isinstance(key, str) and isinstance(value, str)
    }
    content_hash = payload.get("content_hash")
    return ExistingDoc(
        document_id=str(payload.get("id") or ""),
        original_text=str(payload.get("original_text") or ""),
        content_hash=content_hash if isinstance(content_hash, str) else None,
        created_at=str(payload.get("created_at") or ""),
        updated_at=str(payload.get("updated_at") or ""),
        memory_unit_count=int(payload.get("memory_unit_count") or 0),
        metadata=metadata,
    )


class Inventory:
    """Gateway-backed lookups used by the classify step."""

    def __init__(self, gateway: HindsightGateway) -> None:
        self._gateway = gateway

    async def load_candidates(
        self, bank_id: str, doc_id: str, alt_id: str | None = None
    ) -> tuple[ExistingDoc | None, ExistingDoc | None]:
        """Fetch the base document and (when given) the alt document; 404 → None."""
        base_payload = await self._gateway.get_document(bank_id, doc_id)
        base = None if base_payload is None else _existing_doc_from_payload(base_payload)
        alt: ExistingDoc | None = None
        if alt_id is not None:
            alt_payload = await self._gateway.get_document(bank_id, alt_id)
            alt = None if alt_payload is None else _existing_doc_from_payload(alt_payload)
        return (base, alt)

    async def find_related(self, bank_id: str, query: str, *, limit: int = 8) -> list[RecallHit]:
        """Recall with budget ``low``, keeping only results bound to a document."""
        payload = await self._gateway.recall(bank_id, {"query": query, "budget": "low"})
        hits: list[RecallHit] = []
        for result in payload.get("results") or []:
            document_id = result.get("document_id")
            if document_id is None:
                continue  # observations have document_id: null (scout contract §4)
            scores = result.get("scores")
            score = scores.get("final") if isinstance(scores, dict) else None
            if not isinstance(score, (int, float)) or isinstance(score, bool):
                score = None
            hits.append(
                RecallHit(
                    document_id=document_id,
                    text=result["text"],
                    metadata=result.get("metadata") or {},
                    score=score,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    async def known_ids(self, bank_id: str) -> frozenset[str]:
        """Every document id in the bank, paginating list_documents(limit=1000)."""
        ids: set[str] = set()
        offset = 0
        while True:
            page = await self._gateway.list_documents(
                bank_id, limit=_LIST_PAGE_LIMIT, offset=offset
            )
            items = page.get("items") or []
            for item in items:
                document_id = item.get("id")
                if isinstance(document_id, str) and document_id:
                    ids.add(document_id)
            offset += len(items)
            total = page.get("total")
            if not items or (isinstance(total, int) and offset >= total):
                return frozenset(ids)
