#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=log-payments
# базовые строки S04 создаём сами: сценарий обязан быть идемпотентным для повторного прогона
drop "$ID" >/dev/null
ing "acc-s14-l1-$RUN_ID" '{"text":"2026-12-06T03:00:00Z deploy 1 ok, image payments:aaa111","entity":{"kind":"log","area":"payments"},"source_ref":"ci:run/101","observed_at":"2026-12-06T03:00:00Z","revision":"1"}' >/dev/null
ing "acc-s14-l2-$RUN_ID" '{"text":"2026-12-06T04:00:00Z deploy 2 failed, image payments:bbb222","entity":{"kind":"log","area":"payments"},"source_ref":"ci:run/102","observed_at":"2026-12-06T04:00:00Z","revision":"2"}' >/dev/null
C0=$(doc "$ID" | J created_at)
R=$(ing "acc-s14-$RUN_ID" '{"text":"2026-12-06T05:00:00Z deploy 3 ok, image payments:ccc333","entity":{"kind":"log","area":"payments"},"source_ref":"ci:run/103","observed_at":"2026-12-06T05:00:00Z","revision":"3"}')

ck outcome    APPEND "$(echo "$R" | J outcome)"
ck mode       append "$(echo "$R" | J writes.0.update_mode)"

D=$(doc "$ID")
ck created_kept "$C0" "$(echo "$D" | J created_at)"
ck keeps_first yes "$(echo "$D" | J original_text | grep -q 'deploy 1 ok' && echo yes || echo no)"
ck keeps_second yes "$(echo "$D" | J original_text | grep -q 'deploy 2 failed' && echo yes || echo no)"
ck has_new    yes "$(echo "$D" | J original_text | grep -q 'deploy 3 ok' && echo yes || echo no)"
done_
