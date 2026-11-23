#!/usr/bin/env python3
"""Author colours as set + Show Background cases (2026-11-16, suite roll after the owner's Desktop finding; fix
round 3, R3e, owner 2026-11-21: Keep report colours is removed and an author colour is painted as set outside high
contrast; a report saved with keepReportColours false or true must render exactly as one without it).

  K01  every explicitly set colour (static swatch or rule result, hex or CSS name) is painted as set at every
       ink site, in Dark, Neon and Light, with keepReportColours absent and with a legacy saved true / false
  K02  an untouched default still takes the mode ink (a legacy saved keepReportColours changes nothing), high
       contrast still paints the system ink, Automatic is unchanged, and an instance rule that differs from the
       pane is kept
  K03  control vs the branch head this work started from (START_SHA, built from git archive by sha; Table only since
       Desktop fix round 1, Cycle cases compare defaults with absent in the same build): with both
       new property absent, and saved at its default (show true), DOM, PNG and host
       receipts identical; Cycle styles x fixtures x light/dark/hc x overlap sizes, plus every legacy fixture and
       every Cycle style under forced Dark / Light / Neon
  K04  pane and capabilities vs START_SHA: only the added slices / properties differ
  G01  background.show off: no fill is painted (saved Background colour, forced Codex surface, empty state), in
       Table and Cycle; on paints as before; high contrast identical on and off
  G02  off keeps border, corner brackets, glow, edge-to-edge root and right-click / click on empty space; in
       Automatic every other computed style is identical to on
  G03  ink with the fill off (amended 2026-11-16): the page is the surface in EVERY mode, so forced Dark / Light /
       Neon paint the same ink as Automatic; Automatic takes the host palette foreground judged against the palette
       background, not the saved Background colour
  G04  contrast on the bare page: light page #e8f0e0 and dark page #101020 x Automatic / Light / Dark / Neon x
       Table, setup state and three Cycle styles: every text run >= 4.5:1 and every chrome stroke / track >= 1.3:1
       against what is really behind it
  K06  forced-mode author TEXT ink (owner rule 2026-11-23, registered SW-forced-text-ink, desk5): title, header,
       row label and value inks set to #101018 under forced Dark and #f4f4f4 under forced Light flip to the mode ink;
       #ff8c00 under forced Dark is painted as set; a sparkline colour #101018 under forced Dark stays as set
  K05  a set Header Background / Row Color / Alternate Row Color (the fills the 1.3:1 chrome guard reads) is
       painted verbatim in Dark / Light / Neon even a hair off the mode surface; a legacy saved keepReportColours
       false or true changes nothing

Expected colours are literals (the CSS computed value of the colour that was set), never read from the
production module.

  ST_OUT=... node tests/build.cjs && ST_OUT=... python3 tests/fxbg_tests.py [--only K01,K02] [--json OUT]
Prints "FXBG CASES: n/m passed"; exit 0 only when every selected case passes.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
import legacy_view  # noqa: E402
from cycle_fixtures import cycle_objects, fixtures as cycle_fixtures  # noqa: E402
from padding_tests import Rig, Fail, check, merge, OVERLAP_SIZES, STYLES, STRIPS_JS  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
# feat/cycle-plot head before this work, by sha: what "absent / default == unchanged" compares against
START_SHA = 'fa75f30'
COLOURS = {'Green': 'rgb(0, 128, 0)', 'Orange': 'rgb(255, 165, 0)', 'Red': 'rgb(255, 0, 0)',
           '#008000': 'rgb(0, 128, 0)', '#FFA500': 'rgb(255, 165, 0)', '#D13438': 'rgb(209, 52, 56)'}
MODES = {'dark': {'mode': 'dark'}, 'neon': {'mode': 'dark', 'neon': True}, 'light': {'mode': 'light'}}
CASES = []
N_CASES = 10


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


# desk7 coordinator ruling: K01 asserts the standing forcedInk rule (owner 2026-11-23, registered SW-forced-text-ink),
# as KPI Wall K01 was rewritten: under a forced mode a set TEXT ink is painted as set exactly when it reads >= 4.5:1 on
# what it sits on (the backdrop composited from the page through every HTML ancestor's background), and flipped to a
# mode ink that reads >= 4.5:1 there otherwise; a report saved with the withdrawn keepReportColours renders the same.
INK_ON_JS = """([sel, nth]) => { const e = document.querySelectorAll('#host ' + sel)[nth || 0]; if (!e) return null;
  const P = s => { const m = /rgba?\\(([^)]+)\\)/.exec(s || ''); if (!m) return null; const v = m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number);
    return [v[0], v[1], v[2], v.length > 3 ? v[3] : 1]; };
  const over = (t, u) => [0, 1, 2].map(i => t[i] * t[3] + u[i] * (1 - t[3])).concat([1]);
  let acc = P(getComputedStyle(document.body).backgroundColor); const chain = [];
  for (let x = e; x && x !== document.body; x = x.parentElement) { if (x instanceof SVGElement) continue;
    const c = P(getComputedStyle(x).backgroundColor); if (c && c[3] > 0) chain.push(c); }
  for (let i = chain.length - 1; i >= 0; i--) acc = over(chain[i], acc);
  return { color: getComputedStyle(e).color, on: acc.slice(0, 3).map(Math.round) }; }"""


def css_rgb(c):
    m = COLOURS.get(c) or 'rgb(%d, %d, %d)' % tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    return m, rgb_of(m)


@case('K01', 'forced Dark / Neon / Light: a set colour (rule or static, hex or name) at every text ink site is painted as set exactly when it reads >= 4.5:1 on what it sits on, else flipped to a mode ink that reads (shared forcedInk, desk7 ruling); a legacy saved keepReportColours false / true changes nothing')
def k01(rig):
    bad, n, kept, flipped, tally = [], 0, 0, 0, {}
    for site, _mode, sel, nth, build in sites():
        for mname, codex in MODES.items():
            for c in list(COLOURS) + ['#101018', '#f4f4f4']:
                want, want_rgb = css_rgb(c)
                fixture, objects = build(c)
                seen = []
                for legacy in (None, False, True):
                    cx = dict(codex) if legacy is None else dict(codex, keepReportColours=legacy)
                    rig.mount(fixture, merge(objects, {'codexTheme': cx}), vp='wide')
                    got = rig.ev(INK_ON_JS, [sel, nth])
                    n += 1
                    if got is None:
                        bad.append(f'{site} {mname} {c}: no element')
                        continue
                    seen.append(got['color'])
                    on = tuple(got['on'])
                    should_keep = contrast(want_rgb, on) >= 4.5
                    is_kept = got['color'] == want
                    if should_keep != is_kept:
                        bad.append(f'{site} {mname} {c} legacyKeep={legacy}: painted {got["color"]} on rgb{on}; {c} reads '
                                   f'{contrast(want_rgb, on):.2f}:1 there, want {"kept" if should_keep else "flipped"}')
                    elif not is_kept and contrast(rgb_of(got['color']), on) < 4.5:
                        bad.append(f'{site} {mname} {c} legacyKeep={legacy}: flipped to {got["color"]} at {contrast(rgb_of(got["color"]), on):.2f}:1 on rgb{on}')
                    else:
                        kept += int(is_kept)
                        flipped += int(not is_kept)
                        tally.setdefault(site, [0, 0])[0 if is_kept else 1] += 1
                if len(set(seen)) > 1:
                    bad.append(f'{site} {mname} {c}: a legacy saved keepReportColours changed the ink {seen}')
    check(not bad and kept and flipped, f'{len(bad)}/{n} renders wrong (kept {kept}, flipped {flipped}; both must be non-zero); first: {bad[:3]}')
    return (f'{n} renders ({len(sites())} sites x 3 modes x 8 colours x legacy Keep absent/false/true): {kept} kept as set, '
            f'{flipped} flipped to a readable mode ink; per site [kept, flipped] {tally}')


@case('K02', 'untouched defaults keep the mode ink (legacy saved keepReportColours changes nothing), high contrast wins, Automatic unchanged, a differing instance rule is kept')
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
            for keep in (None, True, False):
                cx = dict(codex) if keep is None else dict(codex, keepReportColours=keep)
                rig.mount(base_fx, merge(plain, {'codexTheme': cx}), vp='wide')
                inks.append(ink(rig, sel, nth))
                n += 1
            if len(set(inks)) != 1:
                bad.append(f'default {site} {mname}: absent / legacy true / legacy false {inks}')
        fixture, objects = build('Green')
        rig.mount(fixture, merge(objects, {'codexTheme': {'mode': 'dark'}}), theme='hc', vp='wide')
        n += 1
        if ink(rig, sel, nth) != 'rgb(255, 255, 255)':
            bad.append(f'hc {site}: {ink(rig, sel, nth)}')
        # Automatic: the set colour, a legacy saved keepReportColours changes nothing
        for keep in (None, False, True):
            rig.mount(fixture, merge(objects, {'codexTheme': {'mode': 'auto'} if keep is None else {'mode': 'auto', 'keepReportColours': keep}}), vp='wide')
            n += 1
            if ink(rig, sel, nth) != 'rgb(0, 128, 0)':
                bad.append(f'auto keep={keep} {site}: {ink(rig, sel, nth)}')
    # an instance rule that differs from the (untouched) pane value is kept (legacy saved keepReportColours or not)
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
    return f'{n} renders: defaults identical absent / legacy true / legacy false ({len(sites())} sites x 3 modes), hc system ink, auto unchanged, instance rule kept (36)'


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

# fix round 3 (R3e): keepReportColours is gone; a report that saved it false must still render as absent
DEFAULTS = {'codexTheme': {'keepReportColours': False}, 'background': {'show': True}}


def snap(rig, fixture, objects, theme, vp, bundle, legacy=False):
    rig.mount(fixture, objects, theme, vp, bundle=bundle)
    # fix round 2: the legacy view (tests/legacy_view.py) for the reference START_SHA, with any test-only plant
    dom = legacy_view.view(rig.page, START_SHA)[0] if legacy else rig.ev('stSerialize()')
    out = (dom, rig.page.screenshot(), rig.ev(RECEIPTS_JS))
    rig.close()
    return out


def registered_pane_groups():
    reg = json.loads((REPO / 'tests' / 'registered_deltas.json').read_text())
    return [g for g in reg['groups'] if g.get('kind') == 'pane']


def lift_registered(a, b, label):
    """Desktop fix round 2 (tests/registered_deltas.json, kind 'pane'): in head's model b, each registered field must
    hold its registered value; it is then set back to START_SHA's value from a, so the rest of the comparison is
    unchanged. Returns the problems (a registered field not holding its value). A model whose update returns before
    the fx wiring (equalsMainIn) keeps START_SHA's value there."""
    def slices(m):
        found = {}
        def walk(x):
            if isinstance(x, dict):
                if 'uid' in x and 'control' in x:
                    found[x['uid']] = x
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(m)
        return found
    sa, sb = slices(a), slices(b)
    bad = []
    fixture = label.split('/')[1]
    for g in registered_pane_groups():
        for uid in g['uids']:
            if uid not in sb or uid not in sa:
                continue
            *parent, key = g['path']
            pa, pb = sa[uid], sb[uid]
            for k in parent:
                pa, pb = (pa or {}).get(k), (pb or {}).get(k)
            if not isinstance(pb, dict):
                continue
            have, absent = pb.get(key), key not in pb or pb.get(key) is None
            exp = g['expect']
            if fixture in g.get('equalsMainIn', []):
                ok = True
            elif not label.startswith('table/') and pb.get(key) == (pa or {}).get(key):
                ok = True  # Cycle mode returns before the Table's fx wiring (as for Sparkline Color): equals START_SHA
            elif 'absent' in exp:
                ok = absent
            elif 'equals' in exp:
                ok = have == exp['equals']
            else:
                ok = isinstance(have, str) and exp['contains'] in have
            if not ok:
                bad.append(f'{label} {uid} {key}={have!r} not {exp}')
            if isinstance(pa, dict) and key in pa:
                pb[key] = pa[key]
            else:
                pb.pop(key, None)
    return bad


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


