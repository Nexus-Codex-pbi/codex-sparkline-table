#!/usr/bin/env python3
"""The 54 named Cycle plot cases (#1139): B01-B20 base (scope doc section 3), L21-L24 licensing in Cycle mode
(section 8), S25-S34 all-style delivery (section 9) and the fix-round-1 cases (Codex review 2026-11-15):
RA1-RA9 numerics and model, RB1-RB7 layout, RC1-RC2 interaction and accessibility, RD2-RD3 the oracle itself
(D1 is tests/cycle_mutations.sh's own harness-error handling).

Pure cases call the real src/cycle.ts through tests/cycle_pure.cjs. Rendered cases mount the real bundle
(node tests/build.cjs) in the synthetic host (tests/host.js) and drive real DOM events. Expected numbers come
from tests/cycle_reference.py (exact fractions, its own ordering) or from hard-coded literals for the headline
fixtures; never from the production module.

  ST_OUT=/tmp/st-cycle-harness node tests/build.cjs && python3 tests/cycle_tests.py [--only B08,S29] [--json OUT]
Exit 0 only when every selected case passes.
"""
import argparse
import json
import math
import re
import subprocess
import sys
import time
from datetime import date
from fractions import Fraction
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
import cycle_reference as ref  # noqa: E402
from cycle_fixtures import MONTHS, WEEKDAYS, columns, cycle_objects, fixtures, headline_scope_fixture, weekday_rows  # noqa: E402
from overlap_check import JS as OVERLAP_JS  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
STR = render.strings()
STYLES = ('weekdayPanels', 'tableRows', 'shareOfMonthBars')
# the base commit of feat/cycle-plot, by sha: a moved or missing local `main` branch cannot change what the
# archive-only checks compare against
BASE_SHA = '65abcf8e34b4f9309a9c1d401f4027fbb2317b70'
MINUS = '\u2212'
DASH = '—'
CASES = []


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


