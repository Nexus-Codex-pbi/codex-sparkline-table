#!/usr/bin/env bash
# Can the named Cycle cases fail? Each mutation is a one-line deliberate defect in the Cycle source; the named
# cases that guard it must FAIL while it is in place. Every file is restored with `git checkout -- <file>` and
# the tree must be clean afterwards. Prints "MUTATION <name>: ... -> failed [ids] (exit n)" per mutation, or
# "CASES CANNOT SEE THIS DEFECT" as a finding.
#
# A mutation counts as seen only when the harness itself worked: the build succeeded, the case run printed its
# "CYCLE CASES:" line, and at least one of the mutation's own cases printed "FAIL <id> ... :: FAIL:" (a real
# assertion, not "ERROR:"). Any "ERROR:" line in a mutation run, from any case, is a HARNESS ERROR too.
# Anything else is a HARNESS ERROR and the script exits 3, never 0. A clean pre-run of
# the same cases on the unmutated source must pass first (skip with ST_MUTATION_NO_PRERUN=1).
#   bash tests/cycle_mutations.sh [name ...]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
mkdir -p "$ST_OUT"
[ -z "$(git status --porcelain -- src)" ] || { echo "REFUSE: src is not clean"; exit 2; }
CHROME_BIN="${ST_CHROME:-/usr/bin/google-chrome}"
[ -x "$CHROME_BIN" ] || { echo "HARNESS ERROR: browser not found or not executable: $CHROME_BIN"; exit 3; }
WANT=" $* "
fail=0
ran=0
blind=0
harness=0
wanted() { [ "$WANT" = "  " ] || [[ "$WANT" == *" $1 "* ]]; }
build() {  # label
  node "$HERE/build.cjs" > "$ST_OUT/mutation-build.log" 2>&1 && return 0
  echo "HARNESS ERROR ($1): build failed"; tail -5 "$ST_OUT/mutation-build.log"; return 1
}
mutate() {  # name file anchor replacement cases-that-must-fail
  local name="$1" file="$2" anchor="$3" replacement="$4" cases="$5"
  wanted "$name" || return 0
  local n; n=$(python3 -c 'import sys; print(open(sys.argv[1]).read().count(sys.argv[2]))' "$file" "$anchor")
  if [ "$n" != "1" ]; then echo "MUTATION $name: anchor matched $n times (need exactly 1)"; fail=1; harness=$((harness + 1)); return; fi
  python3 - "$file" "$anchor" "$replacement" <<'PY'
import sys
p, a, r = sys.argv[1:4]
s = open(p).read()
assert s.count(a) == 1
open(p, 'w').write(s.replace(a, r))
PY
  if ! build "$name"; then
    git checkout -- "$file"; fail=1; harness=$((harness + 1)); return
  fi
  out=$(python3 "$HERE/cycle_tests.py" --only "$cases" 2>&1); rc=$?
  git checkout -- "$file"
  ran=$((ran + 1))
  local failed seen summary
  failed=$(echo "$out" | sed -n 's/^FAIL \([A-Z][A-Z0-9]*\) .* :: FAIL: .*/\1/p' | paste -sd, -)
  errored=$(echo "$out" | sed -n 's/^FAIL \([A-Z][A-Z0-9]*\) .* :: ERROR: .*/\1/p' | paste -sd, -)
  summary=$(echo "$out" | grep '^CYCLE CASES:' | tail -1)
  seen=0
  for id in ${failed//,/ }; do [[ ",$cases," == *",$id,"* ]] && seen=1; done
  echo "MUTATION $name: ${summary:-no CYCLE CASES line} -> failed [${failed}] errored [${errored}] (exit $rc)"
  if [ -z "$summary" ]; then
    echo "MUTATION $name: HARNESS ERROR (the case run did not finish)"; echo "$out" | tail -3
    fail=1; harness=$((harness + 1))
  elif [ -n "$errored" ] || echo "$out" | grep -q ' :: ERROR: '; then
    # a case that crashed proves nothing about the defect, whichever case it was
    echo "MUTATION $name: HARNESS ERROR (cases errored instead of failing: [${errored}])"
    fail=1; harness=$((harness + 1))
  elif [ "$rc" -eq 0 ] || [ "$seen" -eq 0 ]; then
    echo "MUTATION $name: CASES CANNOT SEE THIS DEFECT"; fail=1; blind=$((blind + 1))
  fi
  [ -z "$(git status --porcelain -- src)" ] || { echo "MUTATION $name: tree not clean after revert"; fail=1; }
}

if [ "${ST_MUTATION_NO_PRERUN:-0}" != "1" ]; then
  build pre-run || exit 3
  pre=$(python3 "$HERE/cycle_tests.py" 2>&1); prc=$?
  echo "PRE-RUN (unmutated): $(echo "$pre" | grep '^CYCLE CASES:' | tail -1) (exit $prc)"
  [ "$prc" -eq 0 ] || { echo "HARNESS ERROR: the unmutated source does not pass its cases"; echo "$pre" | grep -E '^FAIL ' | head -5; exit 3; }
fi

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
mutate negative-shared src/cycle.ts 'if (flags.rawNegative > 0 || panels.some(p => p.cells.some(c => c.value !== null && c.value < 0))) return empty("negative", "negative");' 'if (panels.length < 0) return empty("negative", "negative");' S30
# 11. Escape stops clearing the selection
mutate escape-keeps-selection src/visual.ts 'this.selectionManager.clear().then(() => this.applyCycleSelection([]));' 'void 0;' B15
# 12. high contrast leaks a non-host grey into the muted ink
mutate hc-grey src/visual.ts '? { hc, surface, text: fg, muted: fg, mean: fg, track: surface, up: fg, down: fg }' '? { hc, surface, text: fg, muted: "#888888", mean: fg, track: surface, up: fg, down: fg }' B16
# 13. Cycle dispatch dropped: Cycle mode falls through to the Table and its Measure guard
mutate no-dispatch src/visual.ts 'if (cycleSettings.mode === "cycle") {' 'if (cycleSettings.mode === "never") {' B04,S32

# 14. numeric labels sort as text ("10" before "9")
mutate numeric-as-text src/cycle.ts 'if (a.num !== null && b.num !== null && a.num !== b.num && Number.isFinite(a.num) && Number.isFinite(b.num)) return a.num - b.num;' 'if (a.num === -0.5 && b.num === -0.5) return 0;' RD2

# 15. C's share origin moves off zero in the model (the oracle must see it: R4)
mutate share-origin-model src/cycle.ts 'totals, periodReason, shares, meanShare, domain: [0, hi > 0 ? hi : 1], validPeriods' 'totals, periodReason, shares, meanShare, domain: [0.75, hi > 0 ? hi : 1], validPeriods' S29,RA11
# 16. C's bars stand on an origin above zero in the renderer
mutate share-origin-render src/cycleRenderers.ts 'const domain: [number, number] = [0, top];' 'const domain: [number, number] = [top * 0.25, top];' RA11
# 17. the batched form silently drops every other bar (R5: never omit bars)
mutate batch-drops-bars src/cycleRenderers.ts 'if (!interactive && !isFigure) { normalPath += rectPath(' 'if (!interactive && !isFigure) { if (j % 2 === 1) return; normalPath += rectPath(' RA11,RA7
# 18. the exact path drops tiny terms again (R1: [1e308, 1e-100, -1e308] must sum to 1e-100)
mutate residual-dropped src/cycle.ts 'if (p.m !== BigInt(0)) num += p.m << BigInt(p.e - exp);' 'if (p.m !== BigInt(0) && p.e > -600) num += p.m << BigInt(p.e - exp);' RA10
# 19. a pointer-opened tooltip is not tracked, so Escape skips it (R3)
mutate hover-tip-untracked src/visual.ts $'tipFor = m;\n                if (m.kind === "point") e.stopPropagation();' 'if (m.kind === "point") e.stopPropagation();' RC3
# 20. the panel-range cue stops following the scroll (R6)
mutate panel-cue-static src/cycleRenderers.ts 'v.on(plot, "scroll", update);' 'void update;' RB8
# 21. C paints the figure bar inside the bar loop again, so the batched paths (above the cap) and later stubs (below
#     it) cover the highlight (round-3 P2)
mutate figure-under-batch src/cycleRenderers.ts $'if (isFigure) figureBar = attrs;\n            else svg("rect", attrs, b.g);' 'svg("rect", attrs, b.g);' RA12
# 22. B03's title goes back to the claim it did not measure ("+1 object"; 2026-11-16)
mutate b03-title-stale tests/cycle_tests.py "B03_TITLE = 'capabilities/card parity: +2 objects (contentPadding, cycleSettings); Table mode shows only the Mode slice, Cycle mode five; reset covers them'" "B03_TITLE = 'capabilities/card parity: +1 object; Cycle slices hidden in Table, five in Cycle; reset covers them'" B03
echo "MUTATIONS: $ran run, $blind not seen by their cases, $harness harness errors, tree $( [ -z "$(git status --porcelain -- src)" ] && echo clean || echo DIRTY )"
[ "$harness" -eq 0 ] || exit 3
exit $fail
