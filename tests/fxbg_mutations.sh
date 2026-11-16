#!/usr/bin/env bash
# Can the Keep report colours / Show Background cases fail? Each mutation is a one-line deliberate defect; the named
# cases that guard it must FAIL with a real assertion (":: FAIL:", not ":: ERROR:") while it is in place. Same rules as
# tests/cycle_mutations.sh: a failed build, an unfinished case run or any ERROR line is a HARNESS ERROR (exit 3);
# a clean pre-run of the guarding cases must pass first (skip with ST_MUTATION_NO_PRERUN=1). Every file is
# restored with `git checkout -- <file>` and src/ + style/ must be clean afterwards.
#   bash tests/fxbg_mutations.sh [name ...]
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
GUARDS="K01,K02,K04,G01,G02,G03"
wanted() { [ "$WANT" = "  " ] || [[ "$WANT" == *" $1 "* ]]; }
build() {
  node "$HERE/build.cjs" > "$ST_OUT/fxbg-mutation-build.log" 2>&1 && return 0
  echo "HARNESS ERROR ($1): build failed"; tail -5 "$ST_OUT/fxbg-mutation-build.log"; return 1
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
  out=$(python3 "$HERE/fxbg_tests.py" --only "$cases" 2>&1); rc=$?
  git checkout -- "$file"
  ran=$((ran + 1))
  local failed errored summary seen=0
  failed=$(echo "$out" | sed -n 's/^FAIL \([A-Z][0-9]*\) .* :: FAIL: .*/\1/p' | paste -sd, -)
  errored=$(echo "$out" | sed -n 's/^FAIL \([A-Z][0-9]*\) .* :: ERROR: .*/\1/p' | paste -sd, -)
  summary=$(echo "$out" | grep '^FXBG CASES:' | tail -1)
  for id in ${failed//,/ }; do [[ ",$cases," == *",$id,"* ]] && seen=1; done
  echo "MUTATION $name: ${summary:-no FXBG CASES line} -> failed [${failed}] errored [${errored}] (exit $rc)"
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
  pre=$(python3 "$HERE/fxbg_tests.py" --only "$GUARDS" 2>&1); prc=$?
  echo "PRE-RUN (unmutated): $(echo "$pre" | grep '^FXBG CASES:' | tail -1) (exit $prc)"
  [ "$prc" -eq 0 ] || { echo "HARNESS ERROR: the unmutated source does not pass its cases"; echo "$pre" | grep -E '^FAIL ' | head -5; exit 3; }
fi

# A1. the toggle is ignored: every forced-mode ink falls back to the guard
mutate keep-ignored src/visual.ts 'if (keep && codex.mode !== "auto" && value !== defaultValue) return value;' 'if (false && keep && codex.mode !== "auto" && value !== defaultValue) return value;' K01
# A2. the toggle also keeps an untouched default (the mode ink is lost)
mutate keep-takes-defaults src/visual.ts 'if (keep && codex.mode !== "auto" && value !== defaultValue) return value;' 'if (keep && codex.mode !== "auto") return value;' K02
# A3. one site not routed: the header text ink ignores the toggle
mutate header-unrouted src/visual.ts 'adaptiveInk(tblSettings.headerTextColor.value.value, "#333333", headerBg, codex, keepInks, hostInk);' 'adaptiveInk(tblSettings.headerTextColor.value.value, "#333333", headerBg, codex, false, hostInk);' K01
# A4. the Cycle title ink ignores the toggle
mutate cycle-title-unrouted src/visual.ts '"#1a1a2e", surface, codex, this.formattingSettings.codexTheme.keepsReportColours(), hostInk);' '"#1a1a2e", surface, codex, false, hostInk);' K01
# A5. the measure text ink ignores the toggle (static pane colour and a rule equal to it)
mutate measure-unrouted src/visual.ts 'adaptiveInk(tblSettings.measureTextColor.value.value, "#333333", rowSurface, codex, keepInks, hostInk);' 'adaptiveInk(tblSettings.measureTextColor.value.value, "#333333", rowSurface, codex, false, hostInk);' K01
# A6. the slice shows in Automatic too (the pane gains a slice where the toggle does nothing)
mutate keep-visible-in-auto src/settings.ts 'this.keepReportColours.visible = this.currentMode() !== "auto";' 'this.keepReportColours.visible = true;' K04
# B1. Show Background off still paints the saved Background colour (Automatic)
mutate fill-painted-off src/visual.ts 'const outerBgTransparencyPct = backgroundOff ? 100 : (background.transparency.value ?? 100);' 'const outerBgTransparencyPct = (background.transparency.value ?? 100);' G01
# B2. off still paints the forced Codex surface (Table)
mutate forced-surface-painted-off src/visual.ts 'if (!backgroundOff) this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);' 'this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);' G01
# B3. off still paints the forced surface behind the Cycle plot
mutate cycle-surface-painted-off src/visual.ts $'            if (!this.backgroundOff()) this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);\n        }\n        const hostInk' $'            this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);\n        }\n        const hostInk' G01
# B4. off still paints the forced surface behind the empty state
mutate empty-surface-painted-off src/visual.ts $'                if (!this.backgroundOff()) this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);\n            }\n            empty.style.color' $'                this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);\n            }\n            empty.style.color' G01
# B5. Automatic with the fill off ignores the host palette (ink still from the saved Background colour)
mutate host-ink-ignored src/visual.ts 'return typeof fg === "string" && /^#[0-9a-f]{6}$/i.test(fg) ? fg : undefined;' 'return undefined;' G03
# B6. the host ink also replaces a forced mode's ink
mutate host-ink-in-forced src/visual.ts 'if (!this.backgroundOff() || codex.mode !== "auto" || this.isHighContrast) return undefined;' 'if (!this.backgroundOff() || this.isHighContrast) return undefined;' G03
# B7. the host foreground is painted even where it does not read
mutate host-ink-unchecked src/visual.ts 'const modeDefault = readableInk(hostInk ?? contrastInk(surface, defaultValue, surfaceTokens("dark").text), surface);' 'const modeDefault = hostInk ?? readableInk(contrastInk(surface, defaultValue, surfaceTokens("dark").text), surface);' G03
# B8. the toggle is not the card's top-level toggle (not in the pane at all)
mutate no-top-level-toggle src/settings.ts '    topLevelSlice = this.show;' '' K04
# B9. off also drops the visual border (Table)
mutate border-dropped-off src/visual.ts $'            this.container.style.boxSizing = "border-box";\n            applyBorder(' $'            this.container.style.boxSizing = "border-box";\n            if (!backgroundOff) applyBorder(' G02
# B10. off also drops the bracket glow (Table)
mutate glow-dropped-off src/visual.ts 'glowMix: this.isHighContrast ? 0 : (codex.neon ? codex.glow : (theme === "dark" ? 55 : 0)),' 'glowMix: this.isHighContrast || backgroundOff ? 0 : (codex.neon ? codex.glow : (theme === "dark" ? 55 : 0)),' G02

# leave the bundle matching the restored source
build restore >/dev/null 2>&1
echo "MUTATIONS: $ran run, $blind not seen by their cases, $harness harness errors, tree $( [ -z "$(git status --porcelain -- src style)" ] && echo clean || echo DIRTY )"
[ "$harness" -eq 0 ] || exit 3
exit $fail
