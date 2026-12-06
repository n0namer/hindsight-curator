"""Tests for curator classification rules (ACCEPTANCE-MATRIX.md §4, S02–S07, S12–S14)."""

from __future__ import annotations

import hashlib

from memory_router.curator.classify import classify, extract_facts
from memory_router.curator.targets import alt_document_id
from memory_router.curator.types import Decision, Entity, ExistingDoc, IngestRequest, WriteOp


def _doc(
    document_id: str,
    text: str,
    source_ref: str = "repo:acme@a1",
    **overrides: object,
) -> ExistingDoc:
    fields: dict[str, object] = {
        "document_id": document_id,
        "original_text": text,
        "content_hash": "hash-" + document_id,
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "memory_unit_count": 1,
        "metadata": {"source_ref": source_ref, "revision": "1"},
    }
    fields.update(overrides)
    return ExistingDoc(**fields)  # type: ignore[arg-type]


def _req(
    text: str,
    source_ref: str = "repo:acme@a1",
    kind: str = "svc",
    name: str = "billing-api",
    **entity_fields: str,
) -> IngestRequest:
    return IngestRequest(
        text=text,
        entity=Entity(kind=kind, name=name, **entity_fields),
        source_ref=source_ref,
        observed_at="2026-12-06T01:00:00Z",
        revision="1",
    )


def test_extract_facts_keeps_digit_and_identifier_tokens_casefolded() -> None:
    facts = extract_facts("Service billing-api listens on TCP port 18081.")
    assert facts == {"billing-api", "18081."}
    assert extract_facts("Billing-API v1.2_beta") == {"billing-api", "v1.2_beta"}
    assert extract_facts("plain words only") == frozenset()
    assert extract_facts("") == frozenset()


def test_create_when_base_missing() -> None:
    decision = classify(
        _req("Service billing-api listens on TCP port 18081."), None, None, frozenset(), []
    )

    assert decision.outcome == "CREATE"
    assert decision.document_id == "svc-billing-api"
    assert decision.writes == (WriteOp("retain", "svc-billing-api", "replace"),)
    assert decision.reason is None
    assert decision.metadata == {}
    assert decision.recall_query == "billing-api 18081"


def test_duplicate_when_normalized_text_is_equal() -> None:
    base = _doc("svc-billing-api", "Service billing-api listens on TCP port 18081.")
    decision = classify(
        _req("service BILLING-API   listens on tcp port 18081."), base, None, frozenset(), []
    )

    assert decision.outcome == "DUPLICATE"
    assert decision.document_id == "svc-billing-api"
    assert decision.writes == ()
    assert decision.reason is not None
    assert decision.reason.duplicate_of == "svc-billing-api"
    assert decision.metadata == {}


def test_duplicate_when_facts_are_subset_s12_rewording() -> None:
    base = _doc("svc-billing-api", "Service billing-api listens on TCP port 18081.")
    decision = classify(
        _req("The billing-api service is listening on TCP port 18081."), base, None, frozenset(), []
    )

    assert decision.outcome == "DUPLICATE"
    assert decision.reason is not None
    assert decision.reason.duplicate_of == "svc-billing-api"


def test_update_same_source_new_digit_literal_s03() -> None:
    base = _doc("svc-payments-api", "Service payments-api listens on TCP port 18081.")
    decision = classify(
        _req("Service payments-api listens on TCP port 18091."), base, None, frozenset(), []
    )

    assert decision.outcome == "UPDATE"
    assert decision.document_id == "svc-payments-api"
    assert decision.writes == (WriteOp("retain", "svc-payments-api", "replace"),)
    assert decision.stale_literal == "18081"
    assert decision.reason is None


def test_update_stale_literal_is_none_when_all_literals_survive() -> None:
    base = _doc("svc-payments-api", "ports 18081 and 18082")
    decision = classify(_req("ports 18081, 18082, 18083"), base, None, frozenset(), [])

    assert decision.outcome == "UPDATE"
    assert decision.stale_literal is None


def test_append_for_log_new_line_s04() -> None:
    base = _doc("log-payments", "deploy 1 ok", source_ref="ci:run/101")
    decision = classify(
        _req("deploy 2 failed", source_ref="ci:run/102", kind="log", name="", area="payments"),
        base,
        None,
        frozenset(),
        [],
    )

    assert decision.outcome == "APPEND"
    assert decision.document_id == "log-payments"
    assert decision.writes == (WriteOp("retain", "log-payments", "append"),)
    assert decision.recall_query == "payments 2"


def test_log_duplicate_when_line_already_present() -> None:
    base = _doc("log-payments", "deploy 1 ok\ndeploy 2 failed")
    decision = classify(
        _req("DEPLOY 1 OK", source_ref="ci:run/103", kind="log", area="payments"),
        base,
        None,
        frozenset(),
        [],
    )

    assert decision.outcome == "DUPLICATE"
    assert decision.reason is not None
    assert decision.reason.duplicate_of == "log-payments"


