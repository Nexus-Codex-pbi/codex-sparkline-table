#!/usr/bin/env python3
"""Render every Cycle style x fixture x theme (light, dark, high contrast) x viewport (narrow, wide) and write
one contact sheet per style + fixture, so each can be opened and looked at.

  ST_OUT=/tmp/st-cycle-dev node tests/build.cjs && ST_OUT=/tmp/st-cycle-dev python3 tests/cycle_render.py [fixture ...]

Writes $ST_OUT/cycle-render/png/<style>__<fixture>__<theme>__<vp>.png, sheets/<style>__<fixture>.png and
results.json (page errors, rendering events). Exits 1 on any page error, exception or event mismatch.
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
from cycle_fixtures import cycle_objects, fixtures  # noqa: E402

STYLES = ('weekdayPanels', 'tableRows', 'shareOfMonthBars')
THEMES = ('light', 'dark', 'hc')
VPS = ('narrow', 'wide')


def sheet(paths, out):
    shots = [Image.open(p) for p in paths]
    pad = 8
    narrow = [s for p, s in zip(paths, shots) if '__narrow' in p.name]
    wide = [s for p, s in zip(paths, shots) if '__wide' in p.name]
    w = max(sum(s.width for s in narrow) + pad * (len(narrow) + 1), max(s.width for s in wide) + 2 * pad)
    h = pad + max(s.height for s in narrow) + pad + sum(s.height + pad for s in wide)
    img = Image.new('RGB', (w, h), (128, 128, 128))
    x = pad
    for s in narrow:
        img.paste(s, (x, pad))
        x += s.width + pad
    y = pad + max(s.height for s in narrow) + pad
    for s in wide:
        img.paste(s, (pad, y))
        y += s.height + pad
    ImageDraw.Draw(img)
    img.save(out)


def main():
    out = render.OUT_ROOT / 'cycle-render'
    (out / 'png').mkdir(parents=True, exist_ok=True)
    (out / 'sheets').mkdir(parents=True, exist_ok=True)
    bundle = render.OUT_ROOT / 'bundle' / 'visual.js'
    wanted = set(sys.argv[1:])
    fx = {k: v for k, v in fixtures().items() if not wanted or k in wanted}
    results, bad = [], 0
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'])
        for style in STYLES:
            for fname, fixture in fx.items():
                paths = []
                for theme in THEMES:
                    for vp in VPS:
                        name = f'{style}__{fname}__{theme}__{vp}'
                        r = render.render_case(browser, bundle, name, fixture, theme, vp, cycle_objects(style), out, png=True, dom_out=True)
                        if r.get('exception') or r.get('pageErrors') or r.get('renderingFailed') or r.get('started') != r.get('finished'):
                            bad += 1
                        results.append(r)
                        paths.append(out / 'png' / f'{name}.png')
                sheet(paths, out / 'sheets' / f'{style}__{fname}.png')
        browser.close()
    (out / 'results.json').write_text(json.dumps(results, indent=1))
    print(f'CYCLE RENDER: {len(results)} cases, {bad} with page errors / exceptions / event mismatch -> {out}')
    for r in results:
        if r.get('exception') or r.get('pageErrors') or r.get('renderingFailed'):
            print('  ', r['case'], r.get('exception'), r.get('pageErrors'), r.get('failedDetail'))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