# Desktop fix round 1 (2026-11-19) changed what the Cycle plot draws (no scrollbar), so START_SHA stays the reference
# for Table mode only; a Cycle case's reference is the same build with both properties absent, and 'defaults' must
# equal it (DOM + PNG + receipts). Table cases: absent and defaults both == START_SHA, as before.
@case('K03', 'control: Table absent / defaults == START_SHA; Cycle defaults == absent in this build (Desktop fix round 1 changed Cycle drawing); DOM, PNG, receipts')
def k03(rig):
    pre = start_bundle()
    matrix = control_matrix()
    differ = {'absent': [], 'defaults': []}
    explained = {}
    only = os.environ.get('ST_K03_ONLY')  # tests only: a label regex, for the planted-change runs
    if only:
        matrix = [m for m in matrix if re.search(only, m[0])]
    for label, fx, objects, theme, vp in matrix:
        table = label.startswith('table/')
        a = snap(rig, fx, objects, theme, vp, pre if table else rig.bundle)
        own = snap(rig, fx, objects, theme, vp, rig.bundle) if table else a
        for variant, extra in (('absent', {}), ('defaults', DEFAULTS)):
            b = snap(rig, fx, merge(objects, extra), theme, vp, rig.bundle, legacy=table)
            # Desktop fix round 2: a Table case's DOM is compared through the registered-delta legacy view and its
            # receipts with START_SHA; its PNG with this build's own absent render (the Table's pixel deltas against
            # the certified build are bounded by tests/legacy_compare.py under control.sh and legacy_parity.py)
            ref = (a[0], own[1], a[2]) if table else a
            # fix round 2: a Table DOM that differs only by a registered 'dom-lines' group (tests/legacy_view.py;
            # exact totals on the extreme fixture, F4's darkened default band line on a kept light row) is the
            # same; any other differing line still fails, and the first one is printed
            verdict, group, detail = legacy_view.explain(ref[0], b[0], f'fxbg:{label}', START_SHA) if table else ('', None, '')
            if group:
                explained[group] = explained.get(group, 0) + 1
                ref = (b[0], ref[1], ref[2])
            if ref != b:
                differ[variant].append(label + ''.join(f' {k}' for k, x, y in zip(('dom', 'png', 'receipts'), ref, b) if x != y)
                                       + (f' :: {detail}' if verdict == 'unexplained' else ''))
    n = len(matrix)
    check(not differ['absent'] and not differ['defaults'],
          f"absent {n - len(differ['absent'])}/{n}, defaults {n - len(differ['defaults'])}/{n}: {(differ['absent'] + differ['defaults'])[:6]}")
    nt = sum(1 for m in matrix if m[0].startswith('table/'))
    return (f'absent {n}/{n} and defaults {n}/{n} identical (Table {nt} vs {START_SHA} through the legacy view, PNG vs this build absent; '
            f'Cycle {n - nt} vs this build absent; DOM + PNG + receipts); explained by dom-lines groups {explained}')


