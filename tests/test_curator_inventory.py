"""Tests for the curator inventory read-side (scout contract §2–§4)."""

from __future__ import annotations

from typing import Any

from memory_router.curator.inventory import Inventory


class _FakeGateway:
    """Tiny in-test stand-in for HindsightGateway (Worker A owns the real one)."""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}
        self.ids: list[str] = []
        self.get_calls: list[str] = []
        self.list_calls: list[dict[str, Any]] = []
        self.recall_calls: list[tuple[str, dict[str, Any]]] = []
        self.recall_results: list[dict[str, Any]] = []

    async def get_document(self, bank_id: str, document_id: str) -> dict[str, Any] | None:
        self.get_calls.append(document_id)
        return self.documents.get(document_id)

    async def list_documents(
        self, bank_id: str, *, q: str | None = None, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]:
        self.list_calls.append({"q": q, "limit": limit, "offset": offset})
        window = self.ids[offset : offset + limit]
        return {
            "items": [{"id": document_id} for document_id in window],
            "total": len(self.ids),
            "limit": limit,
            "offset": offset,
        }

    async def recall(self, bank_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self.recall_calls.append((bank_id, body))
        return {"results": self.recall_results}


def _payload(document_id: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": document_id,
        "original_text": f"text of {document_id}",
        "content_hash": "hash-" + document_id,
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-02T00:00:00Z",
        "memory_unit_count": 2,
        "document_metadata": {"source_ref": "repo:a@1", "revision": "1"},
    }
    payload.update(overrides)
    return payload


async def test_load_candidates_maps_base_and_alt_payloads() -> None:
    gateway = _FakeGateway()
    gateway.documents["svc-x"] = _payload(
        "svc-x", document_metadata={"source_ref": "s", "revision": "1", "nonstring": 3}
    )
    gateway.documents["svc-x-alt-1a2b3c4d"] = _payload(
        "svc-x-alt-1a2b3c4d", original_text="other side", memory_unit_count=0
    )
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    base, alt = await inventory.load_candidates("curator-test", "svc-x", "svc-x-alt-1a2b3c4d")

    assert base is not None
    assert base.document_id == "svc-x"
    assert base.original_text == "text of svc-x"
    assert base.content_hash == "hash-svc-x"
    assert base.memory_unit_count == 2
    assert base.metadata == {"source_ref": "s", "revision": "1"}
    assert alt is not None
    assert alt.document_id == "svc-x-alt-1a2b3c4d"
    assert alt.original_text == "other side"
    assert alt.memory_unit_count == 0
    assert gateway.get_calls == ["svc-x", "svc-x-alt-1a2b3c4d"]


async def test_load_candidates_returns_none_on_404() -> None:
    gateway = _FakeGateway()
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    base, alt = await inventory.load_candidates("curator-test", "svc-x", "svc-x-alt-1a2b3c4d")
    assert base is None and alt is None


async def test_load_candidates_with_base_present_and_alt_missing() -> None:
    gateway = _FakeGateway()
    gateway.documents["svc-x"] = _payload("svc-x")
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    base, alt = await inventory.load_candidates("curator-test", "svc-x", "svc-x-alt-1a2b3c4d")
    assert base is not None and alt is None
    assert gateway.get_calls == ["svc-x", "svc-x-alt-1a2b3c4d"]

    base, alt = await inventory.load_candidates("curator-test", "svc-x")
    assert base is not None and alt is None
    assert gateway.get_calls == ["svc-x", "svc-x-alt-1a2b3c4d", "svc-x"]


async def test_find_related_maps_hits_and_drops_observations() -> None:
    gateway = _FakeGateway()
    gateway.recall_results = [
        {"document_id": None, "text": "observation text", "metadata": {}, "scores": {}},
        {
            "document_id": "svc-x",
            "text": "Service x listens on port 18081.",
            "metadata": {"revision": "2"},
            "scores": {"final": 1.25, "semantic": 0.9},
        },
        {"document_id": "infra-registry", "text": "registry", "metadata": None},
    ]
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    hits = await inventory.find_related("curator-test", "svc-x port")

    assert gateway.recall_calls == [("curator-test", {"query": "svc-x port", "budget": "low"})]
    assert [hit.document_id for hit in hits] == ["svc-x", "infra-registry"]
    assert hits[0].text == "Service x listens on port 18081."
    assert hits[0].metadata == {"revision": "2"}
    assert hits[0].score == 1.25
    assert hits[1].metadata == {}
    assert hits[1].score is None


async def test_find_related_limits_after_filtering() -> None:
    gateway = _FakeGateway()
    gateway.recall_results = [
        {"document_id": None, "text": "observation", "metadata": {}},
        {"document_id": "svc-a", "text": "a", "metadata": {}},
        {"document_id": "svc-b", "text": "b", "metadata": {}},
        {"document_id": "svc-c", "text": "c", "metadata": {}},
    ]
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    hits = await inventory.find_related("curator-test", "query", limit=2)
    assert [hit.document_id for hit in hits] == ["svc-a", "svc-b"]


async def test_known_ids_paginates_past_1000() -> None:
    gateway = _FakeGateway()
    gateway.ids = [f"doc-{index:05d}" for index in range(2500)]
    inventory = Inventory(gateway)  # type: ignore[arg-type]

    ids = await inventory.known_ids("curator-test")

    assert ids == frozenset(gateway.ids)
    assert [call["offset"] for call in gateway.list_calls] == [0, 1000, 2000]
    assert all(call["limit"] == 1000 for call in gateway.list_calls)


async def test_known_ids_stops_on_empty_page_without_total() -> None:
    gateway = _FakeGateway()
    gateway.ids = ["doc-a", "doc-b"]

    class _NoTotal(_FakeGateway):
        async def list_documents(
            self, bank_id: str, *, q: str | None = None, limit: int = 100, offset: int = 0
        ) -> dict[str, Any]:
            self.list_calls.append({"limit": limit, "offset": offset})
            window = self.ids[offset : offset + limit]
            return {"items": [{"id": document_id} for document_id in window]}

    no_total = _NoTotal()
    no_total.ids = gateway.ids
    ids = await Inventory(no_total).known_ids("curator-test")  # type: ignore[arg-type]

    assert ids == frozenset({"doc-a", "doc-b"})
    assert [call["offset"] for call in no_total.list_calls] == [0, 2]
