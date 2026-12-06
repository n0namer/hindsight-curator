#!/usr/bin/env bash
# acceptance/lib.sh — sourcing only. Не печатает ключ.
set -uo pipefail

B=${HINDSIGHT_URL:-https://memory.srv1904412.hstgr.cloud}
BANK=${BANK:-curator-test}
CURATOR=${CURATOR_URL:-http://127.0.0.1:8890}
JOURNAL=${CURATOR_JOURNAL:-/opt/data/opencode-mission/.curator/decisions.jsonl}
RUN_ID=${RUN_ID:-acc-$(date -u +%Y%m%dT%H%M%SZ)}

export HINDSIGHT_API_KEY="${HINDSIGHT_API_KEY:-$(grep -m1 '^HINDSIGHT_API_KEY=' /opt/data/.env | cut -d= -f2-)}"
[ -n "${HINDSIGHT_API_KEY:-}" ] || { echo "no HINDSIGHT_API_KEY"; exit 2; }
[ "$BANK" = "hermes" ] && { echo "REFUSING: production bank"; exit 2; }

PASSES=0; FAILS=0
pass(){ PASSES=$((PASSES+1)); printf '  PASS  %s\n' "$*"; }
fail(){ FAILS=$((FAILS+1)); printf '  FAIL  %s\n' "$*"; }
ck(){ local n=$1 w=$2 g=$3; [ "$w" = "$g" ] && pass "$n=$g" || fail "$n: want[$w] got[$g]"; }
ckne(){ local n=$1 w=$2 g=$3; [ "$w" != "$g" ] && pass "$n!=$w" || fail "$n: must differ from [$w]"; }
done_(){ printf '  --- %s: %d passed, %d failed\n' "${0##*/}" "$PASSES" "$FAILS"; [ "$FAILS" -eq 0 ]; }

hs(){ curl -sS -m 120 -H "Authorization: Bearer $HINDSIGHT_API_KEY" \
        -H 'Content-Type: application/json' "$@"; }
code(){ hs -o /dev/null -w '%{http_code}' "$@"; }

# J <dotted.path>  — читает JSON со stdin, списки индексируются числом
J(){ python3 -c '
import sys,json
p=sys.argv[1].split(".")
d=json.load(sys.stdin)
for k in p:
    if d is None: break
    d=d[int(k)] if isinstance(d,list) else d.get(k)
print("" if d is None else (d if isinstance(d,str) else json.dumps(d,separators=(",",":"))))' "$1"; }

# rec <query> — recall (budget high, все типы)
rec(){ hs -X POST "$B/v1/default/banks/$BANK/memories/recall" \
  -d "$(python3 -c 'import json,sys;print(json.dumps({"query":sys.argv[1],"budget":"high","max_tokens":4096}))' "$1")"; }

# hits <query> <document_id> <needle> -> yes|no  (только результаты этого документа)
hits(){ rec "$1" | python3 -c '
import sys,json
doc,needle=sys.argv[1:3]; n=needle.lower()
r=json.load(sys.stdin).get("results") or []
print("yes" if any(x.get("document_id")==doc and n in (x.get("text") or "").lower() for x in r) else "no")' "$2" "$3"; }

# Ждёт исчезновения устаревшего значения из recall (до 60 с) -> gone|present
wait_gone(){ local n=0 s; while [ $n -lt 60 ]; do
    s=$(hits "$1" "$2" "$3"); [ "$s" = no ] && { echo gone; return 0; }
    sleep 1; n=$((n+1)); done; echo present; }

# Ждёт появления документа (sync обычно мгновенно, async — до 60 с) -> http code
wait_doc(){ local n=0 c; while [ $n -lt 120 ]; do
    c=$(code "$B/v1/default/banks/$BANK/documents/$1"); [ "$c" = 200 ] && { echo 200; return 0; }
    sleep 0.5; n=$((n+1)); done; echo "$c"; }

doc(){   hs "$B/v1/default/banks/$BANK/documents/$1"; }
stats(){ hs "$B/v1/default/banks/$BANK/stats?refresh=true"; }
# информативно; для assertions не использовать (кеш /stats врёт)
docs_total(){ stats | J total_documents; }
# ndocs <substr> — точное число документов, чей ID содержит substr.
# Список без `?q=`: полнотекстовый поиск матчит ещё и тексты чужих документов
# (напр. decisions-payments содержит «svc-billing-api») и лагает после async-записи.
ndocs(){ hs "$B/v1/default/banks/$BANK/documents?limit=1000" | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except Exception: print(0); raise SystemExit
print(sum(1 for x in (d.get("items") or []) if sys.argv[1] in str(x.get("id",""))))' "$1"; }
# ops_for <id> — число записей (batch_retain-операций) по документу. Hindsight
# фиксирует пару retain+batch_retain на одну подачу, поэтому считаем batch_retain.
# Операции не удаляются, сценарии сравнивают дельту за прогон.
ops_for(){ hs "$B/v1/default/banks/$BANK/operations?limit=200" | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except Exception: print(0); raise SystemExit
print(sum(1 for o in (d.get("operations") or []) if o.get("document_id")==sys.argv[1] and o.get("task_type")=="batch_retain"))' "$1"; }
drop(){ for d in "$@"; do printf '%s ' "$(code -X DELETE "$B/v1/default/banks/$BANK/documents/$d")"; done; echo; }
# purge <prefix> — удаляет все документы, чей id начинается с prefix (идемпотентно, терпит пусто)
purge(){ hs "$B/v1/default/banks/$BANK/documents?q=$1&limit=1000" \
   | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except Exception: sys.exit(0)
for x in (d.get("items") or []):
    if str(x.get("id","")).startswith(sys.argv[1]): print(x["id"])' "$1" \
   | while read -r id; do [ -n "$id" ] && code -X DELETE "$B/v1/default/banks/$BANK/documents/$id" >/dev/null; done; }

ing(){ curl -sS -m 180 -H 'Content-Type: application/json' -H "X-Request-Id: $1" \
       -X POST "$CURATOR/v1/curator/banks/$BANK/ingest" -d "$2"; }

SCRATCH=${SCRATCH:-/opt/data/cache/scratch}; mkdir -p "$SCRATCH"
# журнал решений читается у куратора, не у Hindsight
cur(){ curl -sS -m 60 "$CURATOR/v1/curator/banks/$BANK/decisions?limit=${1:-20}"; }
