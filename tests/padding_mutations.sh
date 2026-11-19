#!/usr/bin/env bash
# Can the Content padding cases fail? Each mutation is a one-line deliberate defect; the named cases that guard
# it must FAIL with a real assertion (":: FAIL:", not ":: ERROR:") while it is in place. Same rules as
# tests/cycle_mutations.sh: a failed build, an unfinished case run or any ERROR line is a HARNESS ERROR (exit 3);
# a clean pre-run of the guarding cases must pass first (skip with ST_MUTATION_NO_PRERUN=1). Every file is
# restored with `git checkout -- <file>` and src/ + style/ must be clean afterwards.
#   bash tests/padding_mutations.sh [name ...]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
mkdir -p "$ST_OUT"
[ -z "$(git status --porcelain -- src style)" ] || { echo "REFUSE: src/style is not clean"; exit 2; }
CHROME_BIN="${ST_CHROME:-/usr/bin/google-chrome}"
[ -x "$CHROME_BIN" ] || { echo "HARNESS ERROR: browser not found or not executable: $CHROME_BIN"; exit 3; }
WANT=" $* "
fail=0; ran=0; blind=0; harness=0
GUARDS="P04,P05,P06,P07,P08,P09,P10,P11,P12,P13,P15,P16,P17"
wanted() { [ "$WANT" = "  " ] || [[ "$WANT" == *" $1 "* ]]; }
build() {
  node "$HERE/build.cjs" > "$ST_OUT/padding-mutation-build.log" 2>&1 && return 0
  echo "HARNESS ERROR ($1): build failed"; tail -5 "$ST_OUT/padding-mutation-build.log"; return 1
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
  if ! build "$name"; then git checkout -- "$file"; fail=1; harness=$((harness + 1)); return; fi
  out=$(python3 "$HERE/padding_tests.py" --only "$cases" 2>&1); rc=$?
  git checkout -- "$file"
  ran=$((ran + 1))
  local failed errored summary seen=0
  failed=$(echo "$out" | sed -n 's/^FAIL \(P[0-9]*\) .* :: FAIL: .*/\1/p' | paste -sd, -)
  errored=$(echo "$out" | sed -n 's/^FAIL \(P[0-9]*\) .* :: ERROR: .*/\1/p' | paste -sd, -)
  summary=$(echo "$out" | grep '^PADDING CASES:' | tail -1)
  for id in ${failed//,/ }; do [[ ",$cases," == *",$id,"* ]] && seen=1; done
  echo "MUTATION $name: ${summary:-no PADDING CASES line} -> failed [${failed}] errored [${errored}] (exit $rc)"
  echo "$out" | grep '^FAIL ' | sed 's/^/    /' | cut -c1-260
  if [ -z "$summary" ]; then
    echo "MUTATION $name: HARNESS ERROR (the case run did not finish)"; echo "$out" | tail -3; fail=1; harness=$((harness + 1))
  elif [ -n "$errored" ]; then
    echo "MUTATION $name: HARNESS ERROR (cases errored instead of failing: [${errored}])"; fail=1; harness=$((harness + 1))
  elif [ "$rc" -eq 0 ] || [ "$seen" -eq 0 ]; then
    echo "MUTATION $name: CASES CANNOT SEE THIS DEFECT"; fail=1; blind=$((blind + 1))
  fi
  [ -z "$(git status --porcelain -- src style)" ] || { echo "MUTATION $name: tree not clean after revert"; fail=1; }
}

if [ "${ST_MUTATION_NO_PRERUN:-0}" != "1" ]; then
  build pre-run || exit 3
  pre=$(python3 "$HERE/padding_tests.py" --only "$GUARDS" 2>&1); prc=$?
  echo "PRE-RUN (unmutated): $(echo "$pre" | grep '^PADDING CASES:' | tail -1) (exit $prc)"
  [ "$prc" -eq 0 ] || { echo "HARNESS ERROR: the unmutated source does not pass its cases"; echo "$pre" | grep -E '^FAIL ' | head -5; exit 3; }
fi

# T2 1. Cycle paints left/right swapped
mutate cycle-sides-swapped src/visual.ts 'root.style.padding = `${p.top}px ${p.right}px ${p.bottom}px ${p.left}px`;' 'root.style.padding = `${p.top}px ${p.left}px ${p.bottom}px ${p.right}px`;' P05,P06,P07
# T2 2. Table paints the bottom value at the top
mutate table-top-from-bottom src/visual.ts 'this.container.style.paddingTop = `${padTop}px`;' 'this.container.style.paddingTop = `${padBottom}px`;' P04
# T3 3. the Table viewport loses its box (no height / scroller): rows run through the bottom padding
mutate viewport-unbounded src/visual.ts 'viewport.className = "st-content-viewport";' 'viewport.className = "st-content-viewport-off";' P09
# T3 4. the Cycle root is sized by width/height as a content box: its padding pushes the content past the card.
# (box-sizing alone is an equivalent mutant: the root is absolute with inset 0 and auto size, so CSS solves its
# width as the card minus padding either way; measured 2026-11-16, P08 passed it, which proved nothing.)
mutate cycle-root-sized-content-box style/visual.less $'    box-sizing: border-box;\n    padding: 8px 12px 6px;' $'    box-sizing: content-box; inset: 0 auto auto 0; width: 100%; height: 100%;\n    padding: 8px 12px 6px;' P08
# T4 5. the padding goes on options.element as margin (the 1180.2.5 dead zone)
mutate padding-on-target src/visual.ts 'root.style.padding = `${p.top}px ${p.right}px ${p.bottom}px ${p.left}px`;' 'this.target.style.margin = `${p.top}px ${p.right}px ${p.bottom}px ${p.left}px`;' P10
# T5 6. saved padding never yields
mutate no-yield src/contentPadding.ts 'if (!(shortBy > 0) || flex <= 0) return [start, end];' 'if (shortBy === shortBy) return [start, end];' P11
# T6 7. saved values are not clamped to 0..64
mutate no-clamp src/contentPadding.ts 'return Math.max(0, Math.min(CONTENT_PADDING_MAX, Math.round(raw)));' 'return Math.round(raw);' P12
# T7 8. a saved side is ADDED to the automatic value (double padding on a saved report)
mutate double-padding src/contentPadding.ts 'if (v !== null) { pad[side] = v; explicit[side] = true; }' 'if (v !== null) { pad[side] += v; explicit[side] = true; }' P13,P01
# T5 9. saved sides yield all the way to 0 again, below the automatic value (2026-11-16 floor rule)
mutate yield-below-auto src/contentPadding.ts 'for (const side of SIDES) floor[side] = Math.min(pad[side], auto[side]);' 'for (const side of SIDES) floor[side] = 0;' P15
# 10. empty/setup states ignore Content padding again (2026-11-16)
mutate empty-unpadded src/visual.ts '        this.padEmptyState(empty);' '' P16
# 11. PA1: saved sides are no longer held clear of the border and bracket strokes
mutate strokes-not-cleared src/contentPadding.ts 'const c = Math.max(0, Math.ceil(clear[side] || 0));' 'const c = 0;' P17
# 12. PA1: Glass Tube held as if it were a 4 px bracket
mutate tube-as-bracket src/visual.ts 'const w = sig.variant === "glassTube" ? thickness + 3 : thickness;' 'const w = thickness;' P17

# leave the bundle matching the restored source
build restore >/dev/null 2>&1
echo "MUTATIONS: $ran run, $blind not seen by their cases, $harness harness errors, tree $( [ -z "$(git status --porcelain -- src style)" ] && echo clean || echo DIRTY )"
[ "$harness" -eq 0 ] || exit 3
exit $fail
