# Shared types for the Knowledge Curator (frozen contract, see CONTRACT.md).

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KINDS = ("svc", "project", "infra", "decision", "note", "log")
OUTCOMES = ("CREATE", "UPDATE", "APPEND", "LINK", "CONTRADICTION", "DUPLICATE", "REJECT")
CURATOR_TAG = "hindsight-curator/0.1"


@dataclass(frozen=True)
class Entity:
    kind: str
    name: str = ""
    area: str | None = None
    topic: str | None = None
    date: str | None = None


@dataclass(frozen=True)
class IngestRequest:
    text: str
    entity: Entity
    source_ref: str
    observed_at: str
    revision: str = "1"
    dry_run: bool = False
    mode: str = "sync"


@dataclass(frozen=True)
class WriteOp:
    op: str
    document_id: str
    update_mode: str


@dataclass(frozen=True)
class Reason:
    code: str | None = None
    matched: str | None = None
    duplicate_of: str | None = None


@dataclass(frozen=True)
class Decision:
    outcome: str
    document_id: str | None
    writes: tuple[WriteOp, ...]
    reason: Reason | None
    metadata: dict[str, str]
    recall_query: str = ""
    stale_literal: str | None = None


@dataclass(frozen=True)
class ExistingDoc:
    document_id: str
    original_text: str
    content_hash: str | None
    created_at: str
    updated_at: str
    memory_unit_count: int
    metadata: dict[str, str]


@dataclass(frozen=True)
class Readback:
    ok: bool
    checked: list[str]
    document: dict[str, Any]
    details: dict[str, Any]

    def as_payload(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checked": list(self.checked),
            "document": self.document,
            "details": dict(self.details),
        }
