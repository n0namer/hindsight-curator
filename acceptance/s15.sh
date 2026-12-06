#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
ID=svc-catalog-api; drop "$ID" >/dev/null
OPS0=$(ops_for "$ID")   # операции не удаляются: считаем дельту за прогон
BODY='{"text":"Service catalog-api listens on TCP port 18901.","entity":{"kind":"svc","name":"catalog-api"},"source_ref":"repo:acme/catalog@v1","observed_at":"2026-12-06T13:00:00Z","revision":"1"}'

ing "acc-s15-a-$RUN_ID" "$BODY" > "$SCRATCH/s15a.json" &
ing "acc-s15-b-$RUN_ID" "$BODY" > "$SCRATCH/s15b.json" &
wait
OA=$(J outcome < "$SCRATCH/s15a.json"); OB=$(J outcome < "$SCRATCH/s15b.json")
SORTED=$(printf '%s\n%s\n' "$OA" "$OB" | sort | tr '\n' ' ')
ck outcomes "CREATE DUPLICATE " "$SORTED"
ck both_valid_json true "$(python3 -c 'import json,sys
ok=all(json.load(open(p)).get("outcome") in {"CREATE","DUPLICATE"} for p in sys.argv[1:])
print("true" if ok else "false")' "$SCRATCH/s15a.json" "$SCRATCH/s15b.json")"
ck one_doc  1 "$(ndocs "$ID")"
ck one_op   1 "$(( $(ops_for "$ID") - OPS0 ))"
done_
