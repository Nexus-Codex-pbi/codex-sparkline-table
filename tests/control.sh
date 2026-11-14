#!/usr/bin/env bash
# THE CONTROL. Rebuild from the current source, render the legacy Table cases (tests/fixtures.json x
# light/dark x narrow/wide + high contrast wide) once per variant and diff each against tests/baselines
# (DOM, and PNG when manifest.json says the PNGs are control).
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
  python3 "$HERE/render.py" --out "$ST_OUT/control-$v" --overlay "$overlay" > "$ST_OUT/control-$v.log" 2>&1
  python3 - "$HERE/baselines" "$ST_OUT/control-$v" "$v" <<'PY' || status=1
import json, sys
from pathlib import Path
base, run, variant = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
manifest = json.loads((base / 'manifest.json').read_text())
png_control = manifest.get('pngsAreControl', False)
names = sorted(p.stem for p in (base / 'dom').glob('*.txt'))
results = {r['case']: r for r in json.loads((run / 'results.json').read_text())}
identical, different, findings = 0, [], []
for n in names:
    a = (base / 'dom' / f'{n}.txt')
    b = (run / 'dom' / f'{n}.txt')
    ok = b.exists() and a.read_bytes() == b.read_bytes()
    if ok and png_control:
        pa, pb = base / 'png' / f'{n}.png', run / 'png' / f'{n}.png'
        ok = pb.exists() and pa.read_bytes() == pb.read_bytes()
    r = results.get(n, {})
    if r.get('exception') or r.get('pageErrors') or r.get('renderingFailed') or r.get('finished') != r.get('started') or not r.get('started'):
        # one terminal event per started update (main: 2 started / 2 finished, the licence replay)
        findings.append(n)
    if ok: identical += 1
    else: different.append(n)
print(f'CONTROL {variant}: {identical}/{len(names)} identical (png compared: {png_control}; render findings: {len(findings)})')
for n in different[:20]: print('  DIFFERS', n)
for n in findings[:20]: print('  FINDING', n)
sys.exit(0 if not different and not findings else 1)
PY
done
# Table-mode format pane vs main (default run only; the positive control is about rendering)
if [ "$#" -eq 0 ]; then python3 "$HERE/pane_check.py" || status=1; fi
exit $status
