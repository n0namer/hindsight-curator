"""Service-level tests for the curator request orchestration.

Drives ``CuratorService`` through the HTTP boundary (a minimal FastAPI app with
the same ``/v1/curator/...`` routes) the way the production ``app.py`` mounts
it, using fake gateway/policy doubles. Covers matrix scenarios S08 (replay),
S15 (parallel ingest serialization), S17 (protected bank) and the dry-run,
rejection and journal bookkeeping paths.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request, Response

from memory_router import app as app_module
from memory_router.curator.journal import DecisionJournal
from memory_router.curator.service import CuratorService

# --------------------------------------------------------------------- doubles


class FakeHindsight:
    """One fake upstream for both the policy and gateway faces.

    A retained write becomes visible to ``get_document`` and ``recall``,
    mirroring Hindsight's retention behaviour (documents store their text as
    ``original_text``; recall returns ``results`` with ``document_id``/``text``).
    """

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}
        self.recall_results: list[dict[str, Any]] = []
        self.retain_calls: list[tuple[str, str, dict[str, Any]]] = []
        self.get_document_calls = 0
        self.get_operation_calls = 0
        self.recall_calls: list[str] = []
        self.get_document_delay = 0.0

    async def get_document(self, bank_id: str, document_id: str) -> dict[str, Any] | None:
        self.get_document_calls += 1
        if self.get_document_delay:
            await asyncio.sleep(self.get_document_delay)
        return self.documents.get(document_id)

    async def list_documents(
        self, bank_id: str, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    async def recall(self, bank_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self.recall_calls.append(str(body.get("query")))
        return {"results": list(self.recall_results)}

    async def get_operation(self, bank_id: str, operation_id: str) -> dict[str, Any] | None:
        self.get_operation_calls += 1
        return {"id": operation_id, "status": "completed"}

    async def retain_bank(
        self, principal_id: str, bank: str, body: dict[str, Any], source: str
    ) -> dict[str, Any]:
        self.retain_calls.append((principal_id, bank, body))
        for item in body.get("items") or []:
            document_id = str(item.get("document_id"))
            text = str(item.get("content"))
            self.documents[document_id] = {
                "id": document_id,
                "text": text,
                "original_text": text,
                "document_metadata": item.get("metadata") or {},
                "content_hash": f"sha256:{document_id}",
                "updated_at": "2026-12-06T01:00:00Z",
            }
            self.recall_results.append(
                {"document_id": document_id, "text": text, "scores": {"final": 0.9}}
            )
        return {"ok": True, "operation_id": "op-0000-0000"}


# --------------------------------------------------------------------- helpers


def _ingest_request(
    request_id: str = "req-1",
    text: str = "Service billing-api listens on TCP port 18081.",
    bank: str = "curator-test",
    dry_run: bool | None = None,
    entity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "text": text,
        "entity": entity or {"kind": "svc", "name": "billing-api"},
        "source_ref": "repo:acme/platform/README.md@a1b2c3d",
        "observed_at": "2026-12-06T01:00:00Z",
        "revision": "1",
    }
    if dry_run is not None:
        payload["dry_run"] = dry_run
    return payload


class CuratorHarness:
    """A fresh service behind a minimal ASGI app for one test."""

    def __init__(self, fake: FakeHindsight) -> None:
        app = FastAPI()
        self.journal = DecisionJournal(_journal_path())
        service = CuratorService(
            gateway=fake,
            policy=fake,  # type: ignore[arg-type]
            journal=self.journal,
            protected_banks=frozenset({"hermes"}),
            readback_timeout_ms=50,
        )

        @app.api_route("/v1/curator/banks/{bank_id}/{action}", methods=["POST", "GET"])
        async def route(bank_id: str, action: str, request: Request) -> Response:
            return await service.dispatch(
                request, f"/v1/curator/banks/{bank_id}/{action}", request.method
            )

        self.app = app
        self.service = service
        self.upstream = fake

    async def call(
        self, method: str, url: str, *, request_id: str | None = None, **kwargs: Any
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        if request_id is not None:
            headers["X-Request-Id"] = request_id
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://curator") as client:
            return await client.request(method, url, headers=headers, **kwargs)


def _journal_path() -> str:
    return str(Path(tempfile.gettempdir()) / f"curator-journal-{uuid.uuid4().hex}.jsonl")


@pytest.fixture
def harness() -> CuratorHarness:
    return CuratorHarness(FakeHindsight())


@pytest.fixture
def runtime_settings():
    """Point the real app's runtime at curator-enabled settings; restore after."""
    from memory_router.config import RouterSettings

    original = app_module.runtime.settings
    app_module.runtime.settings = RouterSettings(curator_enabled=True)
    yield app_module.runtime.settings
    app_module.runtime.settings = original
    app_module.runtime.curator = None


def _read_journal(harness: CuratorHarness) -> list[dict[str, Any]]:
    return harness.journal.recent(1_000)


# ----------------------------------------------------------------------- tests


async def test_create_happy_path_journals_decision(harness: CuratorHarness) -> None:
    response = await harness.call(
        "POST", "/v1/curator/banks/curator-test/ingest", json=_ingest_request()
    )
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "CREATE"
    assert body["document_id"] == "svc-billing-api"
    assert body["upstream_calls"] == 1
    assert body["readback"]["ok"] is True
    assert body["writes"][0]["update_mode"] == "replace"
    records = _read_journal(harness)
    assert [r["seq"] for r in records] == [1]
    assert records[0]["bank_id"] == "curator-test"
    assert records[0]["dry_run"] is False


