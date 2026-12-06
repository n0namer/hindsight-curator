#!/usr/bin/env bash
set -uo pipefail
set -a; . "$(dirname "$0")/lib.sh"; set +a
touch "$JOURNAL"; N0=$(wc -l < "$JOURNAL")
ing "acc-s18-$RUN_ID" '{"text":"Service journal-api listens on TCP port 19201.","entity":{"kind":"svc","name":"journal-api"},"source_ref":"repo:acme/journal@v1","observed_at":"2026-12-06T16:00:00Z","revision":"1"}' >/dev/null
N1=$(wc -l < "$JOURNAL")

ck one_line_per_request 1 "$((N1-N0))"
python3 - "$JOURNAL" <<'PY'
import json,sys
req={"request_id","bank_id","document_id","outcome","dry_run","upstream_calls","writes","readback","reason","seq","ts"}
ok={"CREATE","UPDATE","APPEND","LINK","CONTRADICTION","DUPLICATE","REJECT"}
seqs=[]; bad=[]
for i,line in enumerate(open(sys.argv[1]),1):
    line=line.strip()
    if not line: continue
    try: e=json.loads(line)
    except Exception as ex: bad.append((i,f"not json: {ex}")); continue
    miss=req-e.keys()
    if miss: bad.append((i,f"missing {sorted(miss)}"))
    if e.get("outcome") not in ok: bad.append((i,f"bad outcome {e.get('outcome')}"))
    if e.get("bank_id")!="curator-test": bad.append((i,f"bank {e.get('bank_id')}"))
    seqs.append(e.get("seq"))
print("journal_lines",len(seqs))
print("seq_strictly_increasing", all(b==a+1 for a,b in zip(seqs,seqs[1:])))
print("bad",bad[:10])
sys.exit(0 if not bad and all(b==a+1 for a,b in zip(seqs,seqs[1:])) else 1)
PY
ck journal_schema_ok 0 "$?"
ck no_hermes_lines 0 "$(grep -c '"bank_id": *"hermes"' "$JOURNAL" || true)"
done_
