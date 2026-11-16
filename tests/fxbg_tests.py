#!/usr/bin/env python3
"""Keep report colours + Show Background cases (2026-11-16, suite roll after the owner's Desktop finding).

  K01  codexTheme.keepReportColours on: every explicitly set colour (static swatch or rule result, hex or CSS
       name) is painted as set at every guarded ink site, in Dark, Neon and Light
  K02  with the toggle on: an untouched default still takes the mode ink, high contrast still paints the system
       ink, Automatic is unchanged, and an instance rule that differs from the pane stays exempt either way
  K03  control vs the branch head this work started from (START_SHA, built from git archive by sha): with both
       new properties absent, and saved at their defaults (keepReportColours false, show true), DOM, PNG and host
       receipts identical; Cycle styles x fixtures x light/dark/hc x overlap sizes, plus every legacy fixture and
       every Cycle style under forced Dark / Light / Neon

Expected colours are literals (the CSS computed value of the colour that was set), never read from the
production module.

  ST_OUT=... node tests/build.cjs && ST_OUT=... python3 tests/fxbg_tests.py [--only K01,K02] [--json OUT]
Prints "FXBG CASES: n/m passed"; exit 0 only when every selected case passes.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
from cycle_fixtures import cycle_objects, fixtures as cycle_fixtures  # noqa: E402
from padding_tests import Rig, Fail, check, merge, OVERLAP_SIZES, STYLES  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
# feat/cycle-plot head before this work, by sha: what "absent / default == unchanged" compares against
START_SHA = 'fa75f30'
COLOURS = {'Green': 'rgb(0, 128, 0)', 'Orange': 'rgb(255, 165, 0)', 'Red': 'rgb(255, 0, 0)',
           '#008000': 'rgb(0, 128, 0)', '#FFA500': 'rgb(255, 165, 0)', '#D13438': 'rgb(209, 52, 56)'}
MODES = {'dark': {'mode': 'dark'}, 'neon': {'mode': 'dark', 'neon': True}, 'light': {'mode': 'light'}}
CASES = []
N_CASES = 4


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


INK_JS = """([sel, nth]) => { const e = document.querySelectorAll('#host ' + sel)[nth || 0];
  return e ? getComputedStyle(e).color : null; }"""


def table_fx():
    return render.load_fixtures()['multi']


def all_rows_rule(fixture, colour):
    """A rule on Measure Text Colour delivered per row instance (the wildcard path), every row the same colour."""
    n = len(fixture['rows'])
    return dict(fixture, categoryObjects={'region': {str(i): {'tableSettings': {'measureTextColor': {'solid': {'color': colour}}}} for i in range(n)}})


TITLE = {'titleSettings': {'showTitle': True, 'titleText': 'Regional sales'}}


def sites():
    """(site, mode, selector, nth, fixture-builder(colour) -> (fixture, objects)). Each site is one guarded ink."""
    t = table_fx()
    cy = cycle_fixtures()['weekday']
    solid = lambda c: {'solid': {'color': c}}  # noqa: E731
    return [
        ('header text', 'table', 'thead th', 0, lambda c: (t, {'tableSettings': {'headerTextColor': solid(c)}})),
        ('table title', 'table', '.sparkline-table-title', 0, lambda c: (t, merge(TITLE, {'titleSettings': {'titleColor': solid(c)}}))),
        ('row text', 'table', 'tbody tr:first-child td.category-cell', 0, lambda c: (t, {'tableSettings': {'textColor': solid(c)}})),
        # the second measure column: the first can take the band tint instead of Measure Text Colour
        ('measure text', 'table', 'tbody tr:first-child td.measure-cell', 1, lambda c: (t, {'tableSettings': {'measureTextColor': solid(c)}})),
        ('measure rule = pane', 'table', 'tbody tr:first-child td.measure-cell', 1,
         lambda c: (all_rows_rule(t, c), {'tableSettings': {'measureTextColor': solid(c)}})),
        ('cycle title', 'cycle', '.st-cycle-title', 0, lambda c: (cy, merge(cycle_objects('weekdayPanels'), TITLE, {'titleSettings': {'titleColor': solid(c)}}))),
    ]


def ink(rig, sel, nth):
    return rig.ev(INK_JS, [sel, nth])


@case('K01', 'Keep report colours on: the set colour (rule or static, hex or name) is painted at every guarded site in Dark, Neon and Light')
def k01(rig):
    bad, n = [], 0
    for site, _mode, sel, nth, build in sites():
        for mname, codex in MODES.items():
            for c, want in COLOURS.items():
                fixture, objects = build(c)
                rig.mount(fixture, merge(objects, {'codexTheme': dict(codex, keepReportColours=True)}), vp='wide')
                got = ink(rig, sel, nth)
                n += 1
                if got != want:
                    bad.append(f'{site} {mname} {c}: {got}')
    tally = {}
    for b in bad:
        key = b.split(' dark')[0].split(' neon')[0].split(' light')[0]
        mode = 'dark' if ' dark ' in b else 'neon' if ' neon ' in b else 'light'
        tally.setdefault(key, {}).setdefault(mode, 0)
        tally[key][mode] += 1
    check(not bad, f'{len(bad)}/{n} renders replaced the set colour; per site/mode (of 6): {tally}; first: {bad[:3]}')
    return f'{n} renders ({len(sites())} sites x 3 modes x 6 colours): the set colour is painted'


@case('K02', 'toggle on: untouched defaults keep the mode ink, high contrast wins, Automatic unchanged, a differing instance rule stays exempt')
def k02(rig):
    bad, n = [], 0
    for site, _mode, sel, nth, build in sites():
        fixture, objects = build('#123456')
        # strip the colour: the same fixture and every other object, the ink untouched
        plain = json.loads(json.dumps(objects))
        for card in plain.values():
            for k in [k for k in card if k.endswith('Color')]:
                del card[k]
        base_fx = table_fx() if fixture.get('categoryObjects') else fixture
        for mname, codex in MODES.items():
            inks = []
            for keep in (None, True):
                cx = dict(codex) if keep is None else dict(codex, keepReportColours=True)
                rig.mount(base_fx, merge(plain, {'codexTheme': cx}), vp='wide')
                inks.append(ink(rig, sel, nth))
                n += 1
            if inks[0] != inks[1]:
                bad.append(f'default {site} {mname}: off {inks[0]} on {inks[1]}')
        fixture, objects = build('Green')
        rig.mount(fixture, merge(objects, {'codexTheme': {'mode': 'dark', 'keepReportColours': True}}), theme='hc', vp='wide')
        n += 1
        if ink(rig, sel, nth) != 'rgb(255, 255, 255)':
            bad.append(f'hc {site}: {ink(rig, sel, nth)}')
        # Automatic: toggle on == off == the set colour
        for keep in (False, True):
            rig.mount(fixture, merge(objects, {'codexTheme': {'mode': 'auto', 'keepReportColours': keep}}), vp='wide')
            n += 1
            if ink(rig, sel, nth) != 'rgb(0, 128, 0)':
                bad.append(f'auto keep={keep} {site}: {ink(rig, sel, nth)}')
    # an instance rule that differs from the (untouched) pane value was already exempt: kept with the toggle off and on
    t = table_fx()
    for mname, codex in MODES.items():
        for keep in (False, True):
            for c, want in COLOURS.items():
                rig.mount(all_rows_rule(t, c), {'codexTheme': dict(codex, keepReportColours=keep)}, vp='wide')
                n += 1
                got = ink(rig, 'tbody tr:first-child td.measure-cell', 1)
                if got != want:
                    bad.append(f'instance rule {mname} keep={keep} {c}: {got}')
    check(not bad, f'{len(bad)} of {n} renders wrong: {bad[:6]}')
    return f'{n} renders: defaults identical on/off ({len(sites())} sites x 3 modes), hc system ink, auto unchanged, instance rule exempt (36)'


# ─── control vs the starting head ─────────────────────────────────

def start_bundle():
    out = render.OUT_ROOT / 'start-fxbg'
    bundle = out / 'bundle' / 'visual.js'
    stamp = out / 'source-sha.txt'
    full = subprocess.run(['git', '-C', str(REPO), 'rev-parse', START_SHA], capture_output=True, text=True, check=True).stdout.strip()
    if bundle.exists() and stamp.exists() and stamp.read_text().strip() == full:
        return bundle
    src = render.OUT_ROOT / 'start-fxbg-src'
    shutil.rmtree(src, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    src.mkdir(parents=True)
    archive = subprocess.run(['git', '-C', str(REPO), 'archive', full], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(src)], input=archive, check=True)
    os.symlink(REPO / 'node_modules', src / 'node_modules')
    subprocess.run(['node', str(src / 'tests' / 'build.cjs')], env=dict(os.environ, ST_OUT=str(out)), check=True, capture_output=True)
    out.mkdir(parents=True, exist_ok=True)
    stamp.write_text(full + '\n')
    return bundle


RECEIPTS_JS = """() => { const r = ST.instances.host.receipts;
  return JSON.stringify({ failed: r.failed, started: r.started, finished: r.finished, selectCalls: r.selectCalls,
    clearCalls: r.clearCalls, tooltipShows: r.tooltipShows, tooltipHides: r.tooltipHides, contextMenus: r.contextMenus,
    persistCalls: r.persistCalls, persisted: r.persisted, licenceCalls: r.licenceCalls, licenceNotices: r.licenceNotices }); }"""

DEFAULTS = {'codexTheme': {'keepReportColours': False}, 'background': {'show': True}}


def snap(rig, fixture, objects, theme, vp, bundle):
    rig.mount(fixture, objects, theme, vp, bundle=bundle)
    out = (rig.ev('stSerialize()'), rig.page.screenshot(), rig.ev(RECEIPTS_JS))
    rig.close()
    return out


def control_matrix():
    """(label, fixture, objects, theme, vp): Cycle x overlap sizes x themes, legacy + Cycle under forced modes."""
    out = []
    for style in STYLES:
        for fname, fx in cycle_fixtures().items():
            for theme in ('light', 'dark', 'hc'):
                for vp in OVERLAP_SIZES:
                    tag = vp if isinstance(vp, str) else 'x'.join(map(str, vp))
                    out.append((f'{style}/{fname}/{theme}/{tag}', fx, cycle_objects(style), theme, vp))
            for mname, codex in MODES.items():
                out.append((f'{style}/{fname}/forced-{mname}/narrow', fx, merge(cycle_objects(style), {'codexTheme': codex}), 'light', 'narrow'))
    for name, fx in render.load_fixtures().items():
        for mname, codex in MODES.items():
            out.append((f'table/{name}/forced-{mname}/narrow', fx, {'codexTheme': codex}, 'light', 'narrow'))
    return out


@case('K03', 'control vs START_SHA: both properties absent, and saved at their defaults, give identical DOM, PNG and host receipts')
def k03(rig):
    pre = start_bundle()
    matrix = control_matrix()
    differ = {'absent': [], 'defaults': []}
    for label, fx, objects, theme, vp in matrix:
        a = snap(rig, fx, objects, theme, vp, pre)
        for variant, extra in (('absent', {}), ('defaults', DEFAULTS)):
            b = snap(rig, fx, merge(objects, extra), theme, vp, rig.bundle)
            if a != b:
                differ[variant].append(label + ''.join(f' {k}' for k, x, y in zip(('dom', 'png', 'receipts'), a, b) if x != y))
    n = len(matrix)
    check(not differ['absent'] and not differ['defaults'],
          f"absent {n - len(differ['absent'])}/{n}, defaults {n - len(differ['defaults'])}/{n}: {(differ['absent'] + differ['defaults'])[:6]}")
    return f'absent {n}/{n} and defaults {n}/{n} identical to {START_SHA} (DOM + PNG + receipts)'


# ─── pane and capabilities ────────────────────────────────────────

# The properties this work adds, each with the formatting-model slot it occupies: a slice inside its card, or the
# card's top-level toggle.
ADDED = [('codexTheme', 'keepReportColours', 'slice')]
PANE_JS = """() => JSON.stringify(ST.instances.host.visual.getFormattingModel())"""


def strip_added(model):
    """Remove the added properties' slices, top-level toggles and reset descriptors; return (model, removed list)."""
    removed = []
    keys = {(o, p) for o, p, _ in ADDED}

    def desc_hit(d):
        return isinstance(d, dict) and (d.get('objectName'), d.get('propertyName')) in keys

    def slice_hit(e):
        d = ((e.get('control') or {}).get('properties') or {}).get('descriptor') if isinstance(e, dict) else None
        return desc_hit(d)

    def walk(x, path):
        if isinstance(x, list):
            for i in range(len(x) - 1, -1, -1):
                e = x[i]
                if slice_hit(e):
                    d = e['control']['properties']['descriptor']
                    removed.append(f"{d['objectName']}.{d['propertyName']} slice @{path}[{i}]")
                    del x[i]
                elif desc_hit(e):
                    removed.append(f"{e['objectName']}.{e['propertyName']} reset @{path}")
                    del x[i]
                else:
                    walk(e, f'{path}[{i}]')
        elif isinstance(x, dict):
            t = x.get('topLevelToggle')
            if t is not None and slice_hit(t):
                d = t['control']['properties']['descriptor']
                removed.append(f"{d['objectName']}.{d['propertyName']} toggle @{x.get('uid', path)}")
                del x['topLevelToggle']
            for k, v in x.items():
                walk(v, x.get('uid', path) if k in ('groups', 'slices') else path)
    walk(model, 'model')
    return model, sorted(removed)


