"""Pure classification of ingest requests (ACCEPTANCE-MATRIX.md §4).

No I/O, no clock, no randomness: identical inputs yield an identical Decision,
byte-for-byte where ids are involved (S02, S06). Priority order (matrix §4 is
authority):

1. unusable entity        — handled by the caller before classify (never seen here)
2. kind=log + base exists — DUPLICATE when the normalized line already exists, else APPEND
3. ≥2 known ids mentioned — LINK (write to the conventional decision target)
4. base is None           — CREATE
5. same source_ref        — DUPLICATE (normalized equal or facts subset) else UPDATE
6. different source, facts not subset — CONTRADICTION (or DUPLICATE of the alt doc)
7. different source, facts subset     — DUPLICATE
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from memory_router.curator.inventory import RecallHit
from memory_router.curator.targets import alt_document_id, resolve_target
from memory_router.curator.types import Decision, ExistingDoc, IngestRequest, Reason, WriteOp

_DIGIT_RUN = re.compile(r"\d+")
# Document ids are slug-like; trim punctuation that hugs a token in prose
# ("svc-billing-api." / "(infra-registry)" still count as mentions).
_EDGE_NOISE = re.compile(r"^[^a-z0-9_-]+|[^a-z0-9_-]+$")


def _tokens(text: str) -> list[str]:
    return unicodedata.normalize("NFKC", text).casefold().split()


def _normalized(text: str) -> str:
    """NFKC + casefold + whitespace collapse (local copy of the dedupe style)."""
    return " ".join(_tokens(text))


def extract_facts(text: str) -> frozenset[str]:
    """Identifier-like tokens: containing a digit or ``-``/``_``/``.``, casefolded."""
    return frozenset(
        token
        for token in _tokens(text)
        if any(ch.isdigit() for ch in token) or any(ch in "-_." for ch in token)
    )


def _digit_literals(text: str) -> list[str]:
    return _DIGIT_RUN.findall(unicodedata.normalize("NFKC", text))


def _first_literal(text: str) -> str:
    literals = _digit_literals(text)
    return literals[0] if literals else ""


def _stale_literal(base_text: str, req_text: str) -> str | None:
    """First digit-literal present in ``base_text`` but absent from ``req_text``."""
    req_text_nfkc = unicodedata.normalize("NFKC", req_text)
    for literal in _digit_literals(base_text):
        if literal not in req_text_nfkc:
            return literal
    return None


def _mentioned_ids(text: str, known_ids: frozenset[str], target: str) -> list[str]:
    mentioned: set[str] = set()
    for token in _tokens(text):
        cleaned = _EDGE_NOISE.sub("", token)
        if cleaned in known_ids and cleaned != target:
            mentioned.add(cleaned)
    return sorted(mentioned)


def _recall_query(req: IngestRequest) -> str:
    """Entity name/area/topic plus the first digit-literal of the text (used by verify)."""
    entity = req.entity
    label = entity.name or entity.area or entity.topic or ""
    literal = _first_literal(req.text)
    return " ".join(part for part in (label, literal) if part)


def _duplicate(document_id: str) -> Decision:
    return Decision(
        outcome="DUPLICATE",
        document_id=document_id,
        writes=(),
        reason=Reason(duplicate_of=document_id),
        metadata={},
    )


def classify(
    req: IngestRequest,
    base: ExistingDoc | None,
    alt: ExistingDoc | None,
    known_ids: frozenset[str],
    related: Sequence[RecallHit],
) -> Decision:
    """Classify ``req`` against the existing document ``base`` (and CONTRADICTION ``alt``).

    ``related`` recall hits are accepted for interface completeness; the decision
    rules themselves only need ``base``/``alt``/``known_ids``. Raises
    TargetResolutionError for entities the caller should have rejected already.
    """
    target = resolve_target(req.entity)
    facts = extract_facts(req.text)
    normalized = _normalized(req.text)
    recall_query = _recall_query(req)

    if base is not None and req.entity.kind == "log":
        lines = {_normalized(line) for line in base.original_text.splitlines()}
        if normalized in lines:
            return _duplicate(base.document_id)
        return Decision(
            outcome="APPEND",
            document_id=base.document_id,
            writes=(WriteOp("retain", base.document_id, "append"),),
            reason=None,
            metadata={},
            recall_query=recall_query,
        )

    mentioned = _mentioned_ids(req.text, known_ids, target)
    if len(mentioned) >= 2:
        return Decision(
            outcome="LINK",
            document_id=target,
            writes=(WriteOp("retain", target, "replace"),),
            reason=None,
            metadata={"links_to": ",".join(mentioned)},
            recall_query=recall_query,
        )

    if base is None:
        return Decision(
            outcome="CREATE",
            document_id=target,
            writes=(WriteOp("retain", target, "replace"),),
            reason=None,
            metadata={},
            recall_query=recall_query,
        )

    base_normalized = _normalized(base.original_text)
    base_facts = extract_facts(base.original_text)

    if base.metadata.get("source_ref") == req.source_ref:
        if normalized == base_normalized or facts <= base_facts:
            return _duplicate(base.document_id)
        return Decision(
            outcome="UPDATE",
            document_id=base.document_id,
            writes=(WriteOp("retain", base.document_id, "replace"),),
            reason=None,
            metadata={},
            recall_query=recall_query,
            stale_literal=_stale_literal(base.original_text, req.text),
        )

    if facts <= base_facts:
        return _duplicate(base.document_id)

    conflict_id = alt_document_id(base.document_id, req.source_ref, req.text)
    if alt is not None:
        alt_normalized = _normalized(alt.original_text)
        if normalized == alt_normalized or facts <= extract_facts(alt.original_text):
            return _duplicate(alt.document_id)
    return Decision(
        outcome="CONTRADICTION",
        document_id=conflict_id,
        writes=(WriteOp("retain", conflict_id, "replace"),),
        reason=None,
        metadata={"contradicts": base.document_id},
        recall_query=recall_query,
    )
