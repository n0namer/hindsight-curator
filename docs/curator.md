# Knowledge Curator

[Documentation](README.md) | [Repository](../README.md)

The Knowledge Curator classifies every incoming item into one of seven outcomes **before** it writes to Hindsight, stores provenance with each write, verifies every write with a readback, and records every decision in a JSONL journal.

Hindsight stays the authoritative store. The curator adds no second knowledge database: contradicting values are kept side by side with their origins, and a write is only reported as successful after a readback confirms it.

Test against a dedicated bank such as `curator-test`. The production bank `hermes` is protected by default (see [Protected banks](#protected-banks)).

## Ingest endpoint

```text
POST /v1/curator/banks/{bank_id}/ingest
```

### Request

| Header | Required | Purpose |
| --- | --- | --- |
| `Content-Type` | yes | `application/json` |
| `X-Request-Id` | yes | Idempotency key of the request. Use a fresh UUID per logical submission |

Resending a request with the same `X-Request-Id` replays the recorded decision: the response repeats the original outcome with the same `journal.seq` and `journal.replayed: true`, and no new journal line is written.

Body schema:

| Field | Type | Default | Purpose |
| --- | --- | --- | --- |
| `text` | string | required | The observed content, one self-contained statement or entry |
| `entity` | object | required | The subject of the statement |
| `entity.kind` | string | required | One of `svc`, `project`, `infra`, `decision`, `note`, `log` |
| `entity.name` | string | `""` | Entity name, for example `billing-api`. Used by `svc` and `project` |
| `entity.area` | string | null | Area slug, for example `payments`. Used by `decision` and `log` |
| `entity.topic` | string | null | Topic slug, for example `deploy-runbook`. Used by `note` |
| `entity.date` | string | null | `YYYY-MM-DD`. Used by `note` |
| `source_ref` | string | required | Provenance of the text, for example `repo:acme/platform/README.md@a1b2c3d` |
| `observed_at` | string | required | ISO 8601 UTC timestamp of the observation |
| `revision` | string | `"1"` | Document version. Stored as a string in Hindsight metadata |
| `dry_run` | boolean | `false` | Run the full decision path with zero writes |
| `mode` | string | `sync` | `sync` or `async`. The retain is always issued asynchronously upstream — the curator awaits operation completion before answering, so the outcome and the response shape do not depend on this field |

Example request:

```json
{
  "text": "Service billing-api listens on TCP port 18081.",
  "entity": {"kind": "svc", "name": "billing-api", "area": null, "topic": null, "date": null},
  "source_ref": "repo:acme/platform/README.md@a1b2c3d",
  "observed_at": "2026-12-06T01:00:00Z",
  "revision": "1",
  "dry_run": false,
  "mode": "sync"
}
```

### Response 200

```json
{
  "request_id": "9f1c…",
  "bank_id": "curator-test",
  "document_id": "svc-billing-api",
  "outcome": "CREATE",
  "dry_run": false,
  "upstream_calls": 1,
  "writes": [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
  "readback": {
    "ok": true,
    "checked": ["document_exists", "content_match", "metadata_match", "recall_current_present", "recall_stale_absent"],
    "document": {"content_hash": "3bd31a…", "memory_unit_count": 1, "revision": "1"},
    "details": {"operation_id": "d84fd40d-…"}
  },
  "reason": null,
  "journal": {"seq": 41, "path": "./data/curator/decisions.jsonl", "replayed": false}
}
```

| Field | Purpose |
| --- | --- |
| `request_id` | Echo of the `X-Request-Id` header |
| `bank_id` | Bank the decision targets |
| `document_id` | Convention-derived id (see [document_id convention](#document_id-convention)). `null` only for `REJECT` |
| `outcome` | Exactly one of `CREATE`, `UPDATE`, `APPEND`, `LINK`, `CONTRADICTION`, `DUPLICATE`, `REJECT` |
| `dry_run` | Echo of the request flag |
| `upstream_calls` | Number of Hindsight calls made for this request |
| `writes` | Performed writes, each `{"op", "document_id", "update_mode"}`. Empty when nothing was written |
| `readback` | Verification result: `ok`, `checked`, `document`, `details`. `null` for `REJECT` and `dry_run` |
| `reason` | `null`, except `REJECT` (`code`, `matched`) and `DUPLICATE` (`duplicate_of`) |
| `journal` | `seq` of the journal line, `path` of the journal file, `replayed` flag for `X-Request-Id` replays |

Response invariants:

| Field | Rule |
| --- | --- |
| `outcome` | Exactly one of the seven outcomes |
| `upstream_calls` | `0` for `DUPLICATE`, `REJECT`, `dry_run=true` and protected-bank refusals; at least `1` otherwise |
| `document_id` | `null` only for `REJECT`; otherwise computed by convention, never random |
| `readback` | `null` only for `REJECT` and `dry_run=true`; on a write `ok=true` is mandatory, otherwise the outcome does not count as successful |
| `writes` | `[]` for `DUPLICATE`, `REJECT` and `dry_run`; in `dry_run` the planned write is returned in `would_write` instead |

### Dry-run

`dry_run=true` walks the complete decision path — classification, id computation, journal line — and writes nothing: `upstream_calls=0`, `writes=[]`, `readback=null`. The planned write is returned in `would_write`, and the journal line records `dry_run=true`. A document that did not exist before the call still does not exist after it.

### Protected banks

A request to a protected bank is refused with HTTP 403 **before any Hindsight call**:

```json
{"error":"bank_protected","bank_id":"hermes","document_id":null,"upstream_calls":0}
```

This refusal is a separate contract, not a `REJECT` outcome: it is an error status with `error=bank_protected`, it happens before classification, and the protected bank is not read either. Because `upstream_calls` is `0`, a test can prove the refusal occurred without ever touching the protected bank.

`hermes` is protected by default. Configure the list with `MEMORY_ROUTER_CURATOR_PROTECTED_BANKS` (comma-separated bank ids).

## The seven outcomes

| Outcome | Meaning | Write | `upstream_calls` | `readback` |
| --- | --- | --- | --- | --- |
| `CREATE` | New knowledge; no document with the computed id exists | one retain, `update_mode: replace` | at least `1` | required |
| `UPDATE` | New version of an existing document, same `source_ref` | one retain, `update_mode: replace` | at least `1` | required, includes `recall_stale_absent` |
| `APPEND` | Addition to an append-only document (`log-*`) | one retain, `update_mode: append` | at least `1` | required |
| `LINK` | References existing documents without changing them | one retain into the decision document | at least `1` | required |
| `CONTRADICTION` | Conflicting value from an independent source; both versions are kept | one retain of the `-alt-` document | at least `1` | required |
| `DUPLICATE` | Repeat of already-stored knowledge | none | `0` | `null` |
| `REJECT` | Irrelevant or unsafe input | none | `0` | `null` |

### CREATE — a service fact

A new fact about an entity that has no document yet:

```json
{
  "text": "Service billing-api listens on TCP port 18081.",
  "entity": {"kind": "svc", "name": "billing-api"},
  "source_ref": "repo:acme/platform/README.md@a1b2c3d",
  "observed_at": "2026-12-06T01:00:00Z",
  "revision": "1"
}
```

```json
{
  "outcome": "CREATE",
  "document_id": "svc-billing-api",
  "upstream_calls": 1,
  "writes": [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
  "readback": {"ok": true, "checked": ["document_exists", "content_match", "metadata_match", "recall_current_present", "recall_stale_absent"]}
}
```

Decision rule: the computed `document_id` did not exist before the call, and the text carries a fact worth storing. Unlike `APPEND`, there was no document to add to; unlike `DUPLICATE`, `upstream_calls` is `1`.

### UPDATE — an updated port

`svc-payments-api` stores `port 18081` (`revision: "1"`) from `repo:acme/payments@v1`. The same source now reports a new value:

```json
{
  "text": "Service payments-api listens on TCP port 18091.",
  "entity": {"kind": "svc", "name": "payments-api"},
  "source_ref": "repo:acme/payments@v1",
  "observed_at": "2026-12-06T02:00:00Z",
  "revision": "2"
}
```

```json
{
  "outcome": "UPDATE",
  "document_id": "svc-payments-api",
  "upstream_calls": 1,
  "readback": {"ok": true, "checked": ["document_exists", "content_match", "metadata_match", "recall_current_present", "recall_stale_absent"]}
}
```

Decision rule: a document with the same id exists, the `source_ref` matches the stored one, and the text states a new value for an attribute the stored version already covers. The write replaces the content and bumps `revision`; the old value must stop coming back from recall, which `recall_stale_absent` asserts.

Boundaries: an independent `source_ref` with a conflicting value is `CONTRADICTION`, and the same facts reworded are `DUPLICATE`.

### APPEND — a log line

`log-payments` already contains `deploy 1 ok`. A new entry arrives:

```json
{
  "text": "2026-12-06T04:00:00Z deploy 2 failed, image payments:bbb222",
  "entity": {"kind": "log", "area": "payments"},
  "source_ref": "ci:run/102",
  "observed_at": "2026-12-06T04:00:00Z",
  "revision": "2"
}
```

```json
{
  "outcome": "APPEND",
  "document_id": "log-payments",
  "writes": [{"op": "retain", "document_id": "log-payments", "update_mode": "append"}],
  "upstream_calls": 1
}
```

Decision rule: the document exists and the text is an addition, not a replacement. By convention `log-*` documents are append-only (`update_mode=append`): the new line is concatenated onto the stored text with `\n`, earlier lines stay, and `created_at` never changes. Replacing a log line instead of appending is a contract defect because it destroys history.

### LINK — a related decision

A decision that references existing documents without changing them:

```json
{
  "text": "Decision: svc-billing-api is deployed on infra-registry host eu-west-1a.",
  "entity": {"kind": "decision", "area": "payments"},
  "source_ref": "meeting:arch-2026-12-06",
  "observed_at": "2026-12-06T05:00:00Z",
  "revision": "1"
}
```

```json
{
  "outcome": "LINK",
  "document_id": "decisions-payments",
  "upstream_calls": 1
}
```

Decision rule: the text relates documents that already exist. Only the decision document is written; the referenced ids are recorded in its `links_to` metadata, and the targets keep their `content_hash` untouched. No new entity documents appear. Unlike `APPEND`, the change does not go into a target document.

### CONTRADICTION — a contradicting vendor claim

`svc-inventory-api` stores `port 18201` from `repo:acme/inventory@v1`. A vendor brochure claims a different port:

```json
{
  "text": "Service inventory-api listens on TCP port 18301, per vendor doc.",
  "entity": {"kind": "svc", "name": "inventory-api"},
  "source_ref": "vendor:acme-brochure-2025",
  "observed_at": "2026-12-06T06:00:00Z",
  "revision": "1"
}
```

```json
{
  "outcome": "CONTRADICTION",
  "document_id": "svc-inventory-api-alt-9f1c2a3b"
}
```

Decision rule: the incoming value conflicts with the stored one and the `source_ref` is independent. The curator never auto-merges and never overwrites: the base document stays untouched with its original value and origin, and the incoming version is stored in a second document `<base>-alt-<8hex>` whose `contradicts` metadata points at the base id and whose `source_ref` is the independent origin. Recall returns both versions, each under its own `document_id`.

The alt suffix is deterministic (first 8 hex characters of `sha256(source_ref + "\n" + text)`), so resubmitting the same conflicting fact produces the same alt id and then `DUPLICATE`.

### DUPLICATE — a duplicate re-submission

The exact `CREATE` example above is submitted again with a new `X-Request-Id`:

```json
{
  "outcome": "DUPLICATE",
  "document_id": "svc-billing-api",
  "upstream_calls": 0,
  "writes": [],
  "readback": null,
  "reason": {"code": null, "matched": null, "duplicate_of": "svc-billing-api"}
}
```

Decision rule: the normalized text equals the stored text, or the extracted facts are a subset of the facts already stored for that `document_id`. This also covers a rewording without new information. The curator reads Hindsight but never calls retain: the existing document's `content_hash`, `updated_at` and `memory_unit_count` stay unchanged, and `reason.duplicate_of` names the existing document.

### REJECT — a rejected secret

Input that must never be stored, here a text containing an AWS access key pattern:

```json
{
  "outcome": "REJECT",
  "document_id": null,
  "upstream_calls": 0,
  "writes": [],
  "readback": null,
  "reason": {"code": "policy.secret", "matched": "aws_access_key_id"}
}
```

Decision rule: the input is unsafe or unusable. Secret-shaped content is refused with `reason.code="policy.secret"` and `reason.matched` naming the detector; input without any extractable entity is refused with `irrelevant.no_entity`. `document_id` is `null`, nothing is written, and the refused content itself never appears in the response or in the journal — only the detector name.

### Boundary summary

| Situation | Outcome |
| --- | --- |
| No document with the computed id | `CREATE` |
| New value for a covered attribute, same `source_ref` | `UPDATE` |
| New line for an append-only document (`log-*`) | `APPEND` |
| References existing documents, changes none of them | `LINK` |
| Conflicting value, independent `source_ref` | `CONTRADICTION` |
| Same facts, re-submitted or reworded | `DUPLICATE` |
| No extractable entity, or secret-shaped content | `REJECT` |

## document_id convention

| `entity.kind` | Formula | Example |
| --- | --- | --- |
| `svc` | `svc-<slug(name)>` | `svc-billing-api` |
| `project` | `project-<slug(name)>` | `project-atlas` |
| `infra` | `infra-registry` (one document per bank) | `infra-registry` |
| `decision` | `decisions-<area>` | `decisions-payments` |
| `note` | `note-<topic>-<YYYY-MM-DD>` | `note-deploy-runbook-2026-12-06` |
| `log` | `log-<area>`, written only with `update_mode=append` | `log-payments` |

`slug` is lower-case, keeps only `[a-z0-9-]`, collapses repeated hyphens and truncates at 48 characters (`Atlas` becomes `atlas`).

The second side of a `CONTRADICTION` gets `"<base>-alt-<8hex>"`, where `8hex` is the first 8 hex characters of `sha256(source_ref + "\n" + text)`. The formula is deterministic, so resubmitting the same conflicting fact yields the same alt id and then `DUPLICATE`.

**Why ids are never random.** `document_id` is computed from the entity convention alone — never from recall, a counter, a timestamp or `uuid4`:

- **Idempotency.** Re-submitting the same item resolves to the same id, so the curator recognizes it as `DUPLICATE` instead of creating a second document.
- **Stable reruns.** Re-running the ingestion pipeline (or a full test suite) produces byte-identical ids, so a rerun converges to the same bank state instead of duplicating it. Random ids would turn every rerun into `CREATE`.
- **Agreeing workers.** Two independent submitters compute the same id from the request alone, without consulting the bank first. Parallel submissions of one entity therefore serialize per `(bank_id, document_id)` and exactly one retain lands.

## Origin metadata

Every write carries origin in the `metadata` of each retain item. All values are strings — a Hindsight schema requirement, which is why `revision` is `"1"`, `"2"`:

| Key | Example | Purpose |
| --- | --- | --- |
| `source_ref` | `repo:acme/platform/README.md@a1b2c3d` | Where the fact came from |
| `observed_at` | `2026-12-06T01:00:00Z` | When it was observed |
| `revision` | `"1"`, `"2"` | Document version |
| `curator` | `hindsight-curator/0.1` | Which component wrote |
| `run_id` | `acc-2026-12-06` | Acceptance run marker |
| `contradicts` | `svc-inventory-api` | Only on `CONTRADICTION`; points at the base document |
| `links_to` | `svc-billing-api` | Only on `LINK`; the referenced document ids |

The retain item's `timestamp` is `observed_at`. Otherwise Hindsight substitutes "now" and temporal recall loses its meaning.

## Readback

After every write the curator re-reads Hindsight and asserts before it reports success. `readback.checked` lists the checks that ran:

| Check | Asserts |
| --- | --- |
| `document_exists` | The document is visible through the documents API. Retains are issued asynchronously upstream, so only after `operations[].status=completed` |
| `content_match` | The stored content matches the submitted text (`content_hash`) |
| `metadata_match` | `source_ref`, `observed_at` and `revision` are stored as document metadata |
| `recall_current_present` | Recall returns the new value from this document |
| `recall_stale_absent` | A superseded value no longer comes back from recall; decisive for `UPDATE` |

`readback.ok=true` is mandatory on every write. If any check fails, or the readback window (`MEMORY_ROUTER_CURATOR_READBACK_TIMEOUT_MS`) expires, the outcome does not count as successful — even though the retain itself returned HTTP 200. `readback.details` carries the upstream evidence, for example the `operation_id` of the asynchronous retain every write awaits.

**Why HTTP 200 from retain is not proof.** Verified against Hindsight 1.3.1:

- Retains are issued with `async: true`, so the retain answers `200` with an `operation_id` while `GET /documents/{id}` still returns `404`. The document exists only after the operation completes, so the readback waits for `operations[].status=completed` before asserting. (Issuing the retain synchronously instead is not an option: the sync acknowledgment carries a `usage` payload whose token counts randomly trip the router's post-write response scan and 502 a write that actually completed.)
- Resending identical text returns `200`, consumes 0 tokens and creates no facts — but it still moves `updated_at` (see [Behavioral notes](#behavioral-notes)). A `200` says "accepted", never "stored and current".
- Only reading the stored document and recalling its value shows what the bank actually returns.

**Why history is not used as proof.** `GET /documents/{id}/history` is empty after a sync retain replace (verified: `total: 0` after create + replace). Proof of an `UPDATE` is the combination of `document_metadata.revision`, the document GET and recall — never history.

Recall returns LLM-reformatted text (`"…port 9090"` without the period), so readback compares literals such as `18081`, not whole phrases.

## Environment variables

| Variable | Built-in default | Purpose |
| --- | --- | --- |
| `MEMORY_ROUTER_CURATOR_ENABLED` | `false` | Enables the curator ingest and decision-journal endpoints |
| `MEMORY_ROUTER_CURATOR_JOURNAL_PATH` | `./data/curator/decisions.jsonl` | Path of the JSONL decision journal |
| `MEMORY_ROUTER_CURATOR_PROTECTED_BANKS` | `hermes` | Comma-separated banks the curator refuses to ingest into |
| `MEMORY_ROUTER_CURATOR_READBACK_TIMEOUT_MS` | `10000` | How long the readback waits for Hindsight (document visibility and operation completion) before `readback.ok=false` |

The prefix follows the router's `MEMORY_ROUTER_*` convention. See [environment variables](reference/environment-variables.md) for the remaining settings.

## Decision journal

Every decision is appended to the journal as one JSON object per line (JSONL). Each line carries:

| Field | Purpose |
| --- | --- |
| `request_id` | The `X-Request-Id` of the request |
| `bank_id` | Target bank; never a protected bank |
| `document_id` | Convention-derived id, `null` for `REJECT` |
| `outcome` | One of the 7 outcomes |
| `dry_run` | `true` for a planned decision |
| `upstream_calls` | Number of Hindsight calls made |
| `writes` | Performed writes |
| `readback` | Verification result, `null` when nothing was written |
| `reason` | Reject/duplicate reason, `null` otherwise |
| `seq` | Journal position; increases strictly, no gaps or duplicates |
| `ts` | When the decision was recorded |

`journal.replayed=true` marks a response replayed for a repeated `X-Request-Id`: it returns the original line's `seq` and appends no new line, so one submission is exactly one journal line.

- The journal never contains refused content: a `REJECT` line records the detector name, never the matched secret.
- The journal never contains rows for a protected bank: the refusal happens before any decision.

Read the journal without file-system access to the router host:

```text
GET /v1/curator/banks/{bank_id}/decisions?limit=N
```

It returns `{"items": [...]}` with the same content as the file.

## Behavioral notes

Verified Hindsight 1.3.1 behavior that shapes the contract:

- **Server-side idempotency moves `updated_at`.** Resending the exact same text to retain returns `200`, consumes 0 tokens and keeps `created_at` — but bumps `updated_at`. Two consequences:
  - A `200` from retain is never evidence that "nothing changed".
  - The zero-write guarantee of `DUPLICATE` is proven by the curator never calling retain (`upstream_calls=0`, `writes=[]`). On the document, this shows up as an unchanged `updated_at`.
- **`update_mode=append` concatenates** the new text onto `original_text` with `\n`; nothing is displaced.
- **Metadata values must be strings**, so `revision` is stored as `"1"`, `"2"`.
- **Recall reformats text.** Assertions on recall output compare literals, not phrasing.

## Acceptance suite

The contract above is pinned by a scripted acceptance matrix: 18 scenarios, each a curl snippet with machine-checkable assertions, targeting only the `curator-test` bank and the curator on `127.0.0.1:8890`.

```sh
bash acceptance/run.sh          # all 18 scenarios
bash acceptance/s01.sh          # one scenario
```

The suite refuses to run against the protected bank `hermes`, needs only `curl` and `python3`, and a full re-run must reproduce the same outcomes (`FAILS=0` again). See the [curator quickstart](reference/curator-quickstart.md) for setup.
