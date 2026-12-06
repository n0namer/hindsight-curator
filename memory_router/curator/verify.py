"""Readback verification for the Knowledge Curator.

After a retain the curator must prove the write actually landed: the document
exists, carries the new content and origin metadata, and recall reflects the
change — the current value is retrievable and a replaced stale value is gone
(ACCEPTANCE-MATRIX.md S01/S03/S06/S16). Async writes are only verifiable after
the upstream operation completes: the document may 404 until then (scout
contract §11), so the operation is polled first.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from memory_router.curator.types import Decision, IngestRequest, Readback
from memory_router.hindsight import HindsightGateway

# Poll cadences and windows. Async operations finish in ~5-15 s (S16, scout
# contract §11), so the operation wait is capped at 60 s regardless of the
# configured readback timeout; a replaced stale value gets the same window to
# disappear from recall (S03).
_OPERATION_POLL_SECONDS = 0.5
_OPERATION_WAIT_MS = 60_000
_DOCUMENT_POLL_SECONDS = 0.5
_DOCUMENT_WAIT_SECONDS = 2.0
_STALE_POLL_SECONDS = 1.0
_STALE_WAIT_SECONDS = 60.0

_RECALL_BODY: dict[str, Any] = {"budget": "high", "max_tokens": 4096}
_DIGIT = re.compile(r"\d")
_LITERAL_EDGE_CHARS = ".,;:!?()[]{}<>\"'`"
_OPERATION_TERMINAL = frozenset({"completed", "failed", "cancelled"})


class CuratorVerifier:
    """Verifies a curator write by reading the document and recall back."""

    def __init__(self, gateway: HindsightGateway, *, timeout_ms: int = 10_000) -> None:
        self.gateway = gateway
        self.timeout_ms = timeout_ms

    async def verify(
        self,
        bank_id: str,
        req: IngestRequest,
        decision: Decision,
        *,
        operation_id: str | None = None,
    ) -> Readback:
        """Check the write described by ``decision`` against upstream state.

        ``checked`` lists the performed checks that passed, in frozen order;
        skipped checks (recall_current without a digit literal or without a
        recall query) are absent, and failing checks are reported via
        ``details`` instead. In async mode (``operation_id`` given) the upstream
        operation is awaited first and its id is always recorded in
        ``details``.
        """
        details: dict[str, Any] = {}
        if decision.document_id is None:
            return Readback(ok=False, checked=[], document={}, details=details)
        document_id = decision.document_id
        if operation_id is not None:
            details["operation_id"] = operation_id
            status = await self._wait_for_operation(bank_id, operation_id)
            if status != "completed":
                details["operation_status"] = status
                return Readback(ok=False, checked=[], document={}, details=details)
        doc = await self._wait_for_document(bank_id, document_id)
        if doc is None:
            details["document_exists"] = "missing"
            return Readback(ok=False, checked=[], document={}, details=details)
        checked = ["document_exists"]
        ok = True
        original_text = str(doc.get("original_text") or "")
        if req.text.strip() in original_text:
            checked.append("content_match")
        else:
            ok = False
            details["content_match"] = "mismatch"
        if self._metadata_matches(doc, req):
            checked.append("metadata_match")
        else:
            ok = False
            details["metadata_match"] = "mismatch"
        current_literal = _first_digit_literal(req.text)
        if current_literal is not None and decision.recall_query:
            texts = await self._recall_texts(bank_id, decision.recall_query, document_id)
            if _any_contains(texts, current_literal):
                checked.append("recall_current_present")
            else:
                ok = False
                details["recall_current_present"] = "absent"
        if decision.stale_literal is not None:
            if await self._wait_stale_gone(bank_id, decision, document_id):
                checked.append("recall_stale_absent")
            else:
                ok = False
                details["recall_stale_absent"] = "still_present"
        return Readback(ok=ok, checked=checked, document=_document_payload(doc), details=details)

    async def _wait_for_operation(self, bank_id: str, operation_id: str) -> str:
        """Poll the async retain operation; returns its terminal (or last) status."""
        cap_ms = max(self.timeout_ms, _OPERATION_WAIT_MS)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + cap_ms / 1000.0
        while True:
            operation = await self.gateway.get_operation(bank_id, operation_id)
            status = str(operation["status"]) if operation is not None else ""
            if status in _OPERATION_TERMINAL:
                return status
            if loop.time() >= deadline:
                return status or "not_found"
            await asyncio.sleep(_OPERATION_POLL_SECONDS)

    async def _wait_for_document(self, bank_id: str, document_id: str) -> dict[str, Any] | None:
        """GET the document; sync writes are visible immediately, allow ~2 s of lag."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _DOCUMENT_WAIT_SECONDS
        while True:
            doc = await self.gateway.get_document(bank_id, document_id)
            if doc is not None:
                return doc
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(_DOCUMENT_POLL_SECONDS)

    async def _wait_stale_gone(self, bank_id: str, decision: Decision, document_id: str) -> bool:
        """Poll recall (≤60 s, 1 s steps) until no hit of this document carries the stale literal."""
        stale_literal = decision.stale_literal
        if stale_literal is None:
            return True
        query = decision.recall_query or stale_literal
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _STALE_WAIT_SECONDS
        while True:
            texts = await self._recall_texts(bank_id, query, document_id)
            if not _any_contains(texts, stale_literal):
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(_STALE_POLL_SECONDS)

    async def _recall_texts(self, bank_id: str, query: str, document_id: str) -> list[str]:
        """Texts of recall results belonging to ``document_id`` (observations have none)."""
        response = await self.gateway.recall(bank_id, {"query": query, **_RECALL_BODY})
        return [
            str(result.get("text") or "")
            for result in response.get("results") or []
            if isinstance(result, dict) and result.get("document_id") == document_id
        ]

    @staticmethod
    def _metadata_matches(doc: dict[str, Any], req: IngestRequest) -> bool:
        metadata = doc.get("document_metadata")
        if not isinstance(metadata, dict):
            return False
        return (
            metadata.get("source_ref") == req.source_ref
            and metadata.get("observed_at") == req.observed_at
            and str(metadata.get("revision")) == req.revision
        )


def _any_contains(texts: list[str], literal: str) -> bool:
    needle = literal.casefold()
    return any(needle in text.casefold() for text in texts)


def _first_digit_literal(text: str) -> str | None:
    """First whitespace token of ``text`` containing a digit, minus edge punctuation.

    Recall returns LLM-reformatted text ("…port 9090" without the trailing
    period), so the salient literal is compared token-wise
    (ACCEPTANCE-MATRIX.md §6).
    """
    for token in text.split():
        if _DIGIT.search(token):
            literal = token.strip(_LITERAL_EDGE_CHARS)
            if literal:
                return literal
    return None


def _document_payload(doc: dict[str, Any]) -> dict[str, Any]:
    metadata = doc.get("document_metadata")
    revision = metadata.get("revision") if isinstance(metadata, dict) else None
    return {
        "content_hash": doc.get("content_hash"),
        "memory_unit_count": doc.get("memory_unit_count"),
        "revision": revision,
    }
