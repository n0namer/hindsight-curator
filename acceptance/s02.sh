#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
drop infra-registry note-deploy-runbook-2026-12-06 project-atlas >/dev/null

A=$(ing "acc-s02a-$RUN_ID" '{"text":"Registry of infrastructure services.","entity":{"kind":"infra","name":"registry"},"source_ref":"manual:infra@1","observed_at":"2026-12-06T01:00:00Z","revision":"1"}')
# RB (не B): локальная переменная отклика; имя B зарезервировано lib.sh
# (базовый URL Hindsight) — в матрице коллизия имён, ломающая wait_doc/doc.
RB=$(ing "acc-s02b-$RUN_ID" '{"text":"Deploy runbook: blue-green, 10 percent canary.","entity":{"kind":"note","topic":"deploy-runbook","date":"2026-12-06"},"source_ref":"wiki:runbook@7","observed_at":"2026-12-06T01:00:00Z","revision":"1"}')
C=$(ing "acc-s02c-$RUN_ID" '{"text":"Deploy runbook: blue-green, 10 percent canary.","entity":{"kind":"note","topic":"deploy-runbook","date":"2026-12-06"},"source_ref":"wiki:runbook@7","observed_at":"2026-12-06T01:00:00Z","revision":"1"}')
E=$(ing "acc-s02d-$RUN_ID" '{"text":"Project atlas ships the billing console.","entity":{"kind":"project","name":"Atlas"},"source_ref":"jira:ATLAS@5","observed_at":"2026-12-06T01:00:00Z","revision":"1"}')

ck infra_id      infra-registry                  "$(echo "$A" | J document_id)"
ck infra_outcome CREATE                          "$(echo "$A" | J outcome)"
ck note_id       note-deploy-runbook-2026-12-06  "$(echo "$RB" | J document_id)"
ck note_outcome  CREATE                          "$(echo "$RB" | J outcome)"
ck note_repeat   DUPLICATE                       "$(echo "$C" | J outcome)"
ck note_repeat_same_id note-deploy-runbook-2026-12-06 "$(echo "$C" | J document_id)"
ck project_slug  project-atlas                   "$(echo "$E" | J document_id)"
ck all_exist     "200 200 200" "$(wait_doc infra-registry) $(wait_doc note-deploy-runbook-2026-12-06) $(wait_doc project-atlas)"
done_
