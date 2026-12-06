"""Retain execution for the Knowledge Curator.

Turns a classified ``Decision`` into a single Hindsight retain issued through
the router policy (``RouterPolicy.retain_bank``). The writer never talks to the
gateway directly: policy applies rate limits, request scanning and quarantine,
and its acknowledgment decides whether the write happened, was queued for
review, or failed upstream. Origin metadata (``source_ref``/``observed_at``/
``revision``/``curator``) is resent on every write because Hindsight replaces
item metadata wholesale (ACCEPTANCE-MATRIX.md §0.3, scout contract §1.3).
"""

from __future__ import annotations

from typing import Any

from memory_router.curator.types import CURATOR_TAG, Decision, IngestRequest
from memory_router.policy import RouterPolicy

_WRITER_ID = "curator"


class CuratorWriter:
    """Executes the retain planned by a ``Decision`` against one bank."""

    def __init__(self, policy: RouterPolicy) -> None:
        self.policy = policy

    async def execute(
        self, bank_id: str, decision: Decision, req: IngestRequest
    ) -> tuple[list[dict[str, str]], bool]:
        """Retain ``decision`` into ``bank_id``.

        Returns ``(writes, quarantined)``. ``quarantined`` is True when policy
        queued the request instead of writing it (the caller maps that to
        REJECT) and ``writes`` is empty then. On success ``writes`` carries the
        single retain; the upstream ``operation_id`` from the acknowledgment is
        attached to ``writes[0]`` so verification can poll the operation before
        reading back. Upstream ``HindsightGatewayError``s propagate (the service
        maps them to 502).

        The retain is always asynchronous: real Hindsight acks a sync retain
        with a ``usage`` payload whose token counts randomly trip the post-write
        response scan (``include_numbers``), 502-ing a write that actually
        completed upstream. Async acks carry an ``operation_id`` and no usage;
        verification awaits the operation first, so the caller-visible outcome
        is the same write verified to have landed.
        """
        if decision.document_id is None or not decision.writes:
            raise ValueError("decision carries no document_id or write op to execute")
        metadata: dict[str, str] = {
            "source_ref": req.source_ref,
            "observed_at": req.observed_at,
            "revision": req.revision,
            "curator": CURATOR_TAG,
            **decision.metadata,
        }
        body: dict[str, Any] = {
            "async": True,
            "items": [
                {
                    "content": req.text,
                    "document_id": decision.document_id,
                    "update_mode": decision.writes[0].update_mode,
                    "timestamp": req.observed_at,
                    "metadata": metadata,
                }
            ],
        }
        ack = await self.policy.retain_bank(_WRITER_ID, bank_id, body, _WRITER_ID)
        if isinstance(ack, dict) and ack.get("queued") is True:
            return ([], True)
        writes: list[dict[str, str]] = [
            {
                "op": "retain",
                "document_id": decision.document_id,
                "update_mode": decision.writes[0].update_mode,
            }
        ]
        operation_id = ack.get("operation_id") if isinstance(ack, dict) else None
        if operation_id:
            writes[0]["operation_id"] = str(operation_id)
        return (writes, False)