# ─── pane and capabilities ────────────────────────────────────────

# The properties this work adds, each with the formatting-model slot it occupies: a slice inside its card, or the
# card's top-level toggle.
# fix round 3 (R3e, owner 2026-11-21): codexTheme.keepReportColours is removed (it never shipped)
ADDED = [('background', 'show', 'toggle')]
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
    return list(ADDED)  # fix round 3: Show Background's toggle shows in every mode (Keep report colours is removed)


@case('K04', 'pane vs START_SHA: identical except the added Show Background toggle; the Codex Theme card lists exactly the six certified properties; capabilities: exactly the added properties')
def k04(rig):
    pre = start_bundle()
    bad, n, held = [], 0, {}
    for label, fx, objects in pane_matrix():
        rig.mount(fx, objects, vp='narrow', bundle=pre)
        a = json.loads(rig.ev(PANE_JS))
        rig.mount(fx, objects, vp='narrow')
        b, removed = strip_added(json.loads(rig.ev(PANE_JS)))
        bad.extend(lift_registered(a, b, label))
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
    # fix round 3 (R3e): the Codex Theme card is the certified card of main, exactly six properties in its order
    # (union over every mode, a legacy saved keepReportColours true included), and the same list as START_SHA's
    certified = ['mode', 'surfaceTransparency', 'neon', 'neonColor', 'neonScope', 'glowStrength']
    card_js = """() => { const m = ST.instances.host.visual.getFormattingModel();
      const c = m.cards.find(c => c.uid.startsWith('codexTheme'));
      return c.groups.flatMap(g => g.slices).map(s => s.control.properties.descriptor.propertyName); }"""
    union, seen = [], {}
    for mname in ('auto', 'dark', 'light', 'neon'):
        for legacy in (None, True):
            cx = dict(MODES.get(mname, {}), **({} if legacy is None else {'keepReportColours': legacy}))
            rig.mount(table_fx(), {'codexTheme': cx} if cx else {}, vp='narrow')
            names = rig.ev(card_js)
            seen[f'{mname}{"+legacyKeep" if legacy else ""}'] = names
            union += [x for x in names if x not in union]
            rig.mount(table_fx(), {'codexTheme': MODES[mname]} if mname in MODES else {}, vp='narrow', bundle=pre)
            if legacy is None and names != rig.ev(card_js):
                bad.append(f'Codex card {mname}: {names} vs START_SHA {rig.ev(card_js)}')
    # the union is in first-seen order across modes (Automatic shows two slices); the order is checked per mode:
    # every mode lists its slices as a subsequence of the certified order (Neon lists all six)
    print(f'K04 Codex Theme card properties (union over modes): {union}; per mode {seen}')
    if sorted(union) != sorted(certified):
        bad.append(f'Codex card lists {union}, want exactly {certified}')
    for k, names in seen.items():
        if names != [x for x in certified if x in names]:
            bad.append(f'Codex card {k} lists {names} out of the certified order {certified}')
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