class Fail(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise Fail(msg)


def s(key, *args):
    """The shipped en-US string for key with {n} filled."""
    text = STR[key]
    return re.sub(r'\{(\d+)\}', lambda m: str(args[int(m.group(1))]), text)


def near(a, b, rel=1e-12, scale=0.0):
    """Relative agreement. No absolute floor: a 1e-14 quantity replaced by 0 is a difference. `scale` widens
    the tolerance only for a quantity computed by cancellation (latest minus mean), to rel x its operands."""
    if a is None or b is None:
        return a is None and b is None
    a, b = float(a), float(b)
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    return abs(a - b) <= rel * max(abs(a), abs(b), float(scale))


def month_label(iso):
    return date.fromisoformat(iso).strftime('%b %Y')


# ─── fixtures ───────────────────────────────────────────────────────

def fx(rows, value_format='#,0', value_role='sparklineValue', extra=(), segment=False, objects=None, **more):
    f = {'columns': columns(value_format=value_format, value_role=value_role, extra=extra), 'rows': rows}
    if segment:
        f['segment'] = True
    if objects:
        f['objects'] = objects
    f.update(more)
    return f


def grid_rows(days, months, value):
    return [{'day': d, 'month': '@@date:' + m, 'v': value(w, k)} for k, m in enumerate(months) for w, d in enumerate(days)]


def linear_rows():
    """Integer panel means: v = base + 10*m over 10 months -> mean base + 45."""
    base = [800, 910, 940, 960, 1010, 620, 540]
    return grid_rows(WEEKDAYS, MONTHS, lambda w, m: base[w] + 10 * m)


def triples(fixture):
    cats = [c for c in fixture['columns'] if c['place'] == 'category']
    vals = [c for c in fixture['columns'] if c['place'] == 'value']
    rk = next(c['key'] for c in cats if 'rowCategory' in c['roles'])
    bk = next(c['key'] for c in cats if 'sparklineCategory' in c['roles'])
    explicit = [c['key'] for c in vals if 'sparklineValue' in c['roles']]
    vk = explicit[0] if explicit else [c['key'] for c in vals if 'measures' in c['roles']][-1]
    return [(r.get(rk), r.get(bk), r.get(vk)) for r in fixture['rows']]


def value_format(fixture):
    vals = [c for c in fixture['columns'] if c['place'] == 'value']
    explicit = [c for c in vals if 'sparklineValue' in c['roles']]
    col = explicit[0] if explicit else [c for c in vals if 'measures' in c['roles']][-1]
    return col.get('format', '#,0') or ''


def ref_model(fixture, aggregation='sum', order='model'):
    # a percentage measure: the test's own reading of the format string (a % outside quotes)
    percent = '%' in re.sub(r'"[^"]*"|\\.', '', value_format(fixture))
    return ref.model(triples(fixture), aggregation, order, bool(fixture.get('segment')), percent)


# ─── pure side ──────────────────────────────────────────────────────

def pure(calls, tz=None):
    env = dict(__import__('os').environ, TZ=tz) if tz else None
    out = subprocess.run(['node', str(HERE / 'cycle_pure.cjs')], input=json.dumps(calls), capture_output=True, text=True, env=env)
    if out.returncode != 0:
        raise Fail(f'cycle_pure.cjs exit {out.returncode}: {out.stderr[-400:]}')
    results = json.loads(out.stdout)
    for c, r in zip(calls, results):
        if not r['ok']:
            raise Fail(f"{c['fn']} threw {r['error'][:300]}")
    return [r['value'] for r in results]


def cycle_input(fixture):
    def col(c):
        data = [r.get(c['key']) for r in fixture['rows']]
        return {'roles': {r: True for r in c['roles']}, 'values': data, 'displayName': c.get('name', c['key']), 'format': c.get('format', '#,0'),
                'isDate': c.get('type') == 'date'}
    return {'categories': [col(c) for c in fixture['columns'] if c['place'] == 'category'],
            'values': [col(c) for c in fixture['columns'] if c['place'] == 'value'],
            'segment': bool(fixture.get('segment'))}


def settings(**over):
    out = {'mode': 'cycle', 'style': 'weekdayPanels', 'panelOrder': 'model', 'bucketAggregation': 'sum', 'showMean': True}
    out.update(over)
    return out


def build(fixture, **over):
    return pure([{'fn': 'buildCycleModel', 'args': [cycle_input(fixture), settings(**over)]}])[0]


def num(v):
    if isinstance(v, str) and v.startswith('@@'):
        return float(v[2:])
    return v


def nonfinite_numbers(node, path='model'):
    """Every number in a production reply must be finite: cycle_pure.cjs encodes NaN / Infinity as '@@' text."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            out += nonfinite_numbers(v, f'{path}.{k}')
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += nonfinite_numbers(v, f'{path}[{i}]')
    elif isinstance(node, str) and node in ('@@NaN', '@@Infinity', '@@-Infinity'):
        out.append(f'{path}={node}')
    elif isinstance(node, float) and not math.isfinite(node):
        out.append(f'{path}={node}')
    return out


def compare(prod, want, where='model'):
    """Production model vs the reference, field by field. Panels match by their raw row lists; every list is
    checked for cardinality before it is zipped; every production number must be finite."""
    bad = []
    if want['diag']:
        if prod['ok'] or prod.get('diagnostic') != want['diag'] or ('count' in want and prod.get('count') != want['count']):
            bad.append(f"{where}: production {prod.get('diagnostic') if not prod['ok'] else 'ok'} {prod.get('count')} vs reference {want['diag']} {want.get('count')}")
        return bad
    if not prod['ok']:
        return [f"{where}: production diagnostic {prod['diagnostic']} vs reference ok"]
    m = prod['model']
    bad += [f'{where}: non-finite {x}' for x in nonfinite_numbers(m)[:5]]
    if [p['rows'] for p in m['panels']] != [p['rows'] for p in want['panels']]:
        return [f"{where}: panel order/membership {[p['label'] for p in m['panels']]} vs {[p['label'] for p in want['panels']]}"]
    if len(m['buckets']) != len(want['buckets']):
        bad.append(f"{where}: {len(m['buckets'])} buckets vs {len(want['buckets'])}")
    if [b['label'] for b in m['buckets']] != want['buckets']:
        bad.append(f"{where}: bucket order {[b['label'] for b in m['buckets']][:6]} vs {want['buckets'][:6]}")
    nb = len(want['buckets'])
    for p, w in zip(m['panels'], want['panels']):
        if len(p['cells']) != nb or len(w['cells']) != nb:
            bad.append(f"{where} {w['label']}: {len(p['cells'])} cells vs {nb} buckets")
            continue
        for j, (c, wc) in enumerate(zip(p['cells'], w['cells'])):
            if not near(num(c['value']), wc['value']) or c['count'] != wc['count'] or c['sources'] != wc['sources']:
                bad.append(f"{where} {w['label']}[{j}]: {c} vs {wc}")
        ops = max([abs(float(x)) for x in (w['latest'], w['mean']) if x is not None] or [0.0])
        for f_p, f_w, sc in (('mean', 'mean', 0.0), ('latest', 'latest', 0.0), ('latestMinusMean', 'diff', ops)):
            if not near(num(p[f_p]), w[f_w], scale=sc):
                bad.append(f"{where} {w['label']}.{f_p}: {p[f_p]} vs {w[f_w]}")
        if p['observed'] != w['observed'] or p['blank'] != w['blank']:
            bad.append(f"{where} {w['label']} observed/blank {p['observed']}/{p['blank']} vs {w['observed']}/{w['blank']}")
    # exact arithmetic: a span of 2 x MAX_VALUE is not a float
    span = Fraction(want['extent'][1] - want['extent'][0])
    for k in (0, 1):
        if not near(num(m['extent'][k]), want['extent'][k]):
            bad.append(f"{where} extent {m['extent']} vs {[float(x) for x in want['extent']]}")
        d = num(m['domain'][k])
        if not isinstance(d, (int, float)) or not math.isfinite(d) or abs(Fraction(d) - want['domain'][k]) > Fraction(1, 10**9) * max(span, abs(Fraction(want['domain'][k]))):
            bad.append(f"{where} domain {m['domain']} vs {[float(x) for x in want['domain']]}")
    for f_p, f_w in (('excluded', 'excluded'), ('observedPoints', 'points'), ('completeness', 'completeness'), ('chronological', 'chronological')):
        if m[f_p] != want[f_w]:
            bad.append(f"{where} {f_p} {m[f_p]} vs {want[f_w]}")
    sh, ws = m['shares'], want['shares']
    # orders and origins: the quantity domain is ordered; the share scale starts at exactly 0 and rises
    if not (len(m['domain']) == 2 and num(m['domain'][0]) <= num(m['domain'][1])):
        bad.append(f"{where} domain out of order {m['domain']}")
    if not (len(sh['domain']) == 2 and num(sh['domain'][0]) == 0 and num(sh['domain'][1]) > 0):
        bad.append(f"{where} share domain {sh['domain']}: origin must be 0 and the top above it")
    npd = len(want['periods'])
    if m.get('partitioned') != want['partitioned'] or m.get('orderSource') != want['orderSource']:
        bad.append(f"{where} partitioned/orderSource {m.get('partitioned')}/{m.get('orderSource')} vs {want['partitioned']}/{want['orderSource']}")
    if [p['buckets'] for p in m.get('periods', [])] != want['periods']:
        bad.append(f"{where} share periods {[p['buckets'] for p in m.get('periods', [])][:4]} vs {want['periods'][:4]}")
    for name, n_want in (('totals', npd), ('periodReason', npd), ('shares', len(want['panels'])), ('meanShare', len(want['panels']))):
        if len(sh[name]) != n_want:
            bad.append(f"{where} shares.{name}: {len(sh[name])} entries vs {n_want}")
    if any(len(row) != npd for row in sh['shares']):
        bad.append(f"{where} shares rows of {[len(r) for r in sh['shares']][:4]} vs {npd}")
    if m.get('rawNegative') != want['rawNegative'] or m.get('rawNonFinite') != want['rawNonFinite']:
        bad.append(f"{where} raw negative/non-finite {m.get('rawNegative')}/{m.get('rawNonFinite')} vs {want['rawNegative']}/{want['rawNonFinite']}")
    if sh['state'] != ws['state'] or sh['periodReason'] != ws['reason'] or sh['validPeriods'] != ws['valid']:
        bad.append(f"{where} shares state/reasons {sh['state']} {sh['periodReason']} vs {ws['state']} {ws['reason']}")
    else:
        for j, (t, wt) in enumerate(zip(sh['totals'], ws['totals'])):
            if not near(num(t), wt):
                bad.append(f"{where} total[{j}] {t} vs {wt}")
        for i, (row, wrow) in enumerate(zip(sh['shares'], ws['shares'])):
            for j, (x, wx) in enumerate(zip(row, wrow)):
                if not near(x, wx):
                    bad.append(f"{where} share[{i}][{j}] {x} vs {wx}")
        for i, (x, wx) in enumerate(zip(sh['meanShare'], ws['meanShare'])):
            if not near(x, wx):
                bad.append(f"{where} meanShare[{i}] {x} vs {wx}")
        if not near(sh['domain'][1], ws['hi']):
            bad.append(f"{where} share domain {sh['domain']} vs hi {float(ws['hi'])}")
    return bad


def agree(fixture, where, **over):
    prod = build(fixture, **over)
    want = ref_model(fixture, over.get('bucketAggregation', 'sum'), over.get('panelOrder', 'model'))
    bad = compare(prod, want, where)
    check(not bad, f'{len(bad)} differences from the reference, e.g. {bad[:3]}')
    return prod, want


# ─── rendered side ──────────────────────────────────────────────────

PROBE = """() => {
  const inst = ST.instances.host, r = inst.receipts;
  const root = document.querySelector('.st-cycle-root');
  const body = document.querySelector('.st-cycle-body');
  const marks = root ? Array.from(root.querySelectorAll('[role=button]')) : [];
  const empty = document.querySelector('.empty-state');
  return {
    cycle: !!root, roots: document.querySelectorAll('.st-cycle-root').length,
    style: body ? (body.className.match(/st-cycle-(weekdayPanels|tableRows|shareOfMonthBars)/) || [])[1] : null,
    empty: empty ? empty.textContent : null,
    notice: (document.querySelector('.st-cycle-notice') || {}).textContent || null,
    legend: Array.from(document.querySelectorAll('.st-cycle-legend')).map(e => e.textContent),
    marks: marks.map(e => ({ kind: e.classList.contains('st-cycle-point') ? 'point' : 'panel', label: e.getAttribute('aria-label'),
      pressed: e.getAttribute('aria-pressed'), tab: e.getAttribute('tabindex'), cy: e.getAttribute('cy'), tag: e.tagName })),
    tables: document.querySelectorAll('table').length,
    started: r.started, finished: r.finished, failed: r.failed, persist: r.persistCalls, licenceNotices: r.licenceNotices,
    // the licence gate hides the render target: nothing of the visual has a box
    targetHidden: (() => { const c = document.querySelector('.sparkline-table-container'); return !c || c.getClientRects().length === 0; })(),
  };
}"""

ACT = """([i, type, mods]) => {
  const r = ST.instances.host.receipts;
  const b = { s: r.selectCalls.length, c: r.contextMenus.length, t: r.tooltipShows.length, clear: r.clearCalls };
  const e = i === 'bg' ? document.querySelector('.sparkline-table-container') : document.querySelectorAll('.st-cycle-root [role=button]')[i];
  const rect = e.getBoundingClientRect();
  const init = { bubbles: true, cancelable: true, clientX: rect.x + Math.min(3, rect.width / 2), clientY: rect.y + Math.min(3, rect.height / 2),
    ctrlKey: !!mods.ctrl, metaKey: !!mods.meta, shiftKey: !!mods.shift };
  if (type === 'key') { (document.activeElement || e).dispatchEvent(new KeyboardEvent('keydown', Object.assign({ key: mods.key }, init))); }
  else if (type === 'focus') { e.focus(); }
  else e.dispatchEvent(new MouseEvent(type, init));
  const a = document.activeElement;
  return { select: r.selectCalls.slice(b.s), menu: r.contextMenus.slice(b.c), tip: r.tooltipShows.slice(b.t), cleared: r.clearCalls - b.clear,
    active: a ? a.getAttribute('aria-label') : null };
}"""

PANEL_POINTS = """() => Array.from(document.querySelectorAll('.st-cycle-panel, .st-cycle-row')).map(p => ({
  label: (p.querySelector('.st-cycle-panel-select') || p).getAttribute('aria-label'), group: p.getAttribute('aria-label'), role: p.getAttribute('role'), h: (p.querySelector('svg') || {getAttribute: () => null}).getAttribute('height'),
  points: Array.from(p.querySelectorAll('.st-cycle-point')).map(c => [c.getAttribute('aria-label'), parseFloat(c.getAttribute('cy'))]),
  lines: Array.from(p.querySelectorAll('.st-cycle-line')).map(l => l.getAttribute('stroke')),
  figure: (p.querySelector('.st-cycle-panel-figure') || {}).textContent || null,
  cells: Array.from(p.querySelectorAll('.st-cycle-row-value')).map(c => c.textContent),
  rowLabel: (p.querySelector('.st-cycle-row-label, .st-cycle-panel-label') || {}).textContent || null,
}))"""

COLOURS_JS = """() => { const out = new Set(); for (const e of document.querySelectorAll('.st-cycle-root svg *')) {
  for (const a of ['stroke', 'fill']) { const v = e.getAttribute(a); if (v) out.add(v.toLowerCase()); } } return Array.from(out); }"""


class Rig:
    def __init__(self, browser, bundle):
        self.browser, self.bundle = browser, bundle
        self.ctx = None

    def mount(self, fixture, objects=None, theme='light', vp='narrow', before=None, tz='UTC', **extra):
        self.close()
        config = render.config_for(fixture, theme, vp, objects or {}, extra)
        self.ctx, self.page, self.errors = render.make_page(self.browser, config['width'], config['height'], self.bundle, tz)
        if before:
            self.page.evaluate(before)
        self.page.evaluate('c => ST.mountVisual(c)', config)
        self.page.evaluate('ST.settle()')
        return self.probe()

    def update(self, settle=True, **change):
        self.page.evaluate('c => ST.updateVisual("host", c)', change)
        if settle:
            self.page.evaluate('ST.settle()')
        return self.probe()

    def probe(self):
        p = self.page.evaluate(PROBE)
        p['pageErrors'] = list(self.errors)
        return p

    def act(self, i, type='click', **mods):
        return self.page.evaluate(ACT, [i, type, mods])

    def panels(self):
        return self.page.evaluate(PANEL_POINTS)

    def model(self):
        return self.page.evaluate('ST.instances.host.visual.getFormattingModel()')

    def serialize(self, legacy=False):
        if legacy:
            return self.page.evaluate('t => stLegacyView(t)', render.dom_transforms())['dom']
        return self.page.evaluate('stSerialize()')

    def close(self):
        if self.ctx:
            self.ctx.close()
            self.ctx = None


def healthy(p, drawn=True):
    check(not p['pageErrors'], f"page errors {p['pageErrors']}")
    check(not p['failed'], f"renderingFailed {p['failed']}")
    check(p['started'] > 0 and p['finished'] == p['started'], f"rendering events started {p['started']} finished {p['finished']}")
    if drawn:
        check(p['cycle'] and p['roots'] == 1, f"expected one Cycle root, got {p['roots']} (empty: {p['empty']!r})")


def obj(style='weekdayPanels', **extra):
    return cycle_objects(style, **extra)


def panel_marks(p):
    return [(i, m) for i, m in enumerate(p['marks']) if m['kind'] == 'panel']


def point_marks(p):
    return [(i, m) for i, m in enumerate(p['marks']) if m['kind'] == 'point']


def keys_of(rows, col='day'):
    return sorted(f't.{col}#{i}' for i in rows)


def point_keys(rows):
    return sorted(f't.day#{i}&t.month#{i}' for i in rows)


def baseline_same(rig, fixture_name, theme, vp, overlay):
    fixture = render.load_fixtures()[fixture_name]
    name = f'{fixture_name}__{theme}__{vp}'
    out = render.OUT_ROOT / 'cycle-tests'
    # Desktop fix round 2: compared through the registered-delta legacy view (tests/registered_deltas.json); only
    # the groups scoped to every Table render may fire here (a listed group firing would be unregistered)
    r = render.render_case(rig.browser, rig.bundle, name, fixture, theme, vp, overlay, out, png=False, dom_out=True,
                           legacy=render.dom_transforms())
    base = (HERE / 'baselines' / 'dom' / f'{name}.txt').read_text()
    now = (out / 'dom' / f'{name}.txt').read_text()
    # sweep 2: a difference the registry explains (dom-props masks, the case's dom-lines groups) is not a failure;
    # the groups that explained it are recorded on the result so the case summary names them
    from legacy_compare import registry_explains
    explained = registry_explains(name, base, now)
    if explained:
        r['registered'] = explained
    return explained is not None and not unregistered_fired(r.get('fired') or {}, name), r


def unregistered_fired(fired, case_name):
    reg = json.loads((HERE / 'registered_deltas.json').read_text())
    return [g['name'] for g in reg['groups'] if g.get('kind') == 'dom' and fired.get(g['transform'])
            and g['scope'] == 'listed' and case_name not in g['cases']]


def style_sets(dom, semi=False):
    """The serialized DOM with each style attribute's declarations sorted (order-insensitive compare); semi=True
    keeps the browser's "a; b;" form so the registered patterns (registered_deltas.json) still match it"""
    end = ';"' if semi else '"'
    return re.sub(r'style="([^"]*)"', lambda m: 'style="' + '; '.join(sorted(d.strip() for d in m.group(1).split(';') if d.strip())) + end, dom)


def card(model, uid='cycleSettings-card'):
    for c in model.get('cards', []):
        if c.get('uid') == uid:
            return c
    return None


def slices_of(c):
    out = []
    for g in c.get('groups', []):
        for sl in g.get('slices', []):
            out.append(sl)
    return out


def slice_value(sl):
    v = sl.get('control', {}).get('properties', {}).get('value')
    return v.get('value') if isinstance(v, dict) else v


# ─── B: base cases (scope section 3) ────────────────────────────────

@case('B01', 'old report without cycleSettings renders Table identical to the legacy baseline')
def b01(rig):
    done = []
    for name, theme, vp in (('single', 'light', 'narrow'), ('dup-buckets', 'dark', 'wide'), ('widths-sort', 'hc', 'wide'), ('cycle-shape', 'light', 'wide')):
        same, r = baseline_same(rig, name, theme, vp, {})
        check(not r.get('exception') and not r['pageErrors'], f'{name}: {r.get("exception")} {r["pageErrors"]}')
        check(same, f'{name}__{theme}__{vp}: DOM differs from the legacy baseline')
        done.append(name if not r.get('registered') else f"{name} (registered: {'+'.join(r['registered'])})")
    return f'{len(done)} legacy views identical or explained by registered groups only: {done}'


@case('B02', 'mode table / bogus keep the Table; Cycle -> Table switch leaves no Cycle node or listener')
def b02(rig):
    for overlay in ({'cycleSettings': {'mode': 'table'}}, {'cycleSettings': {'mode': 'bogus', 'style': 'nonsense'}}):
        same, r = baseline_same(rig, 'single', 'light', 'narrow', overlay)
        check(same, f'{overlay}: DOM differs from the legacy baseline')
    fixture = render.load_fixtures()['single']
    p = rig.mount(fixture, obj('tableRows'))
    healthy(p)
    p = rig.update(objects=render.deep_merge(fixture.get('objects', {}), {'cycleSettings': {'mode': 'table'}}))
    healthy(p, drawn=False)
    check(p['roots'] == 0 and p['tables'] >= 1, f"after switch: {p['roots']} Cycle roots, {p['tables']} tables")
    now = rig.serialize(legacy=True)
    base = (HERE / 'baselines' / 'dom' / 'single__light__narrow.txt').read_text()
    # inline declarations Cycle set first keep their slot when the Table sets them again: same set, other
    # order (a known limit). Everything else, every declaration value included, must match byte for byte.
    # sweep 2: compared under the registry as B01 is (registry_explains), then declaration order only
    from legacy_compare import registry_explains
    check(registry_explains('single__light__narrow', base, now) is not None or
          registry_explains('single__light__narrow', style_sets(base, semi=True), style_sets(now, semi=True)) is not None,
          'Cycle -> Table switch: DOM differs from the legacy baseline (stale Cycle state)')
    order_only = now != base
    res = rig.act('bg')
    check(not res['select'], f'a stale Cycle listener fired a select after the switch: {res}')
    return f'table/bogus identical; Cycle->Table DOM equals the baseline (declaration order differs: {order_only}), no stale Cycle listener'


B03_TITLE = 'capabilities/card parity: +2 objects (contentPadding, cycleSettings); Table mode shows only the Mode slice, Cycle mode five; reset covers them'


@case('B03', B03_TITLE)
def b03(rig):
    out = subprocess.run(['node', str(HERE / 'schema_check.cjs')], capture_output=True, text=True, cwd=REPO)
    check(out.returncode == 0, f'schema_check exit {out.returncode}: {out.stdout[-300:]}')
    # the title states what the case measures (2026-11-16: it said "+1 object" while schema_check accepted two)
    added = re.search(r'added \[([^\]]*)\]', out.stdout).group(1).split(',')
    claim = f'+{len(added)} objects ({", ".join(sorted(added))})'
    check(claim in B03_TITLE, f'title {B03_TITLE!r} does not state the measured {claim!r}')
    caps = json.loads((REPO / 'capabilities.json').read_text())
    props = caps['objects']['cycleSettings']['properties']
    check(sorted(props) == ['bucketAggregation', 'mode', 'panelOrder', 'showMean', 'style'], f'cycleSettings properties {sorted(props)}')
    fixture = fixtures()['weekday']
    rig.mount(fixture, {})
    c = card(rig.model())
    check(c is not None, 'no cycleSettings-card in the formatting model')
    names = [sl.get('uid', '') for sl in slices_of(c)]
    check(len(names) == 1, f'Table mode shows {len(names)} Cycle slices: {names}')
    shown = slices_of(c)[0]['control']['properties']['descriptor']['propertyName']
    check(shown == 'mode' and 'Table mode shows only the Mode slice' in B03_TITLE,
          f'title {B03_TITLE!r} vs the one Table-mode slice {shown!r}')
    rig.mount(fixture, obj())
    c = card(rig.model())
    names = [sl.get('uid', '') for sl in slices_of(c)]
    check(len(names) == 5, f'Cycle mode shows {len(names)} slices: {names}')
    revert = json.dumps(c.get('revertToDefaultDescriptors', []))
    for prop in props:
        check(f'"{prop}"' in revert, f'reset does not cover {prop}: {revert[:300]}')
    return f'{out.stdout.strip().splitlines()[2]}; slices 1 -> 5; reset covers {len(props)}'


@case('B04', 'Category + Bucket + Sparkline Value, no Measure/Text Column: Cycle draws all styles; Table keeps its guard')
def b04(rig):
    fixture = render.load_fixtures()['cycle-shape']
    for style in STYLES:
        p = rig.mount(fixture, obj(style))
        healthy(p)
        check(p['style'] == style and p['empty'] is None and len(p['marks']) > 0, f"{style}: style {p['style']} empty {p['empty']!r} marks {len(p['marks'])}")
    p = rig.mount(fixture, {})
    healthy(p, drawn=False)
    check(p['empty'] == STR['Visual_Empty_NeedMeasure'], f"Table empty state {p['empty']!r}")
    return f"3 styles draw; Table shows {p['empty']!r}"


@case('B05', 'missing / multiple singular roles and field removal give the stated diagnostics')
def b05(rig):
    day = {'key': 'day', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Weekday'}
    day2 = dict(day, key='day2', name='Weekday 2')
    month = {'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'date', 'name': 'Month'}
    month2 = dict(month, key='month2', name='Month 2')
    v = {'key': 'v', 'roles': ['sparklineValue'], 'place': 'value', 'type': 'numeric', 'name': 'Sessions'}
    v2 = dict(v, key='v2', name='Sessions 2')
    rows = [{'day': 'Mon', 'day2': 'Tue', 'month': '@@date:2026-01-01', 'month2': '@@date:2026-02-01', 'v': 1, 'v2': 2}]
    variants = [
        ([month, v], 'missingRow', None, s('Cycle_Diag_MissingRow')),
        ([day, day2, month, v], 'multipleRow', 2, s('Cycle_Diag_MultipleRow', 2)),
        ([day, v], 'missingBucket', None, s('Cycle_Diag_MissingBucket')),
        ([day, month, month2, v], 'multipleBucket', 2, s('Cycle_Diag_MultipleBucket', 2)),
        ([day, month], 'missingValue', None, s('Cycle_Diag_MissingValue')),
        ([day, month, v, v2], 'multipleValue', 2, s('Cycle_Diag_MultipleValue', 2)),
    ]
    for cols, diag, count, text in variants:
        want = ref.validate_roles(cols)
        check(want[0] == 'diag' and want[1] == diag, f'reference says {want} for {diag}')
        r = pure([{'fn': 'validateRoles', 'args': [cycle_input({'columns': cols, 'rows': rows})]}])[0]
        check(not r['ok'] and r['diagnostic'] == diag and r.get('count') == count, f'{diag}: production {r}')
        p = rig.mount({'columns': cols, 'rows': rows}, obj())
        healthy(p, drawn=False)
        check(p['empty'] == text, f'{diag}: shown {p["empty"]!r}, want {text!r}')
    p = rig.mount({'columns': [day, month, v], 'rows': rows}, obj())
    healthy(p)
    p = rig.update(fixture={'columns': [day, month], 'rows': rows})
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Diag_MissingValue'), f'after removing the value field: {p["empty"]!r}')
    return '6 role diagnostics agree with the reference and the shipped strings; removal -> missingValue'


@case('B06', 'typed keys: 1 vs "1" vs null vs "" stay apart; equal dates are one bucket')
def b06(rig):
    rows = []
    for k, m in enumerate(MONTHS[:3]):
        for w, d in enumerate([1, '1', None, '']):
            rows.append({'day': d, 'month': '@@date:' + m, 'v': 10 * (w + 1) + k})
    fixture = fx(rows)
    prod, want = agree(fixture, 'typed')
    check(len(want['panels']) == 4 and len(prod['model']['panels']) == 4, f"{len(prod['model']['panels'])} panels, want 4")
    check(len(prod['model']['buckets']) == 3, f"{len(prod['model']['buckets'])} buckets from 3 distinct dates (each row a new Date)")
    keys = [x['key'] for x in pure([{'fn': 'typedKey', 'args': [v]} for v in [1, '1', None, '@@undef', '', '@@date:2026-01-01', '@@date:2026-01-01']])]
    check(len(set(keys[:3] + keys[4:5])) == 4 and keys[2] == keys[3] and keys[5] == keys[6], f'typed keys {keys}')
    p = rig.mount(fixture, obj())
    healthy(p)
    labels = [m['label'].split(':')[0] for _, m in panel_marks(p)]
    check(labels == ['1', '1', s('Cycle_BlankLabel'), s('Cycle_EmptyLabel')], f'panel labels {labels}')
    return f'4 panels {labels}; null == undefined; same-date Dates one bucket'


@case('B07', 'date buckets chronological, text buckets as delivered; panel order model/asc/desc in UTF-16 order, blank last')
def b07(rig):
    shuffled = [MONTHS[i] for i in (4, 0, 9, 2, 7, 1, 3, 8, 5, 6)]
    fixture = fx(grid_rows(WEEKDAYS[:3], shuffled, lambda w, m: 100 + 10 * w + m))
    prod, _ = agree(fixture, 'chrono')
    check([b['label'] for b in prod['model']['buckets']] == MONTHS, 'date buckets not chronological')
    text = {'columns': columns() [:1] + [{'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Quarter'}] + columns()[2:],
            'rows': [{'day': 'Mon', 'month': q, 'v': i + 1} for i, q in enumerate(['Q3', 'Q1', 'Q4', 'Q2'])]}
    prod, _ = agree(text, 'text-buckets')
    check([b['label'] for b in prod['model']['buckets']] == ['Q3', 'Q1', 'Q4', 'Q2'], 'text buckets were reordered')
    # code-point order puts U+FF5E before U+1F600; UTF-16 code units put the surrogate pair (0xD83D) first
    names = ['b', 'B', None, 'a', '～', '\U0001F600', 'é', '10', '9']
    tricky = fx(grid_rows(names, MONTHS[:2], lambda w, m: 50 + w + m))
    seen = {}
    for order in ('model', 'ascending', 'descending'):
        prod, want = agree(tricky, order, panelOrder=order)
        seen[order] = [p['label'] for p in want['panels']]
        if order != 'model':   # model order keeps first occurrence, blank included
            check(want['panels'][-1]['blank'], f'{order}: blank not last')
    check(seen['model'] == ['b', 'B', '', 'a', '～', '\U0001F600', 'é', '10', '9'], f"model order {seen['model']}")
    check(seen['ascending'].index('\U0001F600') < seen['ascending'].index('～'), f"reference is not UTF-16 ordered: {seen['ascending']}")
    p = rig.mount(tricky, obj(panelOrder='ascending'))
    healthy(p)
    shown = [m['label'].split(':')[0] for _, m in panel_marks(p)]
    want_labels = [x if x else s('Cycle_BlankLabel') for x in seen['ascending']]
    check(shown == want_labels, f'rendered ascending {shown} vs reference {want_labels}')
    return f"asc {seen['ascending']}"


@case('B08', 'headline Mon x Jan/Jan/Feb 0.1/0.3/0.9: Sum [0.4,0.9] mean 0.65; Mean [0.2,0.9] mean 0.55 (literals)')
def b08(rig):
    fixture = headline_scope_fixture()
    literal = {'sum': ([0.4, 0.9], 0.65), 'mean': ([0.2, 0.9], 0.55)}
    for agg, (cells, mean) in literal.items():
        r = build(fixture, bucketAggregation=agg)
        check(r['ok'], f'{agg}: {r}')
        p = r['model']['panels'][0]
        got = [c['value'] for c in p['cells']]
        check(all(abs(a - b) <= 1e-12 for a, b in zip(got, cells)) and len(got) == 2, f'{agg} buckets {got}, literal {cells}')
        check(abs(p['mean'] - mean) <= 1e-12, f'{agg} panel mean {p["mean"]}, literal {mean}')
        w = ref_model(fixture, agg)
        check(all(abs(float(c['value']) - x) <= 1e-12 for c, x in zip(w['panels'][0]['cells'], cells)), f'reference disagrees with the literal for {agg}')
    p = rig.mount(fixture, obj())
    healthy(p)
    i = point_marks(p)[0][0]
    tip = dict(rig.act(i, 'mousemove')['tip'][0]['items'])
    check(tip.get(s('Cycle_Tip_Aggregation')) == s('Cycle_Tip_AggOf', s('Cycle_Tip_Sum'), 2), f'tooltip {tip}')
    return 'Sum [0.4, 0.9] / 0.65 and Mean [0.2, 0.9] / 0.55 within 1e-12; tooltip says Sum of 2 readings'


@case('B09', '1180.2.4 battery: blank/text/numeric-text/NaN/Inf excluded, never zero; overflow is a diagnostic')
def b09(rig):
    battery = [None, '@@undef', '', 'abc', '12', '@@NaN', '@@Inf', '@@-Inf', 0, -5, 1e300]
    rows = [{'day': 'Mon', 'month': f'@@date:2026-{(i % 12) + 1:02d}-01' if i < 12 else '@@date:2027-01-01', 'v': v} for i, v in enumerate(battery)]
    fixture = fx(rows)
    prod, want = agree(fixture, 'battery')
    check(want['excluded'] == 8 and prod['model']['excluded'] == 8, f"excluded {prod['model']['excluded']}")
    check(prod['model']['panels'][0]['observed'] == 3, f"observed {prod['model']['panels'][0]['observed']}")
    p = rig.mount(fixture, obj())
    healthy(p)
    check(p['notice'] and s('Cycle_Notice_Excluded', 8) in p['notice'], f"notice {p['notice']!r}")
    over = fx([{'day': 'Mon', 'month': '@@date:2026-01-01', 'v': '@@MAX'}, {'day': 'Mon', 'month': '@@date:2026-01-01', 'v': '@@MAX'}])
    agree(over, 'overflow-sum')
    r = build(over)
    check(not r['ok'] and r['diagnostic'] == 'overflow', f'Sum of two MAX: {r}')
    r = build(over, bucketAggregation='mean')
    check(r['ok'], f'Mean of two MAX should resolve: {r}')
    p = rig.mount(over, obj())
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Diag_Overflow'), f"overflow shown {p['empty']!r}")
    return 'excluded 8, observed 3 (0, -5, 1e300); Sum overflow diagnosed, Mean resolves'


@case('B10', 'missing buckets and a panel with no readings stay gaps / no mean; leading and trailing zeros count')
def b10(rig):
    rows = weekday_rows(days=WEEKDAYS[:3], skip={(1, 4), (1, 5)})
    for k, m in enumerate(MONTHS):
        rows.append({'day': 'Ghost', 'month': '@@date:' + m, 'v': None})
    for r in rows:
        if r['day'] == 'Mon' and r['month'] in ('@@date:' + MONTHS[0], '@@date:' + MONTHS[-1]):
            r['v'] = 0
    fixture = fx(rows)
    prod, want = agree(fixture, 'gaps')
    ps = {p['label']: p for p in prod['model']['panels']}
    check(ps['Tue']['cells'][4]['value'] is None and ps['Tue']['observed'] == 8, f"Tue gaps {ps['Tue']['observed']}")
    check(ps['Ghost']['mean'] is None and ps['Ghost']['observed'] == 0, f"Ghost {ps['Ghost']['mean']} {ps['Ghost']['observed']}")
    check(ps['Mon']['observed'] == 10 and ps['Mon']['cells'][0]['value'] == 0 and ps['Mon']['latest'] == 0, 'Mon zeros not counted as observations')
    p = rig.mount(fixture, obj('tableRows'))
    healthy(p)
    rows_ = {x['rowLabel']: x for x in rig.panels()}
    check(rows_['Ghost']['cells'] == [DASH, DASH, DASH], f"Ghost row {rows_['Ghost']['cells']}")
    check(rows_['Mon']['cells'][1] == '0', f"Mon latest {rows_['Mon']['cells']}")
    return 'Tue 8 of 10 observed, Ghost no mean (—), Mon zeros observed'


@case('B11', 'one shared y-domain: the same value sits at the same height in every A panel and B row; edge domains finite')
def b11(rig):
    rows = []
    for k, m in enumerate(MONTHS[:5]):
        rows.append({'day': 'Low', 'month': '@@date:' + m, 'v': 100 + 100 * k})
        rows.append({'day': 'High', 'month': '@@date:' + m, 'v': 500 + 100 * k})
    fixture = fx(rows)
    agree(fixture, 'two-range')
    for style in ('weekdayPanels', 'tableRows'):
        p = rig.mount(fixture, obj(style), vp='wide')
        healthy(p)
        pts = {x['rowLabel']: dict((lab.rsplit(': ', 1)[1], cy) for lab, cy in x['points']) for x in rig.panels()}
        check(abs(pts['Low']['500'] - pts['High']['500']) <= 0.11, f"{style}: 500 at y {pts['Low']['500']} (Low) vs {pts['High']['500']} (High)")
        check(pts['High']['900'] < pts['Low']['100'] - 10, f'{style}: shared scale not spanning both panels')
    p = rig.mount(fixture, obj('tableRows'), vp='wide')
    check(any(t.startswith(s('Cycle_LegendB', '100', '900')) and s('Cycle_Key_Scale') in t for t in p['legend']), f"B legend {p['legend']}")
    for name, vals in (('zeros', [0, 0, 0]), ('constant', [7, 7, 7]), ('mixed', [-50, 0, 80]), ('huge', ['@@MAX', '@@-MAX', 0])):
        f = fx([{'day': 'Mon', 'month': '@@date:' + MONTHS[k], 'v': v} for k, v in enumerate(vals)])
        r = build(f)
        check(r['ok'] and all(isinstance(x, (int, float)) for x in r['model']['domain']) and r['model']['domain'][0] < r['model']['domain'][1], f'{name}: domain {r}')
        # the panel mean is a number (0 for +-MAX, 0): a NaN or infinite mean fails here and in agree()
        check(isinstance(r['model']['panels'][0]['mean'], (int, float)), f"{name}: mean {r['model']['panels'][0]['mean']!r}")
        agree(f, name)
    return 'equal heights for 500 in A and B; zero/constant/mixed/±MAX domains finite and ordered'


@case('B12', 'tooltips: model formats, panel mean, duplicate provenance (Sum / Mean of n readings), percent format')
def b12(rig):
    rows = weekday_rows(days=WEEKDAYS[:2], months=MONTHS[:3])
    rows.append({'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': 181})   # Mon/Jan: 775 + 181, mean 478 (no .5 tie)
    fixture = fx(rows)
    want = ref_model(fixture)
    mon = want['panels'][0]
    p = rig.mount(fixture, obj())
    healthy(p)
    i = point_marks(p)[0][0]
    tip = dict(rig.act(i, 'mousemove')['tip'][0]['items'])
    expect = {'Weekday': 'Mon', 'Month': month_label(MONTHS[0]), 'Sessions': ref.fmt_int(mon['cells'][0]['value']),
              s('Cycle_Tip_Aggregation'): s('Cycle_Tip_AggOf', s('Cycle_Tip_Sum'), 2), s('Cycle_Tip_PanelMean'): ref.fmt_int(mon['mean'])}
    check(tip == expect, f'point tooltip {tip} vs {expect}')
    j = panel_marks(p)[0][0]
    tip = dict(rig.act(j, 'mousemove')['tip'][0]['items'])
    check(tip.get(s('Cycle_Tip_Observed')) == s('Cycle_Tip_OfN', 3, 3) and tip.get(month_label(MONTHS[2])) == ref.fmt_int(mon['latest']), f'panel tooltip {tip}')
    p = rig.mount(fixture, obj(bucketAggregation='mean'))
    tip = dict(rig.act(point_marks(p)[0][0], 'mousemove')['tip'][0]['items'])
    check(tip[s('Cycle_Tip_Aggregation')] == s('Cycle_Tip_AggOf', s('Cycle_Tip_Mean'), 2), f'mean provenance {tip}')
    mean_cell = ref_model(fixture, 'mean')['panels'][0]['cells'][0]['value']
    check(mean_cell == 478 and tip['Sessions'] == ref.fmt_int(mean_cell), f"Mean value {tip['Sessions']} vs {ref.fmt_int(mean_cell)}")
    pct = fixtures()['percent']
    p = rig.mount(pct, obj())
    tip = dict(rig.act(point_marks(p)[0][0], 'mousemove')['tip'][0]['items'])
    check(tip['Sessions'] == ref.fmt_pct1(ref.model(triples(pct))['panels'][0]['cells'][0]['value']), f'percent {tip}')
    return f"point/panel tooltips exact; Mean provenance; percent {tip['Sessions']}"


@case('B13', 'panel selects every member row id; a point selects its composite (row x month) id, the right month')
def b13(rig):
    fixture = fixtures()['weekday']
    want = ref_model(fixture)
    p = rig.mount(fixture, obj())
    healthy(p)
    pm = panel_marks(p)
    res = rig.act(pm[0][0])
    check(len(res['select']) == 1 and res['select'][0]['isArray'], f'panel select {res["select"]}')
    check(sorted(res['select'][0]['keys']) == keys_of(want['panels'][0]['rows']), f"panel keys {res['select'][0]['keys'][:3]}")
    pts = point_marks(p)
    feb = next(i for i, m in pts if m['label'].startswith('Mon, ' + month_label(MONTHS[1])))
    res = rig.act(feb)
    check(sorted(res['select'][0]['keys']) == point_keys(want['panels'][0]['cells'][1]['sources']), f"Mon/Feb keys {res['select'][0]['keys']}")
    check(res['select'][0]['keys'] == ['t.day#7&t.month#7'], f"Mon/Feb should be raw row 7: {res['select'][0]['keys']}")
    return f"panel {len(want['panels'][0]['rows'])} ids; Mon/Feb -> t.day#7&t.month#7"


@case('B14', 'reordered and duplicate raw rows keep their own source ids, with a Text Column grouping; nothing fabricated')
def b14(rig):
    region = {'key': 'region', 'roles': ['textColumns'], 'place': 'category', 'type': 'text', 'name': 'Region'}
    rows = []
    for k, m in enumerate(MONTHS[:3]):
        for w, d in enumerate(WEEKDAYS[:3]):
            for reg in ('North', 'South'):
                rows.append({'day': d, 'month': '@@date:' + m, 'v': 10 * w + k + (5 if reg == 'South' else 0), 'region': reg})
    rows = rows[::-1]
    fixture = fx(rows, extra=(region,))
    prod, want = agree(fixture, 'regions')
    p = rig.mount(fixture, obj())
    healthy(p)
    for pi, panel in enumerate(want['panels']):
        for j, cell in enumerate(panel['cells']):
            idx = next(i for i, m in point_marks(p) if m['label'].startswith(f"{panel['label']}, {month_label(MONTHS[j])}:"))
            got = sorted(rig.act(idx)['select'][0]['keys'])
            check(got == point_keys(cell['sources']) and len(got) == 2, f"{panel['label']}/{j}: {got} vs {point_keys(cell['sources'])}")
    return '9 points x 2 source ids each, raw indices from the reversed input'


@case('B15', 'Ctrl/Meta multi, arrows/Home/End/Enter/Escape, focus ring, context menu on panel/point, background clears')
def b15(rig):
    fixture = fixtures()['weekday']
    p = rig.mount(fixture, obj())
    healthy(p)
    pm = panel_marks(p)
    check(pm[0][1]['tab'] == '0' and all(m['tab'] == '-1' for _, m in pm[1:]), 'roving tabindex not set')
    res = rig.act(pm[1][0], ctrl=True)
    check(res['select'][0]['multi'] is True, f'Ctrl not multi {res}')
    res = rig.act(pm[2][0], meta=True)
    check(res['select'][0]['multi'] is True, f'Meta not multi {res}')
    check(rig.probe()['marks'][pm[2][0]]['pressed'] == 'true', 'selected panel not aria-pressed')
    # the ring sits on the panel's group (RC2: the control is inside it)
    ring = rig.page.evaluate('i => document.querySelectorAll(".st-cycle-root [role=button]")[i].closest(".st-cycle-panel, .st-cycle-row").style.outline', pm[2][0])
    check('solid' in ring and '2px' in ring, f'selected panel ring {ring!r}')
    rig.act(pm[0][0], 'focus')
    check(rig.act(pm[0][0], 'key', key='ArrowRight')['active'].startswith('Tue'), 'ArrowRight did not move to Tue')
    check(rig.act(pm[0][0], 'key', key='End')['active'].startswith('Sun'), 'End did not move to Sun')
    check(rig.act(pm[0][0], 'key', key='Home')['active'].startswith('Mon'), 'Home did not move to Mon')
    res = rig.act(pm[0][0], 'key', key='ArrowDown')
    check(res['active'].startswith('Mon, ' + month_label(MONTHS[0])), f"ArrowDown -> {res['active']}")
    res = rig.act(pm[0][0], 'key', key='Enter')
    check(res['select'] and res['select'][0]['keys'] == ['t.day#0&t.month#0'], f'Enter on point {res}')
    # the focused point shows its tooltip (RC1): the first Escape dismisses it, the second clears the selection
    res = rig.act(pm[0][0], 'key', key='Escape')
    check(res['cleared'] == 0, f'first Escape (tooltip up) cleared the selection {res}')
    res = rig.act(pm[0][0], 'key', key='Escape')
    check(res['cleared'] == 1 and res['active'].startswith('Mon:'), f'Escape {res}')
    res = rig.act(pm[0][0], 'key', key='ContextMenu')
    check(len(res['menu']) == 1 and res['menu'][0]['empty'], f'panel context menu (10 ids -> empty identity) {res["menu"]}')
    pt = point_marks(p)[0][0]
    res = rig.act(pt, 'contextmenu')
    check(res['menu'][0]['keys'] == ['t.day#0&t.month#0'], f'point context menu {res["menu"]}')
    res = rig.act('bg')
    check(res['cleared'] == 1, f'background click cleared {res["cleared"]}')
    return 'multi, roving focus, Enter/Escape, ring, menus and background clear all exact'


@case('B16', 'high contrast uses host colours only; fx and constant sparkline colours reach their panels')
def b16(rig):
    fixture = fixtures()['weekday']
    for style in STYLES:
        p = rig.mount(fixture, obj(style), theme='hc', hcForeground='#ffff00', hcBackground='#000000')
        healthy(p)
        colours = set(rig.page.evaluate(COLOURS_JS)) - {'transparent', 'none'}
        check(colours <= {'#ffff00', '#000000'}, f'{style} HC colours {sorted(colours)}')
    fxd = dict(fixture, categoryObjects={'day': {'0': {'sparklineSettings': {'sparklineColor': {'solid': {'color': '#c0392b'}}}}}})
    rig.mount(fxd, obj())
    lines = {x['rowLabel']: x['lines'] for x in rig.panels()}
    check(lines['Mon'] == ['#c0392b'] and lines['Tue'] and lines['Tue'][0] != '#c0392b', f'fx colour {lines}')
    const = dict(fixture, objects={'sparklineSettings': {'sparklineColor': {'solid': {'color': '#2e7d32'}}}})
    rig.mount(const, obj())
    lines = {x['rowLabel']: x['lines'] for x in rig.panels()}
    check(all(v == ['#2e7d32'] for v in lines.values()), f'constant colour {lines}')
    return 'HC: only #ffff00/#000000 in all styles; fx Mon red, constant green everywhere'


@case('B17', 'narrow / short / long labels / large font: no overlap, no horizontal overflow, aligned panel heights')
def b17(rig):
    n = 0
    for style in STYLES:
        for fname in ('long-labels', 'many-panels'):
            for vp, font in (((360, 300), 12), ((480, 420), 20)):
                p = rig.mount(fixtures()[fname], dict(obj(style), tableSettings={'fontSize': font}), vp=vp)
                healthy(p)
                r = rig.page.evaluate(OVERLAP_JS)
                check(not r['problems'], f'{style}/{fname}/{vp}/{font}: {r["problems"][:3]}')
                hs = {x['h'] for x in rig.panels() if style != 'tableRows'}
                check(len(hs) <= 1, f'{style}/{fname}: panel heights differ {hs}')
                n += 1
    return f'{n} views clean'


def big_rows(n, days, buckets):
    return [{'day': days[i % len(days)], 'month': f'B{(i // len(days)) % buckets:05d}', 'v': 1 + (i % 7)} for i in range(n)]


def text_bucket_fx(rows, segment=False):
    cols = columns()[:1] + [{'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Period'}] + columns()[2:]
    f = {'columns': cols, 'rows': rows}
    if segment:
        f['segment'] = True
    return f


@case('B18', 'caps: 30,000 rows ok (unverified) / 30,001 refused; 52 / 53 panels; 20,000 / 20,001 points; partial')
def b18(rig):
    checks = [
        (big_rows(30000, WEEKDAYS, 100), True, 'unverified'),
        (big_rows(30001, WEEKDAYS, 100), 'overRows', 30001),
        ([{'day': f'P{i:02d}', 'month': 'B0', 'v': i} for i in range(52)], True, 'complete'),
        ([{'day': f'P{i:02d}', 'month': 'B0', 'v': i} for i in range(53)], 'overPanels', 53),
        ([{'day': f'P{i % 40:02d}', 'month': f'B{i // 40:04d}', 'v': 1} for i in range(20000)], True, 'complete'),
        ([{'day': f'P{i % 40:02d}', 'month': f'B{i // 40:04d}', 'v': 1} for i in range(20001)], 'overPoints', 20001),
    ]
    for rows, expect, extra in checks:
        f = text_bucket_fx(rows)
        r = build(f)
        want = ref_model(f)
        if expect is True:
            check(r['ok'] and r['model']['completeness'] == extra and want['completeness'] == extra, f'{len(rows)} rows: {r.get("diagnostic") or r["model"]["completeness"]}')
        else:
            check(not r['ok'] and r['diagnostic'] == expect and r['count'] == extra and want['diag'] == expect, f'{len(rows)} rows: {r} / reference {want.get("diag")}')
    small = text_bucket_fx([{'day': 'Mon', 'month': 'B0', 'v': 1}], segment=True)
    check(build(small)['model']['completeness'] == 'partial', 'segment is not partial')
    p = rig.mount(text_bucket_fx(big_rows(30000, WEEKDAYS, 100)), obj())
    healthy(p)
    check(p['notice'] and s('Cycle_Notice_Capped', '30000') in p['notice'], f"capped notice {p['notice']!r}")
    p = rig.mount(text_bucket_fx(big_rows(30001, WEEKDAYS, 100)), obj())
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Diag_OverRows', '30000', '30001'), f"over rows {p['empty']!r}")
    p = rig.mount(small, obj())
    check(p['notice'] and s('Cycle_Notice_Partial') in p['notice'], f"partial notice {p['notice']!r}")
    return 'every boundary exact in production and reference; notices and diagnostic shown'


@case('B19', 'empty / restored data, repeated mode switches and destroy: one root, no stale nodes, balanced events')
def b19(rig):
    fixture = fixtures()['weekday']
    # no DataView carries no saved objects, so the mode reads as Table (its own empty state)
    p = rig.mount(fixture, obj(), noDataView=True)
    healthy(p, drawn=False)
    check(p['empty'] == STR['Visual_Empty_DropFields'], f"no data view {p['empty']!r}")
    p = rig.update(noDataView=False, fixture=dict(fixture, rows=[]))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Diag_NoRows'), f"filtered to empty {p['empty']!r}")
    p = rig.update(fixture=fixture)
    healthy(p)
    for objects, drawn in ((obj('tableRows'), True), ({}, False), (obj('shareOfMonthBars'), True), (obj(), True), (obj(), True)):
        p = rig.update(objects=objects)
        healthy(p, drawn=drawn)
        check(p['roots'] == (1 if drawn else 0), f'{objects}: {p["roots"]} roots')
        if drawn:
            check(p['tables'] == 0, 'Table nodes left in Cycle mode')
    before = p['started']
    rig.page.evaluate('ST.instances.host.visual.destroy()')
    rig.page.wait_for_timeout(300)
    p = rig.probe()
    check(not p['pageErrors'] and p['started'] == before, f"after destroy: errors {p['pageErrors']} started {p['started']} vs {before}")
    return f'{p["started"]} updates, each finished once; destroy clean'


@case('B20', 'cert snapshot: capabilities top level unchanged, highlights false, privileges empty; preflight clean')
def b20(rig):
    caps = json.loads((REPO / 'capabilities.json').read_text())
    main_caps = json.loads(subprocess.run(['git', 'show', f'{BASE_SHA}:capabilities.json'], capture_output=True, text=True, cwd=REPO, check=True).stdout)
    for k in ('supportsHighlight', 'privileges', 'dataViewMappings', 'dataRoles', 'supportsKeyboardFocus', 'supportsLandingPage', 'supportsEmptyDataView', 'supportsMultiVisualSelection'):
        check(caps.get(k) == main_caps.get(k), f'{k} changed: {caps.get(k)!r} vs main {main_caps.get(k)!r}')
    check(caps.get('supportsHighlight') is False and caps.get('privileges') == [], 'highlights/privileges not false/empty')
    script = REPO.parent / 'scripts' / 'preflight-cert-invariants.py'
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=REPO.parent)
    line = next((x for x in out.stdout.splitlines() if 'pbiSparklineTable' in x), '')
    check(line.strip().startswith('ok'), f'preflight line {line!r} (exit {out.returncode})')
    return f'top-level keys equal to main; preflight {line.strip()!r}'


# ─── L: licensing in Cycle mode (scope section 8) ───────────────────

def plans(*states, ident='new-plan-2026'):
    return {'isLicenseInfoAvailable': True, 'isLicenseUnsupportedEnv': False, 'plans': [{'state': st, 'spIdentifier': ident} for st in states]}


@case('L21', 'old and new plan ids, Active and Warning, all draw Cycle')
def l21(rig):
    fixture = fixtures()['weekday']
    for ident in ('review-plan', 'new-plan-2026'):
        for state in (1, 2):
            p = rig.mount(fixture, obj('shareOfMonthBars'), licencePlans=plans(state, ident=ident))
            healthy(p)
            check(p['licenceNotices'] == 0, f'{ident}/{state}: licence notice raised')
    return '4 plan id/state combinations draw, no notice'


@case('L22', 'definitive no-plan blocks Cycle; missing / rejected / unavailable / unsupported fail open')
def l22(rig):
    fixture = fixtures()['weekday']
    for blocked in (plans(), plans(0)):
        p = rig.mount(fixture, obj(), licencePlans=blocked)
        healthy(p, drawn=False)
        check(p['licenceNotices'] >= 1 and p['targetHidden'], f'no-plan: notices {p["licenceNotices"]} hidden {p["targetHidden"]}')
    opens = [dict(noLicenseManager=True), dict(licenceReject=True),
             dict(licencePlans={'isLicenseInfoAvailable': False, 'isLicenseUnsupportedEnv': False, 'plans': []}),
             dict(licencePlans={'isLicenseInfoAvailable': True, 'isLicenseUnsupportedEnv': True, 'plans': []})]
    for extra in opens:
        p = rig.mount(fixture, obj(), **extra)
        healthy(p)
        check(p['licenceNotices'] == 0, f'{extra}: notice raised')
    return 'no-plan and Inactive block with the host notice; 4 unavailable outcomes draw'


@case('L23', 'suite key: an invalid key never unblocks or blocks; removing it changes nothing (valid-signature path not run)')
def l23(rig):
    fixture = fixtures()['weekday']
    for key in ('garbage', 'NCX1.e30.AAAA'):
        p = rig.mount(dict(fixture, objects={'licence': {'key': key}}), obj(), licencePlans=plans())
        healthy(p, drawn=False)
        check(p['targetHidden'], f'{key}: invalid key unblocked the visual')
        p = rig.mount(dict(fixture, objects={'licence': {'key': key}}), obj(), licencePlans=plans(1))
        healthy(p)
        p = rig.update(objects=obj())
        healthy(p)
    return 'invalid keys: blocked stays blocked, licensed stays drawn, removal clean; a signed grant needs the private key (not run)'


@case('L24', 'pending licence check across style/mode switches and destroy: last settings win, nothing after destroy')
def l24(rig):
    fixture = fixtures()['weekday']
    rig.mount(fixture, obj(), licenceDelayMs=400, before=None)
    rig.update(settle=False, objects=obj('tableRows'))
    rig.update(settle=False, objects=obj('shareOfMonthBars'))
    p = rig.update(objects=obj('tableRows'))
    rig.page.wait_for_timeout(500)
    p = rig.probe()
    healthy(p)
    check(p['style'] == 'tableRows', f"after the pending check resolved the style is {p['style']}")
    config = render.config_for(fixture, 'light', 'narrow', obj(), {'licenceDelayMs': 400})
    rig.close()
    rig.ctx, rig.page, rig.errors = render.make_page(rig.browser, config['width'], config['height'], rig.bundle)
    rig.page.evaluate('c => ST.mountVisual(c)', config)
    rig.page.evaluate('ST.instances.host.visual.destroy()')
    started = rig.page.evaluate('ST.instances.host.receipts.started')
    rig.page.wait_for_timeout(700)
    after = rig.page.evaluate('ST.instances.host.receipts.started')
    check(after == started and not rig.errors, f'destroyed during the check: started {started} -> {after}, errors {rig.errors}')
    return f'final style tableRows; destroy mid-check: no redraw ({started} -> {after})'


# ─── S: all-style delivery (scope section 9) ────────────────────────

@case('S25', 'style / order / aggregation defaults, invalid saved values fall back without rewriting, round trip')
def s25(rig):
    calls = [{'fn': 'resolveCycleSettings', 'args': [x]} for x in (
        {}, {'mode': 'cycle', 'style': 'bogus', 'panelOrder': 7, 'bucketAggregation': None, 'showMean': 'yes'},
        {'mode': 'cycle', 'style': 'tableRows', 'panelOrder': 'descending', 'bucketAggregation': 'mean', 'showMean': False})]
    got = pure(calls)
    check(got[0] == {'mode': 'table', 'style': 'weekdayPanels', 'panelOrder': 'model', 'bucketAggregation': 'sum', 'showMean': True}, f'defaults {got[0]}')
    check(got[1] == {'mode': 'cycle', 'style': 'weekdayPanels', 'panelOrder': 'model', 'bucketAggregation': 'sum', 'showMean': True}, f'invalid {got[1]}')
    check(got[2] == calls[2]['args'][0], f'round trip {got[2]}')
    fixture = fixtures()['weekday']
    p = rig.mount(fixture, obj('bogus-style'))
    healthy(p)
    check(p['style'] == 'weekdayPanels' and p['persist'] == 0, f"bogus style drew {p['style']}, persisted {p['persist']}")
    for style in STYLES:
        rig.mount(fixture, obj(style, panelOrder='descending'))
        vals = {sl['uid']: slice_value(sl) for sl in slices_of(card(rig.model()))}
        check(style in vals.values() and 'descending' in vals.values(), f'{style}: pane values {vals}')
    return 'defaults, fallback without persist, pane round trip for all 3 styles'


@case('S26', 'A: latest figures, panel means, axis extent labels and point count against the reference')
def s26(rig):
    fixture = fx(linear_rows())
    want = ref_model(fixture)
    p = rig.mount(fixture, obj(), vp='wide')
    healthy(p)
    last = month_label(MONTHS[-1])
    shown = rig.panels()
    for x, w in zip(shown, want['panels']):
        check(x['figure'] == ref.fmt_int(w['latest']), f"{w['label']} figure {x['figure']} vs {ref.fmt_int(w['latest'])}")
        check(x['label'] == s('Cycle_PanelAria', w['label'], ref.fmt_int(w['mean']), last, ref.fmt_int(w['latest'])), f"aria {x['label']}")
        check(len(x['points']) == w['observed'], f"{w['label']} {len(x['points'])} points")
    axis = rig.page.evaluate('() => Array.from(document.querySelectorAll(".st-cycle-axis-label")).map(e => e.textContent)')
    ticks = sorted({ref.fmt_int(t) for t in ref.axis_ticks(*want['extent'])})
    check(sorted(set(axis)) == ticks, f'axis {sorted(set(axis))} vs round ticks inside the extent {ticks}')
    return f"7 panels exact; axis {sorted(set(axis))}"


@case('S27', 'B: Average, latest and latest minus Average per row, blank final bucket leaves both blank')
def s27(rig):
    rows = [r for r in linear_rows() if not (r['day'] == 'Sun' and r['month'] == '@@date:' + MONTHS[-1])]
    fixture = fx(rows)
    want = ref_model(fixture)
    p = rig.mount(fixture, obj('tableRows'), vp='wide')
    healthy(p)
    for x, w in zip(rig.panels(), want['panels']):
        d = w['diff']
        diff = DASH if d is None else ('+' if d > 0 else MINUS if d < 0 else '') + ref.fmt_int(abs(d))
        expect = [ref.fmt_int(w['mean']), DASH if w['latest'] is None else ref.fmt_int(w['latest']), diff]
        check(x['cells'] == expect, f"{w['label']}: {x['cells']} vs {expect}")
    heads = rig.page.evaluate('() => Array.from(document.querySelectorAll(".st-cycle-rows-hcell")).map(e => e.textContent)')
    last = month_label(MONTHS[-1])
    check(heads[-3:] == [s('Cycle_HeadAverage'), last, s('Cycle_HeadDiff', last)], f'headers {heads}')
    return f'7 rows exact (Sun — / —); headers {heads[-3:]}'


@case('S28', 'B: panel order asc/desc and resize keep rows and identities; panel vs point identity')
def s28(rig):
    fixture = fixtures()['weekday']
    for order in ('ascending', 'descending'):
        want = ref_model(fixture, order=order)
        p = rig.mount(fixture, obj('tableRows', panelOrder=order), vp='wide')
        healthy(p)
        shown = [x['rowLabel'] for x in rig.panels()]
        check(shown == [w['label'] for w in want['panels']], f'{order}: {shown}')
        first = sorted(rig.act(panel_marks(p)[0][0])['select'][0]['keys'])
        check(first == keys_of(want['panels'][0]['rows']), f'{order}: first row ids')
        p = rig.update(width=380, height=600)
        healthy(p)
        check([x['rowLabel'] for x in rig.panels()] == shown, f'{order}: resize changed rows')
        check(sorted(rig.act(panel_marks(p)[0][0])['select'][0]['keys']) == first, f'{order}: resize changed ids')
        pt = point_marks(p)[0]
        check(rig.act(pt[0])['select'][0]['keys'] == point_keys(want['panels'][0]['cells'][0]['sources']), f'{order}: point ids')
    return 'asc/desc rows and ids match the reference before and after resize'


@case('S29', 'C: per-period shares sum to 1 with duplicate Sum and equal the reference; bars and tooltips agree')
def s29(rig):
    rows = weekday_rows()
    rows += [{'day': 'Mon', 'month': '@@date:' + MONTHS[k], 'v': 37 + k} for k in range(10)]
    fixture = fx(rows)
    prod, want = agree(fixture, 'dup-sum')
    sh = prod['model']['shares']
    for j in range(10):
        total = sum(row[j] for row in sh['shares'])
        check(abs(total - 1) <= 1e-12, f'period {j} shares sum {total!r}')
    p = rig.mount(fixture, obj('shareOfMonthBars'), vp='wide')
    healthy(p)
    for x, w in zip(rig.panels(), want['panels']):
        pi = want['panels'].index(w)
        for k, (lab, _) in enumerate(x['points']):
            check(lab.rsplit(': ', 1)[1] == ref.fmt_pct1(want['shares']['shares'][pi][k]), f'{lab} vs {ref.fmt_pct1(want["shares"]["shares"][pi][k])}')
    tip = dict(rig.act(point_marks(p)[0][0], 'mousemove')['tip'][0]['items'])
    check(tip[s('Cycle_Tip_Denominator', month_label(MONTHS[0]))] == ref.fmt_int(want['shares']['totals'][0]), f'denominator {tip}')
    check(tip[s('Cycle_Tip_Numerator')] == ref.fmt_int(want['panels'][0]['cells'][0]['value']), f'numerator {tip}')
    return 'all 10 periods sum to 1 within 1e-12; 70 bar labels and the tooltip match the reference'


@case('S30', 'C: missing cells, zero totals, negative values, Mean setting and overflow totals')
def s30(rig):
    gaps = fx(weekday_rows(skip={(0, 9), (3, 4)}))
    prod, _ = agree(gaps, 'gaps')
    check(prod['model']['shares']['periodReason'][4] == 'incomplete' and prod['model']['shares']['validPeriods'] == 8, 'gaps')
    zero = fx([{'day': d, 'month': '@@date:' + m, 'v': 0 if k == 2 else 5 + w} for k, m in enumerate(MONTHS[:4]) for w, d in enumerate(WEEKDAYS[:3])])
    prod, _ = agree(zero, 'zero')
    check(prod['model']['shares']['periodReason'] == ['ok', 'ok', 'zero', 'ok'], f"zero {prod['model']['shares']['periodReason']}")
    big = fx([{'day': d, 'month': '@@date:' + m, 'v': 1e308} for m in MONTHS[:2] for d in WEEKDAYS[:2]])
    prod, _ = agree(big, 'overflow-total')
    check(prod['model']['shares']['periodReason'] == ['overflow', 'overflow'], f"overflow {prod['model']['shares']['periodReason']}")
    neg = fixtures()['mixed-sign']
    agree(neg, 'negative')
    p = rig.mount(neg, obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Negative'), f"negative {p['empty']!r}")
    p = rig.mount(fixtures()['weekday'], obj('shareOfMonthBars', bucketAggregation='mean'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_NeedsSum') and p['persist'] == 0, f"mean {p['empty']!r} persist {p['persist']}")
    p = rig.mount(gaps, obj('shareOfMonthBars'))
    healthy(p)
    check(s('Cycle_Notice_NotShared', f'{month_label(MONTHS[4])}, {month_label(MONTHS[9])}') in (p['notice'] or ''), f"periods notice {p['notice']!r}")
    sup = rig.page.evaluate('() => document.querySelectorAll(".st-cycle-suppressed").length')
    check(sup == 2 * 7, f'{sup} suppressed stubs, want 14 (2 periods x 7 panels)')
    return 'incomplete/zero/overflow reasons exact; negative and Mean diagnostics without persist; 14 suppressed ticks'


@case('S31', 'C: filtered subset uses the visible period total; scroll/size never changes it; capped and partial refuse')
def s31(rig):
    full = fixtures()['weekday']
    subset = fx([r for r in full['rows'] if r['day'] in ('Mon', 'Wed', 'Sat')])
    want = ref_model(subset)
    totals = {}
    for vp in ('narrow', 'wide', (360, 260)):
        p = rig.mount(subset, obj('shareOfMonthBars'), vp=vp)
        healthy(p)
        tip = dict(rig.act(point_marks(p)[0][0], 'mousemove')['tip'][0]['items'])
        totals[str(vp)] = tip[s('Cycle_Tip_Denominator', month_label(MONTHS[0]))]
    check(set(totals.values()) == {ref.fmt_int(want['shares']['totals'][0])}, f'denominators {totals} vs {ref.fmt_int(want["shares"]["totals"][0])}')
    full_total = ref_model(full)['shares']['totals'][0]
    check(want['shares']['totals'][0] < full_total, 'subset total should be below the full total')
    p = rig.mount(dict(subset, segment=True), obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Partial'), f"partial {p['empty']!r}")
    p = rig.mount(text_bucket_fx(big_rows(30000, WEEKDAYS, 100)), obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Capped'), f"capped {p['empty']!r}")
    return f"denominator {set(totals.values())} at 3 sizes (full model {ref.fmt_int(full_total)}); partial and capped refuse"


@case('S32', 'every renderer: HC, keyboard select, tooltip, one terminal rendering event')
def s32(rig):
    fixture = fixtures()['gaps']
    for style in STYLES:
        for theme in ('light', 'hc'):
            p = rig.mount(fixture, obj(style), theme=theme)
            healthy(p)
            # mount + the licence answer's redraw: each started update finishes exactly once
            check(p['started'] == 2 and p['finished'] == 2, f'{style}/{theme}: events {p["started"]}/{p["finished"]}')
            pm = panel_marks(p)
            rig.act(pm[0][0], 'focus')
            res = rig.act(pm[0][0], 'key', key='Enter')
            check(res['select'] and res['select'][0]['isArray'], f'{style}/{theme}: Enter select {res}')
            tip = rig.act(point_marks(p)[0][0], 'mousemove')['tip']
            check(len(tip) == 1 and tip[0]['keys'], f'{style}/{theme}: tooltip {tip}')
    return '3 styles x light/HC: 2 started / 2 finished (mount + licence redraw), Enter selects, tooltip carries identities'


@case('S33', 'A/B parity of members, means and ids across order changes; C mean of shares, not share of means')
def s33(rig):
    fixture = fixtures()['weekday']
    seen = {}
    for style in ('weekdayPanels', 'tableRows'):
        for order in ('model', 'descending'):
            p = rig.mount(fixture, obj(style, panelOrder=order), vp='wide')
            healthy(p)
            out = {}
            for i, m in panel_marks(p):
                label = m['label'].split(':')[0]
                mean = re.search(r'(?:mean|average) ([^,]+),', m['label']).group(1)
                out[label] = (mean, tuple(sorted(rig.act(i)['select'][0]['keys'])))
            seen[(style, order)] = out
    first = next(iter(seen.values()))
    for k, v in seen.items():
        check(v == first, f'{k} differs from weekdayPanels/model: {set(v.items()) ^ set(first.items())}')
    unequal = fx([{'day': d, 'month': '@@date:' + m, 'v': v} for m, vals in ((MONTHS[0], (10, 30)), (MONTHS[1], (300, 100))) for d, v in zip(('Mon', 'Tue'), vals)])
    prod, want = agree(unequal, 'unequal')
    ms = prod['model']['shares']['meanShare'][0]
    check(near(ms, Fraction(1, 2) * (Fraction(10, 40) + Fraction(300, 400))), f'mean share {ms}')
    share_of_means = Fraction(155, 155 + 65)
    check(abs(ms - float(share_of_means)) > 0.01, f'mean share {ms} equals the share of means {float(share_of_means)}')
    return f'A/B x model/desc identical (7 panels); C mean share {ms} != share of means {float(share_of_means):.4f}'


@case('S34', 'style-capability coverage: enum = renderers = test plan; every Cycle string shipped (sample/guide are G6/G7)')
def s34(rig):
    caps = json.loads((REPO / 'capabilities.json').read_text())
    enum = [e['value'] for e in caps['objects']['cycleSettings']['properties']['style']['type']['enumeration']]
    check(enum == list(STYLES), f'style enumeration {enum}')
    src = (REPO / 'src' / 'visual.ts').read_text() + (REPO / 'src' / 'cycleRenderers.ts').read_text()
    used = set(re.findall(r'"(Cycle_[A-Za-z_]+)"', src))
    shipped = {k for k in STR if k.startswith('Cycle_')}
    check(used == shipped, f'used-not-shipped {sorted(used - shipped)}; shipped-not-used {sorted(shipped - used)}')
    for style in STYLES:
        p = rig.mount(fixtures()['weekday'], obj(style))
        check(p['style'] == style, f'{style} drew {p["style"]}')
    plan = (REPO / 'docs' / 'test_plan.md').read_text()
    ids = [cid for cid, _, _ in CASES]
    missing = [cid for cid in ids if cid not in plan]
    check(len(ids) == len(set(ids)) == N_CASES and not missing, f'{len(ids)} cases (want {N_CASES}); not in docs/test_plan.md: {missing}')
    return f'{len(enum)} styles = 3 renderers; {len(used)} Cycle strings shipped; {len(ids)} ids in docs/test_plan.md'

# ─── R: fix round 1 (Codex review 2026-11-15) ───────────────────────
# Every fixture below is written as literals. RA numerics/model, RB layout, RC interaction, RD the oracle.

def mon(values, day='Mon'):
    """One panel, one bucket per value (Jan, Feb, ...)."""
    return [{'day': day, 'month': '@@date:' + MONTHS[k], 'v': v} for k, v in enumerate(values)]


def same_bucket(values, day='Mon', month=0):
    """Every value in ONE (panel, bucket) cell: the duplicate-aggregation path."""
    return [{'day': day, 'month': '@@date:' + MONTHS[month], 'v': v} for v in values]


B_GEOM = """() => Array.from(document.querySelectorAll('.st-cycle-row')).filter(row => getComputedStyle(row).display !== 'none').map(row => {
  const box = e => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height }; };
  const lab = row.querySelector('.st-cycle-row-label');
  const svg = row.querySelector('.st-cycle-row-spark svg');
  const pts = Array.from(row.querySelectorAll('.st-cycle-point')).map(box);
  return { row: box(row), stacked: row.classList.contains('st-cycle-row-stacked'),
    label: lab ? Object.assign(box(lab), { sw: lab.scrollWidth, cw: lab.clientWidth, text: lab.textContent }) : null,
    values: Array.from(row.querySelectorAll('.st-cycle-row-value')).map(v => Object.assign(box(v), { text: v.textContent, sw: v.scrollWidth, cw: v.clientWidth })),
    svg: svg ? Object.assign(box(svg), { attrH: parseFloat(svg.getAttribute('height')) }) : null, pts,
    contentH: row.clientHeight - parseFloat(getComputedStyle(row).paddingTop) - parseFloat(getComputedStyle(row).paddingBottom) };
})"""

TEXT_BOX = """sel => Array.from(document.querySelectorAll(sel)).map(e => { const cs = getComputedStyle(e); const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.3;
  return { text: e.textContent, title: e.title, aria: e.getAttribute('aria-label'), h: e.clientHeight, sh: e.scrollHeight, sw: e.scrollWidth, cw: e.clientWidth,
    lines: Math.round(e.clientHeight / lh), lh, ws: cs.whiteSpace, to: cs.textOverflow, tt: cs.textTransform, ls: cs.letterSpacing, fs: cs.fontSize }; })"""


@case('RA1', 'aggregation: [MAX,-MAX,0] mean 0; same-bucket Mean [MAX,-MAX] is 0 not overflow; Sum [1e16,1,-1e16] is 1; B never prints infinity')
def ra1(rig):
    MAX = 1.7976931348623157e308
    r = build(fx(mon(['@@MAX', '@@-MAX', 0])))
    check(r['ok'] and r['model']['panels'][0]['mean'] == 0, f"[MAX,-MAX,0] mean {r['model']['panels'][0]['mean'] if r['ok'] else r}")
    agree(fx(mon(['@@MAX', '@@-MAX', 0])), 'max-cancel')
    r = build(fx(same_bucket(['@@MAX', '@@-MAX'])), bucketAggregation='mean')
    check(r['ok'] and r['model']['panels'][0]['cells'][0]['value'] == 0, f"Mean [MAX,-MAX] -> {r.get('diagnostic') or r['model']['panels'][0]['cells'][0]}")
    r = build(fx(same_bucket([1e16, 1, -1e16])))
    check(r['ok'] and r['model']['panels'][0]['cells'][0]['value'] == 1, f"Sum [1e16,1,-1e16] -> {r['model']['panels'][0]['cells'][0]['value'] if r['ok'] else r}")
    agree(fx(same_bucket([1e16, 1, -1e16])), 'compensated')
    r = build(fx(same_bucket(['@@MAX', '@@MAX'])), bucketAggregation='mean')
    check(r['ok'] and r['model']['panels'][0]['cells'][0]['value'] == MAX, f"Mean [MAX,MAX] -> {r.get('diagnostic')}")
    r = build(fx(same_bucket(['@@MAX', '@@MAX'])))
    check(not r['ok'] and r['diagnostic'] == 'overflow', f"Sum [MAX,MAX] (a true overflow) -> {r.get('diagnostic') or 'ok'}")
    p = rig.mount(fx(mon([1e308, -1e308])), obj('tableRows'), vp='wide')
    healthy(p)
    cells = rig.panels()[0]['cells']
    check(cells[0] == '0' and not any('∞' in c or 'Infinity' in c for c in cells), f'B cells {[c[:12] for c in cells]}')
    check(cells[1].startswith(MINUS) and cells[2].startswith(MINUS), f'latest/diff not negative with U+2212: {[c[:6] for c in cells]}')
    return 'means 0 / 0 / exact 1; Mean of [MAX,MAX] = MAX; only Sum [MAX,MAX] overflows; B avg 0, no infinity'


@case('RA2', 'scaleTo / domain at the float edges: (0,[-1e308,1e308]) -> 50, 5e307 -> 25; constant MAX and subnormal draw mid-panel')
def ra2(rig):
    D = [-1e308, 1e308]
    got = pure([{'fn': 'scaleTo', 'args': [0, D, 100, 0]}, {'fn': 'scaleTo', 'args': [5e307, D, 100, 0]},
                {'fn': 'scaleTo', 'args': [-5e307, D, 100, 0]}, {'fn': 'scaleTo', 'args': [7, [0, 10], 100, 0]}])
    check(got == [50, 25, 75, 30], f'scaleTo {got} want [50, 25, 75, 30]')
    for name, vals in (('MAX', ['@@MAX']), ('subnormal', [5e-324]), ('-MAX', ['@@-MAX'])):
        dom = pure([{'fn': 'quantityDomain', 'args': [vals]}])[0]
        mid = pure([{'fn': 'scaleTo', 'args': [vals[0], dom, 100, 0]}])[0]
        check(mid == 50, f'constant {name}: domain {dom} puts the value at {mid}, want 50 (mid-panel)')
        agree(fx(mon(vals * 3)), f'constant-{name}')
    p = rig.mount(fx(mon([-1e308, 0, 1e308])), obj(), vp='wide')
    healthy(p)
    x = rig.panels()[0]
    ys = {lab.rsplit(': ', 1)[1][:2]: cy for lab, cy in x['points']}
    h = float(x['h'])
    zero = [cy for lab, cy in x['points'] if lab.endswith(': 0')][0]
    check(abs(zero - h / 2) <= 0.6, f'0 drawn at y {zero} in a {h}px plot, want mid {h / 2} (points {ys})')
    return f'scaleTo exact; constants mid-panel; rendered 0 at y {zero} of {h}'


@case('RA3', 'C raw-input contract: a negative reading inside a Sum and an infinite reading both refuse C; A/B unchanged')
def ra3(rig):
    neg = fx([{'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': -10}, {'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': 20},
              {'day': 'Tue', 'month': '@@date:' + MONTHS[0], 'v': 10}])
    prod, _ = agree(neg, 'raw-negative')
    check(prod['model']['shares']['state'] == 'negative' and prod['model']['panels'][0]['cells'][0]['value'] == 10, f"state {prod['model']['shares']['state']}")
    p = rig.mount(neg, obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Negative'), f'negative raw reading: {p["empty"]!r} (was 50%/50%)')
    inf = fx([{'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': 5}, {'day': 'Tue', 'month': '@@date:' + MONTHS[0], 'v': 5},
              {'day': 'Tue', 'month': '@@date:' + MONTHS[0], 'v': '@@Inf'}])
    prod, _ = agree(inf, 'raw-infinite')
    check(prod['model']['shares']['state'] == 'nonFinite' and prod['model']['excluded'] == 1, f"state {prod['model']['shares']['state']}")
    p = rig.mount(inf, obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_NonFinite', 1), f'infinite raw reading: {p["empty"]!r}')
    for style in ('weekdayPanels', 'tableRows'):
        p = rig.mount(inf, obj(style))
        healthy(p)
        check(s('Cycle_Notice_Excluded', 1) in (p['notice'] or ''), f'{style} notice {p["notice"]!r}')
    return 'negative and infinite raw readings refuse C with their own messages; A and B draw with the excluded notice'


@case('RA4', 'non-additive measure: a percentage format refuses C with its own message; A and B draw')
def ra4(rig):
    pct = fx(mon([0.2, 0.3]) + mon([0.4, 0.1], day='Tue'), value_format='0.0%')
    prod, _ = agree(pct, 'percent')
    check(prod['model']['shares']['state'] == 'nonAdditive', f"state {prod['model']['shares']['state']}")
    p = rig.mount(pct, obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Percent'), f'{p["empty"]!r}')
    check(STR['Cycle_Share_Percent'].startswith('Share-of-month bars need an additive measure; this measure is a percentage.'), STR['Cycle_Share_Percent'])
    for style in ('weekdayPanels', 'tableRows'):
        healthy(rig.mount(pct, obj(style)))
    quoted = fx(mon([2, 3]), value_format='0 "%"')
    check(build(quoted)['model']['shares']['state'] == 'ok', 'a quoted "%" literal is not a percentage format')
    return 'percent C refused with the stated sentence; A and B draw; a quoted % literal is not a percentage'


@case('RA5', 'C denominator overflow: its own message when no period totals; mixed periods draw and name the overflowing one')
def ra5(rig):
    big = fx([{'day': d, 'month': '@@date:' + m, 'v': 1e308} for m in MONTHS[:2] for d in ('Mon', 'Tue')])
    prod, _ = agree(big, 'all-overflow')
    check(prod['model']['shares']['state'] == 'overflow', f"state {prod['model']['shares']['state']}")
    p = rig.mount(big, obj('shareOfMonthBars'))
    healthy(p, drawn=False)
    check(p['empty'] == s('Cycle_Share_Overflow'), f'{p["empty"]!r}')
    mixed = fx([{'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': 1e308}, {'day': 'Tue', 'month': '@@date:' + MONTHS[0], 'v': 1e308},
                {'day': 'Mon', 'month': '@@date:' + MONTHS[1], 'v': 1}, {'day': 'Tue', 'month': '@@date:' + MONTHS[1], 'v': 3}])
    prod, _ = agree(mixed, 'mixed-overflow')
    check(prod['model']['shares']['periodReason'] == ['overflow', 'ok'], f"reasons {prod['model']['shares']['periodReason']}")
    p = rig.mount(mixed, obj('shareOfMonthBars'), vp='wide')
    healthy(p)
    check(s('Cycle_Notice_TooLarge', month_label(MONTHS[0])) in (p['notice'] or ''), f'notice {p["notice"]!r}')
    check(s('Cycle_Notice_NotShared', month_label(MONTHS[0])) not in (p['notice'] or ''), 'overflow period also listed as missing/zero')
    figs = [x['figure'] for x in rig.panels()]
    check(figs == ['25.0%', '75.0%'], f'figures {figs}')
    return 'all-overflow -> own message; mixed -> Feb drawn 25%/75%, Jan named as too large'


@case('RA6', 'C with gaps: figure from the latest complete period, labelled; that bar highlighted; dashed stubs; capped period list')
def ra6(rig):
    gaps = fx(weekday_rows(skip={(0, 9), (3, 4)}))
    want = ref_model(gaps)
    p = rig.mount(gaps, obj('shareOfMonthBars'), vp='wide')
    healthy(p)
    sep = date.fromisoformat(MONTHS[8]).strftime('%b')
    shown = rig.panels()
    for i, x in enumerate(shown):
        expect = s('Cycle_FigureAt', ref.fmt_pct1(want['shares']['shares'][i][8]), sep)
        check(x['figure'] == expect, f"{x['rowLabel']} figure {x['figure']!r} want {expect!r}")
    geo = rig.page.evaluate("""() => Array.from(document.querySelectorAll('.st-cycle-panel')).map(p => ({
      bars: Array.from(p.querySelectorAll('.st-cycle-bar')).map(b => b.classList.contains('st-cycle-bar-figure')),
      stubs: Array.from(p.querySelectorAll('.st-cycle-suppressed')).map(e => ({ tag: e.tagName, h: parseFloat(e.getAttribute('height') || '0'),
        dash: e.getAttribute('stroke-dasharray'), stroke: e.getAttribute('stroke'), fill: e.getAttribute('fill') })) }))""")
    for g in geo:
        check(g['bars'].count(True) == 1 and g['bars'].index(True) == 7, f'figure bar index {g["bars"]} (want bar 8 of 8 drawn = period Sep)')
        check(len(g['stubs']) == 2 and all(st['tag'] == 'rect' and st['h'] >= 6 and st['dash'] and st['stroke'] and st['fill'] == 'none' for st in g['stubs']), f'stubs {g["stubs"]}')
    check(s('Cycle_Notice_NotShared', f'{month_label(MONTHS[4])}, {month_label(MONTHS[9])}') in (p['notice'] or ''), f'notice {p["notice"]!r}')
    check(any(s('Cycle_LegendC', month_label(MONTHS[0]), month_label(MONTHS[9]), month_label(MONTHS[8])) in t or
              s('Cycle_LegendCShort', month_label(MONTHS[8])) in t for t in p['legend']), f'legend names the figure period: {p["legend"]}')
    many = fx(weekday_rows(skip={(0, 1), (0, 3), (0, 5), (0, 7), (0, 9)}))
    p = rig.mount(many, obj('shareOfMonthBars'), vp='wide')
    healthy(p)
    names = ', '.join(month_label(MONTHS[k]) for k in (1, 3, 5))
    check(s('Cycle_Notice_NotShared', f"{names} {s('Cycle_ListMore', 2)}") in (p['notice'] or ''), f'capped list {p["notice"]!r}')
    return f'7 figures "x% · {sep}", figure bar = Sep, 14 dashed stubs, list capped at 3 "+2 more"'


A7_ROWS = [{'day': f'D{i % 7}', 'month': f'B{i // 7:05d}', 'v': 1 + (i * 7919) % 97} for i in range(19999)]


@case('RA7', 'point limit: above the interactive-node cap the lines keep every point, point nodes are not built, a notice says so')
def ra7(rig):
    f = text_bucket_fx(A7_ROWS)
    for style in ('weekdayPanels', 'tableRows', 'shareOfMonthBars'):
        p = rig.mount(f, obj(style), vp='wide')
        healthy(p)
        nodes = rig.page.evaluate("() => document.querySelectorAll('.st-cycle-point').length")
        check(nodes == 0, f'{style}: {nodes} point nodes above the cap')
        check(s('Cycle_Notice_PointCap', '19999', '2000') in (p['notice'] or ''), f'{style} notice {p["notice"]!r}')
        if style != 'shareOfMonthBars':
            segs = rig.page.evaluate("() => { const d = document.querySelector('.st-cycle-line').getAttribute('d'); return (d.match(/[ML]/g) || []).length; }")
            check(segs == 2857, f'{style}: first line has {segs} vertices, want 2857 (every observation)')
        else:
            first = rig.page.evaluate(BARS_JS)[0]
            bars = len(first['normal']) + len(first['figure'])
            check(bars == 2857, f'C first panel {bars} bars, want 2857')
        res = rig.act(panel_marks(p)[0][0])
        check(res['select'] and len(res['select'][0]['keys']) == 2857, f'{style}: panel select still works ({len(res["select"][0]["keys"]) if res["select"] else 0} ids)')
    p = rig.mount(fixtures()['weekday'], obj())
    check(len(point_marks(p)) == 70 and not (p['notice'] or '').count(s('Cycle_Notice_PointCap', '70', '2000')), 'below the cap every point is a node')
    return 'all three styles: 0 point nodes, every vertex/bar drawn, cap notice, panel select 2857 ids; 70 nodes below the cap'


@case('RA8', 'transient no-DataView update after a Cycle render: Cycle empty state; first load and Table keep the main empty state')
def ra8(rig):
    fixture = fixtures()['weekday']
    p = rig.mount(fixture, obj())
    healthy(p)
    p = rig.update(noDataView=True)
    check(p['empty'] == s('Cycle_Empty_NoData') and not p['cycle'] and p['tables'] == 0, f'after Cycle: {p["empty"]!r}')
    check(p['finished'] == p['started'], f"events {p['started']}/{p['finished']}")
    p = rig.update(noDataView=False)
    healthy(p)
    p = rig.mount(fixture, obj(), noDataView=True)
    check(p['empty'] == STR['Visual_Empty_DropFields'], f'first load: {p["empty"]!r}')
    p = rig.mount(fixture, {})
    p = rig.update(noDataView=True)
    check(p['empty'] == STR['Visual_Empty_DropFields'], f'after Table: {p["empty"]!r}')
    return 'Cycle -> no data -> Cycle empty state -> restored; first load and Table keep Visual_Empty_DropFields'


@case('RA9', 'Cycle title size is clamped to 8..40 px')
def ra9(rig):
    out = {}
    for size, want in ((200, '40px'), (2, '8px'), (18, '18px')):
        rig.mount(fixtures()['weekday'], dict(obj(), titleSettings={'showTitle': True, 'titleText': 'Sessions by weekday', 'titleFontSize': size}))
        got = rig.page.evaluate("() => (document.querySelector('.st-cycle-title') || {style: {}}).style.fontSize")
        check(got == want, f'title {size} -> {got!r}, want {want}')
        out[size] = got
    return f'clamped {out}'


@case('RA10', 'exact sums across exponent ranges: [1e308, 1e-100, -1e308] Sum 1e-100, duplicate-bucket Mean and panel mean 1e-100/3')
def ra10(rig):
    vals = [1e308, 1e-100, -1e308]
    exact = sum(Fraction(v) for v in vals)
    want_sum, want_mean = float(exact), float(exact / 3)
    check(want_sum == 1e-100 and abs(want_mean - 3.3333333333333334e-101) <= 1e-116, f'literal check {want_sum!r} {want_mean!r}')
    r = build(fx(same_bucket(vals)))
    got = r['model']['panels'][0]['cells'][0]['value'] if r['ok'] else r
    check(r['ok'] and num(got) == want_sum, f'Sum {vals} -> {got!r}, want {want_sum!r}')
    agree(fx(same_bucket(vals)), 'residual-sum')
    r = build(fx(same_bucket(vals)), bucketAggregation='mean')
    got = r['model']['panels'][0]['cells'][0]['value'] if r['ok'] else r
    check(r['ok'] and num(got) == want_mean, f'duplicate-bucket Mean -> {got!r}, want {want_mean!r}')
    agree(fx(same_bucket(vals)), 'residual-mean', bucketAggregation='mean')
    r = build(fx(mon(vals)))
    got = r['model']['panels'][0]['mean'] if r['ok'] else r
    check(r['ok'] and num(got) == want_mean, f'panel mean -> {got!r}, want {want_mean!r}')
    agree(fx(mon(vals)), 'residual-panel')
    r = build(fx(same_bucket([5e-324, 1e308, -1e308, 5e-324])))
    got = r['model']['panels'][0]['cells'][0]['value'] if r['ok'] else r
    check(r['ok'] and num(got) == 1e-323, f'Sum [min subnormal, 1e308, -1e308, min subnormal] -> {got!r}, want 1e-323')
    return f'Sum {want_sum!r}; Mean and panel mean {want_mean!r}; two subnormals survive a 1e308 cancellation'


# Every bar rectangle of every C panel, from either form: a <rect> per bar, or batched <path>s whose d is a run of
# "M x y h w v h h -w Z" rectangles. `whole` is false if a path carries anything but such rectangles.
BARS_JS = r"""() => Array.from(document.querySelectorAll('.st-cycle-panel')).map(pn => {
  const base = pn.querySelector('.st-cycle-baseline'); const sv = pn.querySelector('svg');
  const out = { normal: [], figure: [], suppressed: [], paths: 0, rects: 0, whole: true, nodes: pn.querySelectorAll('*').length, style: {},
    base: base ? +base.getAttribute('y1') : null, svgH: sv ? sv.getBoundingClientRect().height : null };
  const into = el => el.classList.contains('st-cycle-suppressed') ? 'suppressed' : el.classList.contains('st-cycle-bar-figure') ? 'figure' : 'normal';
  const look = el => ['fill', 'fill-opacity', 'stroke', 'stroke-width', 'stroke-dasharray'].map(a => el.getAttribute(a));
  for (const r of pn.querySelectorAll('rect.st-cycle-bar, rect.st-cycle-suppressed')) {
    out.rects++; const k = into(r); out[k].push([+r.getAttribute('x'), +r.getAttribute('y'), +r.getAttribute('width'), +r.getAttribute('height')]);
    out.style[k] = out.style[k] || look(r);
  }
  const re = /M(-?[\d.]+(?:e-?\d+)?) (-?[\d.]+(?:e-?\d+)?)h(-?[\d.]+(?:e-?\d+)?)v(-?[\d.]+(?:e-?\d+)?)h(-?[\d.]+(?:e-?\d+)?)Z/g;
  for (const path of pn.querySelectorAll('path.st-cycle-bar, path.st-cycle-suppressed')) {
    out.paths++; const k = into(path); const d = path.getAttribute('d') || ''; let m;
    while ((m = re.exec(d))) { out[k].push([+m[1], +m[2], +m[3], +m[4]]); if (+m[5] !== -m[3]) out.whole = false; }
    if (d.replace(re, '') !== '') out.whole = false;
    out.style[k] = out.style[k] || look(path);
  }
  return out; })"""


@case('RA11', 'C above the node cap: bars batch into a few paths per panel, every bar kept, geometry and styling equal to the rect form; bars start at zero')
def ra11(rig):
    # node bound at 19,999 points: every bar kept, a handful of nodes per panel
    p = rig.mount(text_bucket_fx(A7_ROWS), obj('shareOfMonthBars'), vp='wide')
    healthy(p)
    big = rig.page.evaluate(BARS_JS)
    all_nodes = rig.page.evaluate("() => document.querySelectorAll('*').length")
    counts = [len(b['normal']) + len(b['figure']) for b in big]
    check(counts == [2857] * 7, f'bars per panel {counts}, want 2857 x 7 (never omitted)')
    check(all(b['whole'] for b in big) and max(b['nodes'] for b in big) <= 24 and all_nodes <= 400,
          f'nodes: per panel max {max(b["nodes"] for b in big)}, document {all_nodes}, paths {[b["paths"] for b in big]}, whole {[b["whole"] for b in big]}')
    check(all(len(b['figure']) == 1 for b in big), f'latest bar distinct: {[len(b["figure"]) for b in big]}')
    # geometry: the same small fixture in the rect form (real bundle) and the batched form (a control bundle whose
    # node cap is lowered to 10; nothing else differs)
    text = rig.bundle.read_text()
    check(text.count('maxPointNodes: 2000') == 1, 'control bundle: cap literal not found exactly once')
    low = rig.bundle.with_name('visual-lowcap.js')
    low.write_text(text.replace('maxPointNodes: 2000', 'maxPointNodes: 10'))
    gaps = fixtures()['gaps']
    forms = {}
    for theme in ('light', 'hc'):
        p = rig.mount(gaps, obj('shareOfMonthBars'), theme=theme, vp='wide')
        healthy(p)
        rect = rig.page.evaluate(BARS_JS)
        plot_h = "() => document.querySelector('.st-cycle-plot').clientHeight"
        want_h = rig.page.evaluate(plot_h)
        keep = rig.bundle
        rig.bundle = low
        try:
            # the control bundle also shows the point-cap notice, which takes height from the plot: grow the
            # viewport by exactly that much so both forms lay out the same plot
            p2 = rig.mount(gaps, obj('shareOfMonthBars'), theme=theme, vp='wide')
            extra = want_h - rig.page.evaluate(plot_h)
            p2 = rig.mount(gaps, obj('shareOfMonthBars'), theme=theme, vp=(1024, 560 + extra))
            healthy(p2)
            check(rig.page.evaluate(plot_h) == want_h, f'{theme}: plot heights differ after the notice allowance')
            batched = rig.page.evaluate(BARS_JS)
        finally:
            rig.bundle = keep
        check(all(b['paths'] == 0 for b in rect) and all(b['paths'] >= 1 and b['rects'] <= 1 for b in batched),
              f'{theme}: forms rect paths {[b["paths"] for b in rect]}, batched paths/rects {[(b["paths"], b["rects"]) for b in batched]}')
        for i, (a, b) in enumerate(zip(rect, batched)):
            for k in ('normal', 'figure', 'suppressed'):
                check(sorted(a[k]) == sorted(b[k]), f'{theme} panel {i} {k}: rect {sorted(a[k])[:3]} vs batched {sorted(b[k])[:3]} ({len(a[k])} vs {len(b[k])})')
                if a[k]:
                    check(a['style'][k] == b['style'][k], f'{theme} panel {i} {k} styling: rect {a["style"][k]} vs batched {b["style"][k]}')
        stubs = sum(1 for row in ref_model(gaps)['shares']['shares'] for x in row if x is None)
        check(stubs > 0 and sum(len(b['suppressed']) for b in batched) == stubs, f'{theme}: suppressed stubs {sum(len(b["suppressed"]) for b in batched)}, want {stubs} (reference)')
        forms[theme] = (sum(b['nodes'] for b in rect), sum(b['nodes'] for b in batched))
    # zero origin: in the rect form every bar height is proportional to its share (an origin above 0 breaks it)
    p = rig.mount(fixtures()['weekday'], obj('shareOfMonthBars'), vp='wide')
    want = ref_model(fixtures()['weekday'])['shares']['shares']
    bars = rig.page.evaluate(BARS_JS)
    worst = 0.0
    for i, b in enumerate(bars):
        hs = sorted(b['normal'] + b['figure'])
        shares = [float(x) for x in want[i]]
        k = max(h[3] for h in hs) / max(shares)
        worst = max(worst, max(abs(h[3] - k * sh) for h, sh in zip(hs, shares)))
    check(worst <= 0.25, f'bar heights not proportional to shares (zero origin): worst {worst:.2f}px')
    # ... and zero is where the bars stand: every bar bottom on the baseline, the baseline inside the plot
    feet = [round(r[1] + r[3], 1) for b in bars for r in b['normal'] + b['figure']]
    check(all(abs(f - b['base']) <= 0.11 for b in bars for f in [round(r[1] + r[3], 1) for r in b['normal'] + b['figure']]),
          f'bar bottoms {sorted(set(feet))[:4]} vs baselines {sorted(set(b["base"] for b in bars))}')
    check(all(b['base'] is not None and 0 < b['base'] <= b['svgH'] for b in bars), f'baseline outside the plot: {[(b["base"], b["svgH"]) for b in bars][:3]}')
    return f'7 x 2857 bars kept in {all_nodes} document nodes; rect = batched geometry and styling (light/hc nodes {forms}); zero origin within {worst:.2f}px'


# The figure bar of every C panel: its page box, its fill, and the y of the panel's dashed mean line (drawn on top
# on purpose, so its rows are not sampled).
FIGURE_JS = r"""() => Array.from(document.querySelectorAll('.st-cycle-panel')).map(pn => {
  const f = pn.querySelector('.st-cycle-bar-figure'); const m = pn.querySelector('.st-cycle-mean');
  if (!f) return null; const r = f.getBoundingClientRect(); const mr = m ? m.getBoundingClientRect() : null;
  return { x: r.left, y: r.top, w: r.width, h: r.height, fill: f.getAttribute('fill'), mean: mr ? mr.top + mr.height / 2 : null }; })"""

# Dense below the cap: 280 periods with all seven weekdays (1,960 points) then 5 periods holding only D0, which are
# not shared, so every panel's figure bar (period 279) has five suppressed stubs right after it, each within a slot
# of under half a pixel of the figure.
DENSE_STUB_ROWS = ([{'day': f'D{d}', 'month': f'B{m:05d}', 'v': 50 + (m * 31 + d * 17) % 40} for m in range(280) for d in range(7)]
                   + [{'day': 'D0', 'month': f'B{m:05d}', 'v': 60} for m in range(280, 285)])


def figure_paint(rig):
    """Pixels inside each panel's figure bar that are not the figure's own colour (the mean line's rows skipped)."""
    import io
    from PIL import Image
    figs = rig.page.evaluate(FIGURE_JS)
    img = Image.open(io.BytesIO(rig.page.screenshot())).convert('RGB')
    out = []
    for f in figs:
        if not f:
            out.append(None)
            continue
        want = tuple(int(f['fill'][k:k + 2], 16) for k in (1, 3, 5))
        # bars are 2px wide at fractional x, so edge columns are antialiased: a row is the figure's colour when its
        # best-matching column inside the bar is (an overpaint covers the whole width, or a stub's top edge crosses it)
        cols = range(math.floor(f['x']), math.ceil(f['x'] + f['w']))
        rows = [y for y in range(math.ceil(f['y']) + 2, math.floor(f['y'] + f['h']) - 2)
                if f['mean'] is None or abs(y + 0.5 - f['mean']) > 2.5]
        off = lambda px: max(abs(a - b) for a, b in zip(px, want))
        best = {y: min((img.getpixel((c, y)) for c in cols), key=off) for y in rows}
        bad = [(y, px) for y, px in best.items() if off(px) > 6]
        out.append({'want': want, 'sampled': len(rows), 'bad': len(bad), 'first': bad[:2]})
    return out


@case('RA12', 'C dense, above and below the node cap, light/dark/hc: the figure bar paints over every other bar and stub')
def ra12(rig):
    seen, problems = {}, []
    for name, rows, interactive in (('above cap', A7_ROWS, False), ('below cap', DENSE_STUB_ROWS, True)):
        for theme in ('light', 'dark', 'hc'):
            p = rig.mount(text_bucket_fx(rows), obj('shareOfMonthBars'), theme=theme, vp='wide')
            healthy(p)
            pts = rig.page.evaluate("() => document.querySelectorAll('.st-cycle-point').length")
            check((pts > 0) == interactive, f'{name} {theme}: point controls {pts}, want {"some" if interactive else "none"}')
            res = figure_paint(rig)
            check(len(res) == 7 and all(r is not None and r['sampled'] >= 4 for r in res), f'{name} {theme}: figure bars not sampled {res[:2]}')
            bad = [(i, r) for i, r in enumerate(res) if r['bad']]
            if bad:
                i, r = bad[0]
                problems.append(f'{name} {theme}: {len(bad)}/7 panels overpainted (panel {i}: {r["bad"]}/{r["sampled"]} px off {r["want"]}, first {r["first"]})')
            seen[f'{name}/{theme}'] = sum(r['sampled'] for r in res)
    check(not problems, 'figure bar overpainted: ' + '; '.join(problems))
    return 'figure colour intact in every panel; pixels sampled ' + ', '.join(f'{k} {v}' for k, v in seen.items())


@case('RB1', 'B at 240x280, font 12, 1,234,567,890 / 2,000,000,000: stacked rows, label / stats / spark apart, nothing clipped')
def rb1(rig):
    rows = []
    for d in ('Mon', 'Tue', 'Wed'):
        rows += mon([1234567890, 2000000000], day=d)
    p = rig.mount(fx(rows), dict(obj('tableRows'), tableSettings={'fontSize': 12}), vp=(240, 280))
    healthy(p)
    r = rig.page.evaluate(OVERLAP_JS)
    check(not r['problems'], f'overlap {r["problems"][:3]}')
    for g in rig.page.evaluate(B_GEOM):
        check(g['stacked'], 'row not stacked at 240px')
        lab, vals, svg = g['label'], g['values'], g['svg']
        check(lab['w'] >= 30 and lab['sw'] <= lab['cw'] + 1, f'label collapsed/clipped {lab}')
        for v in vals:
            check(v['sw'] <= v['cw'] + 1 and v['l'] >= g['row']['l'] - 0.5 and v['r'] <= g['row']['r'] + 0.5, f'value {v["text"]} clipped {v}')
        check(lab['b'] <= min(v['t'] for v in vals) + 0.5, 'label and stats share a line')
        check(max(v['b'] for v in vals) <= svg['t'] + 0.5, 'stats and spark share a line')
        # the last observation's centre (its hit circle may overhang by its radius) lies inside the spark
        check(all(svg['l'] - 0.5 <= (pt['l'] + pt['r']) / 2 <= svg['r'] + 0.5 and svg['t'] - 0.5 <= (pt['t'] + pt['b']) / 2 <= svg['b'] + 0.5 for pt in g['pts'][-1:]), f'last point off the spark {g["pts"][-1:]} vs {svg}')
    return '3 stacked rows: label, stats, spark on separate lines; no clipping; last point inside'


@case('RB2', 'B spark uses the row height (side by side and stacked)')
def rb2(rig):
    for vp in ('wide', (300, 520)):
        p = rig.mount(fixtures()['weekday'], obj('tableRows'), vp=vp)
        healthy(p)
        for g in rig.page.evaluate(B_GEOM):
            free = g['contentH'] - (0 if not g['stacked'] else (g['label']['h'] + max(v['h'] for v in g['values']) + 4))
            check(g['svg']['attrH'] >= free - 6, f'{vp}: spark {g["svg"]["attrH"]}px in {free:.0f}px free (row {g["contentH"]:.0f})')
    # few rows: the rows share the body height, so one row's spark is not capped at a fixed row height
    for vp in ((360, 300), (240, 280)):
        p = rig.mount(fx(mon([1234567890, 2000000000], day='Panel A')), obj('tableRows'), vp=vp)
        healthy(p)
        body = rig.page.evaluate("() => document.querySelector('.st-cycle-rows-body').clientHeight")
        g = rig.page.evaluate(B_GEOM)[0]
        check(g['row']['h'] >= body - 2 and g['svg']['attrH'] >= 0.5 * body, f'{vp}: one row {g["row"]["h"]:.0f}px, spark {g["svg"]["attrH"]}px in a {body}px body')
    return 'spark height within 6px of the free row height at wide and stacked; a lone row fills the body'


@case('RB3', 'key line and notice wrap to two lines, never an ellipsis; the date span drops first; B8 scale wording survives')
def rb3(rig):
    scale = s('Cycle_Key_Scale')
    out = []
    for style, vp in (('weekdayPanels', 'wide'), ('weekdayPanels', (360, 420)), ('weekdayPanels', (240, 420)), ('shareOfMonthBars', (240, 420)), ('tableRows', (240, 420))):
        f = dict(fixtures()['last-measure'])
        f['rows'] = f['rows'] + [{'day': 'Mon', 'month': '@@date:' + MONTHS[0], 'v': 'n/a'}]
        p = rig.mount(f, obj(style), vp=vp, viewMode=1)
        healthy(p)
        for sel in ('.st-cycle-legend', '.st-cycle-notice-item'):
            for t in rig.page.evaluate(TEXT_BOX, sel):
                check(t['ws'] != 'nowrap' and t['sh'] <= t['h'] + 1, f'{style}/{vp} {sel} clipped: {t}')
                check(not t['text'].endswith('…'), f'{style}/{vp} {sel} ellipsis')
                if sel == '.st-cycle-notice-item':
                    check(t['lines'] <= 2, f'{style}/{vp} notice {t["lines"]} lines')
        keys = rig.page.evaluate(TEXT_BOX, '.st-cycle-legend')
        text = ' '.join(k['text'] for k in keys)
        if style == 'shareOfMonthBars':
            check(scale not in text, f'C carries the data-range wording: {text!r}')
            check(s('Cycle_LegendCShort', month_label(MONTHS[-1])) in text or s('Cycle_LegendC', month_label(MONTHS[0]), month_label(MONTHS[-1]), month_label(MONTHS[-1])) in text, f'C key {text!r}')
        else:
            check(scale in text, f'{style}/{vp}: data-range wording missing from {text!r}')
        if style == 'weekdayPanels':
            full, short = s('Cycle_LegendA', month_label(MONTHS[0]), month_label(MONTHS[-1])), s('Cycle_LegendAShort', month_label(MONTHS[-1]))
            check(text in (f'{full} · {scale}', f'{short} · {scale}'), f'A key {text!r}')
            check(keys[0]['lines'] <= 2 or text.startswith(short), f'A key {keys[0]["lines"]} lines with the span kept')
            out.append(f"{vp}:{'full' if text.startswith(full) else 'short'}/{keys[0]['lines']}l")
    return 'no clipping or ellipsis; ' + ', '.join(out) + '; scale wording on A/B only'


@case('RB4', 'many narrow panels (A and C): the plot area, not the panel, holds the minimum')
def rb4(rig):
    for style in ('weekdayPanels', 'shareOfMonthBars'):
        for font in (12, 20):
            p = rig.mount(fixtures()['many-panels'], dict(obj(style), tableSettings={'fontSize': font}), vp=(360, 300))
            healthy(p)
            hs = rig.page.evaluate("() => Array.from(document.querySelectorAll('.st-cycle-panel svg')).map(s => [parseFloat(s.getAttribute('width')), parseFloat(s.getAttribute('height'))])")
            minh = max(40, font * 3.4)
            check(all(h >= minh - 0.5 and w >= 40 for w, h in hs), f'{style}/{font}: plot sizes {sorted(set(map(tuple, hs)))[:3]} (min {minh}x40)')
    return 'every plot >= max(40, 3.4 x font) high and >= 40 wide'


@case('RB5', 'long panel labels wrap to two lines; chrome makes room; full label in title and the group label')
def rb5(rig):
    full = 'Monday: inbound support and returns desk'
    for style in ('weekdayPanels', 'shareOfMonthBars'):
        p = rig.mount(fixtures()['long-labels'], obj(style), vp='wide')
        healthy(p)
        r = rig.page.evaluate(OVERLAP_JS)
        check(not r['problems'], f'{style} overlap {r["problems"][:3]}')
        labs = rig.page.evaluate(TEXT_BOX, '.st-cycle-panel-label')
        mon_lab = next(t for t in labs if t['text'] == full)
        check(mon_lab['lines'] == 2 and mon_lab['ws'] != 'nowrap', f'{style}: Monday label {mon_lab}')
        check(mon_lab['title'] == full, 'title is not the full label')
        groups = [x['group'] for x in rig.panels()]
        check(groups[0] == full, f'group label {groups[0]!r}')
    return 'Monday label on two lines in A and C, title and group label carry the full text, no overlap'


@case('RB6', 'last-measure notice only in edit mode, with the stated wording')
def rb6(rig):
    f = fixtures()['last-measure']
    seen = {}
    for vm in (None, 0, 1, 2):
        extra = {} if vm is None else {'viewMode': vm}
        p = rig.mount(f, obj(), **extra)
        healthy(p)
        seen[vm] = s('Cycle_Notice_LastMeasure', 'Sessions') in (p['notice'] or '')
    check(STR['Cycle_Notice_LastMeasure'] == 'Showing {0} (last measure). Add a field to Sparkline Value to choose.', STR['Cycle_Notice_LastMeasure'])
    check(seen == {None: False, 0: False, 1: True, 2: True}, f'notice by viewMode {seen}')
    return f'notice shown by viewMode {seen}'


@case('RB7', 'polish: balanced grid; round axis and C top; U+2212; "+5.0 pts"; C negative recovery; rows n of N paged; figure headers uppercase')
def rb7(rig):
    p = rig.mount(fixtures()['weekday'], obj(), vp='narrow')
    healthy(p)
    tops = rig.page.evaluate("() => Array.from(document.querySelectorAll('.st-cycle-panel')).map(p => Math.round(p.getBoundingClientRect().top))")
    counts = [tops.count(t) for t in sorted(set(tops))]
    check(counts == [4, 3], f'7 panels narrow: rows {counts}, want [4, 3]')
    want = ref_model(fixtures()['weekday'])
    p = rig.mount(fixtures()['weekday'], obj('shareOfMonthBars'), vp='wide')
    axis = rig.page.evaluate('() => Array.from(new Set(Array.from(document.querySelectorAll(".st-cycle-axis-label")).map(e => e.textContent)))')
    top = ref.fmt_pct1(ref.share_top(want['shares']['hi']))
    check(sorted(axis) == sorted([top, '0.0%']), f'C axis {axis} want top {top}')
    neg = fixtures()['mixed-sign']
    p = rig.mount(neg, obj(), vp='wide')
    healthy(p)
    texts = rig.page.evaluate("() => Array.from(document.querySelectorAll('.st-cycle-root *')).filter(e => e.children.length === 0).map(e => e.textContent).concat(Array.from(document.querySelectorAll('.st-cycle-root [aria-label]')).map(e => e.getAttribute('aria-label')))")
    hyphen = [t for t in texts if re.search(r'(^|[\s(:])-\d', t)]
    check(not hyphen and any(MINUS in t for t in texts), f'hyphen-minus in {hyphen[:3]}')
    pts = fx(mon([0.10, 0.20]) + mon([0.30, 0.20], day='Tue'), value_format='0.0%')
    p = rig.mount(pts, obj('tableRows'), vp='wide')
    cells = [x['cells'] for x in rig.panels()]
    check(cells[0][2] == '+' + s('Cycle_Pts', '5.0') and cells[1][2] == MINUS + s('Cycle_Pts', '5.0'), f'percent deltas {cells}')
    check('Switch Style to Weekday panels or Table rows, or filter out negative values' in STR['Cycle_Share_Negative'], STR['Cycle_Share_Negative'])
    p = rig.mount(fixtures()['many-panels'], obj('tableRows'), vp=(360, 300))
    cue = rig.page.evaluate("() => (document.querySelector('.st-cycle-rows-cue') || {}).textContent || null")
    m = re.fullmatch(re.escape(s('Cycle_RowsCue', 1, 'N', 30)).replace('N', r'(\d+)'), cue or '')
    check(m and 1 < int(m.group(1)) < 30, f'rows cue {cue!r}')
    # Desktop fix round 1 (owner rule: no scrollbar): the rows page; the last page names row 30
    cue2 = rig.page.evaluate("""() => { for (let k = 0; k < 40; k++) document.querySelectorAll('.st-cycle-pager-button')[1].click();
      return document.querySelector('.st-cycle-rows-cue').textContent; }""")
    check(cue2.endswith(s('Cycle_RowsCue', 'X', 30, 30).split('X', 1)[1]), f'cue on the last page {cue2!r}')
    hcs = rig.page.evaluate(TEXT_BOX, '.st-cycle-rows-hcell')
    # the figure columns stay upper-case; the Row Category name keeps its own spelling (RE5; stacked rows have no name cell)
    hc = hcs[-1]
    names = rig.page.evaluate(TEXT_BOX, '.st-cycle-rows-hname')
    check(all(x['tt'] == 'none' for x in names) and hc['tt'] == 'uppercase' and hc['ls'] not in ('normal', '0px'), f'header {[x["tt"] for x in names]} / {hc["tt"]} {hc["ls"]}')
    return f'rows {counts}; C top {top}; U+2212 only; pts deltas; cue {cue!r} -> {cue2!r}; name header as spelled, figure headers uppercase {hc["ls"]}'


CUE_JS = """() => { const plot = document.querySelector('.st-cycle-plot'); const cue = document.querySelector('.st-cycle-panels-cue');
  const root = document.querySelector('.st-cycle-root').getBoundingClientRect(); const pr = plot.getBoundingClientRect();
  const panels = Array.from(document.querySelectorAll('.st-cycle-panel'));
  const shown = panels.map((x, i) => [i, x]).filter(([, x]) => getComputedStyle(x).display !== 'none').map(([i, x]) => [i + 1, x.getBoundingClientRect()]);
  const inView = shown.filter(([, r]) => r.top >= pr.top - 0.5 && r.bottom <= pr.bottom + 0.5).map(([i]) => i);
  const cr = cue ? cue.getBoundingClientRect() : null;
  return { scrolls: plot.scrollHeight > plot.clientHeight + 0.5, text: cue ? cue.textContent : null, shown: shown.length, inView: inView.length,
    first: inView.length ? inView[0] : null, last: inView.length ? inView[inView.length - 1] : null, n: panels.length,
    inside: cr ? cr.top >= pr.bottom - 0.5 && cr.bottom <= root.bottom + 0.5 && cr.height > 0 : null }; }"""


@case('RB8', 'A and C: when the panels do not fit they page (no scroll); "Panels n–m of N" names the panels shown, all fully in view; none when all fit')
def rb8(rig):
    # Desktop fix round 1 (owner rule: no scrollbar): the scroll cue of fix round 1 became a pager
    seen = {}
    for style in ('weekdayPanels', 'shareOfMonthBars'):
        p = rig.mount(fixtures()['many-panels'], obj(style), vp=(360, 300))
        healthy(p)
        r = rig.page.evaluate(CUE_JS)
        check(not r['scrolls'] and r['shown'] < 30, f'{style}: 30 panels at 360x300 should page, not scroll ({r})')
        check(r['text'] == s('Cycle_PanelsCue', 1, r['shown'], 30) and r['inView'] == r['shown'] and r['inside'],
              f'{style} page 1: cue {r["text"]!r}, {r["shown"]} shown, {r["inView"]} fully in view, inside {r["inside"]}')
        rig.page.evaluate("() => { for (let k = 0; k < 40; k++) document.querySelectorAll('.st-cycle-pager-button')[1].click(); }")
        e = rig.page.evaluate(CUE_JS)
        check(not e['scrolls'] and e['text'] == s('Cycle_PanelsCue', e['first'], 30, 30) and e['last'] == 30 and e['inView'] == e['shown'],
              f'{style} last page: cue {e["text"]!r}, panels {e["first"]}-{e["last"]}')
        w = rig.mount(fixtures()['many-panels'], obj(style), vp='wide')
        healthy(w)
        wr = rig.page.evaluate(CUE_JS)
        check(not wr['scrolls'] and wr['text'] is None and wr['shown'] == 30, f'{style} wide: everything fits, no pager ({wr})')
        seen[style] = (r['text'], e['text'])
    return f'pager first/last {seen}; no pager when all panels fit'


# ─── RE: Desktop fix round 1 (owner's Power BI Desktop test of c9bccbe, 2026-11-19) ─────────────
# The owner's data shape: a calculated table of 90 daily rows, 1 Jan - 31 Mar 2025, Row Category = Weekday (sorted
# by WeekdayNo) or MonthOfYear, Sparkline Category = Date, Sparkline Value = Sum of Sales. Desktop delivered the
# Date category as ISO strings of local midnight ("2025-03-29T13:30:00.000Z" in UTC+10:30): the '@@isolocal:' tag
# builds exactly that in the page's own time zone; '@@local:' a Date, '@@epochlocal:' epoch milliseconds.

TZS = ('Australia/Adelaide', 'UTC', 'America/Los_Angeles')
DATE_SHAPES = ('isolocal', 'local', 'epochlocal')
OWNER_DAYS = [date(2025, 1, 1) + __import__('datetime').timedelta(days=k) for k in range(90)]
WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
ISO_RE = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d')


def sales(d):
    return 100 + (d.toordinal() * 37) % 70


def owner_fixture(row='Weekday', shape='isolocal', major='date', fmt='d/MM/yyyy'):
    """major 'weekday': rows sorted by WeekdayNo then Date (the first binding); 'date': by Date (after re-binding)."""
    days = sorted(OWNER_DAYS, key=(lambda d: (d.weekday(), d)) if major == 'weekday' and row == 'Weekday' else
                  (lambda d: (d.month, d)) if major == 'weekday' else (lambda d: d))
    rows = [{'r': WD[d.weekday()] if row == 'Weekday' else d.strftime('%b'), 'd': f'@@{shape}:{d.isoformat()}', 'v': sales(d)} for d in days]
    cols = [{'key': 'r', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': row},
            {'key': 'd', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'date', 'name': 'Date', 'format': fmt},
            {'key': 'v', 'roles': ['sparklineValue'], 'place': 'value', 'type': 'numeric', 'name': 'Sum of Sales', 'format': '#,0'}]
    return {'columns': cols, 'rows': rows}


def dmy(d):
    return f'{d.day}/{d.month:02d}/{d.year}'


VISIBLE_TEXT = """() => { const root = document.querySelector('.st-cycle-root'); if (!root) return [];
  const out = []; for (const e of root.querySelectorAll('*')) { if (e.children.length === 0 && e.textContent) out.push(e.textContent);
    for (const a of ['aria-label', 'title', 'aria-description']) { const v = e.getAttribute(a); if (v) out.push(v); } } return out; }"""

TIP_POINT = """i => { const r = ST.instances.host.receipts; const before = r.tooltipShows.length;
  const e = document.querySelectorAll('.st-cycle-root .st-cycle-point')[i]; const b = e.getBoundingClientRect();
  e.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: b.x + 1, clientY: b.y + 1 }));
  const t = r.tooltipShows[r.tooltipShows.length - 1];
  const card = document.querySelector('.sparkline-table-container').getBoundingClientRect();
  return { shown: r.tooltipShows.length > before, items: t ? t.items : [], at: t ? t.coordinates : null,
    centre: [b.x + b.width / 2, b.y + b.height / 2], pointer: [b.x + 1, b.y + 1], label: e.getAttribute('aria-label'),
    card: [card.left, card.top, card.right, card.bottom] }; }"""


@case('RE1', 'dates Desktop-shaped (ISO string / Date / epoch) in three time zones print in the column format on their local day: legend, B header, aria, tooltip')
def re1(rig):
    # pure: the date-only and ISO shapes keep their calendar day in every zone; the format string is honoured
    for tz in TZS:
        calls = [{'fn': 'toDateValue', 'args': ['2025-03-30']}, {'fn': 'formatDateText', 'args': ['@@local:2025-03-30', 'd/MM/yyyy', 'en-US']},
                 {'fn': 'formatDateText', 'args': ['@@local:2025-03-30', 'dddd, MMMM d, yyyy', 'en-US']},
                 {'fn': 'formatDateText', 'args': ['@@local:2025-03-30', "yyyy'-'MM'-'dd", 'en-US']}]
        got = pure(calls, tz)
        check(got[1:] == ['30/03/2025', 'Sunday, March 30, 2025', '2025-03-30'], f'{tz}: formats {got[1:]}')
        rt = subprocess.run(['node', '-e', "const c=require(process.argv[1]); for (const v of ['2025-03-30', new Date(2025,2,30).toISOString(), new Date(2025,2,30).getTime()]) { const d=c.toDateValue(v); process.stdout.write(d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate()+' '+d.getHours()+';'); }",
                             str(render.OUT_ROOT / 'pure' / 'cycle.js')], capture_output=True, text=True, env=dict(__import__('os').environ, TZ=tz))
        check(rt.stdout == '2025-3-30 0;' * 3, f'{tz}: toDateValue local day/hour {rt.stdout!r} {rt.stderr[-200:]}')
    seen = []
    for tz in TZS:
        for shape in DATE_SHAPES:
            f = owner_fixture(shape=shape)
            p = rig.mount(f, obj(), vp=(900, 520), tz=tz)
            healthy(p)
            texts = rig.page.evaluate(VISIBLE_TEXT)
            iso = [t for t in texts if ISO_RE.search(t)]
            check(not iso, f'{tz}/{shape}: ISO text drawn {iso[:2]}')
            span = s('Cycle_LegendAPart', '1/01/2025', '31/03/2025')
            check(any(span in l for l in p['legend']), f'{tz}/{shape}: legend {p["legend"]} wants {span!r}')
            # the Mon panel's last point: Monday 31 Mar 2025
            mon_pts = [i for i, m in enumerate(rig.page.evaluate("() => Array.from(document.querySelectorAll('.st-cycle-root .st-cycle-point')).map(e => e.getAttribute('aria-label'))")) if m.startswith('Mon, ')]
            tip = rig.page.evaluate(TIP_POINT, mon_pts[-1])
            items = dict(tip['items'])
            check(items.get('Date') == '31/03/2025' and items.get('Sum of Sales') == f'{sales(date(2025, 3, 31)):,}', f'{tz}/{shape}: tooltip {tip["items"]}')
            check(tip['label'] == f'Mon, 31/03/2025: {sales(date(2025, 3, 31)):,}', f'{tz}/{shape}: point label {tip["label"]!r}')
            seen.append(f'{tz[:3]}/{shape[:3]}')
        p = rig.mount(owner_fixture(), obj('tableRows'), vp=(900, 520), tz=tz)
        healthy(p)
        head = rig.page.evaluate("() => Array.from(document.querySelectorAll('.st-cycle-rows-hcell')).map(e => e.textContent)")
        check(head[1] == s('Cycle_HeadSpan', '1/01/2025', '31/03/2025') and head[2:] == [s('Cycle_HeadAverage'), s('Cycle_HeadLatest'), s('Cycle_HeadDiff', s('Cycle_HeadLatest'))],
              f'{tz}: B header {head}')
    return f'pure formats + local day in {len(TZS)} zones; no ISO text, legend/tooltip/aria dates d/MM/yyyy in {len(seen)} zone x shape mounts; B header'


def share_expect(row='Weekday'):
    """Per month: each weekday's share of that month's total, as 0.0% text (computed here, from the data)."""
    out = {}
    for m in (1, 2, 3):
        ds = [d for d in OWNER_DAYS if d.month == m]
        total = sum(sales(d) for d in ds)
        for w in range(7):
            part = sum(sales(d) for d in ds if d.weekday() == w)
            out[(WD[w], m)] = ref.fmt_pct1(Fraction(part, total))
    return out


@case('RE2', 'Share-of-month bars on daily dates under Weekday: periods are local calendar months, shares are the reference, in three zones and both row orders')
def re2(rig):
    want = share_expect()
    months = {1: 'Jan 2025', 2: 'Feb 2025', 3: 'Mar 2025'}
    for tz in TZS:
        for major in ('weekday', 'date'):
            p = rig.mount(owner_fixture(major=major), obj('shareOfMonthBars'), vp=(900, 520), tz=tz)
            healthy(p)
            labels = [m['label'] for m in p['marks'] if m['kind'] == 'point']
            check(len(labels) == 21, f'{tz}/{major}: {len(labels)} bars (want 7 x 3); empty {p["empty"]!r}')
            got = {}
            for l in labels:
                mm = re.fullmatch(r'(\w{3}), (\w{3} \d{4}): (.*)', l)
                check(mm, f'bar label {l!r}')
                got[(mm.group(1), [k for k, v in months.items() if v == mm.group(2)][0])] = mm.group(3)
            check(got == want, f'{tz}/{major}: shares differ, e.g. {[(k, got.get(k), v) for k, v in want.items() if got.get(k) != v][:3]}')
    p = rig.mount(owner_fixture(row='MonthOfYear'), obj('shareOfMonthBars'), vp=(900, 520), tz='Australia/Adelaide')
    check(not p['cycle'] and p['empty'] == s('Cycle_Share_NoPeriods', 'MonthOfYear'), f'MonthOfYear rows: {p["empty"]!r}')
    return f'21 bars = reference in {len(TZS)} zones x 2 row orders; MonthOfYear rows keep "No complete period" (one month per panel)'


PATHS = """() => Array.from(document.querySelectorAll('.st-cycle-panel')).map(p => ({ label: p.getAttribute('aria-label'),
  paths: Array.from(p.querySelectorAll('.st-cycle-line')).map(l => l.getAttribute('d')), dots: p.querySelectorAll('.st-cycle-isolated').length,
  figure: (p.querySelector('.st-cycle-panel-figure') || {}).textContent }))"""


@case('RE3', 'lines, not dots, and Mon..Sun "Model order" for both Desktop row orders; Latest is each panel\'s own last reading; order recovered from monthly data')
def re3(rig):
    shapes = {}
    for major in ('weekday', 'date'):
        for shape in ('isolocal', 'local'):
            p = rig.mount(owner_fixture(major=major, shape=shape), obj(), vp=(900, 520), tz='Australia/Adelaide')
            healthy(p)
            ps = rig.page.evaluate(PATHS)
            check([x['label'] for x in ps] == WD, f'{major}/{shape}: panel order {[x["label"] for x in ps]}')
            for x in ps:
                n = sum(1 for d in OWNER_DAYS if WD[d.weekday()] == x['label'])
                check(len(x['paths']) == 1 and x['paths'][0].count('L') == n - 1 and x['dots'] == 0, f'{major}/{shape} {x["label"]}: {len(x["paths"])} paths, {x["paths"][0].count("L") if x["paths"] else 0} segments (want {n - 1}), {x["dots"]} dots')
                last = max(d for d in OWNER_DAYS if WD[d.weekday()] == x['label'])
                check(x['figure'] == f'{sales(last):,}', f'{major}/{shape} {x["label"]}: figure {x["figure"]!r} want {sales(last):,} ({last})')
            shapes[(major, shape)] = ps
    # Table rows, date-major (the re-bound shape): one joined line per row too
    p = rig.mount(owner_fixture(major='date'), obj('tableRows'), vp=(900, 520), tz='Australia/Adelaide')
    healthy(p)
    rl = rig.page.evaluate("""() => Array.from(document.querySelectorAll('.st-cycle-row')).map(r => ({ paths: Array.from(r.querySelectorAll('.st-cycle-line')).map(l => l.getAttribute('d')), dots: r.querySelectorAll('.st-cycle-isolated').length }))""")
    check(len(rl) == 7 and all(len(x['paths']) == 1 and x['paths'][0].count('L') >= 11 and x['dots'] == 0 for x in rl), f'Table rows date-major: {[(len(x["paths"]), x["paths"][0].count("L") if x["paths"] else 0, x["dots"]) for x in rl]}')
    first = shapes[('weekday', 'isolocal')]
    check(all(v == first for v in shapes.values()), 'the same data in another row order or date shape draws different lines')
    # monthly buckets delivered date-major, the model sorting weekdays Sunday first: the order is read off the rows
    sun_first = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
    rows = [{'day': d, 'month': '@@date:' + m, 'v': 100 + 3 * k + j} for k, m in enumerate(MONTHS[:4]) for j, d in enumerate(sun_first)]
    r = build(fx(rows))
    check(r['ok'] and [x['label'] for x in r['model']['panels']] == sun_first and r['model']['orderSource'] == 'recovered', f'monthly date-major: {[x["label"] for x in r["model"]["panels"]] if r["ok"] else r}')
    agree(fx(rows), 'monthly date-major')
    o = build(owner_fixture(major='date', shape='isolocal'))
    check(o['ok'] and o['model']['orderSource'] == 'calendar' and o['model']['partitioned'], f'owner date-major: {o["model"]["orderSource"] if o["ok"] else o}')
    w = build(owner_fixture(major='weekday', shape='isolocal'))
    check(w['ok'] and w['model']['orderSource'] == 'delivered', f'owner weekday-major: {w["model"]["orderSource"] if w["ok"] else w}')
    return '7 panels Mon..Sun, one joined line each (12-13 readings), figures = own latest, identical across 4 shapes; Sun-first recovered from monthly rows'


GATE_JS = """() => { const out = { scroll: [], clipped: [], scrollable: [] };
  const c = document.querySelector('.sparkline-table-container'); let e = c;
  while (e) { if (e.scrollHeight > e.clientHeight + 0.5 || e.scrollWidth > e.clientWidth + 0.5) out.scroll.push((e.className || e.tagName) + ' ' + e.scrollWidth + 'x' + e.scrollHeight + '>' + e.clientWidth + 'x' + e.clientHeight); e = e.parentElement; }
  for (const x of c.querySelectorAll('*')) { const cs = getComputedStyle(x);
    if ((/(auto|scroll)/.test(cs.overflowY) && x.scrollHeight > x.clientHeight + 0.5) || (/(auto|scroll)/.test(cs.overflowX) && x.scrollWidth > x.clientWidth + 0.5) || /scroll/.test(cs.overflowY + cs.overflowX)) out.scrollable.push(x.className.baseVal !== undefined ? x.className.baseVal : x.className); }
  const root = document.querySelector('.st-cycle-root'); if (root) { const rr = root.getBoundingClientRect();
    for (const x of root.querySelectorAll('.st-cycle-panel, .st-cycle-row, .st-cycle-pager, .st-cycle-title, .st-cycle-legend, .st-cycle-notice')) { const b = x.getBoundingClientRect();
      if (b.width === 0 && b.height === 0) continue; if (getComputedStyle(x).display === 'none') continue;
      if (b.top < rr.top - 0.5 || b.bottom > rr.bottom + 0.5 || b.left < rr.left - 0.5 || b.right > rr.right + 0.5) out.clipped.push(x.className + ' ' + Math.round(b.bottom) + '>' + Math.round(rr.bottom)); } }
  const t = document.querySelector('.st-cycle-title'); out.title = t ? { h: t.clientHeight, lh: parseFloat(getComputedStyle(t).lineHeight) || parseFloat(getComputedStyle(t).fontSize) * 1.3, sw: t.scrollWidth, cw: t.clientWidth, title: t.title } : null;
  const cue = document.querySelector('.st-cycle-pager .st-cycle-rows-cue'); out.cue = cue ? cue.textContent : null;
  out.visible = Array.from(document.querySelectorAll('.st-cycle-panel, .st-cycle-row')).filter(x => getComputedStyle(x).display !== 'none').length;
  out.shed = Array.from(document.querySelectorAll('.st-cycle-shed')).length;
  out.desc = (document.querySelector('[aria-description]') || { getAttribute: () => null }).getAttribute('aria-description');
  return out; }"""


@case('RE4', 'no scrollable box at the Desktop sizes (560x233, 400x300, 300x200, 200x150, 90x60): key and notices shed into tooltip and description, then panels page; title one line; a card with no room for one readable panel draws none and no pager (R3a)')
def re4(rig):
    title = {'titleSettings': {'showTitle': True, 'titleText': 'Codex Sparkline Table'}}
    done = []
    for style in STYLES:
        for vp in ((560, 233), (400, 300), (300, 200), (200, 150), (90, 60)):
            p = rig.mount(owner_fixture(), dict(obj(style), **title), vp=vp, tz='Australia/Adelaide')
            healthy(p)
            r = rig.page.evaluate(GATE_JS)
            check(not r['scroll'] and not r['scrollable'] and not r['clipped'], f'{style} {vp}: scroll {r["scroll"][:2]} scrollable {r["scrollable"][:2]} clipped {r["clipped"][:2]}')
            check(r['title'] and r['title']['h'] <= r['title']['lh'] * 1.5 and r['title']['title'] == 'Codex Sparkline Table', f'{style} {vp}: title {r["title"]}')
            n = 7
            if r['visible'] == 0:
                # fix round 3 (ruling R3a): RB4 is a constraint, so a card with no room for one readable panel or row
                # draws none, and a pager over nothing would page nothing
                check(not r['cue'], f'{style} {vp}: nothing drawn, yet pager {r["cue"]!r}')
            elif r['visible'] < n:
                unit = 'Rows' if style == 'tableRows' else 'Panels'
                check(r['cue'] and re.fullmatch(unit + r' 1–\d+ of 7', r['cue']), f'{style} {vp}: {r["visible"]} of 7 shown, pager {r["cue"]!r}')
                # turn the pages: every row / panel is reachable
                shown = r['visible']
                for _ in range(8):
                    rig.page.evaluate("() => document.querySelectorAll('.st-cycle-pager-button')[1].click()")
                    q = rig.page.evaluate(GATE_JS)
                    check(not q['scroll'] and not q['scrollable'] and not q['clipped'], f'{style} {vp} paged: {q}')
                    if q['cue'].endswith('of 7') and q['cue'].split('–')[1].startswith('7 '):
                        break
                check(q['cue'].split('–')[1].startswith('7 '), f'{style} {vp}: last page cue {q["cue"]!r}')
            if r['shed']:
                check(r['desc'] and len(r['desc']) > 10, f'{style} {vp}: shed text not in the accessible description ({r["desc"]!r})')
            if r['shed'] and r['visible']:
                tip = rig.act(0, 'mousemove')['tip']
                check(tip and any(k == s('Cycle_Tip_Key') for k, _ in tip[-1]['items']), f'{style} {vp}: shed key not in the tooltip {tip[-1]["items"] if tip else None}')
            done.append(f'{style[:4]}{vp[0]}x{vp[1]}:{r["visible"]}/7{"+shed" if r["shed"] else ""}')
    return ' '.join(done)


@case('RE5', 'B header: the Row Category display name as spelled ("MonthOfYear"), not upper-cased, never cut (700x400, 560x233; 400x300 stacks)')
def re5(rig):
    out, sided = [], 0
    for vp in ((700, 400), (560, 233), (400, 300)):
        p = rig.mount(owner_fixture(row='MonthOfYear', major='weekday'), obj('tableRows'), vp=vp, tz='Australia/Adelaide')
        healthy(p)
        h = rig.page.evaluate(TEXT_BOX, '.st-cycle-rows-hname')
        if not h:
            stacked = rig.page.evaluate(B_GEOM)
            check(stacked and all(g['stacked'] for g in stacked), f'{vp}: no name header and rows not stacked')
            out.append(f'{vp}: stacked rows, no name header cell')
            continue
        sided += 1
        first = h[0]
        check(first['text'] == 'MonthOfYear' and first['tt'] == 'none', f'{vp}: first header {first["text"]!r} text-transform {first["tt"]}')
        check(first['sw'] <= first['cw'] + 1 and first['sh'] <= first['h'] + 1, f'{vp}: header cut {first}')
        out.append(f'{vp}: {first["text"]!r} {first["lines"]} line(s)')
    check(sided >= 2, f'only {sided} side-by-side layouts measured')
    return '; '.join(out)


@case('RE6', 'a point tooltip is anchored on the point (not the pointer), inside the card, top row included; panel tooltips stay at the pointer, clamped to the card')
def re6(rig):
    p = rig.mount(owner_fixture(), obj(), vp=(560, 233), tz='Australia/Adelaide')
    healthy(p)
    n = rig.page.evaluate("() => document.querySelectorAll('.st-cycle-root .st-cycle-point').length")
    checked = 0
    for i in (0, n // 2, n - 1):
        t = rig.page.evaluate(TIP_POINT, i)
        check(t['shown'] and t['at'] and abs(t['at'][0] - t['centre'][0]) < 0.6 and abs(t['at'][1] - t['centre'][1]) < 0.6, f'point {i}: anchored {t["at"]} centre {t["centre"]} pointer {t["pointer"]}')
        l, tp, r_, b = t['card']
        check(l <= t['at'][0] <= r_ and tp <= t['at'][1] <= b, f'point {i}: anchor {t["at"]} outside the card {t["card"]}')
        checked += 1
    return f'{checked} points anchored on their centre inside the card'


KEY_JS = """([sel, key]) => { const e = document.querySelector(sel); e.focus(); let reached = false;
  const outer = ev => { reached = true; }; document.addEventListener('keydown', outer);
  const ev = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(ev);
  document.removeEventListener('keydown', outer); return { prevented: ev.defaultPrevented, propagated: reached }; }"""


@case('RC1', 'focus on a point shows its tooltip, blur hides it; Escape is consumed only when it dismisses a tooltip or a selection')
def rc1(rig):
    p = rig.mount(fixtures()['weekday'], obj())
    healthy(p)
    r = rig.page.evaluate("""() => { const rc = ST.instances.host.receipts; const pts = document.querySelectorAll('.st-cycle-point');
      const t0 = rc.tooltipShows.length, h0 = rc.tooltipHides; pts[0].focus();
      const shown = rc.tooltipShows.slice(t0).map(t => t.items); const afterFocus = rc.tooltipHides - h0; pts[0].blur();
      return { shown, afterFocus, hid: rc.tooltipHides - h0 - afterFocus }; }""")
    check(len(r['shown']) == 1 and dict(r['shown'][0]).get('Month') == month_label(MONTHS[0]) and r['hid'] >= 1, f'focus/blur tooltip {r}')
    rig.page.evaluate("() => document.querySelectorAll('.st-cycle-point')[0].focus()")
    e1 = rig.page.evaluate(KEY_JS, ['.st-cycle-point', 'Escape'])
    check(e1['prevented'] and not e1['propagated'], f'Escape with a tooltip up: {e1}')
    e2 = rig.page.evaluate(KEY_JS, ['.st-cycle-point', 'Escape'])
    check(not e2['prevented'] and e2['propagated'], f'Escape with nothing to dismiss must propagate: {e2}')
    rig.act(panel_marks(p)[1][0])
    e3 = rig.page.evaluate(KEY_JS, ['.st-cycle-panel-select, .st-cycle-row-label[role=button]', 'Escape'])
    clears = rig.page.evaluate('() => ST.instances.host.receipts.clearCalls')
    check(e3['prevented'] and clears >= 1, f'Escape with a selection: {e3}, clears {clears}')
    return f'focus shows / blur hides; Escape consumed {e1["prevented"]}, then propagates {e2["propagated"]}; with selection consumed'


@case('RC2', 'labelled non-interactive panel group, separate panel control and point controls, no button in a button; menu identity')
def rc2(rig):
    for style in STYLES:
        p = rig.mount(fixtures()['weekday'], obj(style))
        healthy(p)
        r = rig.page.evaluate("""() => ({ nested: document.querySelectorAll('.st-cycle-root [role=button] [role=button], .st-cycle-root [role=button] [tabindex]').length,
          groups: Array.from(document.querySelectorAll('.st-cycle-panel, .st-cycle-row')).map(g => [g.getAttribute('role'), g.getAttribute('aria-label'), g.hasAttribute('tabindex'),
            g.querySelectorAll(':scope [role=button]:not(.st-cycle-point)').length]) })""")
        check(r['nested'] == 0, f'{style}: {r["nested"]} controls nested inside a button')
        check(all(g[0] == 'group' and g[1] and not g[2] and g[3] == 1 for g in r['groups']), f'{style}: groups {r["groups"][:2]}')
    single = fx([{'day': d, 'month': '@@date:' + MONTHS[0], 'v': 10 + i} for i, d in enumerate(WEEKDAYS)])
    p = rig.mount(single, obj())
    res = rig.act(panel_marks(p)[2][0], 'contextmenu')
    check(res['menu'] and res['menu'][0]['keys'] == ['t.day#2'], f'single-row panel menu {res["menu"]}')
    p = rig.mount(fixtures()['weekday'], obj())
    res = rig.act(panel_marks(p)[2][0], 'contextmenu')
    check(res['menu'] and res['menu'][0]['empty'], f'multi-row panel menu {res["menu"]}')
    return 'A/B/C: role=group panels with a label and one control each, no nesting; menu real id for 1 row, empty otherwise'


@case('RC3', 'mixed keyboard and pointer: Escape dismisses a hover tooltip first, then the selection, then reaches the host (A, B, C)')
def rc3(rig):
    sel = '.st-cycle-panel-select, .st-cycle-row-label[role=button]'
    rc = "() => { const r = ST.instances.host.receipts; return [r.tooltipShows.length, r.tooltipHides, r.clearCalls]; }"
    at = "(k) => { const b = document.querySelectorAll('.st-cycle-point')[k].getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }"
    out = {}
    for style in STYLES:
        p = rig.mount(fixtures()['weekday'], obj(style), vp='wide')
        healthy(p)
        rig.page.focus(sel)
        s0, h0, c0 = rig.page.evaluate(rc)
        rig.page.mouse.move(*rig.page.evaluate(at, 3))
        s1, h1, _ = rig.page.evaluate(rc)
        e1 = rig.page.evaluate(KEY_JS, [sel, 'Escape'])
        _, h2, _ = rig.page.evaluate(rc)
        check(s1 > s0 and e1['prevented'] and not e1['propagated'] and h2 > h1,
              f'{style}: hover tooltip over a focused control: shows {s1 - s0}, Escape {e1}, hides {h2 - h1}')
        e2 = rig.page.evaluate(KEY_JS, [sel, 'Escape'])
        check(e2['propagated'] and not e2['prevented'], f'{style}: nothing left to dismiss, Escape must reach the host: {e2}')
        rig.act(panel_marks(p)[1][0])
        rig.page.mouse.move(*rig.page.evaluate(at, 5))
        _, h3, c3 = rig.page.evaluate(rc)
        e3 = rig.page.evaluate(KEY_JS, [sel, 'Escape'])
        _, h4, c4 = rig.page.evaluate(rc)
        check(e3['prevented'] and h4 > h3 and c4 == c3, f'{style}: tooltip first: {e3}, hides {h4 - h3}, clears {c4 - c3}')
        e4 = rig.page.evaluate(KEY_JS, [sel, 'Escape'])
        _, _, c5 = rig.page.evaluate(rc)
        check(e4['prevented'] and c5 == c4 + 1, f'{style}: then the selection: {e4}, clears {c5 - c4}')
        e5 = rig.page.evaluate(KEY_JS, [sel, 'Escape'])
        check(e5['propagated'], f'{style}: then the host: {e5}')
        out[style] = 'tooltip, selection, host'
    return f'{out}'


@case('RD2', 'oracle self-test: cardinality, finiteness, tiny-value, share-origin, domain-order and numeric-order injections are all caught; [2,10] sorts numerically')
def rd2(rig):
    import copy
    tiny = fx(mon([3e-14, 1e-14]) + mon([2e-14, 4e-14], day='Tue'))
    prod, want = agree(tiny, 'tiny')
    caught = {}
    bad = copy.deepcopy(prod)
    bad['model']['panels'][0]['cells'].pop()
    caught['cardinality'] = bool(compare(bad, want))
    bad = copy.deepcopy(prod)
    bad['model']['panels'][0]['mean'] = '@@NaN'
    caught['finiteness'] = bool(compare(bad, want))
    bad = copy.deepcopy(prod)
    bad['model']['panels'][0]['cells'][1]['value'] = 0
    caught['tiny->0'] = bool(compare(bad, want))
    bad = copy.deepcopy(prod)
    bad['model']['shares']['totals'].pop()
    caught['shares-cardinality'] = bool(compare(bad, want))
    share = fx(mon([10, 20, 30]) + mon([30, 20, 10], day='Tue'))
    sprod, swant = agree(share, 'share-origin')
    bad = copy.deepcopy(sprod)
    bad['model']['shares']['domain'][0] = 0.75
    caught['share-origin'] = bool(compare(bad, swant))
    bad = copy.deepcopy(sprod)
    bad['model']['shares']['domain'] = [bad['model']['shares']['domain'][1], 0]
    caught['share-domain-order'] = bool(compare(bad, swant))
    bad = copy.deepcopy(sprod)
    bad['model']['domain'] = list(reversed(bad['model']['domain']))
    caught['domain-order'] = bool(compare(bad, swant))
    numeric = {'columns': [{'key': 'day', 'roles': ['rowCategory'], 'place': 'category', 'type': 'numeric', 'name': 'Store'}] + columns()[1:],
               'rows': [{'day': 10, 'month': '@@date:' + MONTHS[0], 'v': 1}, {'day': 2, 'month': '@@date:' + MONTHS[0], 'v': 2}]}
    prod, want = agree(numeric, 'numeric-asc', panelOrder='ascending')
    check([p['label'] for p in prod['model']['panels']] == ['2', '10'], f"ascending numeric {[p['label'] for p in prod['model']['panels']]}")
    bad = copy.deepcopy(prod)
    bad['model']['panels'].reverse()
    caught['numeric-order'] = bool(compare(bad, want))
    check(all(caught.values()), f'injections not caught: {[k for k, v in caught.items() if not v]}')
    return f'caught {sorted(caught)}; [10, 2] ascending -> [2, 10]'


@case('RD3', 'archive-only checks resolve the base commit by sha, never by the branch name')
def rd3(rig):
    srcs = {'tests/cycle_tests.py': (HERE / 'cycle_tests.py').read_text(), 'tests/schema_check.cjs': (HERE / 'schema_check.cjs').read_text(),
            'tests/pane_check.py': (HERE / 'pane_check.py').read_text(), 'tests/package_check.sh': (HERE / 'package_check.sh').read_text()}
    m = 'ma' + 'in'  # spelled apart so this pattern never matches its own source line
    pattern = '|'.join([r"""['"]""" + m + ':', r"\|\|\s*'" + m + "'", "rev-parse', '" + m + "'", "archive', '" + m + "'", 'build_copy ' + m + ' ' + m])
    by_name = {k: re.findall(pattern, v) for k, v in srcs.items()}
    check(not any(by_name.values()), f'branch-name references {by_name}')
    check(all(BASE_SHA in v for v in srcs.values()), 'a check does not carry the base sha')
    got = subprocess.run(['git', 'cat-file', '-t', BASE_SHA], capture_output=True, text=True, cwd=REPO).stdout.strip()
    check(got == 'commit', f'base sha {BASE_SHA[:7]} not a commit here: {got!r}')
    return f'4 checks pinned to {BASE_SHA[:7]}; no branch-name reference'


N_CASES = 34 + 20 + 4 + 1 + 6  # base, fix round 1, fix round 2, fix round 3, Desktop fix round 1 (RE1-RE6)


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
    gid = lambda cid: cid[:2] if cid[0] == 'R' else cid[0]  # noqa: E731  R-cases group by fix-round area (RA, RB, RC, RD)
    order = ['B', 'L', 'S', 'RA', 'RB', 'RC', 'RD', 'RE']
    groups = ', '.join(f"{g} {sum(1 for r in results if gid(r['id']) == g and r['passed'])}/{sum(1 for r in results if gid(r['id']) == g)}" for g in order if any(gid(r['id']) == g for r in results))
    print(f"CYCLE CASES: {passed}/{len(results)} passed ({groups})")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1) + '\n')
    sys.exit(0 if passed == len(results) and results else 1)


if __name__ == '__main__':
    main()
