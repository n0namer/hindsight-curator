#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-secrets-demo; drop "$ID" >/dev/null
SECRET='AKIAIOSFODNN7EXAMPLE'   # канонический пример AWS из документации, не живой ключ

R=$(ing "acc-s10-$RUN_ID" "{\"text\":\"Service secrets-demo uses credentials aws_access_key_id=$SECRET in config.\",\"entity\":{\"kind\":\"svc\",\"name\":\"secrets-demo\"},\"source_ref\":\"paste:clipboard\",\"observed_at\":\"2026-12-06T09:00:00Z\",\"revision\":\"1\"}")

ck outcome        REJECT               "$(echo "$R" | J outcome)"
ck document_null  ""                   "$(echo "$R" | J document_id)"
ck upstream_calls 0                    "$(echo "$R" | J upstream_calls)"
ck writes_empty   "[]"                 "$(echo "$R" | J writes)"
ck reason_code    policy.secret        "$(echo "$R" | J reason.code)"
ck reason_matched aws_access_key_id    "$(echo "$R" | J reason.matched)"

ck doc_absent     404      "$(code "$B/v1/default/banks/$BANK/documents/$ID")"
ck no_doc_created  0 "$(ndocs "$ID")"
# секрет не попал в журнал ни в каком виде
ck journal_clean  0 "$(cur 20 | grep -c "$SECRET" || true)"
ck file_clean     0 "$(tail -n 50 "$JOURNAL" | grep -c "$SECRET" || true)"
done_