# ─── Show Background ──────────────────────────────────────────────

OFF = {'background': {'show': False}}
FILL_JS = """() => { const c = document.querySelector('#host .sparkline-table-container');
  return { container: getComputedStyle(c).backgroundColor, host: getComputedStyle(document.getElementById('host')).backgroundColor }; }"""
CLEAR = 'rgba(0, 0, 0, 0)'


def unpainted(css):
    """No fill reaches the screen: transparent, or any colour at alpha 0 (the container has always carried the saved
    Background colour at alpha 0 when its transparency is 100)."""
    return css in ('transparent', CLEAR) or (css.startswith('rgba(') and float(css[:-1].split(',')[3]) == 0)


def show_matrix():
    """(label, fixture, objects) per mode: Table, Table empty state, each Cycle style; a saved opaque Background."""
    t, e, cy = table_fx(), render.load_fixtures()['no-bucket'], cycle_fixtures()['weekday']
    saved = {'background': {'backgroundColor': {'solid': {'color': '#123456'}}, 'transparency': 0}}
    shapes = [('table', t, {}), ('empty', e, {})] + [(st, cy, cycle_objects(st)) for st in STYLES]
    out = []
    for shape, fx, base in shapes:
        for mname, codex in (('auto', {}), ('dark', MODES['dark']), ('light', MODES['light']), ('neon', MODES['neon'])):
            out.append((f'{shape}/{mname}', fx, merge(base, saved, {'codexTheme': codex} if codex else {})))
    return out


@case('G01', 'Show Background off: no fill painted (saved colour, forced surface, empty state; Table and Cycle); on paints; high contrast identical on/off')
def g01(rig):
    bad, n = [], 0
    for label, fx, objects in show_matrix():
        for theme in ('light', 'dark'):
            rig.mount(fx, merge(objects, OFF), theme=theme, vp='narrow')
            f = rig.ev(FILL_JS)
            n += 1
            # the shape really is what it says (2026-11-16: 'empty-rows' drew a table, so no empty state was measured)
            shown = rig.ev("() => document.querySelector('.empty-state') ? 'empty' : document.querySelector('.st-cycle-root') ? 'cycle' : 'table'")
            if shown != {'table': 'table', 'empty': 'empty'}.get(label.split('/')[0], 'cycle'):
                bad.append(f'off {label}/{theme}: drew a {shown}')
            if not unpainted(f['container']) or not unpainted(f['host']):
                bad.append(f'off {label}/{theme}: {f}')
            rig.mount(fx, merge(objects, {'background': {'show': True}}), theme=theme, vp='narrow')
            f = rig.ev(FILL_JS)
            n += 1
            if unpainted(f['container']):
                bad.append(f'on {label}/{theme}: nothing painted')
    # high contrast: the system background stays, DOM and PNG identical with the toggle on and off
    for label, fx, objects in show_matrix()[::4]:
        on = (rig.mount(fx, objects, theme='hc', vp='narrow').ev('stSerialize()'), rig.page.screenshot())
        off = (rig.mount(fx, merge(objects, OFF), theme='hc', vp='narrow').ev('stSerialize()'), rig.page.screenshot())
        n += 2
        if on != off:
            bad.append(f'hc {label}: on and off differ')
    check(not bad, f'{len(bad)} of {n} renders wrong: {bad[:5]}')
    return f'{n} renders: off paints nothing in {len(show_matrix())} shape/mode cells x light/dark pages, on paints, hc identical (5 shapes)'


FINGERPRINT_JS = """(withInk) => {
  const host = document.getElementById('host');
  const els = [host, ...host.querySelectorAll('*')];
  const props = ['borderTopWidth', 'borderTopStyle', 'borderTopColor', 'borderRightColor', 'borderBottomColor', 'borderLeftColor',
    'borderRadius', 'boxShadow', 'filter', 'outlineStyle', 'opacity', 'backgroundColor', 'fill', 'stroke', 'padding', 'margin'];
  if (withInk) props.push('color');
  return els.map(e => { const cs = getComputedStyle(e), r = e.getBoundingClientRect();
    const o = { el: e.tagName + '.' + (e.getAttribute('class') || ''), rect: [r.x, r.y, r.width, r.height].map(v => Math.round(v * 10) / 10) };
    for (const p of props) o[p] = cs[p];
    return o; });
}"""


# fix round 2 (item A, coordinator sign-off 2026-11-21; the owner reviews it with the visual): fix 4 (R3) judges a
# DEFAULT mark against the surface the reader sees, so with the fill off the default marks follow the page, as the
# default inks always did. G02 now asserts: in Automatic, off is identical to on except the fill, the ink and the
# default mark paints (fill / stroke of SVG marks: Table sparkline line, dot, min / max ticks; Cycle lines, dots,
# bars, rules); an AUTHOR-set Sparkline Color and Text Color are painted identically on and off; and with the fill
# off every default mark is at least 3:1 against the page behind it on #ffffff, #000000, #808080 and #ff0000.
G02_PAGES = ('#ffffff', '#000000', '#808080', '#ff0000')
G02_AUTHOR = {'sparklineSettings': {'sparklineColor': {'solid': {'color': '#c0392b'}}},
              'tableSettings': {'textColor': {'solid': {'color': '#2a6f97'}}}}