async def test_replay_returns_recorded_decision_without_rejournaled_call(
    harness: CuratorHarness,
) -> None:
    first = await harness.call(
        "POST",
        "/v1/curator/banks/curator-test/ingest",
        json=_ingest_request(),
        request_id="req-replay",
    )
    replay = await harness.call(
        "POST",
        "/v1/curator/banks/curator-test/ingest",
        json=_ingest_request(),
        request_id="req-replay",
    )
    assert replay.json()["journal"]["replayed"] is True
    # The replayed body repeats the recorded decision; only the journal echo
    # differs (the replay marks itself), and no second record or retain happened.
    for key in (
        "request_id",
        "bank_id",
        "document_id",
        "outcome",
        "upstream_calls",
        "writes",
        "readback",
        "reason",
    ):
        assert replay.json()[key] == first.json()[key]
    records = _read_journal(harness)
    assert len(records) == 1
    assert replay.json()["journal"]["seq"] == records[0]["seq"]
    assert len(harness.upstream.retain_calls) == 1


async def test_protected_bank_refused_without_upstream_call(harness: CuratorHarness) -> None:
    response = await harness.call(
        "POST", "/v1/curator/banks/hermes/ingest", json=_ingest_request(bank="hermes")
    )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "bank_protected"
    assert body["upstream_calls"] == 0
    assert body["document_id"] is None
    assert harness.upstream.get_document_calls == 0
    assert harness.upstream.retain_calls == []
    assert _read_journal(harness) == []


async def test_parallel_ingests_serialize_on_document_lock(harness: CuratorHarness) -> None:
    gateway = harness.upstream
    gateway.get_document_delay = 0.05

    async def ingest(request_id: str) -> httpx.Response:
        return await harness.call(
            "POST",
            "/v1/curator/banks/curator-test/ingest",
            json=_ingest_request(request_id=request_id),
        )

    first, second = await asyncio.gather(ingest("req-a"), ingest("req-b"))
    outcomes = {first.json()["outcome"], second.json()["outcome"]}
    assert outcomes == {"CREATE", "DUPLICATE"}
    # The loser observed the winner's document: same id, no second write.
    assert len(harness.upstream.retain_calls) == 1


async def test_dry_run_decides_but_writes_nothing(harness: CuratorHarness) -> None:
    response = await harness.call(
        "POST", "/v1/curator/banks/curator-test/ingest", json=_ingest_request(dry_run=True)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "CREATE"
    assert body["writes"] == []
    assert body["upstream_calls"] == 0
    assert harness.upstream.retain_calls == []
    records = _read_journal(harness)
    assert [r["dry_run"] for r in records] == [True]


async def test_invalid_payload_rejected(harness: CuratorHarness) -> None:
    response = await harness.call(
        "POST",
        "/v1/curator/banks/curator-test/ingest",
        json={"text": "", "entity": {"kind": "svc"}},
    )
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"
    assert _read_journal(harness) == []


async def test_secret_in_text_refused_and_not_journaled(harness: CuratorHarness) -> None:
    text = "Service keys: AKIAIOSFODNN7EXAMPLE for production."
    response = await harness.call(
        "POST",
        "/v1/curator/banks/curator-test/ingest",
        json=_ingest_request(text=text),
        request_id="req-secret",
    )
    # S10: REJECT with reason.policy.secret, no write, secret never echoed.
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "REJECT"
    assert body["document_id"] is None
    assert body["upstream_calls"] == 0
    assert body["reason"]["code"] == "policy.secret"
    assert body["reason"]["matched"] == "aws_access_key_id"
    assert "AKIAIOSFODNN7EXAMPLE" not in json.dumps(body)
    # The REJECT is journaled (S10 allows a record), but the secret must not
    # appear anywhere in it, in any form.
    records = _read_journal(harness)
    assert [r["outcome"] for r in records] == ["REJECT"]
    assert "AKIAIOSFODNN7EXAMPLE" not in json.dumps(records)


async def test_decisions_endpoint_returns_recent_records(harness: CuratorHarness) -> None:
    await harness.call(
        "POST", "/v1/curator/banks/curator-test/ingest", json=_ingest_request(), request_id="req-q"
    )
    response = await harness.call("GET", "/v1/curator/banks/curator-test/decisions?limit=10")
    assert response.status_code == 200
    records = response.json()["items"]
    assert [r["request_id"] for r in records] == ["req-q"]


def test_disabled_curator_falls_through_to_regular_flow() -> None:
    from memory_router.config import RouterSettings

    class _StubRequest:
        pass

    original = app_module.runtime.settings
    app_module.runtime.settings = RouterSettings(curator_enabled=False)
    try:
        # Returns None so app.dispatch falls through to the regular flow,
        # which answers 404/401 — the curator endpoint is not served.
        assert (
            asyncio.run(
                app_module._dispatch_curator(
                    _StubRequest(), "/v1/curator/banks/curator-test/ingest", "POST"
                )
            )
            is None
        )
        assert app_module.runtime.curator is None
    finally:
        app_module.runtime.settings = original
