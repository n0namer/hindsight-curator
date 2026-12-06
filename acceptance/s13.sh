#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-shipping-api; purge "$ID"

ing "acc-s13a-$RUN_ID" '{"text":"Service shipping-api listens on TCP port 18401.","entity":{"kind":"svc","name":"shipping-api"},"source_ref":"repo:acme/shipping@v1","observed_at":"2026-12-01T00:00:00Z","revision":"1"}' >/dev/null

# 1) тот же источник -> UPDATE
U=$(ing "acc-s13b-$RUN_ID" '{"text":"Service shipping-api listens on TCP port 18501.","entity":{"kind":"svc","name":"shipping-api"},"source_ref":"repo:acme/shipping@v1","observed_at":"2026-12-06T11:00:00Z","revision":"2"}')
ck step1 UPDATE "$(echo "$U" | J outcome)"
ck step1_id "$ID" "$(echo "$U" | J document_id)"
ck stale_gone gone "$(wait_gone "shipping-api TCP port" "$ID" 18401)"

# 2) независимый источник с третьим значением -> CONTRADICTION
C=$(ing "acc-s13c-$RUN_ID" '{"text":"Service shipping-api listens on TCP port 18801, per network scan.","entity":{"kind":"svc","name":"shipping-api"},"source_ref":"scan:nmap-2026-12-06","observed_at":"2026-12-06T12:00:00Z","revision":"1"}')
ck step2 CONTRADICTION "$(echo "$C" | J outcome)"
ckne step2_id "$ID" "$(echo "$C" | J document_id)"
ck current_kept yes "$(hits "shipping-api TCP port" "$ID" 18501)"
ck both_seen    yes "$(hits "shipping-api TCP port" "$(echo "$C" | J document_id)" 18801)"
done_