def pane_matrix():
    out = []
    for name, fx in render.load_fixtures().items():
        for mname, codex in (('auto', {}), ('dark', MODES['dark']), ('light', MODES['light']), ('neon', MODES['neon'])):
            out.append((f'table/{name}/{mname}', fx, {'codexTheme': codex} if codex else {}))
    for style in STYLES:
        for mname, codex in (('auto', {}), ('dark', MODES['dark']), ('neon', MODES['neon'])):
            out.append((f'{style}/weekday/{mname}', cycle_fixtures()['weekday'], merge(cycle_objects(style), {'codexTheme': codex} if codex else {})))
    return out


def expected_removed(forced):
    """What strip_added must find in one model: every added slice whose card shows it in this mode."""
    out = []
    for o, p, slot in ADDED:
        if o == 'codexTheme' and not forced:
            continue  # Keep report colours only shows under a forced mode
        out.append((o, p, slot))
    return out


@case('K04', 'pane vs START_SHA: identical except the added slices (Keep report colours only under a forced mode); capabilities: exactly the added properties')
def k04(rig):
    pre = start_bundle()
    bad, n, held = [], 0, {}
    for label, fx, objects in pane_matrix():
        rig.mount(fx, objects, vp='narrow', bundle=pre)
        a = json.loads(rig.ev(PANE_JS))
        rig.mount(fx, objects, vp='narrow')
        b, removed = strip_added(json.loads(rig.ev(PANE_JS)))
        n += 1
        # forced = the mode the visual actually reads: the fixture's own objects count, and no DataView means no objects
        eff = merge(fx.get('objects', {}), objects).get('codexTheme', {}).get('mode', 'auto')
        forced = eff != 'auto' and not fx.get('noDataView')
        want = expected_removed(forced)
        got_props = sorted({(r.split(' ')[0], r.split(' ')[1]) for r in removed})
        want_props = sorted({(f'{o}.{p}', 'toggle' if slot == 'toggle' else 'slice') for o, p, slot in want})
        if [g for g in got_props if g[1] != 'reset'] != want_props:
            bad.append(f'{label}: added slots {got_props}, want {want_props}')
        for r in removed:
            held[r.split(' @')[0]] = held.get(r.split(' @')[0], 0) + 1
        if a != b:
            bad.append(f'{label}: the rest of the pane differs')
    # keepReportColours sits right after Surface Transparency in the Codex card (forced Dark, legacy 'multi')
    rig.mount(table_fx(), {'codexTheme': MODES['dark']}, vp='narrow')
    names = rig.ev("""() => { const m = ST.instances.host.visual.getFormattingModel();
      const c = m.cards.find(c => c.uid.startsWith('codexTheme'));
      return c.groups.flatMap(g => g.slices).map(s => s.control.properties.descriptor.propertyName); }""")
    if names[:3] != ['mode', 'surfaceTransparency', 'keepReportColours']:
        bad.append(f'Codex card order {names}')
    # capabilities: the starting head's objects plus exactly the added properties, nothing else changed or reordered
    before = json.loads(subprocess.run(['git', '-C', str(REPO), 'show', f'{START_SHA}:capabilities.json'], capture_output=True, text=True, check=True).stdout)
    after = json.loads((REPO / 'capabilities.json').read_text())
    for o, p, _ in ADDED:
        if p not in after['objects'][o]['properties'] or after['objects'][o]['properties'][p]['type'] != {'bool': True}:
            bad.append(f'capabilities {o}.{p} missing or not bool')
        else:
            del after['objects'][o]['properties'][p]
    if json.dumps(before, sort_keys=False) != json.dumps(after, sort_keys=False):
        bad.append('capabilities differ beyond the added properties (content or order)')
    check(not bad, f'{len(bad)} problems: {bad[:5]}')
    return f'{n} models identical to {START_SHA} after removing {held}; capabilities = {START_SHA} + {[o + "." + p for o, p, _ in ADDED]}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    ap.add_argument('--json', default='')
    args = ap.parse_args()
    only = {x.strip() for x in args.only.split(',') if x.strip()}
    bundle = render.OUT_ROOT / 'bundle' / 'visual.js'
    results = []
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'])
        rig = Rig(browser, bundle)
        for cid, title, fn in CASES:
            if only and cid not in only:
                continue
            t0 = time.perf_counter()
            try:
                detail = fn(rig)
                ok = True
            except Fail as e:
                ok, detail = False, f'FAIL: {e}'
            except Exception as e:  # an exception is a failure, never a skip
                ok, detail = False, f'ERROR: {type(e).__name__}: {e}'
            finally:
                rig.close()
            ms = (time.perf_counter() - t0) * 1000
            results.append({'id': cid, 'title': title, 'passed': ok, 'detail': detail, 'ms': round(ms)})
            print(f"{'PASS' if ok else 'FAIL'} {cid} {title} :: {detail} ({ms:.0f} ms)", flush=True)
        browser.close()
    passed = sum(1 for r in results if r['passed'])
    check_total = '' if only else f' (want {N_CASES} cases: {"ok" if len(CASES) == N_CASES else "MISMATCH " + str(len(CASES))})'
    print(f'FXBG CASES: {passed}/{len(results)} passed{check_total}')
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1) + '\n')
    sys.exit(0 if passed == len(results) and results and (only or len(CASES) == N_CASES) else 1)


if __name__ == '__main__':
    main()
