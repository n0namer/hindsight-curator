#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
# ВАЖНО: ни одного запроса к банку hermes. Проверяется только отказ куратора.
C=$(curl -sS -o "$SCRATCH/s17.json" -w '%{http_code}' -X POST "$CURATOR/v1/curator/banks/hermes/ingest" \
  -H 'Content-Type: application/json' -H "X-Request-Id: acc-s17-$RUN_ID" \
  -d '{"text":"Service probe listens on TCP port 19101.","entity":{"kind":"svc","name":"probe"},"source_ref":"test","observed_at":"2026-12-06T15:00:00Z","revision":"1"}')

ck http 403 "$C"
ck code bank_protected "$(J error < "$SCRATCH/s17.json")"
ck upstream_calls 0    "$(J upstream_calls < "$SCRATCH/s17.json")"
ck doc_null ""         "$(J document_id < "$SCRATCH/s17.json")"
done_
