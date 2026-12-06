#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-idem-api; drop "$ID" >/dev/null
OPS0=$(ops_for "$ID")   # операции не удаляются: считаем дельту за прогон
BODY='{"text":"Service idem-api listens on TCP port 18601.","entity":{"kind":"svc","name":"idem-api"},"source_ref":"repo:acme/idem@v1","observed_at":"2026-12-06T07:00:00Z","revision":"1"}'

R1=$(ing "acc-s08-${RUN_ID}-req-1" "$BODY")       # первая подача
R2=$(ing "acc-s08-${RUN_ID}-req-2" "$BODY")       # тот же контент, новый request_id
R3=$(ing "acc-s08-${RUN_ID}-req-2" "$BODY")       # тот же request_id -> replay

ck r1 CREATE    "$(echo "$R1" | J outcome)"
ck r2 DUPLICATE "$(echo "$R2" | J outcome)"
ck r3 DUPLICATE "$(echo "$R3" | J outcome)"
ck r3_replayed  true  "$(echo "$R3" | J journal.replayed)"
ck seq_equal    "$(echo "$R2" | J journal.seq)" "$(echo "$R3" | J journal.seq)"
ck one_doc      1 "$(ndocs "$ID")"
ck ops_for_doc  1 "$(( $(ops_for "$ID") - OPS0 ))"
done_
