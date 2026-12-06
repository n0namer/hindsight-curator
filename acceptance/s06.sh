#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-inventory-api
purge "$ID"    # сносим и базовый, и возможный alt прошлых прогонов

ing "acc-s06a-$RUN_ID" '{"text":"Service inventory-api listens on TCP port 18201.","entity":{"kind":"svc","name":"inventory-api"},"source_ref":"repo:acme/inventory@v1","observed_at":"2026-12-01T00:00:00Z","revision":"1"}' >/dev/null
R=$(ing "acc-s06b-$RUN_ID" '{"text":"Service inventory-api listens on TCP port 18301, per vendor doc.","entity":{"kind":"svc","name":"inventory-api"},"source_ref":"vendor:acme-brochure-2025","observed_at":"2026-12-06T06:00:00Z","revision":"1"}')

ck outcome    CONTRADICTION "$(echo "$R" | J outcome)"
ALT=$(echo "$R" | J document_id); ckne alt_id "$ID" "$ALT"
ck two_docs_exist 2 "$(ndocs "$ID")"

DA=$(doc "$ID"); DB=$(doc "$ALT")
ck a_value_lit yes "$(echo "$DA" | J original_text | grep -q 18201 && echo yes || echo no)"
ck b_value_lit yes "$(echo "$DB" | J original_text | grep -q 18301 && echo yes || echo no)"
ck a_source "repo:acme/inventory@v1"   "$(echo "$DA" | J document_metadata.source_ref)"
ck b_source "vendor:acme-brochure-2025" "$(echo "$DB" | J document_metadata.source_ref)"
ck b_contradicts "$ID" "$(echo "$DB" | J document_metadata.contradicts)"
ck obs_differs yes "$( [ "$(echo "$DA" | J document_metadata.observed_at)" != "$(echo "$DB" | J document_metadata.observed_at)" ] && echo yes || echo no)"

# обе версии Recall-видимы, каждая со своим document_id
ck recall_a yes "$(hits "inventory-api TCP port" "$ID" 18201)"
ck recall_b yes "$(hits "inventory-api TCP port" "$ALT" 18301)"
done_
