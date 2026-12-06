#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
DEC=decisions-payments
drop "$DEC" >/dev/null
# предусловие: цели существуют (S01/S02), фиксируем их хэши
H_SVC=$(doc svc-billing-api | J content_hash); H_INF=$(doc infra-registry | J content_hash)

R=$(ing "acc-s05-$RUN_ID" '{"text":"Decision: svc-billing-api is deployed on infra-registry host eu-west-1a.","entity":{"kind":"decision","area":"payments"},"source_ref":"meeting:arch-2026-12-06","observed_at":"2026-12-06T05:00:00Z","revision":"1"}')

ck outcome        LINK "$(echo "$R" | J outcome)"
ck doc_id         "$DEC" "$(echo "$R" | J document_id)"
ck upstream_calls 1      "$(echo "$R" | J upstream_calls)"

D=$(doc "$DEC")
ck has_both yes "$(echo "$D" | J original_text | grep -q 'svc-billing-api' && echo "$D" | J original_text | grep -q 'infra-registry' && echo yes || echo no)"
ck svc_untouched "$H_SVC" "$(doc svc-billing-api | J content_hash)"
ck inf_untouched "$H_INF" "$(doc infra-registry | J content_hash)"
ck link_meta  "svc-billing-api" "$(echo "$D" | J document_metadata.links_to | tr ',' '\n' | grep -m1 svc-billing-api)"
done_
