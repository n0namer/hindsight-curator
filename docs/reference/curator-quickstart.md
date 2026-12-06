# Curator quickstart

[Documentation](../README.md) | [Repository](../../README.md)

From a running router to a verified, journaled write in five minutes. The full contract — all seven outcomes, the `document_id` convention, readback checks — lives in [Knowledge Curator](../curator.md).

Prerequisites:

- A running Memory Router (see [Getting started](../getting-started.md)), health check answering on `http://127.0.0.1:8890`.
- A reachable Hindsight 1.3.1 service.
- A test bank. The examples use `curator-test`. Never point them at a production bank; `hermes` is protected by default anyway.

Ground rules: one self-contained statement per ingest, always with `source_ref` and `observed_at`, and a fresh `X-Request-Id` per logical submission.

## 1. Install and start with the curator enabled

Install from the repository root:

```bash
pip install -e .            # or, inside a virtualenv: .venv/bin/pip install -e '.[dev]'
```

Then start with the curator enabled. The canonical start command is `python -m memory_router` — the same entrypoint the Dockerfile uses:

```bash
export HINDSIGHT_BASE_URL=https://hindsight.example.internal
# If your Hindsight requires a key, export it from your secret store, e.g.:
#   export HINDSIGHT_API_KEY=<key-from-your-secret-store>
export MEMORY_ROUTER_CURATOR_ENABLED=true
export MEMORY_ROUTER_CURATOR_JOURNAL_PATH=./data/curator/decisions.jsonl
export MEMORY_ROUTER_CURATOR_PROTECTED_BANKS=hermes
export MEMORY_ROUTER_CURATOR_READBACK_TIMEOUT_MS=15000

python -m memory_router     # listens on 127.0.0.1:8890 (MEMORY_ROUTER_HOST / MEMORY_ROUTER_PORT)
curl --fail http://127.0.0.1:8890/health/ready
```

With Docker Compose instead, put `MEMORY_ROUTER_CURATOR_ENABLED=true` in `.env` and restart:

```bash
docker compose up -d
```

The journal defaults to `./data/curator/decisions.jsonl`; set `MEMORY_ROUTER_CURATOR_JOURNAL_PATH` only to move the file. The protected-bank list defaults to `hermes`.

## 2. First ingest (CREATE)

```bash
curl -sS -X POST http://127.0.0.1:8890/v1/curator/banks/curator-test/ingest \
  -H 'Content-Type: application/json' \
  -H 'X-Request-Id: quickstart-01-create' \
  -d '{
    "text": "Service billing-api listens on TCP port 18081.",
    "entity": {"kind": "svc", "name": "billing-api"},
    "source_ref": "repo:acme/platform/README.md@a1b2c3d",
    "observed_at": "2026-12-06T01:00:00Z",
    "revision": "1"
  }'
```

Expected response (abbreviated):

```json
{
  "request_id": "quickstart-01-create",
  "bank_id": "curator-test",
  "document_id": "svc-billing-api",
  "outcome": "CREATE",
  "upstream_calls": 1,
  "writes": [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
  "readback": {"ok": true, "checked": ["document_exists", "content_match", "metadata_match", "recall_current_present"]},
  "reason": null,
  "journal": {"seq": 1, "path": "./data/curator/decisions.jsonl", "replayed": false}
}
```

The id `svc-billing-api` comes from the entity convention, not from a generator. `readback.ok=true` means the write was verified after the fact, not just accepted.

## 3. Re-submit the same item (DUPLICATE)

Send the identical body again with a **new** `X-Request-Id`:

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

Nothing was stored twice: `upstream_calls=0` means the curator never called retain. Sending the *same* `X-Request-Id` instead would replay the recorded response (`journal.replayed=true`) without a new decision.

## 4. Update a value (UPDATE)

The same source reports a new port:

```bash
curl -sS -X POST http://127.0.0.1:8890/v1/curator/banks/curator-test/ingest \
  -H 'Content-Type: application/json' \
  -H 'X-Request-Id: quickstart-04-update' \
  -d '{
    "text": "Service billing-api listens on TCP port 18091.",
    "entity": {"kind": "svc", "name": "billing-api"},
    "source_ref": "repo:acme/platform/README.md@a1b2c3d",
    "observed_at": "2026-12-06T02:00:00Z",
    "revision": "2"
  }'
```

Expected: `outcome=UPDATE`, the same `document_id`, and `readback.checked` containing `recall_stale_absent` — recall no longer returns `18081` for this document. An independent `source_ref` with a conflicting value would have been a `CONTRADICTION` instead, keeping both versions.

## 5. Rehearse without writing (dry-run)

Add `"dry_run": true` to a request for a new entity:

```json
{
  "outcome": "CREATE",
  "dry_run": true,
  "upstream_calls": 0,
  "writes": [],
  "would_write": [{"op": "retain", "document_id": "svc-reporting-api", "update_mode": "replace"}],
  "readback": null
}
```

The full decision path ran, the plan is in `would_write`, and nothing was stored: `upstream_calls=0` and the document does not exist.

## 6. Read the decision journal

```bash
curl -sS http://127.0.0.1:8890/v1/curator/banks/curator-test/decisions?limit=5
```

Returns `{"items": [...]}` — the same content as the JSONL file at `MEMORY_ROUTER_CURATOR_JOURNAL_PATH`. Each line is one decision with `request_id`, `outcome`, `seq`, `dry_run` and the write/readback details; `seq` increases strictly, and refused content never appears in it.

## 7. Confirm the protected bank refusal

```bash
curl -i -X POST http://127.0.0.1:8890/v1/curator/banks/hermes/ingest \
  -H 'Content-Type: application/json' \
  -H 'X-Request-Id: quickstart-07-protected' \
  -d '{"text":"probe","entity":{"kind":"svc","name":"probe"},"source_ref":"test","observed_at":"2026-12-06T03:00:00Z","revision":"1"}'
```

Expected: HTTP `403` with `{"error":"bank_protected","bank_id":"hermes","document_id":null,"upstream_calls":0}`. The request never reaches Hindsight — `upstream_calls=0` proves the refusal happened before any upstream call. Change the list with `MEMORY_ROUTER_CURATOR_PROTECTED_BANKS`.

## 8. Run the acceptance suite

The acceptance matrix pins the contract: 18 scenarios, each a curl snippet with machine-checkable assertions, targeting only `curator-test` on `127.0.0.1:8890`.

```bash
bash acceptance/s01.sh          # one scenario: CREATE with a convention id
bash acceptance/run.sh          # the whole suite
```

Each scenario prints `PASS`/`FAIL` lines and ends with `N passed, 0 failed`. The suite needs only `curl` and `python3`, refuses to run against the protected bank `hermes`, and a full re-run must reproduce the same outcomes. Point it at your Hindsight with `HINDSIGHT_URL` and `HINDSIGHT_API_KEY` (from your secret store — never a literal key). If you set a custom `MEMORY_ROUTER_CURATOR_JOURNAL_PATH`, export the same value as `CURATOR_JOURNAL` so the suite can read the journal file.

## Next

- Full contract: [Knowledge Curator](../curator.md)
- All settings: [environment variables](environment-variables.md)
