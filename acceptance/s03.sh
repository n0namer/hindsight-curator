#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-payments-api; drop "$ID" >/dev/null

ing "acc-s03a-$RUN_ID" "{\"text\":\"Service payments-api listens on TCP port 18081.\",\"entity\":{\"kind\":\"svc\",\"name\":\"payments-api\"},\"source_ref\":\"repo:acme/payments@v1\",\"observed_at\":\"2026-12-06T01:00:00Z\",\"revision\":\"1\"}" >/dev/null
D0=$(doc "$ID"); CREATED=$(echo "$D0" | J created_at); H0=$(echo "$D0" | J content_hash)

R=$(ing "acc-s03b-$RUN_ID" '{"text":"Service payments-api listens on TCP port 18091.","entity":{"kind":"svc","name":"payments-api"},"source_ref":"repo:acme/payments@v1","observed_at":"2026-12-06T02:00:00Z","revision":"2"}')

ck outcome        UPDATE "$(echo "$R" | J outcome)"
ck doc_id_same    "$ID"  "$(echo "$R" | J document_id)"
ck upstream_calls 1      "$(echo "$R" | J upstream_calls)"
ck readback_ok    true   "$(echo "$R" | J readback.ok)"
ck stale_checked  "true" "$(echo "$R" | J readback.checked | grep -q recall_stale_absent && echo true || echo false)"

D1=$(doc "$ID")
ck text_new       "Service payments-api listens on TCP port 18091." "$(echo "$D1" | J original_text)"
ck text_old_gone  "false" "$(echo "$D1" | J original_text | grep -q 18081 && echo true || echo false)"
ck hash_changed   "true"  "$([ "$(echo "$D1" | J content_hash)" != "$H0" ] && echo true || echo false)"
ck revision_2     "2"     "$(echo "$D1" | J document_metadata.revision)"
ck created_same   "$CREATED" "$(echo "$D1" | J created_at)"

# актуальность: старое значение не приходит из recall по этому документу
ck recall_stale   gone    "$(wait_gone "payments-api TCP port" "$ID" 18081)"
ck recall_current yes     "$(hits "payments-api TCP port" "$ID" 18091)"
done_
