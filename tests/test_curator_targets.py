"""Tests for curator target id derivation (ACCEPTANCE-MATRIX.md §1)."""

from __future__ import annotations

import hashlib
import re

import pytest

from memory_router.curator.targets import (
    EntityInput,
    TargetResolutionError,
    alt_document_id,
    resolve_target,
    slug,
)
from memory_router.curator.types import Entity


def test_same_entity_resolves_to_identical_id() -> None:
    entity = Entity(kind="svc", name="billing-api")
    first = resolve_target(entity)
    second = resolve_target(entity)
    assert first == second == "svc-billing-api"


def test_all_six_kinds_resolve_per_convention() -> None:
    assert resolve_target(Entity(kind="svc", name="billing-api")) == "svc-billing-api"
    assert resolve_target(Entity(kind="project", name="atlas")) == "project-atlas"
    assert resolve_target(Entity(kind="infra", name="registry")) == "infra-registry"
    # infra is name-agnostic: one registry document per bank (matrix §1).
    assert resolve_target(Entity(kind="infra", name="anything-else")) == "infra-registry"
    assert resolve_target(Entity(kind="decision", area="payments")) == "decisions-payments"
    assert resolve_target(Entity(kind="log", area="payments")) == "log-payments"
    note = Entity(kind="note", topic="deploy-runbook", date="2026-12-06")
    assert resolve_target(note) == "note-deploy-runbook-2026-12-06"


def test_uppercase_and_unicode_names_are_slugified() -> None:
    assert resolve_target(Entity(kind="project", name="Atlas")) == "project-atlas"
    # Fullwidth forms fold to ASCII via NFKC; sharp s casefolds to "ss".
    assert slug("Ａｔｌａｓ") == "atlas"
    assert slug("Straße") == "strasse"


def test_slug_keeps_only_lowercase_digits_and_hyphens() -> None:
    assert slug("  Billing  API! (v2)  ") == "billing-api-v2"
    assert slug("already--slug--ed") == "already-slug-ed"
    assert slug("--padded--") == "padded"


def test_slug_truncates_to_48_characters() -> None:
    assert slug("a" * 100) == "a" * 48
    assert len(slug("Ａ" * 100)) == 48


def test_slug_is_empty_safe() -> None:
    assert slug("") == ""
    assert slug("!!!") == ""


def test_empty_name_raises_target_resolution_error() -> None:
    with pytest.raises(TargetResolutionError):
        resolve_target(Entity(kind="svc", name=""))
    with pytest.raises(TargetResolutionError):
        resolve_target(Entity(kind="decision", area="!!"))


def test_note_requires_topic_and_date() -> None:
    with pytest.raises(TargetResolutionError):
        resolve_target(Entity(kind="note", topic="", date="2026-12-06"))
    with pytest.raises(TargetResolutionError):
        resolve_target(Entity(kind="note", topic="runbook", date=None))


def test_unknown_kind_raises_target_resolution_error() -> None:
    with pytest.raises(TargetResolutionError):
        resolve_target(Entity(kind="mystery", name="x"))


def test_unspecified_fields_do_not_affect_id() -> None:
    minimal = Entity(kind="svc", name="billing-api")
    decorated = Entity(
        kind="svc", name="billing-api", area="payments", topic="ports", date="2020-01-01"
    )
    assert resolve_target(minimal) == resolve_target(decorated)


def test_entity_input_alias_accepts_curator_entity() -> None:
    entity: EntityInput = Entity(kind="log", area="payments")
    assert resolve_target(entity) == "log-payments"


def test_alt_document_id_is_deterministic_and_8_hex() -> None:
    first = alt_document_id("svc-inventory-api", "repo:acme/inventory@v1", "port 18301")
    second = alt_document_id("svc-inventory-api", "repo:acme/inventory@v1", "port 18301")
    assert first == second
    assert re.fullmatch(r"svc-inventory-api-alt-[0-9a-f]{8}", first) is not None
    expected = hashlib.sha256(b"repo:acme/inventory@v1\nport 18301").hexdigest()[:8]
    assert first == f"svc-inventory-api-alt-{expected}"


def test_alt_document_id_depends_on_source_ref_and_text() -> None:
    base = "svc-inventory-api"
    assert alt_document_id(base, "repo:a@1", "text") != alt_document_id(base, "repo:b@1", "text")
    assert alt_document_id(base, "repo:a@1", "text") != alt_document_id(base, "repo:a@1", "other")
