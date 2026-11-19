#!/usr/bin/env bash
# Does cycle_mutations.sh refuse a mutation run whose output carries an ERROR line? Runs the given copy of the
# script (default: the working tree's) in a throwaway git repo next to a fake build (always succeeds) and a fake
# cycle_tests.py that prints synthetic output, so only the script's parsing is under test.
#   mixed: "FAIL B08 :: FAIL:" plus "FAIL B12 :: ERROR:"  -> the script must exit 3 (a harness error)
#   clean: both cases "FAIL ... :: FAIL:"                -> the script must exit 0 (the control: not always 3)
# Prints "PROBE mixed: exit N" / "PROBE clean: exit N" and exits 0 only when both are as required.
#   bash tests/mutation_parser_probe.sh [path/to/cycle_mutations.sh]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
SCRIPT="${1:-$HERE/cycle_mutations.sh}"
[ -f "$SCRIPT" ] || { echo "PROBE: no script at $SCRIPT"; exit 2; }
T="$(mktemp -d "${TMPDIR:-/tmp}/st-mutation-probe.XXXXXX")"
trap 'rm -rf "$T"' EXIT
( cd "$REPO" && git archive HEAD src ) | tar -x -C "$T"
mkdir -p "$T/tests"
cp "$SCRIPT" "$T/tests/cycle_mutations.sh"
printf 'process.exit(0);\n' > "$T/tests/build.cjs"
cat > "$T/tests/cycle_tests.py" <<'PY'
import os
import sys
if '--only' not in sys.argv:
    print('CYCLE CASES: 2/2 passed (B 2/2)')
    sys.exit(0)
print('FAIL B08 mean literal :: FAIL: mean 1,054 want 924 (12 ms)')
if os.environ.get('PROBE_MODE') == 'mixed':
    print("FAIL B12 duplicate mean :: ERROR: TypeError: 'NoneType' object is not subscriptable (3 ms)")
else:
    print('FAIL B12 duplicate mean :: FAIL: mean 2 want 1 (3 ms)')
print('CYCLE CASES: 0/2 passed (B 0/2)')
sys.exit(1)
PY
( cd "$T" && git init -q && git add -A && git -c user.name=probe -c user.email=probe@example.invalid commit -qm probe )
ok=0
for mode in mixed clean; do
  out=$(cd "$T" && PROBE_MODE=$mode ST_TSC=true ST_CHROME=/bin/true ST_OUT="$T/out" bash tests/cycle_mutations.sh mean-as-sum 2>&1); rc=$?
  echo "PROBE $mode: exit $rc"
  echo "$out" | grep -E '^(MUTATION|MUTATIONS|HARNESS)' | sed 's/^/  /'
  if [ "$mode" = mixed ] && [ "$rc" -ne 3 ]; then ok=1; fi
  if [ "$mode" = clean ] && [ "$rc" -ne 0 ]; then ok=1; fi
done
[ "$ok" -eq 0 ] && echo "PROBE: PASS (an ERROR line forces exit 3; clean failures exit 0)" || echo "PROBE: FAIL"
exit $ok
