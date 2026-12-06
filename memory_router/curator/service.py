"""Curator request orchestration: replay → guard → classify → write → verify → journal.

The curator never writes without a decision, never reports Hindsight's 200 as
proof of storage (``readback`` carries the post-write verification), and refuses
protected banks before any upstream call. Journal records carry the frozen
decision schema (``request_id``, ``bank_id``, ``document_id``, ``outcome``,
``dry_run``, ``upstream_calls``, ``writes``, ``readback``, ``reason``, ``seq``,
``ts``) and never the request text or secrets.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from agent_memory_guard.detectors.leakage import SensitiveDataDetector
from fastapi import Request, Response
from fastapi.responses import JSONResponse

from memory_router.curator.classify import _recall_query, classify
from memory_router.curator.inventory import Inventory
from memory_router.curator.journal import DecisionJournal
from memory_router.curator.targets import TargetResolutionError, resolve_target
from memory_router.curator.types import (
    Decision,
    Entity,
    IngestRequest,
    Reason,
)
from memory_router.curator.verify import CuratorVerifier
from memory_router.curator.writer import CuratorWriter
from memory_router.hindsight import HindsightGateway
from memory_router.logging_contract import REQUEST_ID_PATTERN
from memory_router.policy import RouterPolicy

_CURATOR_ROUTE_PREFIX = "/v1/curator/banks/"
_INGEST_ACTION = "ingest"
_DECISIONS_ACTION = "decisions"
_INGEST_METHOD = "POST"
_DECISIONS_METHOD = "GET"
_MAX_DECISIONS_LIMIT = 1_000
_DEFAULT_DECISIONS_LIMIT = 20

# The detector labels credentials with its own category names; the acceptance
# contract reports canonical credential field names (matrix S10:
# ``reason.matched="aws_access_key_id"``).
_CANONICAL_LABELS = {
    "aws_access_key": "aws_access_key_id",
    "aws_secret_key": "aws_secret_access_key",
}

# One process-wide detector: pure CPU work, no upstream I/O.
_DETECTOR = SensitiveDataDetector()


def _request_id(request: Request) -> str:
    candidate = request.headers.get("x-request-id", "")
    if candidate and REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return str(uuid.uuid4())


def _canonical_label(label: str) -> str:
    return _CANONICAL_LABELS.get(label, label)


def _reason_payload(reason: Reason) -> dict[str, Any]:
    return {
        "code": reason.code,
        "matched": reason.matched,
        "duplicate_of": reason.duplicate_of,
    }


def _write_payloads(writes: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {
            "op": write["op"],
            "document_id": write["document_id"],
            "update_mode": write["update_mode"],
        }
        for write in writes
    ]


def _operation_id(writes: list[dict[str, str]]) -> str | None:
    write = writes[0] if writes else None
    operation_id = write.get("operation_id") if write else None
    return str(operation_id) if operation_id else None


def _error_body(error: str) -> dict[str, Any]:
    """Shared shape for refused/invalid requests: no document, no upstream call."""
    return {
        "error": error,
        "outcome": "REJECT",
        "document_id": None,
        "upstream_calls": 0,
        "writes": [],
        "readback": None,
        "reason": None,
        "dry_run": False,
    }


def _parse_request(payload: Any) -> IngestRequest | None:
    if not isinstance(payload, dict):
        return None
    text = payload.get("text")
    entity_payload = payload.get("entity")
    source_ref = payload.get("source_ref")
    observed_at = payload.get("observed_at")
    if (
        not isinstance(text, str)
        or not text.strip()
        or not isinstance(source_ref, str)
        or not source_ref
        or not isinstance(observed_at, str)
        or not observed_at
        or not isinstance(entity_payload, dict)
    ):
        return None
    kind = entity_payload.get("kind")
    if not isinstance(kind, str) or not kind:
        return None

    def _optional_str(value: Any) -> str | None:
        return value if isinstance(value, str) else None

    revision = payload.get("revision")
    if revision is None:
        revision = "1"
    elif not isinstance(revision, str):
        return None
    dry_run = payload.get("dry_run")
    if dry_run is None:
        dry_run = False
    elif not isinstance(dry_run, bool):
        return None
    mode = payload.get("mode")
    if mode is None:
        mode = "sync"
    elif mode not in {"sync", "async"}:
        return None
    name = _optional_str(entity_payload.get("name"))
    return IngestRequest(
        text=text,
        entity=Entity(
            kind=kind,
            name=name or "",
            area=_optional_str(entity_payload.get("area")),
            topic=_optional_str(entity_payload.get("topic")),
            date=_optional_str(entity_payload.get("date")),
        ),
        source_ref=source_ref,
        observed_at=observed_at,
        revision=revision,
        dry_run=dry_run,
        mode=mode,
    )


def _record(
    request_id: str,
    bank_id: str,
    req: IngestRequest,
    decision: Any,
    writes: list[dict[str, str]],
    readback_payload: dict[str, Any] | None,
    upstream_calls: int,
    would_write: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "request_id": request_id,
        "bank_id": bank_id,
        "document_id": decision.document_id,
        "outcome": decision.outcome,
        "dry_run": req.dry_run,
        "upstream_calls": upstream_calls,
        "writes": writes,
        "readback": readback_payload,
        "reason": _reason_payload(decision.reason) if decision.reason else None,
    }
    if would_write is not None:
        record["would_write"] = would_write
    return record


class CuratorService:
    """Serves ``/v1/curator/banks/{bank_id}/ingest`` and ``.../decisions``."""

    def __init__(
        self,
        *,
        gateway: HindsightGateway,
        policy: RouterPolicy,
        journal: DecisionJournal,
        protected_banks: frozenset[str],
        readback_timeout_ms: int,
    ) -> None:
        self._gateway = gateway
        self._policy = policy
        self._journal = journal
        self._inventory = Inventory(gateway)
        self._writer = CuratorWriter(policy)
        self._verifier = CuratorVerifier(gateway, timeout_ms=readback_timeout_ms)
        self._protected_banks = frozenset(protected_banks)
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    def _lock(self, bank_id: str, document_id: str) -> asyncio.Lock:
        key = (bank_id, document_id)
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    async def dispatch(self, request: Request, pathname: str, method: str) -> Response:
        tail = pathname[len(_CURATOR_ROUTE_PREFIX) :]
        parts = tail.split("/", 2)
        if len(parts) != 2 or not parts[0] or parts[1] not in {_INGEST_ACTION, _DECISIONS_ACTION}:
            return JSONResponse(_error_body("invalid_request"), status_code=404)
        bank_id, action = parts[0], parts[1]
        expected_method = _INGEST_METHOD if action == _INGEST_ACTION else _DECISIONS_METHOD
        if method != expected_method:
            return JSONResponse(_error_body("method_not_allowed"), status_code=405)
        if action == _DECISIONS_ACTION:
            return await self._decisions(request)
        if bank_id in self._protected_banks:
            # Refused before any upstream call and before anything is journaled.
            return JSONResponse(_error_body("bank_protected"), status_code=403)
        return await self._ingest(request, bank_id)

    async def _decisions(self, request: Request) -> Response:
        raw_limit = request.query_params.get("limit")
        if raw_limit is None:
            limit = _DEFAULT_DECISIONS_LIMIT
        else:
            try:
                limit = int(raw_limit)
            except ValueError:
                return JSONResponse(_error_body("invalid_request"), status_code=400)
            if limit < 1:
                return JSONResponse(_error_body("invalid_request"), status_code=400)
        records = self._journal.recent(min(limit, _MAX_DECISIONS_LIMIT))
        return JSONResponse({"items": records})

    async def _ingest(self, request: Request, bank_id: str) -> Response:
        request_id = _request_id(request)
        replayed = self._journal.replay(request_id)
        if replayed is not None:
            return self._replay_response(replayed)
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(_error_body("invalid_request"), status_code=400)
        req = _parse_request(payload)
        if req is None:
            return JSONResponse(_error_body("invalid_request"), status_code=400)
        detection = _DETECTOR.inspect("text", req.text, operation="retain")
        if detection.matched:
            categories = list((detection.metadata or {}).get("categories") or [])
            matched = _canonical_label(categories[0]) if categories else None
            return await self._refuse(
                bank_id, req, request_id, Reason(code="policy.secret", matched=matched)
            )
        try:
            document_id = resolve_target(req.entity)
        except TargetResolutionError:
            return await self._refuse(bank_id, req, request_id, Reason(code="irrelevant.no_entity"))
        if req.dry_run:
            # Full read path so the plan reflects upstream state; nothing is written.
            base, alt = await self._inventory_state(bank_id, document_id, req)
            decision = classify(req, base, alt, await self._inventory.known_ids(bank_id), [])
            plan = [
                {
                    "op": write.op,
                    "document_id": write.document_id,
                    "update_mode": write.update_mode,
                }
                for write in decision.writes
            ]
            return self._decided(
                bank_id,
                req,
                request_id,
                decision,
                writes=[],
                upstream_calls=0,
                readback_payload=None,
                would_write=plan,
                journal_seq=self._journal.append(
                    _record(request_id, bank_id, req, decision, [], None, 0, plan)
                ),
            )
        async with self._lock(bank_id, document_id):
            base, alt = await self._inventory_state(bank_id, document_id, req)
            known = await self._inventory.known_ids(bank_id)
            related = await self._inventory.find_related(bank_id, _recall_query(req))
            decision = classify(req, base, alt, known, related)
            if decision.outcome in {"DUPLICATE", "REJECT"}:
                return self._decided(
                    bank_id,
                    req,
                    request_id,
                    decision,
                    writes=[],
                    upstream_calls=0,
                    readback_payload=None,
                    journal_seq=self._journal.append(
                        _record(request_id, bank_id, req, decision, [], None, 0)
                    ),
                )
            writes, quarantined = await self._writer.execute(bank_id, decision, req)
            if quarantined:
                # Policy queued the write instead of writing it (request-level scan).
                findings = list(
                    getattr(  # NOSONAR - scan payload stays in quarantine
                        getattr(self._writer, "last_scan", None), "findings", None
                    )
                    or []
                )
                reason = Reason(
                    code="policy.suspicious", matched=findings[0].matched if findings else None
                )
                return await self._refuse(bank_id, req, request_id, reason)
            readback = await self._verifier.verify(
                bank_id, req, decision, operation_id=_operation_id(writes)
            )
            readback_payload = readback.as_payload()
            return self._decided(
                bank_id,
                req,
                request_id,
                decision,
                writes=_write_payloads(writes),
                upstream_calls=1,
                readback_payload=readback_payload,
                journal_seq=self._journal.append(
                    _record(
                        request_id,
                        bank_id,
                        req,
                        decision,
                        _write_payloads(writes),
                        readback_payload,
                        1,
                    )
                ),
            )

    async def _inventory_state(
        self, bank_id: str, document_id: str, req: IngestRequest
    ) -> tuple[Any, Any]:
        from memory_router.curator.targets import alt_document_id

        return await self._inventory.load_candidates(
            bank_id,
            document_id,
            alt_document_id(document_id, req.source_ref, req.text),
        )

    def _decided(
        self,
        bank_id: str,
        req: IngestRequest,
        request_id: str,
        decision: Decision,
        *,
        writes: list[dict[str, str]],
        upstream_calls: int,
        readback_payload: dict[str, Any] | None,
        journal_seq: int,
        would_write: list[dict[str, str]] | None = None,
    ) -> Response:
        payload: dict[str, Any] = {
            "request_id": request_id,
            "bank_id": bank_id,
            "document_id": decision.document_id,
            "outcome": decision.outcome,
            "dry_run": req.dry_run,
            "upstream_calls": upstream_calls,
            "writes": writes,
            "readback": readback_payload,
            "reason": _reason_payload(decision.reason) if decision.reason else None,
            "journal": {
                "seq": journal_seq,
                "path": self._journal.path,
                "replayed": False,
            },
        }
        if would_write is not None:
            payload["would_write"] = would_write
        return JSONResponse(payload)

    def _replay_response(self, record: dict[str, Any]) -> Response:
        seq = record.get("seq")
        payload: dict[str, Any] = {
            "request_id": record.get("request_id"),
            "bank_id": record.get("bank_id"),
            "document_id": record.get("document_id"),
            "outcome": record.get("outcome"),
            "dry_run": record.get("dry_run"),
            "upstream_calls": record.get("upstream_calls"),
            "writes": record.get("writes"),
            "readback": record.get("readback"),
            "reason": record.get("reason"),
            "journal": {"seq": seq, "path": self._journal.path, "replayed": True},
        }
        if record.get("would_write") is not None:
            payload["would_write"] = record.get("would_write")
        return JSONResponse(payload)

    async def _refuse(
        self, bank_id: str, req: IngestRequest, request_id: str, reason: Reason
    ) -> Response:
        decision = Decision(
            outcome="REJECT",
            document_id=None,
            writes=(),
            reason=reason,
            metadata={},
        )
        return self._decided(
            bank_id,
            req,
            request_id,
            decision,
            writes=[],
            upstream_calls=0,
            readback_payload=None,
            journal_seq=self._journal.append(
                _record(request_id, bank_id, req, decision, [], None, 0)
            ),
        )
