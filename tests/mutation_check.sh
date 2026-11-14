#!/usr/bin/env bash
# Can the baseline fail? One formatting-object POSITIVE control plus one-line source mutations to legacy
# Table code; each must make the control report a NON-zero difference count. A settings mutation must make
# the PANE comparison differ. Each file is restored with `git checkout -- <file>` and the tree must be
# clean afterwards.   bash tests/mutation_check.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
[ -z "$(git status --porcelain -- src)" ] || { echo "REFUSE: src is not clean"; exit 2; }
fail=0
count_changed() {  # $1 = control output, $2 = variant
  local same total
  same=$(echo "$1" | sed -n "s/^CONTROL $2: \([0-9]*\)\/\([0-9]*\) identical.*/\1/p")
  total=$(echo "$1" | sed -n "s/^CONTROL $2: \([0-9]*\)\/\([0-9]*\) identical.*/\2/p")
  echo $(( total - same )) "$total"
}
patch_once() {  # file anchor replacement
  python3 - "$1" "$2" "$3" <<'PY'
import sys
p, a, r = sys.argv[1:4]
s = open(p).read()
assert s.count(a) == 1, f"anchor matched {s.count(a)} times"
open(p, 'w').write(s.replace(a, r))
PY
}
# P0: formatting-object positive control (tableSettings.rowHeight 32 -> 33), no source change
out=$(bash "$HERE/control.sh" positive); rc=$?
read changed total <<< "$(count_changed "$out" positive)"
echo "POSITIVE rowHeight=33: $changed/$total cases changed (control exit $rc)"
[ "$changed" -gt 0 ] || { echo "POSITIVE: BASELINE CANNOT SEE A FORMATTING-OBJECT CHANGE"; fail=1; }
run_mutation() {
  local name="$1" file="$2" anchor="$3" replacement="$4"
  patch_once "$file" "$anchor" "$replacement" || { fail=1; return; }
  out=$(bash "$HERE/control.sh" absent); rc=$?
  git checkout -- "$file"
  read changed total <<< "$(count_changed "$out" absent)"
  echo "MUTATION $name: $changed/$total cases changed (control exit $rc)"
  if [ "$changed" -eq 0 ]; then echo "MUTATION $name: BASELINE CANNOT SEE THIS CHANGE"; fail=1; fi
  [ -z "$(git status --porcelain -- src)" ] || { echo "MUTATION $name: tree not clean after revert"; fail=1; }
}
run_mutation M1-geometry src/visual.ts 'th.style.height = rowHeight + "px";' 'th.style.height = (rowHeight + 0.5) + "px";'
run_mutation M2-text src/visual.ts 'addTh("Δ", "measure-cell");' 'addTh("Delta", "measure-cell");'
run_mutation M3-empty-state src/visual.ts 'empty.className = "empty-state";' 'empty.className = "empty-state muted";'
# P4: the pane comparison can see a settings change (a renamed pane slice)
patch_once src/settings.ts 'displayName: "Side Padding",' 'displayName: "Side padding",'
node "$HERE/build.cjs" > "$ST_OUT/mutation-build.log" 2>&1
out=$(python3 "$HERE/pane_check.py"); rc=$?
git checkout -- src/settings.ts
echo "MUTATION M4-pane: $(echo "$out" | grep '^PANE table') (exit $rc)"
[ "$rc" -ne 0 ] || { echo "MUTATION M4-pane: PANE CHECK CANNOT SEE THIS CHANGE"; fail=1; }
# leave the bundle matching the (restored) source
node "$HERE/build.cjs" >/dev/null 2>&1
[ -z "$(git status --porcelain -- src)" ] && echo "tree clean after mutations" || { echo "TREE DIRTY"; fail=1; }
exit $fail
