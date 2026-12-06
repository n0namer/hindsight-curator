"""Tests for the curator readback verifier (CURATOR-INTERFACES.md §Worker-C)."""

from __future__ import annotations

from typing import Any

import pytest

from memory_router.curator import verify as verify_module
from memory_router.curator.types import Decision, Entity, IngestRequest, WriteOp
from memory_router.curator.verify import CuratorVerifier

BANK = "curator-test"
DOC = "svc-billing-api"
TEXT = "Service billing-api listens on TCP port 18081."
SOURCE_REF = "repo:acme/platform/README.md@a1b2c3d"
OBSERVED_AT = "2026-12-06T01:00:00Z"
CONTENT_HASH = "3bd31a" + "0" * 58
OP_ID = "5f0c9a2e-1111-4222-8333-944455566677"
RECALL_BODY = {"budget": "high", "max_tokens": 4096}


class FakeGateway:
    """Scripted gateway: no network, deterministic payloads."""

    def __init__(
        self,
        document: dict[str, Any] | None = None,
        *,
        operation_statuses: list[str] | None = None,
        recall_pages: list[list[dict[str, Any]]] | None = None,
        document_after_operations: int = 0,
    ) -> None:
        self.document = document
        self.document_after_operations = document_after_operations
        self.operation_statuses = operation_statuses or []
        self.recall_pages = recall_pages or []
        self.operation_calls = 0
        self.operation_ids: list[str] = []
        self.recall_calls = 0
        self.recall_bodies: list[dict[str, Any]] = []
        self.get_document_calls: list[tuple[str, str]] = []

    async def get_document(self, bank_id: str, document_id: str) -> dict[str, Any] | None:
        self.get_document_calls.append((bank_id, document_id))
        if self.operation_calls < self.document_after_operations:
            return None
        return self.document

    async def get_operation(self, bank_id: str, operation_id: str) -> dict[str, Any]:
        statuses = self.operation_statuses or ["completed"]
        status = statuses[min(self.operation_calls, len(statuses) - 1)]
        self.operation_calls += 1
        self.operation_ids.append(operation_id)
        return {"id": operation_id, "status": status}

    async def recall(self, bank_id: str, body: dict[str, Any]) -> dict[str, Any]:
        pages = self.recall_pages or [[]]
        page = pages[min(self.recall_calls, len(pages) - 1)]
        self.recall_calls += 1
        self.recall_bodies.append(body)
        return {"results": list(page)}


def _request(**overrides: Any) -> IngestRequest:
    values: dict[str, Any] = {
        "text": TEXT,
        "entity": Entity(kind="svc", name="billing-api"),
        "source_ref": SOURCE_REF,
        "observed_at": OBSERVED_AT,
        "revision": "1",
    }
    values.update(overrides)
    return IngestRequest(**values)


def _decision(**overrides: Any) -> Decision:
    values: dict[str, Any] = {
        "outcome": "CREATE",
        "document_id": DOC,
        "writes": (WriteOp("retain", DOC, "replace"),),
        "reason": None,
        "metadata": {},
        "recall_query": "billing-api 18081",
        "stale_literal": None,
    }
    values.update(overrides)
    return Decision(**values)


def _document(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "id": DOC,
        "original_text": TEXT,
        "content_hash": CONTENT_HASH,
        "memory_unit_count": 1,
        "document_metadata": {
            "source_ref": SOURCE_REF,
            "observed_at": OBSERVED_AT,
            "revision": "1",
        },
    }
    doc.update(overrides)
    return doc


def _hit(text: str, document_id: str = DOC) -> dict[str, Any]:
    return {"document_id": document_id, "text": text}


async def test_happy_create_performs_four_checks_in_order() -> None:
    gateway = FakeGateway(_document(), recall_pages=[[_hit("billing-api runs on port 18081")]])
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision())

    assert readback.ok is True
    assert readback.checked == [
        "document_exists",
        "content_match",
        "metadata_match",
        "recall_current_present",
    ]
    assert readback.document == {
        "content_hash": CONTENT_HASH,
        "memory_unit_count": 1,
        "revision": "1",
    }
    assert readback.details == {}
    assert gateway.recall_bodies == [{"query": "billing-api 18081", **RECALL_BODY}]
    assert gateway.get_document_calls == [(BANK, DOC)]


async def test_update_waits_until_stale_literal_leaves_recall() -> None:
    req = _request(
        text="Service payments-api listens on TCP port 18091.",
        entity=Entity(kind="svc", name="payments-api"),
        source_ref="repo:acme/payments@v1",
        observed_at="2026-12-06T02:00:00Z",
        revision="2",
    )
    decision = _decision(
        outcome="UPDATE",
        document_id="svc-payments-api",
        writes=(WriteOp("retain", "svc-payments-api", "replace"),),
        recall_query="payments-api 18091",
        stale_literal="18081",
    )
    document = _document(
        id="svc-payments-api",
        original_text="Service payments-api listens on TCP port 18091.",
        document_metadata={
            "source_ref": "repo:acme/payments@v1",
            "observed_at": "2026-12-06T02:00:00Z",
            "revision": "2",
        },
    )
    gateway = FakeGateway(
        document,
        recall_pages=[
            [_hit("payments-api listens on port 18091", "svc-payments-api")],
            [_hit("payments-api listens on port 18081", "svc-payments-api")],
            [_hit("payments-api listens on port 18091", "svc-payments-api")],
        ],
    )
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, req, decision)

    assert readback.ok is True
    assert readback.checked == [
        "document_exists",
        "content_match",
        "metadata_match",
        "recall_current_present",
        "recall_stale_absent",
    ]
    assert gateway.recall_calls == 3


