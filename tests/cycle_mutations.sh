#!/usr/bin/env bash
# Can the named Cycle cases fail? Each mutation is a one-line deliberate defect in the Cycle source; the named
# cases that guard it must FAIL while it is in place. Every file is restored with `git checkout -- <file>` and
# the tree must be clean afterwards. Prints "MUTATION <name>: ... -> failed [ids] (exit n)" per mutation, or
# "CASES CANNOT SEE THIS DEFECT" as a finding.
#   bash tests/cycle_mutations.sh [name ...]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
mkdir -p "$ST_OUT"
[ -z "$(git status --porcelain -- src)" ] || { echo "REFUSE: src is not clean"; exit 2; }
WANT=" $* "
fail=0
ran=0
blind=0
mutate() {  # name file anchor replacement cases-that-must-fail
  local name="$1" file="$2" anchor="$3" replacement="$4" cases="$5"
  if [ "$WANT" != "  " ] && [[ "$WANT" != *" $name "* ]]; then return; fi
  local n; n=$(python3 -c 'import sys; print(open(sys.argv[1]).read().count(sys.argv[2]))' "$file" "$anchor")
  if [ "$n" != "1" ]; then echo "MUTATION $name: anchor matched $n times (need exactly 1)"; fail=1; return; fi
  python3 - "$file" "$anchor" "$replacement" <<'PY'
import sys
p, a, r = sys.argv[1:4]
s = open(p).read()
assert s.count(a) == 1
open(p, 'w').write(s.replace(a, r))
PY
  node "$HERE/build.cjs" > "$ST_OUT/mutation-build.log" 2>&1 || { echo "MUTATION $name: build failed"; tail -5 "$ST_OUT/mutation-build.log"; }
  out=$(python3 "$HERE/cycle_tests.py" --only "$cases" 2>&1); rc=$?
  git checkout -- "$file"
  ran=$((ran + 1))
  failed=$(echo "$out" | sed -n 's/^FAIL \([A-Z][0-9]*\) .*/\1/p' | paste -sd, -)
  echo "MUTATION $name: $(echo "$out" | tail -1) -> failed [${failed}] (exit $rc)"
  if [ "$rc" -eq 0 ]; then echo "MUTATION $name: CASES CANNOT SEE THIS DEFECT"; fail=1; blind=$((blind + 1)); fi
  [ -z "$(git status --porcelain -- src)" ] || { echo "MUTATION $name: tree not clean after revert"; fail=1; }
}

# 1. Mean of observations silently becomes Sum (the headline literal fixture must catch it)
mutate mean-as-sum src/cycle.ts 'const value = settings.bucketAggregation === "mean" ? c.mean : c.sum;' 'const value = c.sum;' B08,B12
# 2. a missing bucket reads as zero instead of a gap
mutate gap-as-zero src/cycle.ts 'if (!c) { cells.push({ value: null, count: 0, sources: [] }); continue; }' 'if (!c) { cells.push({ value: 0, count: 0, sources: [] }); continue; }' B10,S27
# 3. a point selects its row only, not the composite row x bucket identity
mutate row-only-point src/visual.ts 'if (mark.kind === "point") builder.withCategory(bucketColumn, r);' 'if (mark.kind === "point" && bucketColumn === null) builder.withCategory(bucketColumn, r);' B13,B14
# 4. a panel selects only its first member (the fallback the plan forbids)
mutate first-member src/visual.ts 'const rows = mark.kind === "panel" ? panel.rows : panel.cells[mark.bucket].sources;' 'const rows = mark.kind === "panel" ? panel.rows.slice(0, 1) : panel.cells[mark.bucket].sources;' B13,S28
# 5. C counts a period with a missing category as complete (denominator over the categories present)
mutate incomplete-period-shared src/cycle.ts 'if (v === null) { complete = false; break; }' 'if (v === null) { continue; }' S30
# 6. exactly 30,000 rows is refused instead of drawn as unverified
mutate row-cap-off-by-one src/cycle.ts 'if (rawRows > CYCLE_LIMITS.maxRawRows) return' 'if (rawRows >= CYCLE_LIMITS.maxRawRows) return' B18
# 7. text order by locale instead of UTF-16 code units
mutate locale-order src/cycle.ts 'return ka < kb ? -1 : ka > kb ? 1 : 0;' 'return ka.localeCompare(kb);' B07
# 8. blank no longer sorts last in ascending/descending order
mutate blank-not-last src/cycle.ts 'if (ta.kind === "blank" || tb.kind === "blank") return (ta.kind === "blank" ? 1 : 0) - (tb.kind === "blank" ? 1 : 0);' 'if (ta.kind === "blank" && tb.kind === "blank") return 0;' B07
# 9. the shared domain loses its padding (observations sit on the panel edge)
mutate domain-unpadded src/cycle.ts '(hi / 2 - lo / 2) * 0.16' '(hi / 2 - lo / 2) * 0' B11
# 10. negative inputs reach C's shares
mutate negative-shared src/cycle.ts 'if (panels.some(p => p.cells.some(c => c.value !== null && c.value < 0))) return empty("negative", "negative");' 'if (panels.length < 0) return empty("negative", "negative");' S30
# 11. Escape stops clearing the selection
mutate escape-keeps-selection src/visual.ts 'this.selectionManager.clear().then(() => this.applyCycleSelection([]));' 'void 0;' B15
# 12. high contrast leaks a non-host grey into the muted ink
mutate hc-grey src/visual.ts '? { hc, surface, text: fg, muted: fg, mean: fg, track: surface, up: fg, down: fg }' '? { hc, surface, text: fg, muted: "#888888", mean: fg, track: surface, up: fg, down: fg }' B16
# 13. Cycle dispatch dropped: Cycle mode falls through to the Table and its Measure guard
mutate no-dispatch src/visual.ts 'if (cycleSettings.mode === "cycle") {' 'if (cycleSettings.mode === "never") {' B04,S32

echo "MUTATIONS: $ran run, $blind not seen by their cases, tree $( [ -z "$(git status --porcelain -- src)" ] && echo clean || echo DIRTY )"
exit $fail
