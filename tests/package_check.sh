#!/usr/bin/env bash
# Package check in SCRATCH COPIES only (never `pbiviz package` in the working tree):
#   1. record the working-tree dist/ sha256 of the shipped 1.0.0.24 package
#   2. git archive HEAD -> $ST_OUT/pkg/head, git archive main -> $ST_OUT/pkg/main (node_modules symlinked)
#   3. pbiviz package in each copy; unzip the HEAD package and grep it:
#      cycleSettings + the Cycle renderers present, harness sentinel / test files absent
#   4. print both package sizes; re-check the working-tree dist sha256 and a clean tracked tree
# Exit 1 on any failed assertion. If a run is interrupted, do not kill pbiviz: `pgrep -f pbiviz`, wait,
# then compare the dist sha256 with the value printed in step 1.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
export ST_OUT="${ST_OUT:-/tmp/st-cycle-harness}"
cd "$REPO"
SHIPPED=$(ls dist/*1.0.0.24.pbiviz 2>/dev/null | head -1)
fail=0
say() { echo "PACKAGE_CHECK $*"; }
bad() { echo "PACKAGE_CHECK FAIL $*"; fail=1; }

[ -n "$SHIPPED" ] || { bad "no dist/*1.0.0.24.pbiviz in the working tree"; exit 1; }
BEFORE=$(sha256sum "$SHIPPED" | cut -d' ' -f1)
say "working-tree $(basename "$SHIPPED") sha256 before: $BEFORE"

PKG="$ST_OUT/pkg"
rm -rf "$PKG" && mkdir -p "$PKG"
build_copy() {  # name ref
  local dir="$PKG/$1"
  mkdir -p "$dir"
  git archive "$2" | tar -x -C "$dir"
  ln -s "$REPO/node_modules" "$dir/node_modules"
  ( cd "$dir" && pbiviz package > "$PKG/$1-package.log" 2>&1 )
  local rc=$?
  say "$1 ($2 $(git rev-parse --short "$2")): pbiviz package exit $rc"
  tail -3 "$PKG/$1-package.log" | sed "s/^/PACKAGE_CHECK   $1 log: /"
  [ $rc -eq 0 ] || bad "$1 package failed"
}
build_copy head HEAD
# the base commit by sha (main 65abcf8 at branch time): a moved local `main` cannot change the comparison
build_copy main 65abcf8e34b4f9309a9c1d401f4027fbb2317b70

HEAD_FILE=$(ls "$PKG"/head/dist/*.pbiviz 2>/dev/null | head -1)
MAIN_FILE=$(ls "$PKG"/main/dist/*.pbiviz 2>/dev/null | head -1)
if [ -n "$HEAD_FILE" ]; then
  mkdir -p "$PKG/unzipped"
  python3 - "$HEAD_FILE" "$PKG/unzipped" <<'PY'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
for i in z.infolist():
    print('PACKAGE_CHECK   entry:', i.filename, i.file_size)
z.extractall(sys.argv[2])
PY
  RES=$(ls "$PKG"/unzipped/resources/*.pbiviz.json 2>/dev/null | head -1)
  [ -n "$RES" ] || bad "no resources/*.pbiviz.json in the package"
  for must in '"cycleSettings"' '"shareOfMonthBars"' 'st-cycle-root' 'Cycle_Diag_MissingRow'; do
    n=$(grep -o -- "$must" "$RES" | wc -l); [ "$n" -ge 1 ] && say "present: $must ($n occurrences)" || bad "missing from package: $must"
  done
  for mustnot in ST_HARNESS_SENTINEL_9c31 cycle_tests stSerialize fixtures.json; do
    n=$(grep -rlF -- "$mustnot" "$PKG/unzipped" | wc -l)
    [ "$n" -eq 0 ] && say "absent: $mustnot (files containing it: 0)" || bad "found in package: $mustnot ($n files)"
  done
  HEAD_BYTES=$(stat -c %s "$HEAD_FILE")
else
  bad "no HEAD package to inspect"; HEAD_BYTES=0
fi
MAIN_BYTES=$( [ -n "$MAIN_FILE" ] && stat -c %s "$MAIN_FILE" || echo 0)
say "package bytes: HEAD=$HEAD_BYTES main=$MAIN_BYTES difference=$((HEAD_BYTES - MAIN_BYTES))"
[ "$MAIN_BYTES" -gt 0 ] || bad "main scratch copy produced no package"

AFTER=$(sha256sum "$SHIPPED" | cut -d' ' -f1)
say "working-tree $(basename "$SHIPPED") sha256 after:  $AFTER"
[ "$AFTER" = "$BEFORE" ] || bad "working-tree dist changed"
[ -z "$(git status --porcelain --untracked-files=no)" ] && say "git tracked files clean" || { bad "git tracked files changed"; git status --short; }
rm -f "$PKG/head/node_modules" "$PKG/main/node_modules"
[ $fail -eq 0 ] && say "ALL OK" || say "FAILED"
exit $fail
