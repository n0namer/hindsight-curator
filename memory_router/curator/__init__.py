"""Knowledge Curator: classify-before-write front end for Hindsight.

The curator inspects incoming items, classifies them into one of seven outcomes
(CREATE / UPDATE / APPEND / LINK / CONTRADICTION / DUPLICATE / REJECT) before any
write, writes through the router's retain pipeline, and verifies the write
afterward. See CONTRACT.md and docs/ for the frozen behavior contract.
"""

from __future__ import annotations

from memory_router.curator.targets import (
    EntityInput,
    TargetResolutionError,
    alt_document_id,
    resolve_target,
    slug,
)
from memory_router.curator.types import (
    CURATOR_TAG,
    KINDS,
    OUTCOMES,
    Decision,
    Entity,
    ExistingDoc,
    IngestRequest,
    Readback,
    Reason,
    WriteOp,
)

__all__ = [
    "CURATOR_TAG",
    "KINDS",
    "OUTCOMES",
    "Decision",
    "Entity",
    "EntityInput",
    "ExistingDoc",
    "IngestRequest",
    "Readback",
    "Reason",
    "TargetResolutionError",
    "WriteOp",
    "alt_document_id",
    "resolve_target",
    "slug",
]