def test_link_when_two_known_ids_are_mentioned_s05() -> None:
    entity = Entity(kind="decision", area="payments")
    req = IngestRequest(
        text="Decision: svc-billing-api is deployed on infra-registry host eu-west-1a.",
        entity=entity,
        source_ref="meeting:arch-2026-12-06",
        observed_at="2026-12-06T05:00:00Z",
        revision="1",
    )
    known = frozenset({"svc-billing-api", "infra-registry", "decisions-payments"})
    decision = classify(req, None, None, known, [])

    assert decision.outcome == "LINK"
    assert decision.document_id == "decisions-payments"
    assert decision.writes == (WriteOp("retain", "decisions-payments", "replace"),)
    assert decision.metadata == {"links_to": "infra-registry,svc-billing-api"}


def test_link_excludes_target_doc_and_strips_punctuation() -> None:
    req = IngestRequest(
        text="(decisions-payments): svc-billing-api, infra-registry.",
        entity=Entity(kind="decision", area="payments"),
        source_ref="meeting:arch",
        observed_at="2026-12-06T05:00:00Z",
    )
    known = frozenset({"svc-billing-api", "infra-registry", "decisions-payments"})
    decision = classify(req, None, None, known, [])

    assert decision.outcome == "LINK"
    assert decision.metadata == {"links_to": "infra-registry,svc-billing-api"}


def test_single_known_id_does_not_link() -> None:
    known = frozenset({"svc-billing-api"})
    decision = classify(_req("svc-billing-api listens on TCP port 18081."), None, None, known, [])

    assert decision.outcome == "CREATE"


def test_contradiction_uses_alt_id_and_contradicts_metadata_s06() -> None:
    base = _doc(
        "svc-inventory-api",
        "Service inventory-api listens on TCP port 18201.",
        source_ref="repo:acme/inventory@v1",
    )
    req = _req(
        "Service inventory-api listens on TCP port 18301, per vendor doc.",
        source_ref="vendor:acme-brochure-2025",
        name="inventory-api",
    )
    decision = classify(req, base, None, frozenset(), [])

    expected_alt = (
        "svc-inventory-api-alt-"
        + hashlib.sha256(
            b"vendor:acme-brochure-2025\nService inventory-api listens on TCP port 18301, per vendor doc."
        ).hexdigest()[:8]
    )
    assert decision.outcome == "CONTRADICTION"
    assert decision.document_id == expected_alt
    assert decision.document_id == alt_document_id(base.document_id, req.source_ref, req.text)
    assert decision.metadata == {"contradicts": "svc-inventory-api"}
    assert decision.writes == (WriteOp("retain", expected_alt, "replace"),)


def test_contradiction_resubmit_is_duplicate_of_alt() -> None:
    base = _doc(
        "svc-inventory-api",
        "Service inventory-api listens on TCP port 18201.",
        source_ref="repo:acme/inventory@v1",
    )
    req = _req(
        "Service inventory-api listens on TCP port 18301, per vendor doc.",
        source_ref="vendor:acme-brochure-2025",
        name="inventory-api",
    )
    alt_id = alt_document_id(base.document_id, req.source_ref, req.text)
    alt = _doc(alt_id, req.text, source_ref=req.source_ref)
    decision = classify(req, base, alt, frozenset(), [])

    assert decision.outcome == "DUPLICATE"
    assert decision.document_id == alt_id
    assert decision.reason is not None
    assert decision.reason.duplicate_of == alt_id
    assert decision.writes == ()


def test_duplicate_when_cross_source_facts_are_subset() -> None:
    base = _doc(
        "svc-inventory-api",
        "Service inventory-api listens on TCP port 18081.",
        source_ref="repo:acme/inventory@v1",
    )
    req = _req(
        "inventory-api listens on TCP port 18081.",
        source_ref="vendor:acme-brochure-2025",
        name="inventory-api",
    )
    decision = classify(req, base, None, frozenset(), [])

    assert decision.outcome == "DUPLICATE"
    assert decision.document_id == "svc-inventory-api"
    assert decision.reason is not None
    assert decision.reason.duplicate_of == "svc-inventory-api"


def test_classify_is_deterministic_for_identical_inputs() -> None:
    base = _doc("svc-billing-api", "Service billing-api listens on TCP port 18081.")
    req = _req("The billing-api service is listening on TCP port 18081.")
    known = frozenset({"infra-registry", "svc-billing-api"})

    first = classify(req, base, None, known, [])
    second = classify(req, base, None, known, [])

    assert first == second
    assert first.metadata == second.metadata
    assert first.writes == second.writes
    assert first.recall_query == second.recall_query


def test_recall_query_uses_area_then_topic_for_other_kinds() -> None:
    log_req = _req("deploy 1 ok", kind="log", name="", area="payments")
    note_req = _req(
        "Deploy runbook: 10 percent canary.",
        kind="note",
        name="",
        topic="runbook",
        date="2026-12-06",
    )
    log_decision = classify(log_req, None, None, frozenset(), [])
    note_decision = classify(note_req, None, None, frozenset(), [])

    assert isinstance(log_decision, Decision)
    assert log_decision.recall_query == "payments 1"
    assert note_decision.recall_query == "runbook 10"
