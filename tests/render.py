#!/usr/bin/env python3
"""Render the Sparkline Table bundle in headless Chrome and save normalised DOM + PNG per case.

  python3 tests/render.py --out DIR [--overlay JSON] [--cases SUBSTR,...] [--fixtures a,b] [--no-png]

Needs the bundle from `node tests/build.cjs` ($ST_OUT/bundle/visual.js).
Each fixture in tests/fixtures.json is {columns, rows, objects?, categoryObjects?, segment?, noDataView?};
--overlay is deep-merged OVER the fixture's objects (so a variant such as cycleSettings.mode reaches every
case). reduced_motion is emulated, the page runs in timezone UTC / locale en-US. Adapted from the
pbiProgressBarCard harness (feat/abc-classification).
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT_ROOT = Path(os.environ.get('ST_OUT', '/tmp/st-cycle-harness'))
CHROME = os.environ.get('ST_CHROME', '/usr/bin/google-chrome')

VIEWPORTS = {'narrow': (360, 520), 'wide': (1024, 560),
             # Desktop fix round 2 legacy parity: the owner's default tile and full page
             'tile': (552, 233), 'page': (1280, 720),
             # Desktop fix round 3: the owner's scrolling check size (DOM identity of fitted renders vs a7aca51)
             'min': (300, 200)}
THEMES = {
    'light': {'pageBackground': '#ffffff'},
    'dark': {'pageBackground': '#07071a'},
    'hc': {'pageBackground': '#000000', 'highContrast': True},
}


def strings():
    return json.loads((HERE.parent / 'stringResources' / 'en-US' / 'resources.resjson').read_text())


def deep_merge(a, b):
    out = dict(a or {})
    for key, value in (b or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_fixtures():
    return json.loads((HERE / 'fixtures.json').read_text())


def baseline_fixtures():
    return list(load_fixtures().keys())


def case_matrix(fixtures, sizes=('narrow', 'wide'), hc=True):
    cases = []
    for fx in fixtures:
        for theme in ('light', 'dark'):
            for vp in sizes:
                cases.append((f'{fx}__{theme}__{vp}', fx, theme, vp))
        if hc:
            cases.append((f'{fx}__hc__wide', fx, 'hc', 'wide'))
    return cases


def dom_transforms():
    """The registered DOM deltas' inverse transforms (tests/registered_deltas.json), for stLegacyView."""
    reg = json.loads((HERE / 'registered_deltas.json').read_text())
    return [{'id': g['transform'], **{k: g[k] for k in ('text', 'restore') if k in g}}
            for g in reg['groups'] if g.get('kind') == 'dom']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_page(browser, width, height, bundle, tz='UTC'):
    """tz: the page's time zone (Desktop fix round 1 runs the date cases in three). ST_DOCTYPE=1 renders the
    page in standards mode (<!doctype html>); unset, quirks mode as the baselines were made."""
    context = browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=1,
                                  reduced_motion='reduce', timezone_id=tz, locale='en-US')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    doctype = '<!doctype html>' if os.environ.get('ST_DOCTYPE') == '1' else ''
    page.set_content(doctype + '<html><head></head><body style="margin:0"></body></html>')
    page.add_script_tag(path=str(bundle))
    page.add_script_tag(path=str(HERE / 'host.js'))
    page.add_script_tag(path=str(HERE / 'normalize.js'))
    return context, page, errors


def config_for(fixture, theme, vp, overlay, extra=None):
    width, height = VIEWPORTS[vp] if isinstance(vp, str) else vp
    config = deep_merge({'width': width, 'height': height, 'fixture': fixture,
                         'objects': deep_merge(fixture.get('objects', {}), overlay), 'strings': strings()}, THEMES[theme])
    if fixture.get('noDataView'):
        config['noDataView'] = True
    config.update(extra or {})
    return config