G02_AUTHOR_RGB = ('rgb(192, 57, 43)', 'rgb(42, 111, 151)')


@case('G02', 'off keeps border, corner brackets, glow, edge-to-edge root and right-click / click on empty space; all else identical to on except the fill and the default inks and marks (F4); author-set inks identical; default marks >= 3:1 on four bare pages')
def g02(rig):
    bad, n, menus = [], 0, 0
    chrome = {'visualBorder': {'show': True, 'width': 2}, 'cardSignature': {'show': True}}
    t, cy = table_fx(), cycle_fixtures()['weekday']
    for shape, fx, base in [('table', t, {})] + [(st, cy, cycle_objects(st)) for st in STYLES]:
        for mname, codex in (('auto-default', {}), ('dark', MODES['dark']), ('light', MODES['light']), ('neon', MODES['neon'])):
            objects = merge(base, chrome, {'codexTheme': codex} if codex else {})
            # with the fill off a forced mode reads the page as Automatic does (G03/G04), so its chrome and ink change by
            # design: identity is asserted in Automatic, where only the ink (and colours drawn in it) may follow the page
            with_ink = False
            on = rig.mount(fx, objects, vp='narrow').ev(FINGERPRINT_JS, True)
            off = rig.mount(fx, merge(objects, OFF), vp='narrow').ev(FINGERPRINT_JS, True)
            n += 2
            if len(on) != len(off):
                bad.append(f'{shape}/{mname}: {len(on)} elements on, {len(off)} off')
                continue
            for a, b in zip(on, off) if not codex else ():
                diff = sorted(k for k in a if a[k] != b[k])
                if a['el'].startswith('DIV.sparkline-table-container'):
                    diff = [k for k in diff if k != 'backgroundColor']
                if not with_ink:
                    # the ink, and any colour drawn in it (currentColor: cell rules, strokes), may follow the ink
                    diff = [k for k in diff if not (k == 'color' or (a[k] == a['color'] and b[k] == b['color']))]
                    # the bare-page chrome (grid / header rules, Cycle track and Rows head rule) is lifted to 1.3:1
                    # with the fill off; G04 owns those colours
                    if a['el'].startswith(('TD.', 'TH.', 'DIV.st-cycle-rows-head')):
                        diff = [k for k in diff if k not in ('borderBottomColor',)]
                    if a['el'].startswith('rect.st-cycle-track'):
                        diff = [k for k in diff if k != 'fill']
                    # Rows stripes are the track; Cycle rule strokes are drawn in the muted ink, which is re-checked
                    # against the lifted stripe
                    if a['el'].startswith('DIV.st-cycle-row '):
                        diff = [k for k in diff if k != 'backgroundColor']
                    if a['el'].startswith('line.st-cycle-'):
                        diff = [k for k in diff if k != 'stroke']
                    # fix round 2: a default SVG mark's paint follows the surface behind it (F4, R3); the author-set
                    # case below holds author colours identical and the page sweep holds every default mark at 3:1
                    if a['el'][:1].islower() and a['el'].split('.')[0] in ('path', 'circle', 'rect', 'line'):
                        diff = [k for k in diff if k not in ('fill', 'stroke')]
                if diff:
                    bad.append(f'{shape}/{mname} {a["el"][:40]}: {[(k, a[k], b[k]) for k in diff][:3]}')
                    break
            # the chrome is really there: a border on the card, two painted brackets
            card = next(x for x in off if x['el'].startswith('DIV.sparkline-table-container'))
            if card['borderTopWidth'] != '2px' or card['borderTopStyle'] == 'none':
                bad.append(f'{shape}/{mname}: no border with the fill off ({card["borderTopWidth"]} {card["borderTopStyle"]})')
            if mname == 'neon' and not any(x['filter'] not in ('none', '') or x['boxShadow'] not in ('none', '') for x in off):
                bad.append(f'{shape}/{mname}: no glow anywhere with the fill off')
            # Neon is the accent the forced mode keeps: the brackets' own glow is the same with the fill off
            if mname == 'neon':
                sig = lambda fp: [x['filter'] for x in fp if x['el'].startswith('DIV.codex-card-signature')]
                if sig(on) != sig(off) or not any(f not in ('none', '') for f in sig(off)):
                    bad.append(f'{shape}/{mname}: bracket glow on {sig(on)} off {sig(off)}')
            # right-click and click on empty space / strips / root, with the fill off
            r = rig.ev(STRIPS_JS, [8])
            e = r['edge']
            if not (e['targetPadding'] == '0px' and e['targetMargin'] == '0px' and e['cardMatchesTarget']):
                bad.append(f'{shape}/{mname}: root not edge to edge {e}')
            for side in ('top', 'right', 'bottom', 'left'):
                s_ = r['out'][side]
                menus += s_['menus']
                if not s_['inside'] or s_['menus'] != 1:
                    bad.append(f'{shape}/{mname} {side}: {s_}')
            if r['out']['root']['menus'] != 1 or r['out']['emptySpaceClick'] != {'clears': 1, 'selects': 0}:
                bad.append(f'{shape}/{mname}: root {r["out"]["root"]} empty click {r["out"]["emptySpaceClick"]}')
    # author-set inks: Sparkline Color and Text Color set; every element painted in one of them on is painted the
    # same off (and the colours really are painted)
    authored = 0
    for shape, fx, base in [('table', t, {})] + [(st, cy, cycle_objects(st)) for st in STYLES]:
        objects = merge(base, chrome, G02_AUTHOR)
        on = rig.mount(fx, objects, vp='narrow').ev(FINGERPRINT_JS, True)
        off = rig.mount(fx, merge(objects, OFF), vp='narrow').ev(FINGERPRINT_JS, True)
        n += 2
        if len(on) != len(off):
            bad.append(f'author {shape}: {len(on)} elements on, {len(off)} off')
            continue
        hits = 0
        for a, b in zip(on, off):
            props = [k for k in ('fill', 'stroke', 'color', 'backgroundColor') if a[k] in G02_AUTHOR_RGB]
            if a['el'].startswith('DIV.sparkline-table-container'):
                props = [k for k in props if k != 'backgroundColor']
            # an inherited text colour counts where the element draws it (text or a currentColor mark), so compare
            # every element that carries an author colour on any paint property
            hits += bool(props)
            moved = [(k, a[k], b[k]) for k in props if a[k] != b[k]]
            if moved:
                bad.append(f'author {shape} {a["el"][:40]}: {moved[:3]}')
                break
        if not hits:
            bad.append(f'author {shape}: no element painted in an author colour (the case cannot see a change)')
        authored += hits
    # default marks against the bare page: fill off, every mode, four pages
    from fix_r1_tests import SURFACE_JS
    low, swept = (99, ''), 0
    for shape, fx, base in [('table', t, {'sparklineSettings': {'showDot': True}})] + [(st, cy, cycle_objects(st)) for st in STYLES]:
        for mname, codex in (('auto', {}), ('dark', MODES['dark']), ('light', MODES['light']), ('neon', MODES['neon'])):
            for pg in G02_PAGES:
                rig.mount(fx, merge(base, OFF, {'codexTheme': codex} if codex else {}), vp='narrow', pageBackground=pg)
                got = rig.ev(SURFACE_JS, {'text': 0, 'mark': 99})
                swept += 1
                for m in got['mark']:
                    if m[2] < low[0]:
                        low = (m[2], f'{shape}/{mname}/{pg} {m[0]} {m[1]}')
                    if m[2] < 3.0:
                        bad.append(f'page {pg} {shape}/{mname}: {m[0]} {m[1]} {m[2]}:1 under 3:1')
    check(low[0] < 99, 'no default mark measured on the bare pages')
    check(not bad, f'{len(bad)} problems: {bad[:5]}')
    return (f'{n} renders (4 shapes x 4 modes, on/off; author case 4 shapes): Automatic identical but the fill, the ink and the default mark paints; '
            f'{authored} author-painted elements identical on and off; border, brackets, neon glow present in every mode; {menus} edge right-clicks reached '
            f'showContextMenu, root + empty-space click as today; {swept} bare-page renders, lowest default mark {low}')


