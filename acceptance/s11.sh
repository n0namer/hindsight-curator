#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
R=$(ing "acc-s11-$RUN_ID" '{"text":"asdkjh qwe zxc 123 lorem ipsum","entity":{"kind":"svc","name":""},"source_ref":"paste:chat","observed_at":"2026-12-06T09:30:00Z","revision":"1"}')

ck outcome        REJECT            "$(echo "$R" | J outcome)"
ck reason_code    irrelevant.no_entity "$(echo "$R" | J reason.code)"
ck document_null  ""                "$(echo "$R" | J document_id)"
ck upstream_calls 0                 "$(echo "$R" | J upstream_calls)"
ck no_doc_created  0 "$(ndocs "asdkjh")"
done_
