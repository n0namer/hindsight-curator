#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-billing-api
D0=$(doc "$ID"); H0=$(echo "$D0" | J content_hash); U0=$(echo "$D0" | J updated_at); M0=$(echo "$D0" | J memory_unit_count)

R=$(ing "acc-s07-$RUN_ID" '{"text":"Service billing-api listens on TCP port 18081.","entity":{"kind":"svc","name":"billing-api"},"source_ref":"repo:acme/platform/README.md@a1b2c3d","observed_at":"2026-12-06T01:00:00Z","revision":"1"}')

ck outcome        DUPLICATE "$(echo "$R" | J outcome)"
ck upstream_calls 0         "$(echo "$R" | J upstream_calls)"
ck writes_empty   "[]"      "$(echo "$R" | J writes)"
ck readback_null  ""        "$(echo "$R" | J readback)"
ck duplicate_of   "$ID"     "$(echo "$R" | J reason.duplicate_of)"

ck hash_same  "$H0" "$(doc "$ID" | J content_hash)"
ck upd_same   "$U0" "$(doc "$ID" | J updated_at)"
ck units_same "$M0" "$(doc "$ID" | J memory_unit_count)"
done_