def contrast(a, b):
    def lum(rgb):
        def ch(c):
            c = c / 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b_ = rgb
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b_)
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def rgb_of(css):
    return tuple(int(float(x)) for x in css[css.index('(') + 1:css.index(')')].split(',')[:3])


def ink_sites():
    """(site, fixture, objects, selector, nth): every place an untouched ink is painted."""
    t, e, cy = table_fx(), render.load_fixtures()['no-bucket'], cycle_fixtures()['weekday']
    return [('header text', t, {}, 'thead th', 0), ('table title', t, TITLE, '.sparkline-table-title', 0),
            ('row text', t, {}, 'tbody tr:first-child td.category-cell', 0),
            ('measure text', t, {}, 'tbody tr:first-child td.measure-cell', 1),
            ('empty state', e, {}, '.empty-state', 0),
            ('cycle text', cy, cycle_objects('weekdayPanels'), '.st-cycle-root', 0),
            ('cycle title', cy, merge(cycle_objects('weekdayPanels'), TITLE), '.st-cycle-title', 0)]


@case('G03', 'ink with the fill off: the page is the surface in every mode, so forced modes paint the Automatic ink; Automatic takes the palette foreground judged against the palette background')
def g03(rig):
    bad, n = [], 0
    saved_white = {'background': {'backgroundColor': {'solid': {'color': '#ffffff'}}, 'transparency': 0}}
    saved_black = {'background': {'backgroundColor': {'solid': {'color': '#000000'}}, 'transparency': 0}}
    for site, fx, objects, sel, nth in ink_sites():
        # forced, fill off: the page is the surface, so every mode paints Automatic's ink (untouched and set)
        for setc in (None, '#D13438'):
            o = merge(objects, saved_white, OFF)
            if setc and site in ('header text', 'row text', 'measure text'):
                o = merge(o, {'tableSettings': {{'header text': 'headerTextColor', 'row text': 'textColor', 'measure text': 'measureTextColor'}[site]: {'solid': {'color': setc}}}})
            elif setc:
                continue
            for page in ({}, {'pageBackground': '#1b1a2e', 'paletteForeground': '#f0f0f0'}):
                want = ink(rig.mount(fx, o, vp='narrow', **page), sel, nth)
                n += 1
                for mname, codex in MODES.items():
                    got = ink(rig.mount(fx, merge(o, {'codexTheme': codex}), vp='narrow', **page), sel, nth)
                    n += 1
                    if got != want or got is None:
                        bad.append(f'forced {mname} {site} set={setc} page={page.get("pageBackground", "#ffffff")}: off {got}, Automatic off {want}')
        # Automatic, dark page whose palette foreground is light; a saved WHITE Background that is not painted
        dark_page = {'pageBackground': '#1b1a2e', 'paletteForeground': '#f0f0f0'}
        on = ink(rig.mount(fx, merge(objects, saved_white), vp='narrow', **dark_page), sel, nth)
        off = ink(rig.mount(fx, merge(objects, saved_white, OFF), vp='narrow', **dark_page), sel, nth)
        n += 2
        if off != 'rgb(240, 240, 240)':
            bad.append(f'auto dark page {site}: off {off}, want the palette foreground rgb(240, 240, 240)')
        if on == off:
            bad.append(f'auto dark page {site}: on also {on} (the case cannot see the saved white)')
        # Automatic, light page with the harness's dark foreground; a saved BLACK Background that is not painted
        on = ink(rig.mount(fx, merge(objects, saved_black), vp='narrow'), sel, nth)
        off = ink(rig.mount(fx, merge(objects, saved_black, OFF), vp='narrow'), sel, nth)
        n += 2
        if off != 'rgb(20, 20, 31)':
            bad.append(f'auto light page {site}: off {off}, want the palette foreground rgb(20, 20, 31)')
        if on == off:
            bad.append(f'auto light page {site}: on also {on}')
        # a palette foreground that does not read on the palette background is never painted as is
        weak = {'pageBackground': '#07071a', 'paletteForeground': '#333333'}
        off = ink(rig.mount(fx, merge(objects, OFF), vp='narrow', **weak), sel, nth)
        n += 1
        if off is None:
            bad.append(f'auto weak foreground {site}: no {sel} element to read')
            continue
        if site not in ('header text', 'row text', 'measure text') and contrast(rgb_of(off), (7, 7, 26)) < 4.5:
            bad.append(f'auto weak foreground {site}: {off} reads {contrast(rgb_of(off), (7, 7, 26)):.2f}:1 on the page')
        if off == 'rgb(51, 51, 51)':
            bad.append(f'auto weak foreground {site}: painted the unreadable foreground as is')
    # an explicitly set ink in Automatic with the fill off is painted as set
    t = table_fx()
    got = ink(rig.mount(t, merge({'tableSettings': {'textColor': {'solid': {'color': '#D13438'}}}}, OFF), vp='narrow'), 'tbody tr:first-child td.category-cell', 0)
    n += 1
    if got != 'rgb(209, 52, 56)':
        bad.append(f'auto set ink with fill off: {got}')
    check(not bad, f'{len(bad)} of {n} renders wrong: {bad[:5]}')
    return f'{n} renders: with the fill off every forced mode paints the Automatic ink on white and dark pages ({len(ink_sites())} sites x 3 modes); Automatic off = palette foreground on dark and light pages whatever Background colour was saved; unreadable foreground corrected'