async def test_async_mode_waits_for_operation_then_verifies() -> None:
    gateway = FakeGateway(
        _document(),
        operation_statuses=["pending", "processing", "completed"],
        document_after_operations=3,
        recall_pages=[[_hit("billing-api runs on port 18081")]],
    )
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision(), operation_id=OP_ID)

    assert readback.ok is True
    assert readback.details == {"operation_id": OP_ID}
    assert readback.checked == [
        "document_exists",
        "content_match",
        "metadata_match",
        "recall_current_present",
    ]
    assert gateway.operation_calls == 3
    assert gateway.operation_ids == [OP_ID, OP_ID, OP_ID]
    # The document only became visible once the operation had completed.
    assert gateway.get_document_calls == [(BANK, DOC)]


async def test_failed_operation_fails_readback_without_document_checks() -> None:
    gateway = FakeGateway(_document(), operation_statuses=["processing", "failed"])
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision(), operation_id=OP_ID)

    assert readback.ok is False
    assert readback.checked == []
    assert readback.document == {}
    assert readback.details == {"operation_id": OP_ID, "operation_status": "failed"}
    assert gateway.get_document_calls == []


async def test_cancelled_operation_fails_readback() -> None:
    gateway = FakeGateway(operation_statuses=["cancelled"])
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision(), operation_id=OP_ID)

    assert readback.ok is False
    assert readback.details["operation_id"] == OP_ID
    assert readback.details["operation_status"] == "cancelled"


async def test_operation_not_completed_within_window_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(verify_module, "_OPERATION_WAIT_MS", 0)
    gateway = FakeGateway(operation_statuses=["pending"])
    verifier = CuratorVerifier(gateway, timeout_ms=0)

    readback = await verifier.verify(BANK, _request(), _decision(), operation_id=OP_ID)

    assert readback.ok is False
    assert readback.checked == []
    assert readback.details == {"operation_id": OP_ID, "operation_status": "pending"}


async def test_metadata_mismatch_fails_readback() -> None:
    document = _document(
        document_metadata={
            "source_ref": "repo:other@9",
            "observed_at": OBSERVED_AT,
            "revision": "1",
        }
    )
    gateway = FakeGateway(document, recall_pages=[[_hit("billing-api runs on port 18081")]])
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision())

    assert readback.ok is False
    assert readback.checked == ["document_exists", "content_match", "recall_current_present"]
    assert readback.details == {"metadata_match": "mismatch"}


async def test_content_mismatch_fails_readback() -> None:
    gateway = FakeGateway(
        _document(original_text="Something else entirely."),
        recall_pages=[[_hit("billing-api runs on port 18081")]],
    )
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision())

    assert readback.ok is False
    assert readback.checked == ["document_exists", "metadata_match", "recall_current_present"]
    assert readback.details == {"content_match": "mismatch"}


async def test_recall_current_absent_fails_readback() -> None:
    gateway = FakeGateway(_document(), recall_pages=[[_hit("port 18081", "svc-other")]])
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(BANK, _request(), _decision())

    assert readback.ok is False
    assert readback.checked == ["document_exists", "content_match", "metadata_match"]
    assert readback.details == {"recall_current_present": "absent"}


async def test_no_digit_literal_skips_recall_current() -> None:
    gateway = FakeGateway(
        _document(original_text="Registry of infrastructure services."),
        recall_pages=[[_hit("whatever")]],
    )
    verifier = CuratorVerifier(gateway)

    readback = await verifier.verify(
        BANK, _request(text="Registry of infrastructure services."), _decision(recall_query="")
    )

    assert readback.ok is True
    assert readback.checked == ["document_exists", "content_match", "metadata_match"]
    assert gateway.recall_calls == 0


async def test_stale_literal_still_present_after_window_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(verify_module, "_STALE_WAIT_SECONDS", 0.0)
    gateway = FakeGateway(_document(), recall_pages=[[_hit("payments-api listens on port 18081")]])
    verifier = CuratorVerifier(gateway)
    decision = _decision(recall_query="payments-api 18091", stale_literal="18081")

    readback = await verifier.verify(BANK, _request(), decision)

    assert readback.ok is False
    assert readback.checked == [
        "document_exists",
        "content_match",
        "metadata_match",
        "recall_current_present",
    ]
    assert readback.details == {"recall_stale_absent": "still_present"}
