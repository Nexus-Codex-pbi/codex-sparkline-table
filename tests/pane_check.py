#!/usr/bin/env python3
"""Table-mode format pane vs main. Builds main's source (git archive main) into $ST_OUT/main-out with this
harness's build.cjs, mounts every legacy fixture in both bundles with the cycleSettings object absent,
"table" and "bogus", and compares the full getFormattingModel() JSON. The two intended differences, the new
Cycle card (uid cycleSettings-card) and the new Content padding card (uid contentPadding-card, 2026-11-16), are
removed before comparing; nothing else may differ.

  python3 tests/pane_check.py        (needs node tests/build.cjs first; builds main on first run)
  PANE_KEEP_CYCLE=1 python3 tests/pane_check.py   (sensitivity proof: keep the Cycle card, must differ
                                                   once the card exists)
  PANE_KEEP_PADDING=1 python3 tests/pane_check.py (same for the Content padding card)
Prints "PANE table: N/M formatting models identical to main (Cycle card excluded)".
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
MODEL_JS = """() => {
  const m = ST.instances.host.visual.getFormattingModel();
  if (!window.PANE_KEEP_CYCLE) m.cards = (m.cards || []).filter(c => c.uid !== 'cycleSettings-card');
  if (!window.PANE_KEEP_PADDING) m.cards = (m.cards || []).filter(c => c.uid !== 'contentPadding-card');
  return JSON.stringify(m);
}"""
BASE_SHA = '65abcf8e34b4f9309a9c1d401f4027fbb2317b70'
VARIANTS = (('absent', {}), ('table', {'cycleSettings': {'mode': 'table'}}), ('bogus', {'cycleSettings': {'mode': 'bogus'}}))


def main_bundle():
    src = render.OUT_ROOT / 'main-src'
    out = render.OUT_ROOT / 'main-out'
    sha = BASE_SHA  # by sha, not the branch name: a moved local `main` cannot change the comparison
    stamp = out / 'source-sha.txt'
    bundle = out / 'bundle' / 'visual.js'
    if bundle.exists() and stamp.exists() and stamp.read_text().strip() == sha:
        return bundle, sha
    shutil.rmtree(src, ignore_errors=True)
    src.mkdir(parents=True)
    archive = subprocess.run(['git', '-C', str(REPO), 'archive', sha], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(src)], input=archive, check=True)
    (src / 'tests').mkdir(exist_ok=True)
    for name in ('build.cjs', 'source-loader.cjs', 'style-loader.cjs'):
        shutil.copy(HERE / name, src / 'tests' / name)
    os.symlink(REPO / 'node_modules', src / 'node_modules')
    env = dict(os.environ, ST_OUT=str(out))
    subprocess.run(['node', str(src / 'tests' / 'build.cjs')], env=env, check=True, capture_output=True)
    stamp.write_text(sha + '\n')
    return bundle, sha


def models(browser, bundle, fixtures):
    out = {}
    for name, fx in fixtures.items():
        for variant, overlay in VARIANTS:
            config = render.config_for(fx, 'light', 'narrow', overlay)
            ctx, page, errors = render.make_page(browser, config['width'], config['height'], bundle)
            try:
                if os.environ.get('PANE_KEEP_CYCLE'):
                    page.evaluate('window.PANE_KEEP_CYCLE = true')
                if os.environ.get('PANE_KEEP_PADDING'):
                    page.evaluate('window.PANE_KEEP_PADDING = true')
                page.evaluate('c => ST.mountVisual(c)', config)
                page.evaluate('ST.settle()')
                out[f'{name}/{variant}'] = page.evaluate(MODEL_JS)
            finally:
                ctx.close()
    return out


def main():
    mb, sha = main_bundle()
    fixtures = render.load_fixtures()
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'])
        a = models(browser, mb, fixtures)
        b = models(browser, render.OUT_ROOT / 'bundle' / 'visual.js', fixtures)
        browser.close()
    diffs = [k for k in a if a[k] != b.get(k)]
    print(f'PANE table: {len(a) - len(diffs)}/{len(a)} formatting models identical to main {sha[:7]} (Cycle card excluded: {not os.environ.get("PANE_KEEP_CYCLE")}; Content padding card excluded: {not os.environ.get("PANE_KEEP_PADDING")})')
    for d in diffs[:10]:
        print('PANE DIFF', d)
    sys.exit(0 if not diffs else 1)


if __name__ == '__main__':
    main()