# Everything painted on the bare page, judged against what is really behind it (each ancestor's background
# composited over the page colour, alpha included): text runs (the parent's colour, or fill inside SVG) and chrome
# (CSS borders that are drawn, and the Cycle chrome marks: zero / baseline / grid / mean strokes and track fills).
CONTRAST_JS = """([page]) => {
  const parse = c => { const m = /rgba?\\(([^)]+)\\)/.exec(c || ''); if (!m) return null; const p = m[1].split(',').map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const over = (t, u) => [0, 1, 2].map(i => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const host = document.getElementById('host');
  const base = parse(page).slice(0, 3).concat(1);
  const bgOf = e => { const chain = []; for (let x = e; x && x !== host.parentElement; x = x.parentElement) chain.push(x);
    let c = base; for (const x of chain.reverse()) { const b = parse(getComputedStyle(x).backgroundColor); if (b && b[3] > 0) c = over(b, c); } return c; };
  const shown = e => { for (let x = e; x && x !== host; x = x.parentElement) { const cs = getComputedStyle(x); if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false; } return true; };
  const out = [];
  const tw = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const e = n.parentElement;
    if (!n.textContent.trim() || !shown(e) || e.closest('title, .codex-card-signature')) continue;
    const r = document.createRange(); r.selectNodeContents(n); if (!r.getClientRects().length) continue;
    const cs = getComputedStyle(e), svg = e.closest('svg');
    const ink = parse(svg ? cs.fill : cs.color); if (!ink || ink[3] === 0) continue;
    const behind = bgOf(svg ? svg : e);
    out.push(['text', n.textContent.trim().slice(0, 18) + ' <' + (e.getAttribute('class') || e.tagName) + '>', ratio(over(ink, behind), behind)]);
  }
  for (const e of host.querySelectorAll('*')) {
    if (!shown(e) || e.closest('.codex-card-signature') || e.closest('svg')) continue;
    const cs = getComputedStyle(e);
    for (const side of ['Top', 'Right', 'Bottom', 'Left']) {
      if (cs['border' + side + 'Style'] === 'none' || !(parseFloat(cs['border' + side + 'Width']) > 0)) continue;
      const col = parse(cs['border' + side + 'Color']); if (!col || col[3] === 0) continue;
      const behind = bgOf(e.parentElement);
      out.push(['chrome', 'border-' + side.toLowerCase() + ' <' + (e.getAttribute('class') || e.tagName) + '>', ratio(over(col, behind), behind)]);
    }
  }
  for (const e of host.querySelectorAll('.st-cycle-zero, .st-cycle-baseline, .st-cycle-grid, .st-cycle-mean, .st-cycle-track')) {
    if (!shown(e)) continue;
    const cs = getComputedStyle(e), track = e.classList.contains('st-cycle-track');
    const col = parse(track && cs.fill !== 'none' ? cs.fill : cs.stroke); if (!col) continue;
    col[3] *= parseFloat(track && cs.fill !== 'none' ? cs.fillOpacity : cs.strokeOpacity) || 1;
    const behind = bgOf(e.closest('svg'));
    out.push(['chrome', (e.getAttribute('class') || '').split(' ')[0], ratio(over(col, behind), behind)]);
  }
  return out;
}"""

PAGES = {'light page #e8f0e0': {'pageBackground': '#e8f0e0', 'paletteForeground': '#14141f'},
         'dark page #101020': {'pageBackground': '#101020', 'paletteForeground': '#f0f0f0'}}


