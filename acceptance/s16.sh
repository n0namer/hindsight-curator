#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-ledger-api; drop "$ID" >/dev/null

R=$(ing "acc-s16-$RUN_ID" '{"text":"Service ledger-api listens on TCP port 19001.","entity":{"kind":"svc","name":"ledger-api"},"source_ref":"repo:acme/ledger@v1","observed_at":"2026-12-06T14:00:00Z","revision":"1","mode":"async"}')

ck outcome      CREATE "$(echo "$R" | J outcome)"
ck readback_ok  true   "$(echo "$R" | J readback.ok)"
ck op_recorded  "true" "$(echo "$R" | J readback.details.operation_id | grep -qE '^[0-9a-f-]{36}$' && echo true || echo false)"
ck doc_exists   200    "$(code "$B/v1/default/banks/$BANK/documents/$ID")"
ck op_completed completed "$(hs "$B/v1/default/banks/$BANK/operations?limit=50" | J operations \
   | python3 -c 'import sys,json
docs=[o for o in json.load(sys.stdin) if o.get("document_id")=="svc-ledger-api"]
print(docs[0]["status"] if docs else "none")')"
ck recall_ok    yes "$(hits "ledger-api TCP port" "$ID" 19001)"
done_
