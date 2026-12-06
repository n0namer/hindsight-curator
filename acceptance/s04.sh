#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=log-payments; drop "$ID" >/dev/null

A=$(ing "acc-s04a-$RUN_ID" '{"text":"2026-12-06T03:00:00Z deploy 1 ok, image payments:aaa111","entity":{"kind":"log","area":"payments"},"source_ref":"ci:run/101","observed_at":"2026-12-06T03:00:00Z","revision":"1"}')
C0=$(doc "$ID" | J created_at); U1=$(doc "$ID" | J memory_unit_count)
# RB (не B): локальная переменная отклика; имя B зарезервировано lib.sh
# (базовый URL Hindsight) — в матрице коллизия имён, ломающая doc/ndocs.
RB=$(ing "acc-s04b-$RUN_ID" '{"text":"2026-12-06T04:00:00Z deploy 2 failed, image payments:bbb222","entity":{"kind":"log","area":"payments"},"source_ref":"ci:run/102","observed_at":"2026-12-06T04:00:00Z","revision":"2"}')

ck first_outcome  CREATE "$(echo "$A" | J outcome)"
ck second_outcome APPEND "$(echo "$RB" | J outcome)"
ck doc_id         "$ID"   "$(echo "$RB" | J document_id)"
ck write_mode     append "$(echo "$RB" | J writes.0.update_mode)"

D=$(doc "$ID")
ck has_first   yes "$(echo "$D" | J original_text | grep -q 'deploy 1 ok' && echo yes || echo no)"
ck has_second  yes "$(echo "$D" | J original_text | grep -q 'deploy 2 failed' && echo yes || echo no)"
ck line_split  yes "$(echo "$D" | J original_text | grep -q 'deploy 1 ok.*deploy 2 failed' && echo no || echo yes)"
ck units_grew  true "$([ "$(echo "$D" | J memory_unit_count)" -gt "$U1" ] && echo true || echo false)"
ck created_kept "$C0" "$(echo "$D" | J created_at)"
done_
