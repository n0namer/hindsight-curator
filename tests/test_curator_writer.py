"""Tests for the curator retain writer (CURATOR-INTERFACES.md §Worker-C)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from memory_router.curator.types import CURATOR_TAG, Decision, Entity, IngestRequest, WriteOp
from memory_router.curator.writer import CuratorWriter
from memory_router.hindsight import HindsightGatewayError

BANK = "curator-test"
TEXT = "Service billing-api listens on TCP port 18081."
SOURCE_REF = "repo:acme/platform/README.md@a1b2c3d"
OBSERVED_AT = "2026-12-06T01:00:00Z"
OP_ID = "5f0c9a2e-1111-4222-8333-944455566677"


class FakePolicy:
    """Scripted stand-in for RouterPolicy.retain_bank (no network)."""

    def __init__(self, ack: Any = None, error: Exception | None = None) -> None:
        self.ack = ack
        self.error = error
        self.calls: list[tuple[str, str, dict[str, Any], str]] = []

    async def retain_bank(
        self, principal_id: str, bank: str, body: dict[str, Any], source: str
    ) -> Any:
        self.calls.append((principal_id, bank, body, source))
        if self.error is not None:
            raise self.error
        return self.ack


def _request(mode: str = "sync") -> IngestRequest:
    return IngestRequest(
        text=TEXT,
        entity=Entity(kind="svc", name="billing-api"),
        source_ref=SOURCE_REF,
        observed_at=OBSERVED_AT,
        revision="1",
        mode=mode,
    )


def _create_decision(**metadata: str) -> Decision:
    return Decision(
        outcome="CREATE",
        document_id="svc-billing-api",
        writes=(WriteOp("retain", "svc-billing-api", "replace"),),
        reason=None,
        metadata=dict(metadata),
    )


async def test_builds_retain_body_with_origin_metadata() -> None:
    policy = FakePolicy(ack={"success": True, "operation_id": None})
    writer = CuratorWriter(policy)

    writes, quarantined = await writer.execute(BANK, _create_decision(), _request())

    assert (writes, quarantined) == (
        [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
        False,
    )
    principal_id, bank, body, source = policy.calls[0]
    assert (principal_id, bank, source) == ("curator", BANK, "curator")
    assert body["async"] is False
    (item,) = body["items"]
    assert item["content"] == TEXT
    assert item["document_id"] == "svc-billing-api"
    assert item["update_mode"] == "replace"
    assert item["timestamp"] == OBSERVED_AT
    assert item["metadata"] == {
        "source_ref": SOURCE_REF,
        "observed_at": OBSERVED_AT,
        "revision": "1",
        "curator": CURATOR_TAG,
    }


async def test_metadata_merges_contradicts_and_links_to_as_strings() -> None:
    policy = FakePolicy(ack={"success": True})
    writer = CuratorWriter(policy)
    decision = _create_decision(contradicts="svc-inventory-api", links_to="svc-billing-api")

    await writer.execute(BANK, decision, _request())

    (item,) = policy.calls[0][2]["items"]
    assert item["metadata"] == {
        "source_ref": SOURCE_REF,
        "observed_at": OBSERVED_AT,
        "revision": "1",
        "curator": CURATOR_TAG,
        "contradicts": "svc-inventory-api",
        "links_to": "svc-billing-api",
    }


async def test_sync_ack_carries_no_operation_id() -> None:
    policy = FakePolicy(ack={"success": True, "operation_id": None})
    writer = CuratorWriter(policy)

    writes, quarantined = await writer.execute(BANK, _create_decision(), _request())

    assert quarantined is False
    assert writes == [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}]
    assert "operation_id" not in writes[0]


async def test_async_ack_operation_id_is_propagated_into_writes() -> None:
    policy = FakePolicy(ack={"success": True, "operation_id": OP_ID})
    writer = CuratorWriter(policy)

    writes, quarantined = await writer.execute(BANK, _create_decision(), _request(mode="async"))

    assert quarantined is False
    assert writes == [
        {
            "op": "retain",
            "document_id": "svc-billing-api",
            "update_mode": "replace",
            "operation_id": OP_ID,
        }
    ]
    assert policy.calls[0][2]["async"] is True


async def test_async_ack_without_operation_id_leaves_writes_plain() -> None:
    policy = FakePolicy(ack={"success": True, "operation_id": None})
    writer = CuratorWriter(policy)

    writes, quarantined = await writer.execute(BANK, _create_decision(), _request(mode="async"))

    assert quarantined is False
    assert "operation_id" not in writes[0]


async def test_append_update_mode_is_forwarded() -> None:
    policy = FakePolicy(ack={"success": True})
    writer = CuratorWriter(policy)
    decision = Decision(
        outcome="APPEND",
        document_id="log-payments",
        writes=(WriteOp("retain", "log-payments", "append"),),
        reason=None,
        metadata={},
    )
    req = IngestRequest(
        text="2026-12-06T04:00:00Z deploy 2 failed, image payments:bbb222",
        entity=Entity(kind="log", area="payments"),
        source_ref="ci:run/102",
        observed_at="2026-12-06T04:00:00Z",
        revision="2",
    )

    writes, quarantined = await writer.execute(BANK, decision, req)

    assert quarantined is False
    assert writes == [{"op": "retain", "document_id": "log-payments", "update_mode": "append"}]
    assert policy.calls[0][2]["items"][0]["update_mode"] == "append"


async def test_quarantined_ack_maps_to_empty_writes() -> None:
    policy = FakePolicy(
        ack={
            "queued": True,
            "reason": "suspicious_content",
            "quarantine_id": "q-123",
            "findings": [{"matched": "aws_access_key_id", "reason": "secret"}],
        }
    )
    writer = CuratorWriter(policy)

    writes, quarantined = await writer.execute(BANK, _create_decision(), _request())

    assert (writes, quarantined) == ([], True)
    assert len(policy.calls) == 1


async def test_upstream_error_propagates() -> None:
    error = HindsightGatewayError("http", upstream_status=502, operation="retain", method="POST")
    policy = FakePolicy(error=error)
    writer = CuratorWriter(policy)

    with pytest.raises(HindsightGatewayError) as exc_info:
        await writer.execute(BANK, _create_decision(), _request())

    assert exc_info.value is error


async def test_decision_without_document_id_is_rejected() -> None:
    policy = FakePolicy(ack={"success": True})
    writer = CuratorWriter(policy)
    decision = replace(_create_decision(), document_id=None)

    with pytest.raises(ValueError):
        await writer.execute(BANK, decision, _request())

    assert policy.calls == []