def render_case(browser, bundle, name, fixture, theme, vp, overlay, out_dir, png=True, dom_out=True, extra=None, legacy=None):
    config = config_for(fixture, theme, vp, overlay, extra)
    context, page, errors = make_page(browser, config['width'], config['height'], bundle)
    result = {'case': name, 'pageErrors': errors}
    try:
        page.evaluate('c => ST.mountVisual(c)', config)
        page.evaluate('ST.settle()')
        if legacy is not None:
            view = page.evaluate('t => stLegacyView(t)', legacy)
            dom, result['fired'] = view['dom'], view['fired']
            result['rawDomSha256'] = sha(page.evaluate('stSerialize()').encode())
            # where a legacy-view case may differ in PIXELS (D1): the strip right of the body box (main let a
            # wide table run through the right padding to the card edge) and below the body box (main let a
            # part row run to the card's bottom edge)
            result['bodyBox'] = page.evaluate('''() => { const b = document.querySelector('.st-table-body');
                if (!b) return null; const r = b.getBoundingClientRect();
                const h = document.querySelector('.st-table-head'); const hb = h ? h.getBoundingClientRect().bottom : null;
                const tl = document.querySelector('.codex-card-signature-tl'); const acc = tl ? tl.getBoundingClientRect() : null;
                // desk5: the bottom of the last row wholly inside the body's visible box (the U1 cut-row band starts there)
                const vis = r.top + b.clientTop + b.clientHeight; let lastWholeBottom = null;
                for (const tr of b.querySelectorAll('tbody tr')) { const q = tr.getBoundingClientRect(); if (q.bottom <= vis + 0.5) lastWholeBottom = q.bottom; }
                return {headBottom: hb, accentRight: acc ? acc.right + 16 : null, right: r.right, bottom: r.bottom, lastWholeBottom, hOverflow: b.scrollWidth > b.clientWidth + 0.5,
                        vOverflow: b.scrollHeight > b.clientHeight + 0.5}; }''')
        else:
            dom = page.evaluate('stSerialize()')
        receipts = page.evaluate('({failed: ST.instances.host.receipts.failed, started: ST.instances.host.receipts.started, finished: ST.instances.host.receipts.finished})')
        result.update({'renderingFailed': len(receipts['failed']), 'failedDetail': receipts['failed'], 'started': receipts['started'], 'finished': receipts['finished']})
        if dom_out:
            (out_dir / 'dom').mkdir(parents=True, exist_ok=True)
            (out_dir / 'dom' / f'{name}.txt').write_text(dom)
        result['domSha256'] = sha(dom.encode())
        if png:
            (out_dir / 'png').mkdir(parents=True, exist_ok=True)
            shot = page.screenshot(path=str(out_dir / 'png' / f'{name}.png'))
            result['pngSha256'] = sha(shot)
    except Exception as error:  # a render exception is a finding, never swallowed silently
        result['exception'] = str(error)
    finally:
        result['pageErrors'] = errors
        context.close()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--overlay', default='{}')
    ap.add_argument('--cases', default='')
    ap.add_argument('--fixtures', default='')
    ap.add_argument('--bundle', default='')
    ap.add_argument('--no-png', action='store_true')
    ap.add_argument('--no-dom', action='store_true')
    ap.add_argument('--legacy-view', action='store_true', help='serialise through the registered inverse transforms')
    ap.add_argument('--sizes', default='narrow,wide')
    ap.add_argument('--no-hc', action='store_true')
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay = json.loads(args.overlay)
    fixtures = load_fixtures()
    names = args.fixtures.split(',') if args.fixtures else list(fixtures.keys())
    filters = [c for c in args.cases.split(',') if c]
    cases = [c for c in case_matrix(names, tuple(args.sizes.split(',')), not args.no_hc) if not filters or any(f in c[0] for f in filters)]
    legacy = dom_transforms() if args.legacy_view else None
    bundle = Path(args.bundle) if args.bundle else OUT_ROOT / 'bundle' / 'visual.js'
    if not bundle.exists():
        sys.exit(f'missing bundle {bundle}: run node tests/build.cjs first')
    results = []
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        for name, fx, theme, vp in cases:
            results.append(render_case(browser, bundle, name, fixtures[fx], theme, vp, overlay, out_dir, not args.no_png, not args.no_dom, legacy=legacy))
        browser.close()
    (out_dir / 'results.json').write_text(json.dumps(results, indent=1))
    bad = [r for r in results if r.get('exception') or r.get('pageErrors') or r.get('renderingFailed')]
    print(json.dumps({'cases': len(results), 'withFindings': len(bad), 'out': str(out_dir)}))
    for r in bad:
        print('FINDING', json.dumps({k: r.get(k) for k in ('case', 'exception', 'pageErrors', 'renderingFailed', 'failedDetail')}))


if __name__ == '__main__':
    main()
