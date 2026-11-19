#!/usr/bin/env bash
# THE CONTROL. Rebuild from the current source, render the legacy Table cases (tests/fixtures.json x
# light/dark x narrow/wide + high contrast wide) once per variant and diff each against tests/baselines
# (DOM through the registered-delta legacy view, and PNG under tests/legacy_compare.py's region rules).
#   absent   no cycleSettings object (every saved report from before Cycle)
#   table    cycleSettings.mode = "table"
#   bogus    cycleSettings.mode = "bogus"   (invalid persisted value must fall back to Table)
#   hidden   cycleSettings.mode = "table" with every hidden Cycle setting saved at a non-default value
#   positive tableSettings.rowHeight = 33  (POSITIVE CONTROL: must DIFFER, proves the diff can see a
#            formatting-object change; used by tests/mutation_check.sh, never part of the default run)
# Prints "CONTROL <variant>: N/M identical" and, on the default run, "PANE table: N/M ..." (tests/pane_check.py:
# the Table-mode formatting model vs main's). Exits 1 on any difference.
# Usage: bash tests/control.sh [variant ...]   (default: absent table bogus hidden)
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
mkdir -p "$ST_OUT"
VARIANTS=("$@"); [ ${#VARIANTS[@]} -eq 0 ] && VARIANTS=(absent table bogus hidden)
node "$HERE/build.cjs" > "$ST_OUT/build.log" 2>&1 || { cat "$ST_OUT/build.log"; echo "CONTROL: build failed"; exit 2; }
echo "CONTROL source: $(git -C "$HERE/.." rev-parse --short HEAD) worktree-dirty-src=$( [ -n "$(git -C "$HERE/.." status --porcelain -- src capabilities.json style stringResources)" ] && echo yes || echo no)"
status=0
for v in "${VARIANTS[@]}"; do
  case "$v" in
    absent)   overlay='{}' ;;
    table)    overlay='{"cycleSettings":{"mode":"table"}}' ;;
    bogus)    overlay='{"cycleSettings":{"mode":"bogus"}}' ;;
    hidden)   overlay='{"cycleSettings":{"mode":"table","style":"shareOfMonthBars","panelOrder":"descending","bucketAggregation":"mean","showMean":false}}' ;;
    positive) overlay='{"tableSettings":{"rowHeight":33}}' ;;
    *) echo "unknown variant $v"; exit 2 ;;
  esac
  rm -rf "$ST_OUT/control-$v"
  python3 "$HERE/render.py" --out "$ST_OUT/control-$v" --overlay "$overlay" --legacy-view > "$ST_OUT/control-$v.log" 2>&1
  # Desktop fix round 2: head is compared with main's baselines through the legacy view, i.e. after the inverse
  # transforms of the deltas registered in tests/registered_deltas.json (tests/legacy_compare.py: unexplained,
  # unregistered and stale all fail; PNGs may differ only in the registered regions).
  python3 "$HERE/legacy_compare.py" "$HERE/baselines" "$ST_OUT/control-$v" "$v" --png > "$ST_OUT/control-$v.cmp" 2>&1 || status=1
  sed -e "1s/^LEGACY /CONTROL /" "$ST_OUT/control-$v.cmp"
done
# Table-mode format pane vs main (default run only; the positive control is about rendering)
if [ "$#" -eq 0 ]; then python3 "$HERE/pane_check.py" || status=1; fi
exit $status
