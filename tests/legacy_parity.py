#!/usr/bin/env python3
"""Legacy parity at the owner's default tile (552x233) and full page (1280x720), Desktop fix round 2.

The committed baselines (tests/control.sh) cover 360x520 and 1024x560. This renders main (65abcf8, built by
tests/pane_check.py's main_bundle) and the current source at the two Desktop sizes, light and dark, every legacy
fixture with default settings, and compares them with tests/legacy_compare.py: head through the registered-delta
legacy view against main's raw DOM (and PNG under the registered region rules).

  python3 tests/legacy_parity.py      (needs node tests/build.cjs first)
Prints "LEGACY tile+page: N/M identical through the legacy view ..." and exits 1 on any unexplained,
unregistered or stale difference.
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pane_check  # noqa: E402
import render  # noqa: E402

HERE = Path(__file__).resolve().parent


def main():
    mb, sha = pane_check.main_bundle()
    ref, run = render.OUT_ROOT / 'parity-main', render.OUT_ROOT / 'parity-head'
    common = ['--sizes', 'tile,page', '--no-hc']
    for out, extra in ((ref, ['--bundle', str(mb)]), (run, ['--legacy-view'])):
        subprocess.run(['rm', '-rf', str(out)], check=True)
        r = subprocess.run([sys.executable, str(HERE / 'render.py'), '--out', str(out), *common, *extra],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout, r.stderr)
            sys.exit(2)
    r = subprocess.run([sys.executable, str(HERE / 'legacy_compare.py'), str(ref), str(run), f'tile+page vs main {sha[:7]}', '--png'],
                       capture_output=True, text=True)
    print(r.stdout, end='')
    print(r.stderr, end='')
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
