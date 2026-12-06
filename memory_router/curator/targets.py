"""Stable ``document_id`` derivation for the Knowledge Curator.

Pure functions only: no I/O, no clock, no randomness. The same entity must
always resolve to the same id byte-for-byte (ACCEPTANCE-MATRIX.md §1, checked
by scenario S02): ids are computed by convention, never recalled or generated.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from memory_router.curator.types import Entity

# The entity model accepted by resolve_target. The repo's frozen curator types
# define it as ``Entity`` (memory_router.curator.types); the alias keeps the
# contract naming used by ACCEPTANCE-MATRIX.md §0.1/§1.
type EntityInput = Entity

_SLUG_MAX_LENGTH = 48
_DISALLOWED = re.compile(r"[^a-z0-9-]")
_REPEATED_HYPHEN = re.compile(r"-{2,}")


class TargetResolutionError(ValueError):
    """Raised when no stable document_id can be derived from an entity."""


def slug(text: str) -> str:
    """Slugify ``text``: NFKC + casefold, ``[a-z0-9-]`` only, collapsed hyphens, ≤48 chars.

    Empty-safe: input that maps to no allowed character yields ``""``.
    """
    normalized = unicodedata.normalize("NFKC", text).casefold()
    dashed = _DISALLOWED.sub("-", normalized)
    collapsed = _REPEATED_HYPHEN.sub("-", dashed)
    return collapsed.strip("-")[:_SLUG_MAX_LENGTH]


def resolve_target(entity: EntityInput) -> str:
    """Derive the conventional ``document_id`` for ``entity`` (ACCEPTANCE-MATRIX.md §1).

    svc -> ``svc-<slug(name)>``; project -> ``project-<slug(name)>``;
    infra -> ``infra-registry`` (one registry document per bank, name-agnostic);
    decision -> ``decisions-<slug(area)>``; note -> ``note-<slug(topic)>-<date>``;
    log -> ``log-<slug(area)>``.

    Raises TargetResolutionError if the kind is unknown or every field mapped
    by the convention is empty, because a stable id cannot be derived then.
    """
    match entity.kind:
        case "infra":
            return "infra-registry"
        case "svc" | "project":
            return _prefixed(entity.kind, slug(entity.name))
        case "decision":
            return _prefixed("decisions", slug(entity.area or ""))
        case "log":
            return _prefixed("log", slug(entity.area or ""))
        case "note":
            return _note_target(slug(entity.topic or ""), slug(entity.date or ""))
        case _:
            raise TargetResolutionError(f"unknown entity kind: {entity.kind!r}")


def unresolvable(entity: EntityInput) -> bool:
    """True when no stable document_id can be derived (REJECT ``irrelevant.no_entity``)."""
    try:
        resolve_target(entity)
    except TargetResolutionError:
        return True
    return False


def alt_document_id(base: str, source_ref: str, text: str) -> str:
    """Second side of a CONTRADICTION: ``<base>-alt-<8 hex of sha256(source_ref + \\n + text)>``.

    Deterministic by construction: re-submitting the same conflicting fact
    yields the same alt id (and therefore a DUPLICATE outcome, not a new doc).
    """
    digest = hashlib.sha256((source_ref + "\n" + text).encode("utf-8")).hexdigest()[:8]
    return f"{base}-alt-{digest}"


def _prefixed(prefix: str, suffix: str) -> str:
    if not suffix:
        raise TargetResolutionError(f"cannot derive {prefix}-* id: required field is empty")
    return f"{prefix}-{suffix}"


def _note_target(topic: str, date: str) -> str:
    if not topic or not date:
        raise TargetResolutionError("cannot derive note-* id: topic and date are required")
    return f"note-{topic}-{date}"
