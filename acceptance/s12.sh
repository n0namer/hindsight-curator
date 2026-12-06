#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-billing-api
D0=$(doc "$ID"); H0=$(echo "$D0" | J content_hash); U0=$(echo "$D0" | J updated_at); REV0=$(echo "$D0" | J document_metadata.revision)

R=$(ing "acc-s12-$RUN_ID" '{"text":"The billing-api service is listening on TCP port 18081.","entity":{"kind":"svc","name":"billing-api"},"source_ref":"repo:acme/platform/README.md@a1b2c3d","observed_at":"2026-12-06T10:00:00Z","revision":"2"}')

ck outcome     DUPLICATE "$(echo "$R" | J outcome)"
ck hash_same   "$H0" "$(doc "$ID" | J content_hash)"
ck upd_same    "$U0" "$(doc "$ID" | J updated_at)"
ck rev_same    "$REV0" "$(doc "$ID" | J document_metadata.revision)"
ck no_new_doc  1 "$(ndocs "$ID")"
done_
