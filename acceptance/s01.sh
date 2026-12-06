#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-billing-api; drop "$ID" >/dev/null

R=$(ing "acc-s01-$RUN_ID" '{
  "text":"Service billing-api listens on TCP port 18081.",
  "entity":{"kind":"svc","name":"billing-api"},
  "source_ref":"repo:acme/platform/README.md@a1b2c3d",
  "observed_at":"2026-12-06T01:00:00Z","revision":"1"}')

ck outcome           CREATE "$(echo "$R" | J outcome)"
ck document_id       "$ID"    "$(echo "$R" | J document_id)"
ck upstream_calls    1        "$(echo "$R" | J upstream_calls)"
ck readback_ok       true     "$(echo "$R" | J readback.ok)"

ck get_http          200    "$(wait_doc "$ID")"
D=$(doc "$ID")
ck text_match        "Service billing-api listens on TCP port 18081." "$(echo "$D" | J original_text)"
ck source_ref        "repo:acme/platform/README.md@a1b2c3d"          "$(echo "$D" | J document_metadata.source_ref)"
ck revision          1      "$(echo "$D" | J document_metadata.revision)"
ck units_ge_1        true   "$([ "$(echo "$D" | J memory_unit_count)" -ge 1 ] && echo true || echo false)"
ck only_one_doc      1        "$(ndocs "$ID")"
ck recall_current    yes    "$(hits "billing-api TCP port" "$ID" 18081)"
done_
