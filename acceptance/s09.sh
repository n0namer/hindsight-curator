#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-reporting-api; drop "$ID" >/dev/null

R=$(ing "acc-s09-$RUN_ID" '{"text":"Service reporting-api listens on TCP port 18701.","entity":{"kind":"svc","name":"reporting-api"},"source_ref":"repo:acme/reporting@v1","observed_at":"2026-12-06T08:00:00Z","revision":"1","dry_run":true}')

ck outcome          CREATE "$(echo "$R" | J outcome)"
ck dry_run_flag     true   "$(echo "$R" | J dry_run)"
ck upstream_calls   0      "$(echo "$R" | J upstream_calls)"
ck writes_empty     "[]"   "$(echo "$R" | J writes)"
ck would_write_doc  "$ID"  "$(echo "$R" | J would_write.0.document_id)"
ck would_write_mode replace "$(echo "$R" | J would_write.0.update_mode)"
ck readback_null    ""     "$(echo "$R" | J readback)"

ck doc_absent       404     "$(code "$B/v1/default/banks/$BANK/documents/$ID")"
ck no_doc_created   0 "$(ndocs "$ID")"
ck journal_dry      true    "$(cur 1 | J items.0.dry_run)"
done_
