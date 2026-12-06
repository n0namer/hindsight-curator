#!/usr/bin/env bash
# acceptance/run.sh — прогон всех 18 сценариев (индекс запуска, §8 матрицы).
#
#   bash acceptance/run.sh      # все 18 сценариев (из любого CWD)
#   bash acceptance/s03.sh      # один сценарий
#
# Блок считается пройденным, если его done_ отчитался FAILS=0 (exit 0).
# Вывод каждого сценария (PASS/FAIL строки) сохраняется в acceptance/out/sNN.log,
# в конце — суммарный итог по всем блокам; ненулевой exit, если хоть один блок упал.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/out"
mkdir -p "$OUT"

# Детерминизм банка: фоновая консолидация Hindsight переписывает/удаляет документы
# между записью и проверкой (S05/S08 гибли именно так). Отключаем её на банке
# curator-test до сценариев — идемпотентно, нужен токен из lib.sh.
set -a; . "$HERE/lib.sh"; set +a
curl -sS -m 30 -X PATCH -H "Authorization: Bearer $HINDSIGHT_API_KEY" -H 'Content-Type: application/json' \
  -d '{"updates":{"enable_auto_consolidation":false}}' \
  "$B/v1/default/banks/$BANK/config" > /dev/null || {
  echo "WARNING: cannot pin bank config (enable_auto_consolidation=false)" >&2
}

TOTAL_PASSES=0; TOTAL_FAILS=0; FAILED=0; SUMMARIZED=0; FAILED_LIST=""

for s in 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18; do
  script="${HERE}/s${s}.sh"
  echo "=== S${s} ==="
  if [ ! -f "$script" ]; then
    echo "SCENARIO S${s} FAILED (missing: $script)"
    FAILED=$((FAILED+1)); FAILED_LIST="$FAILED_LIST S${s}"
    continue
  fi
  if bash "$script" 2>&1 | tee "${OUT}/s${s}.log"; then
    :
  else
    echo "SCENARIO S${s} FAILED"
    FAILED=$((FAILED+1)); FAILED_LIST="$FAILED_LIST S${s}"
  fi
  # итог строки done_: "  --- sNN.sh: X passed, Y failed"
  if summary=$(sed -n "s/^  --- s${s}\.sh: \([0-9]\{1,\}\) passed, \([0-9]\{1,\}\) failed$/\1 \2/p" "${OUT}/s${s}.log" | tail -n 1) && [ -n "$summary" ]; then
    read -r p f <<<"$summary"
    TOTAL_PASSES=$((TOTAL_PASSES+p))
    TOTAL_FAILS=$((TOTAL_FAILS+f))
    SUMMARIZED=$((SUMMARIZED+1))
  else
    echo "WARNING: no done_ summary line for S${s}" >&2
  fi
done

echo
echo "==== ACCEPTANCE SUMMARY ===="
echo "blocks:  $((18-FAILED))/18 passed${FAILED_LIST:+, failed:${FAILED_LIST}}"
echo "asserts: ${TOTAL_PASSES} passed, ${TOTAL_FAILS} failed (summary lines: ${SUMMARIZED}/18)"
echo "logs:    ${OUT}/sNN.log"

if [ "$FAILED" -eq 0 ] && [ "$TOTAL_FAILS" -eq 0 ] && [ "$SUMMARIZED" -eq 18 ]; then
  echo "ALL SCENARIOS PASSED"
  exit 0
fi
echo "ACCEPTANCE FAILED"
exit 1