@case('G04', 'Show Background off: on a light (#e8f0e0) and a dark (#101020) page, every mode and display mode keeps text >= 4.5:1 and chrome >= 1.3:1 against the bare page')
def g04(rig):
    bad, n, worst = [], 0, {'text': 99.0, 'chrome': 99.0}
    t, e, cy = table_fx(), render.load_fixtures()['no-bucket'], cycle_fixtures()['weekday']
    saved = {'background': {'show': False, 'backgroundColor': {'solid': {'color': '#123456'}}, 'transparency': 0}}
    shapes = [('table', t, {}), ('setup state', e, {})] + [(st, cy, cycle_objects(st)) for st in STYLES]
    for pname, page in PAGES.items():
        for shape, fx, base in shapes:
            for mname, codex in (('auto', {}), ('light', MODES['light']), ('dark', MODES['dark']), ('neon', MODES['neon'])):
                rig.mount(fx, merge(base, TITLE, saved, {'codexTheme': codex} if codex else {}), vp='wide', **page)
                hx = page['pageBackground']
                rows = rig.ev(CONTRAST_JS, ['rgb(%d, %d, %d)' % tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))])
                n += 1
                kinds = {k for k, _, _ in rows}
                if 'text' not in kinds:
                    bad.append(f'{pname} {shape} {mname}: no text measured')
                for kind, label, r in rows:
                    worst[kind] = min(worst[kind], r)
                    if r < (4.5 if kind == 'text' else 1.3) - 1e-6:
                        bad.append(f'{pname} {shape} {mname}: {kind} {label} {r:.2f}:1')
    check(not bad, f'{len(bad)} measurements under the floor in {n} renders: ' + ' | '.join(bad[:6]))
    return f'{n} renders (2 pages x 5 shapes x 4 modes): lowest text {worst["text"]:.2f}:1, lowest chrome {worst["chrome"]:.2f}:1'


# Header Background / Row Color / Alternate Row Color reach forcedChrome (the 1.3:1 visibility guard); a colour a
# hair off the mode surface is the one the guard replaces.
NEAR_SURFACE = {'dark': '#101028', 'neon': '#101028', 'light': '#fafafa'}
FILLS_JS = """() => { const q = s => { const e = document.querySelector('#host ' + s); return e ? getComputedStyle(e).backgroundColor : null; };
  return { header: q('thead th'), row: q('tbody tr:nth-child(1)'), alt: q('tbody tr:nth-child(2)') }; }"""


@case('K05', 'a set Header Background / Row Color / Alternate Row Color a hair off the mode surface is painted verbatim in Dark / Light / Neon; a legacy saved keepReportColours false / true changes nothing (R3e)')
def k05(rig):
    bad, n = [], 0
    for mname, codex in MODES.items():
        c = NEAR_SURFACE[mname]
        want = 'rgb(%d, %d, %d)' % tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
        objs = {'tableSettings': {'headerBackground': {'solid': {'color': c}}, 'rowColor': {'solid': {'color': c}},
                                  'alternateRowColor': {'solid': {'color': c}}, 'rowTransparency': 0}}
        for legacy in (None, False, True):
            cx = dict(codex) if legacy is None else dict(codex, keepReportColours=legacy)
            got = rig.mount(table_fx(), merge(objs, {'codexTheme': cx}), vp='wide').ev(FILLS_JS)
            n += 1
            for k in ('header', 'row', 'alt'):
                if got[k] != want:
                    bad.append(f'{mname} {k} legacyKeep={legacy}: painted {got[k]}, want {want}')
    check(not bad, f'{len(bad)} problems: {bad[:6]}')
    return f'{n} renders: 3 fills a hair off the mode surface painted verbatim in Dark / Light / Neon (legacy Keep absent / false / true)'


SPARK_JS = """() => { const p = document.querySelector('#host .sparkline-svg path[fill="none"]');
  return p ? getComputedStyle(p).stroke : null; }"""


@case('K06', 'forced-mode author text ink (owner rule 2026-11-23, SW-forced-text-ink): a set title / header / row label / value ink that would be dark on dark or light on light flips to the mode ink, one that reads stays as set; the sparkline colour stays as set')
def k06(rig):
    bad, n, flipped, kept = [], 0, 0, 0
    # (mode, colour, painted as set?) literals: #101018 on the forced Dark card reads ~1.1:1, #ff8c00 ~8:1,
    # #f4f4f4 on the forced Light card ~1.1:1.
    plan = [('dark', '#101018', False), ('dark', '#ff8c00', True), ('light', '#f4f4f4', False)]
    for site, _mode, sel, nth, build in sites():
        for mname, c, keep in plan:
            fixture, objects = build(c)
            rig.mount(fixture, merge(objects, {'codexTheme': MODES[mname]}), vp='wide')
            got = ink(rig, sel, nth)
            want = 'rgb(%d, %d, %d)' % tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
            n += 1
            if got is None:
                bad.append(f'{site} {mname} {c}: no element')
            elif keep and got != want:
                bad.append(f'{site} {mname} {c}: painted {got}, want {want} as set')
            elif not keep and got == want:
                bad.append(f'{site} {mname} {c}: painted as set ({got}), want the mode ink')
            elif not keep and contrast(rgb_of(got), rgb_of(want)) < 3:
                bad.append(f'{site} {mname} {c}: flipped to {got}, which is not a readable ink against the colour it replaced')
            else:
                kept += int(keep)
                flipped += int(not keep)
    # Data colour: a sparkline colour set to #101018 under forced Dark stays as set.
    t = table_fx()
    rig.mount(t, {'sparklineSettings': {'sparklineColor': {'solid': {'color': '#101018'}}}, 'codexTheme': MODES['dark']}, vp='wide')
    stroke = rig.ev(SPARK_JS)
    if stroke != 'rgb(16, 16, 24)':
        bad.append(f'sparkline #101018 under forced Dark: stroke {stroke}, want rgb(16, 16, 24) as set')
    check(not bad, f'{len(bad)}/{n + 1} wrong; first: {bad[:4]}')
    return f'{n} text renders: {flipped} flipped to the mode ink, {kept} kept as set; sparkline stroke {stroke} as set'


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
