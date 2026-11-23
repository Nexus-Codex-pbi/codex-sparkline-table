#!/usr/bin/env python3
"""Content padding cases (2026-11-16, object `contentPadding`: top/right/bottom/left, 0..64 px).

  T1 P01-P03  absent (and an empty object) == the pre-change head (PRE_SHA) for Table; for Cycle == every side saved
              at its automatic value (Desktop fix round 1 changed Cycle drawing), DOM and PNG, every Table and Cycle
              fixture / mode / size / theme the existing suites cover
  T2 P04-P07  each side, each mode: N px (0, 8, 32) moves that content edge by exactly N relative to 0; the
              other three edges do not move
  T3 P08-P09  no content box crosses the padded box, no text clipped mid-glyph, at every overlap-suite size
              (Cycle) and both control sizes (Table) with padding 0 / 8 / 32
  T4 P10      right-click inside each of the four padding strips (32 px) and on the root reaches
              selectionManager.showContextMenu; a click there behaves as a click on empty space; root edge to edge
  T5 P11      starvation: saved sides yield (proportionally, floored) before the content box drops under the
              mode's minimum; automatic sides never move
  T6 P12      odd saved values: negative -> 0, > 64 -> 64, fractions round, NaN / Infinity / text / null -> AUTO
  T7 P13      composition with tableSettings.sidePadding and columnResize.insetLeft/insetRight: a saved side
              replaces, never adds; the outer edge drag writes the side that owns the edge
     P14      the pane card: names from stringResources, values = what the visual uses, capabilities entries

Expected values are literals or computed here from the stated rule, never read from the production module.
The pre-change bundle is built from `git archive PRE_SHA` (by sha, like pane_check) into $ST_OUT/pre-pad.

  ST_OUT=/tmp/st-padding/dev node tests/build.cjs && ST_OUT=/tmp/st-padding/dev python3 tests/padding_tests.py
      [--only P04,P11] [--json OUT]
Prints "PADDING CASES: n/m passed"; exit 0 only when every selected case passes.
"""
import re
import argparse
import json
import math
from fractions import Fraction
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
from overlap_check import JS as OVERLAP_JS  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
# feat/cycle-plot head before Content padding, by sha: what "absent == unchanged" compares against
PRE_SHA = '7eb1c04627e5e273fbc41e2b84fcb3dce2ae6dfd'
STYLES = ('weekdayPanels', 'tableRows', 'shareOfMonthBars')
MODES = ('table',) + STYLES
SIDES = ('top', 'right', 'bottom', 'left')
OVERLAP_SIZES = ('narrow', 'wide', (360, 300), (1280, 720))
CYCLE_AUTO = {'top': 8, 'right': 12, 'bottom': 6, 'left': 12}
STR = render.strings()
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


def pad_obj(**sides):
    return {'contentPadding': dict(sides)}


def all_sides(n):
    return pad_obj(top=n, right=n, bottom=n, left=n)


def merge(*objs):
    out = {}
    for o in objs:
        out = render.deep_merge(out, o)
    return out


def mode_fixture(mode):
    """(fixture, objects) for a mode: Table uses the legacy 'multi' fixture, Cycle the weekday fixture."""
    if mode == 'table':
        return render.load_fixtures()['multi'], {}
    return cycle_fixtures()['weekday'], cycle_objects(mode)


# ─── page helpers ────────────────────────────────────────────────

EDGES_JS = """() => {
  const t = document.getElementById('host').getBoundingClientRect();
  const rel = b => ({ top: b.top - t.top, left: b.left - t.left, right: t.right - b.right, bottom: t.bottom - b.bottom });
  const root = document.querySelector('.st-cycle-root');
  if (root) {
    const kids = Array.from(root.children).map(e => e.getBoundingClientRect()).filter(r => r.width || r.height);
    return rel({ top: Math.min(...kids.map(r => r.top)), bottom: Math.max(...kids.map(r => r.bottom)),
                 left: Math.min(...kids.map(r => r.left)), right: Math.max(...kids.map(r => r.right)) });
  }
  const card = document.querySelector('.sparkline-table-container');
  const vp = document.querySelector('.st-content-viewport');
  const table = card.querySelector('table').getBoundingClientRect();
  const first = (card.querySelector('.sparkline-table-title') || card.querySelector('table')).getBoundingClientRect();
  // bottom: the viewport's edge when there is one; otherwise the card's content edge (Table top/bottom are 0)
  const cr = card.getBoundingClientRect(), cs = getComputedStyle(card);
  const bottom = vp ? vp.getBoundingClientRect().bottom : cr.bottom - parseFloat(cs.borderBottomWidth) - parseFloat(cs.paddingBottom);
  return rel({ top: first.top, left: table.left, right: table.right, bottom });
}"""

PADS_JS = """() => {
  const root = document.querySelector('.st-cycle-root');
  const el = root || document.querySelector('.sparkline-table-container');
  const s = getComputedStyle(el);
  return { top: parseFloat(s.paddingTop), right: parseFloat(s.paddingRight), bottom: parseFloat(s.paddingBottom),
           left: parseFloat(s.paddingLeft), viewport: !!document.querySelector('.st-content-viewport'), cycle: !!root,
           W: (document.querySelector('.sparkline-table-container')).clientWidth,
           H: (document.querySelector('.sparkline-table-container')).clientHeight };
}"""

# T3 Cycle: every rendered box (scrolled parts clipped to their scroller, as overlap_check does) inside the
# padded box = the card's padding box inset by the root's computed padding. SVG <g> groups are skipped (their box
# is the union of their children, which are checked). A point marker (.st-cycle-point) is centred on its datum, so
# the renderer lets it overhang its plot by up to its own radius; that overhang predates Content padding (measured
# 2026-11-16: 1.0-1.3 px past the root's content box at the default 12 px in weekdayPanels 1280x720), so it is
# allowed up to half the marker's width and COUNTED (markerOverhangs), never silently dropped.
CYCLE_CROSS_JS = """() => {
  const card = document.querySelector('.sparkline-table-container');
  const root = document.querySelector('.st-cycle-root');
  if (!root) return { problems: ['no cycle root'], boxes: 0 };
  const c = card.getBoundingClientRect(), cs = getComputedStyle(card), rs = getComputedStyle(root);
  const pl = c.left + parseFloat(cs.borderLeftWidth), pt = c.top + parseFloat(cs.borderTopWidth);
  const box = { left: pl + parseFloat(rs.paddingLeft), top: pt + parseFloat(rs.paddingTop),
                right: pl + card.clientWidth - parseFloat(rs.paddingRight), bottom: pt + card.clientHeight - parseFloat(rs.paddingBottom) };
  const problems = []; let boxes = 0, markerOverhangs = 0;
  for (const e of root.querySelectorAll('*')) {
    if (e.tagName.toLowerCase() === 'g') continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    let v = { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    const sc = e.closest('.st-cycle-plot, .st-cycle-rows-body');
    if (sc && sc !== e) {
      const s = sc.getBoundingClientRect();
      if (r.bottom <= s.top || r.top >= s.bottom) continue;
      v = { left: r.left, right: r.right, top: Math.max(r.top, s.top), bottom: Math.min(r.bottom, s.bottom) };
    }
    boxes++;
    const over = Math.max(box.left - v.left, v.right - box.right, box.top - v.top, v.bottom - box.bottom);
    if (over > 0.5 && e.classList.contains('st-cycle-point') && over <= Math.min(r.width, r.height) / 2 + 0.5) { markerOverhangs++; continue; }
    if (over > 0.5) {
      const name = (e.getAttribute('class') || e.tagName);
      problems.push('crosses ' + name.slice(0, 30) + ' ' + JSON.stringify([v.left - box.left, box.right - v.right, v.top - box.top, box.bottom - v.bottom].map(n => Math.round(n * 10) / 10)));
    }
  }
  return { problems: problems.slice(0, 6), crossings: problems.length, boxes, markerOverhangs };
}"""

# T3 Table: the scroll viewport IS the padded box; a table that does not scroll sideways stays inside it; any
# clipped text ends in an ellipsis (never clipped mid-glyph)
TABLE_CROSS_JS = """() => {
  const card = document.querySelector('.sparkline-table-container');
  const problems = [];
  if (!card) return { problems: ['no table container'], boxes: 0 };
  const c = card.getBoundingClientRect(), cs = getComputedStyle(card);
  const pl = c.left + parseFloat(cs.borderLeftWidth), pt = c.top + parseFloat(cs.borderTopWidth);
  const box = { left: pl + parseFloat(cs.paddingLeft), top: pt + parseFloat(cs.paddingTop),
                right: pl + card.clientWidth - parseFloat(cs.paddingRight), bottom: pt + card.clientHeight - parseFloat(cs.paddingBottom) };
  const vp = card.querySelector('.st-content-viewport');
  if (vp) {
    const v = vp.getBoundingClientRect();
    const d = [v.left - box.left, box.right - v.right, v.top - box.top, box.bottom - v.bottom];
    if (d.some(x => Math.abs(x) > 0.5)) problems.push('viewport is not the padded box ' + JSON.stringify(d.map(n => Math.round(n * 10) / 10)));
  }
  // Desktop fix round 2: the rows live in the body table, inside .st-table-body (the scroller)
  const table = card.querySelector('.st-table-body > table') || card.querySelector('table');
  let boxes = 0;
  if (table) {
    // behavioural, not by class name: the nearest ancestor that clips the table (overflow not visible) must clip
    // at the padded box, or rows show through the padding strips (a renamed / unstyled viewport leaves the card,
    // whose clip edge is its padding box, as the clipper)
    let clip = table.parentElement;
    while (clip && clip !== card && getComputedStyle(clip).overflowY === 'visible') clip = clip.parentElement;
    if (clip) {
      const k = clip.getBoundingClientRect(), ks = getComputedStyle(clip);
      const kb = { left: k.left + parseFloat(ks.borderLeftWidth), top: k.top + parseFloat(ks.borderTopWidth),
                   right: k.left + parseFloat(ks.borderLeftWidth) + clip.clientWidth, bottom: k.top + parseFloat(ks.borderTopWidth) + clip.clientHeight };
      if (clip === card) { kb.right = kb.left + card.clientWidth; kb.bottom = kb.top + card.clientHeight; }
      const dk = [kb.left - box.left, box.right - kb.right, kb.top - box.top, box.bottom - kb.bottom];
      if (dk[2] < -0.5 || dk[3] < -0.5) problems.push('rows clip outside the padded box ' + JSON.stringify(dk.map(n => Math.round(n * 10) / 10)));
    }
    const scroller = card.querySelector('.st-table-body') || vp || card;
    const t = table.getBoundingClientRect();
    if (scroller.scrollWidth <= scroller.clientWidth + 1 && (t.left < box.left - 0.5 || t.right > box.right + 0.5)) problems.push('table crosses the padded box sideways');
    if (t.top < box.top - 0.5) problems.push('table above the padded box');
    for (const e of card.querySelectorAll('th, td, span, div')) {
      if (!Array.from(e.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) continue;
      boxes++;
      const s = getComputedStyle(e);
      if (e.scrollWidth > e.clientWidth + 1 && s.overflow === 'hidden' && s.textOverflow !== 'ellipsis') problems.push('clipped mid-glyph "' + e.textContent.slice(0, 20) + '"');
    }
  }
  return { problems: problems.slice(0, 6), crossings: problems.length, boxes };
}"""

STRIPS_JS = """([pad]) => {
  const inst = ST.instances.host, rc = inst.receipts;
  const t = inst.root.getBoundingClientRect();
  const ts = getComputedStyle(inst.root);
  const card = document.querySelector('.sparkline-table-container').getBoundingClientRect();
  const edge = { targetPadding: ts.padding, targetMargin: ts.margin,
                 cardMatchesTarget: [card.left - t.left, card.top - t.top, t.right - card.right, t.bottom - card.bottom].every(d => Math.abs(d) < 0.5) };
  const h = pad / 2;
  const points = { top: [t.left + t.width / 2, t.top + h], right: [t.right - h, t.top + t.height / 2],
                   bottom: [t.left + t.width / 2, t.bottom - h], left: [t.left + h, t.top + t.height / 2] };
  const out = {};
  for (const [side, [x, y]] of Object.entries(points)) {
    const el = document.elementFromPoint(x, y);
    const m0 = rc.contextMenus.length, c0 = rc.clearCalls, s0 = rc.selectCalls.length;
    if (el) el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: x, clientY: y, view: window }));
    const m1 = rc.contextMenus.length;
    if (el) el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y, view: window }));
    out[side] = { el: el ? (el.getAttribute('class') || el.tagName) : null, inside: !!el && inst.root.contains(el),
                  menus: m1 - m0, empty: m1 > m0 ? rc.contextMenus[m1 - 1].empty : null,
                  clears: rc.clearCalls - c0, selects: rc.selectCalls.length - s0 };
  }
  // the root itself, and a click on plain empty space (the card element) as today's reference behaviour
  const m0 = rc.contextMenus.length;
  inst.root.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: t.left + 1, clientY: t.top + 1, view: window }));
  out.root = { menus: rc.contextMenus.length - m0 };
  const c0 = rc.clearCalls, s0 = rc.selectCalls.length;
  document.querySelector('.sparkline-table-container').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
  out.emptySpaceClick = { clears: rc.clearCalls - c0, selects: rc.selectCalls.length - s0 };
  return { edge, out };
}"""


class Rig:
    def __init__(self, browser, bundle):
        self.browser, self.bundle = browser, bundle
        self.ctx = None

    def mount(self, fixture, objects=None, theme='light', vp='wide', bundle=None, **extra):
        self.close()
        config = render.config_for(fixture, theme, vp, objects or {}, extra)
        self.ctx, self.page, self.errors = render.make_page(self.browser, config['width'], config['height'], bundle or self.bundle)
        # JSON cannot carry NaN / Infinity: decode the harness tags ('@@NaN', '@@Inf', ...) inside saved objects too
        self.page.evaluate("""c => { const walk = o => { for (const k of Object.keys(o)) {
            if (o[k] && typeof o[k] === 'object') walk(o[k]); else o[k] = ST.decode(o[k]); } };
            walk(c.objects || {}); return ST.mountVisual(c); }""", config)
        self.page.evaluate('ST.settle()')
        failed = self.page.evaluate('ST.instances.host.receipts.failed')
        check(not self.errors, f'page errors {self.errors}')
        check(not failed, f'renderingFailed {failed}')
        return self

    def ev(self, js, arg=None):
        return self.page.evaluate(js, arg) if arg is not None else self.page.evaluate(js)

    def close(self):
        if self.ctx:
            self.ctx.close()
            self.ctx = None


def pre_bundle():
    """The pre-change head's bundle, built from git archive PRE_SHA with this harness's build.cjs."""
    out = render.OUT_ROOT / 'pre-pad'
    bundle = out / 'bundle' / 'visual.js'
    stamp = out / 'source-sha.txt'
    if bundle.exists() and stamp.exists() and stamp.read_text().strip() == PRE_SHA:
        return bundle
    src = render.OUT_ROOT / 'pre-pad-src'
    shutil.rmtree(src, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    src.mkdir(parents=True)
    archive = subprocess.run(['git', '-C', str(REPO), 'archive', PRE_SHA], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(src)], input=archive, check=True)
    os.symlink(REPO / 'node_modules', src / 'node_modules')
    subprocess.run(['node', str(src / 'tests' / 'build.cjs')], env=dict(os.environ, ST_OUT=str(out)), check=True, capture_output=True)
    out.mkdir(parents=True, exist_ok=True)
    stamp.write_text(PRE_SHA + '\n')
    return bundle


def snapshot(rig, fixture, objects, theme, vp, bundle, legacy=False):
    rig.mount(fixture, objects, theme, vp, bundle=bundle)
    dom = rig.ev('t => stLegacyView(t).dom', render.dom_transforms()) if legacy else rig.ev('stSerialize()')
    png = rig.page.screenshot()
    rig.close()
    return dom, png


# the Cycle fixtures that draw an empty state instead of a plot (C refuses a percentage / a negative measure)
EMPTY_AUTO = {'top': 20, 'right': 36, 'bottom': 20, 'left': 36}  # the empty / setup state's automatic distances (README)
CYCLE_EMPTY = {('shareOfMonthBars', 'mixed-sign'), ('shareOfMonthBars', 'percent')}


def cycle_auto(label):
    style, fname = label.split('/')[:2]
    return EMPTY_AUTO if (style, fname) in CYCLE_EMPTY else CYCLE_AUTO


def dom_lines_explained(label, a, b):
    """Fix round 1: a Table case listed by a registered 'dom-lines' group (a different calculation, e.g. exact
    totals on the extreme fixture) is the same as the pre-change head when every differing line, on either side,
    matches one of that group's patterns (the rule tests/legacy_compare.py applies under control.sh)."""
    import difflib
    parts = label.split('/')
    if parts[0] != 'table' or len(parts) < 4:
        return False
    case = '__'.join(parts[1:4])
    reg = json.loads((HERE / 'registered_deltas.json').read_text())
    # desk5: the registered dom-props value masks (T1b's table min-width, 33527c8) apply first, as under control.sh
    import legacy_view
    ra, rb = legacy_view.mask_props(a.splitlines(), PRE_SHA)[0], legacy_view.mask_props(b.splitlines(), PRE_SHA)[0]
    if ra == rb:
        return True
    for g in reg['groups']:
        if g.get('kind') != 'dom-lines' or case not in g.get('cases', []):
            continue
        pats = [re.compile(x) for x in g['lines']]
        bad = [ln for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ra, rb, autojunk=False).get_opcodes()
               if tag != 'equal' for ln in ra[i1:i2] + rb[j1:j2] if not any(p.search(ln.strip()) for p in pats)]
        if not bad:
            return True
    return False


def same_as_pre(rig, matrix, ref=None, dom=True, legacy=False):
    """matrix: [(label, fixture, objects_pre, objects_now, theme, vp)] -> (identical, total, differing labels).
    ref: the bundle objects_pre renders with (default: the pre-change head's). dom=False compares pixels only (a
    saved side writes its value inline, so the DOM differs by construction).
    legacy=True (Desktop fix round 2, Table vs the pre-change head): this build's DOM is read through the
    registered-delta legacy view (tests/registered_deltas.json) and its PNG is compared with this build's own
    render of objects_pre (the Table's pixel deltas against the certified build are bounded by
    tests/legacy_compare.py under control.sh, on these same 120 cases)."""
    pre = ref or pre_bundle()
    differ = []
    for label, fixture, before, now, theme, vp in matrix:
        a = snapshot(rig, fixture, before, theme, vp, pre)
        b = snapshot(rig, fixture, now, theme, vp, rig.bundle, legacy=legacy)
        if legacy:
            a = (a[0], snapshot(rig, fixture, before, theme, vp, rig.bundle)[1])
        if legacy and dom and a[0] != b[0] and dom_lines_explained(label, a[0], b[0]):
            a = (b[0], a[1])
        if (dom and a[0] != b[0]) or a[1] != b[1]:
            differ.append(label + (' dom' if dom and a[0] != b[0] else '') + (' png' if a[1] != b[1] else ''))
    return len(matrix) - len(differ), len(matrix), differ


def cycle_matrix(extra):
    out = []
    for style in STYLES:
        for fname, fx in cycle_fixtures().items():
            for theme in ('light', 'dark', 'hc'):
                for vp in OVERLAP_SIZES:
                    tag = vp if isinstance(vp, str) else 'x'.join(map(str, vp))
                    out.append((f'{style}/{fname}/{theme}/{tag}', fx, cycle_objects(style), merge(cycle_objects(style), extra), theme, vp))
    return out


def table_matrix(extra):
    out = []
    for name, fx, theme, vp in [(c[1], render.load_fixtures()[c[1]], c[2], c[3]) for c in render.case_matrix(render.baseline_fixtures())]:
        out.append((f'table/{name}/{theme}/{vp}', fx, {}, extra, theme, vp))
    return out


# ─── T1 ───────────────────────────────────────────────────────────

# Desktop fix round 1 (2026-11-19) changed what the Cycle plot draws (no scrollbar: shed / page / compact), so the
# pre-change head is no longer the Cycle reference. Cycle's padding neutrality is held instead by: absent (and the
# empty / unusable-only objects) == the same build with every side SAVED at Cycle's automatic 8 / 12 / 6 / 12, or the
# empty state's automatic values where C refuses the fixture (a
# different code path: saved sides replace the automatic ones), compared in pixels. Table stays against the pre-change
# head, DOM and PNG (P02, and P03's Table half).
@case('P01', 'T1 Cycle: contentPadding absent == every side saved at its automatic value (8/12/6/12), 3 styles x 7 fixtures x light/dark/hc x 4 sizes, PNG')
def p01(rig):
    matrix = [(label, fx, now, merge(now, pad_obj(**cycle_auto(label))), theme, vp) for label, fx, _, now, theme, vp in cycle_matrix({})]
    same, total, differ = same_as_pre(rig, matrix, ref=rig.bundle, dom=False)
    check(not differ, f'{len(differ)}/{total} differ: {differ[:6]}')
    return f'{same}/{total} identical (PNG; DOM differs only by the saved inline padding)'


@case('P02', 'T1 Table: contentPadding absent == pre-change head, 24 fixtures x (light/dark x narrow/wide + hc wide), DOM through the legacy view')
def p02(rig):
    same, total, differ = same_as_pre(rig, table_matrix({}), legacy=True)
    check(not differ, f'{len(differ)}/{total} differ: {differ[:6]}')
    return f'{same}/{total} identical (DOM through the legacy view; PNG held by control.sh)'


@case('P03', 'T1 an empty contentPadding object, and one carrying only unusable values: Table == pre-change head, Cycle == sides saved at automatic (light narrow)')
def p03(rig):
    results = []
    for extra in ({'contentPadding': {}}, pad_obj(top='12', left='@@NaN', right=None, bottom='@@Inf')):
        matrix = [m for m in table_matrix(extra) if m[0].endswith('/light/narrow')]
        same, total, differ = same_as_pre(rig, matrix, legacy=True)
        cyc = [(label, fx, merge(cycle_objects(label.split('/')[0]), pad_obj(**cycle_auto(label))), now, theme, vp)
               for label, fx, _, now, theme, vp in cycle_matrix(extra) if label.endswith('/light/narrow')]
        s2, t2, d2 = same_as_pre(rig, cyc, ref=rig.bundle, dom=False)
        same, total, differ = same + s2, total + t2, differ + d2
        check(not differ, f'{json.dumps(extra)}: {len(differ)}/{total} differ: {differ[:6]}')
        results.append(f'{same}/{total}')
    return f'empty object {results[0]} identical; unusable-only object {results[1]} identical'


# ─── T2 ───────────────────────────────────────────────────────────

# PA1: the default corner signature (Corner Brackets, both corners, 4 px stroke, no visual border) holds a saved side
# at least this far in, so a saved 0 sits 4 px in and a saved 8 / 32 sits at 8 / 32 (literal, from shared/cardSignature)
DEFAULT_CLEAR = 4
NO_SIG = {'cardSignature': {'show': False}}


def side_moves(rig, mode, vp):
    fixture, base = mode_fixture(mode)
    report = []
    for side in SIDES:
        edges = {}
        for n in (0, 8, 32):
            rig.mount(fixture, merge(base, pad_obj(**{side: n})), vp=vp)
            edges[n] = rig.ev(EDGES_JS)
        for n in (8, 32):
            moved = edges[n][side] - edges[0][side]
            want = max(n, DEFAULT_CLEAR) - max(0, DEFAULT_CLEAR)
            check(abs(moved - want) < 0.01, f'{mode} {vp} {side}={n}: {side} edge moved {moved:.2f}, want {want} (0 held at {DEFAULT_CLEAR})')
            for other in SIDES:
                if other != side:
                    d = edges[n][other] - edges[0][other]
                    check(abs(d) < 0.01, f'{mode} {vp} {side}={n}: {other} edge moved {d:.2f}, want 0')
        report.append(f'{side} +{edges[8][side] - edges[0][side]:g}/+{edges[32][side] - edges[0][side]:g}')
    return report


@case('P04', 'T2 Table: each side 0/8/32 sits N in from the inside of the default brackets (0 held at 4, so it moves +4/+28); the other three stay (wide)')
def p04(rig):
    return '; '.join(side_moves(rig, 'table', 'wide'))


@case('P05', 'T2 Cycle weekdayPanels: each side 0/8/32 sits N in from the inside of the default brackets (0 held at 4: +4/+28); others stay (narrow + wide)')
def p05(rig):
    return ' | '.join('; '.join(side_moves(rig, 'weekdayPanels', vp)) for vp in ('narrow', 'wide'))


@case('P06', 'T2 Cycle tableRows: each side 0/8/32 sits N in from the inside of the default brackets (0 held at 4: +4/+28); others stay (narrow + wide)')
def p06(rig):
    return ' | '.join('; '.join(side_moves(rig, 'tableRows', vp)) for vp in ('narrow', 'wide'))


@case('P07', 'T2 Cycle shareOfMonthBars: each side 0/8/32 sits N in from the inside of the default brackets (0 held at 4: +4/+28); others stay (narrow + wide)')
def p07(rig):
    return ' | '.join('; '.join(side_moves(rig, 'shareOfMonthBars', vp)) for vp in ('narrow', 'wide'))


# ─── T3 ───────────────────────────────────────────────────────────

@case('P08', 'T3 Cycle: padding 0/8/32 at every overlap-suite size, 3 styles x 7 fixtures: overlap check clean, nothing crosses the padded box')
def p08(rig):
    n = boxes = overhang = overhang_renders = diagnostics = 0
    bad = []
    for style in STYLES:
        for fname, fx in cycle_fixtures().items():
            for vp in OVERLAP_SIZES:
                for p in (0, 8, 32):
                    rig.mount(fx, merge(cycle_objects(style), all_sides(p)), vp=vp)
                    o = rig.ev(OVERLAP_JS)
                    n += 1
                    if 'diagnostic' in o:
                        # a diagnostic state draws no plot (C refuses negative / percent shares): no root to pad,
                        # the same count as the overlap suite's own "diagnostic states"
                        diagnostics += 1
                        continue
                    x = rig.ev(CYCLE_CROSS_JS)
                    boxes += x.get('boxes', 0)
                    overhang += x.get('markerOverhangs', 0)
                    overhang_renders += 1 if x.get('markerOverhangs') else 0
                    tag = vp if isinstance(vp, str) else 'x'.join(map(str, vp))
                    if o['problems'] or x['problems']:
                        bad.append(f"{style}/{fname}/{tag}/{p}: {(o['problems'] + x['problems'])[:3]}")
    check(not bad, f'{len(bad)}/{n} renders with problems: {bad[:4]}')
    return (f'{n} renders ({diagnostics} diagnostic states, no plot), {boxes} boxes, 0 crossings, 0 overlap problems; {overhang} point-marker overhangs '
            f'(<= marker radius, pre-existing) in {overhang_renders} renders')


@case('P09', 'T3 Table: padding 0/8/32, 24 fixtures x narrow/wide: viewport = padded box, no sideways crossing, no mid-glyph clip')
def p09(rig):
    n = boxes = 0
    bad = []
    fx_all = render.load_fixtures()
    for name, fx in fx_all.items():
        for vp in ('narrow', 'wide'):
            for p in (0, 8, 32):
                rig.mount(fx, all_sides(p), vp=vp)
                if rig.ev("() => !!document.querySelector('.sparkline-table-container table')"):
                    x = rig.ev(TABLE_CROSS_JS)
                    n += 1
                    boxes += x['boxes']
                    if x['problems']:
                        bad.append(f"{name}/{vp}/{p}: {x['problems'][:3]}")
    check(not bad, f'{len(bad)}/{n} renders with problems: {bad[:4]}')
    return f'{n} table renders (empty-state fixtures have no table), {boxes} text boxes, 0 problems'


# ─── T4 ───────────────────────────────────────────────────────────

@case('P10', 'T4 right-click in each 32 px padding strip and on the root reaches showContextMenu; strip click = empty-space click; root edge to edge')
def p10(rig):
    report = []
    for mode in MODES:
        fixture, base = mode_fixture(mode)
        rig.mount(fixture, merge(base, all_sides(32)), vp='narrow')
        r = rig.ev(STRIPS_JS, [32])
        e = r['edge']
        check(e['targetPadding'] == '0px' and e['targetMargin'] == '0px', f"{mode}: target padding {e['targetPadding']!r} margin {e['targetMargin']!r}")
        check(e['cardMatchesTarget'], f'{mode}: the painted card does not cover the target edge to edge')
        ref = r['out']['emptySpaceClick']
        for side in SIDES:
            s = r['out'][side]
            check(s['inside'], f'{mode} {side} strip: the point hits {s["el"]!r}, outside the visual')
            check(s['menus'] == 1, f'{mode} {side} strip ({s["el"]}): showContextMenu called {s["menus"]} times')
            check(s['clears'] == ref['clears'] and s['selects'] == ref['selects'],
                  f'{mode} {side} strip click: clears {s["clears"]} selects {s["selects"]}, empty space gives {ref}')
        check(r['out']['root']['menus'] == 1, f"{mode} root: showContextMenu called {r['out']['root']['menus']} times")
        check(ref['clears'] == 1 and ref['selects'] == 0, f'{mode}: empty-space click reference {ref}')
        report.append(f"{mode} 4/4 strips + root")
    return '; '.join(report)


# ─── T5 ───────────────────────────────────────────────────────────

def rule_axis(start, end, s_exp, e_exp, size, minimum, s_floor=0, e_floor=0):
    """The stated starvation rule, written out independently (exact fractions): the part of each saved side above
    its floor (min(saved, automatic)) shrinks in proportion, floored to whole px."""
    s0, e0 = min(start, s_floor), min(end, e_floor)
    flex = Fraction(start - s0 if s_exp else 0) + Fraction(end - e0 if e_exp else 0)
    short = Fraction(minimum) - (Fraction(size) - start - end)
    if short <= 0 or flex <= 0:
        return start, end
    kept = max(Fraction(0), flex - short)
    return ((s0 + math.floor((start - s0) * kept / flex)) if s_exp else start), ((e0 + math.floor((end - e0) * kept / flex)) if e_exp else end)


@case('P11', 'T5 starvation: saved sides yield before the content minimum (Cycle plot minimum, Table floor / header + row); auto sides never move')
def p11(rig):
    out = []
    fx = cycle_fixtures()['weekday']
    # Cycle, font 12, 10 monthly buckets: minimum plot max(40, 43.2, 54) x ceil(max(40, 40.8)) = 54 x 41
    min_w, min_h = max(40, 12 * 3.6, min(10, 24) * 4 + 14), math.ceil(max(40, 12 * 3.4))
    check((min_w, min_h) == (54, 41), f'reference minimum {min_w}x{min_h}')
    rig.mount(fx, merge(cycle_objects('weekdayPanels'), pad_obj(top=64, bottom=64)), vp=(360, 160))
    p = rig.ev(PADS_JS)
    want = rule_axis(64, 64, True, True, p['H'], min_h, CYCLE_AUTO['top'], CYCLE_AUTO['bottom'])
    check(want == (59, 59), f'reference yield {want} for H={p["H"]}')
    check((p['top'], p['bottom']) == want, f'Cycle 360x160 top/bottom 64: got {p["top"]}/{p["bottom"]}, want {want}')
    check(p['H'] - p['top'] - p['bottom'] >= min_h, 'Cycle content height under the minimum')
    check((p['left'], p['right']) == (12, 12), f'Cycle auto left/right moved: {p["left"]}/{p["right"]}')
    out.append(f'Cycle 360x160 64/64 -> {p["top"]:g}/{p["bottom"]:g} (content {p["H"] - p["top"] - p["bottom"]:g} >= {min_h})')
    # only top saved: the automatic bottom (6) never yields
    rig.mount(fx, merge(cycle_objects('tableRows'), pad_obj(top=64)), vp=(200, 90))
    p = rig.ev(PADS_JS)
    want = rule_axis(64, 6, True, False, p['H'], min_h, CYCLE_AUTO['top'], CYCLE_AUTO['bottom'])
    check((p['top'], p['bottom']) == want and p['bottom'] == 6, f'Cycle 200x90 top 64: got {p["top"]}/{p["bottom"]}, want {want}')
    out.append(f'Cycle 200x90 top 64 -> {p["top"]:g}, auto bottom {p["bottom"]:g}')
    # sideways: left/right 64 on a 150 px card
    rig.mount(fx, merge(cycle_objects('shareOfMonthBars'), pad_obj(left=64, right=64)), vp=(150, 300))
    p = rig.ev(PADS_JS)
    want = rule_axis(64, 64, True, True, p['W'], min_w, CYCLE_AUTO['left'], CYCLE_AUTO['right'])
    check((p['left'], p['right']) == want, f'Cycle 150 wide left/right 64: got {p["left"]}/{p["right"]}, want {want}')
    out.append(f'Cycle 150 wide 64/64 -> {p["left"]:g}/{p["right"]:g}')
    # no starvation: the same 64s at wide stay 64
    rig.mount(fx, merge(cycle_objects('weekdayPanels'), all_sides(64)), vp='wide')
    p = rig.ev(PADS_JS)
    check([p[s] for s in SIDES] == [64] * 4, f'Cycle wide 64s yielded without need: {[p[s] for s in SIDES]}')
    # Table sideways: the floor is the table's own min-width; at narrow 64/64 must yield to it
    tfx = render.load_fixtures()['multi']
    rig.mount(tfx, pad_obj(left=64, right=64), vp='narrow')
    floor = rig.ev("() => parseFloat(document.querySelector('.sparkline-table-container table').style.minWidth)")
    p = rig.ev(PADS_JS)
    want = rule_axis(64, 64, True, True, p['W'], floor, 16, 16)
    check((p['left'], p['right']) == want, f'Table narrow 64/64 (floor {floor}, W {p["W"]}): got {p["left"]}/{p["right"]}, want {want}')
    check(want != (64, 64), f'Table narrow case did not starve (floor {floor}, W {p["W"]}): pick a narrower size')
    out.append(f'Table narrow 64/64 floor {floor:g} -> {p["left"]:g}/{p["right"]:g}')
    # Table down: header + one row
    rig.mount(tfx, pad_obj(top=64, bottom=64), vp=(1024, 120))
    # Desktop fix round 2: the header is its own box (.st-table-head) above the body table
    hr = rig.ev("() => { const h = document.querySelector('.st-table-head'); const t = document.querySelector('.st-table-body > table') || document.querySelector('.sparkline-table-container table'); return (h ? h.offsetHeight : t.tHead.offsetHeight) + t.tBodies[0].rows[0].offsetHeight; }")
    p = rig.ev(PADS_JS)
    want = rule_axis(64, 64, True, True, p['H'], hr, 0, 0)
    check((p['top'], p['bottom']) == want and want != (64, 64), f'Table 1024x120 top/bottom 64 (min {hr}): got {p["top"]}/{p["bottom"]}, want {want}')
    check((p['left'], p['right']) == (16, 16), f'Table auto left/right moved: {p["left"]}/{p["right"]}')
    out.append(f'Table 1024x120 64/64 min {hr} -> {p["top"]:g}/{p["bottom"]:g}, auto sides 16/16')
    return '; '.join(out)


@case('P15', 'T5 floor: a saved side yields no lower than its automatic value (or its saved value when smaller): narrow scrolling Table, Side Padding 30, saved 8, deep Cycle starvation')
def p15(rig):
    out = []
    tfx = render.load_fixtures()['multi']
    for label, extra, auto, saved in (('Table narrow 64/64', {}, 16, 64),
                                      ('Table narrow Side Padding 30, 64/64', {'tableSettings': {'sidePadding': 30}}, 30, 64),
                                      ('Table narrow saved 8/8', {}, 16, 8)):
        rig.mount(tfx, merge(extra, pad_obj(left=saved, right=saved)), vp='narrow')
        floor = rig.ev("() => parseFloat(document.querySelector('.sparkline-table-container table').style.minWidth)")
        p = rig.ev(PADS_JS)
        check(floor > p['W'] - 2 * auto, f'{label}: the table does not scroll (floor {floor}, W {p["W"]}); pick a narrower size')
        want = (min(saved, auto), min(saved, auto))
        check(rule_axis(saved, saved, True, True, p['W'], floor, auto, auto) == want, f'{label}: reference gives {rule_axis(saved, saved, True, True, p["W"], floor, auto, auto)}')
        check((p['left'], p['right']) == want, f'{label}: got {p["left"]:g}/{p["right"]:g}, want {want} (automatic {auto})')
        out.append(f'{label} -> {p["left"]:g}/{p["right"]:g} (floor {floor:g} > W {p["W"]})')
    # Cycle, 120 px wide: the saved 64s yield to the part above 12, not to 0
    fx = cycle_fixtures()['weekday']
    rig.mount(fx, merge(cycle_objects('shareOfMonthBars'), pad_obj(left=64, right=64)), vp=(120, 300))
    p = rig.ev(PADS_JS)
    min_w = max(40, 12 * 3.6, min(10, 24) * 4 + 14)
    want = rule_axis(64, 64, True, True, p['W'], min_w, 12, 12)
    check(want[0] >= 12 and (p['left'], p['right']) == want, f'Cycle 120 wide 64/64: got {p["left"]:g}/{p["right"]:g}, want {want}')
    out.append(f'Cycle 120 wide 64/64 -> {p["left"]:g}/{p["right"]:g}')
    return '; '.join(out)


# Empty/setup state geometry: the message's text box, the padded box it should centre in (the container's padding
# box inset by the message element's own padding), and the distances from the inside of the border to the text.
EMPTY_JS = """() => {
  const card = document.querySelector('.sparkline-table-container');
  const e = document.querySelector('.empty-state');
  if (!e) return null;
  const rg = document.createRange(); rg.selectNodeContents(e);
  const t = rg.getBoundingClientRect();
  const c = card.getBoundingClientRect(), cs = getComputedStyle(card), es = getComputedStyle(e), er = e.getBoundingClientRect();
  const r = n => Math.round(n * 10) / 10;
  const box = { left: er.left + parseFloat(es.borderLeftWidth) + parseFloat(es.paddingLeft),
                right: er.right - parseFloat(es.borderRightWidth) - parseFloat(es.paddingRight),
                top: er.top + parseFloat(es.paddingTop), bottom: er.bottom - parseFloat(es.paddingBottom) };
  const inL = c.left + parseFloat(cs.borderLeftWidth), inT = c.top + parseFloat(cs.borderTopWidth);
  return { text: [r(t.left - c.left), r(t.top - c.top), r(t.width), r(t.height)],
           box: { left: r(box.left - inL), top: r(box.top - inT), right: r(inL + card.clientWidth - box.right), bottom: r(inT + card.clientHeight - box.bottom) },
           dx: r((t.left + t.right) / 2 - (box.left + box.right) / 2), dy: r((t.top + t.bottom) / 2 - (box.top + box.bottom) / 2),
           cycle: !!document.querySelector('.st-cycle-root'), W: card.clientWidth, H: card.clientHeight };
}"""


@case('P16', 'empty/setup states take Content padding: the message centres in the padded box measured from inside the border; saved = automatic values reproduce the absent pixels; starved sides stop at their automatic value (Table empty, Cycle empty)')
def p16(rig):
    out = []
    shapes = (('Table empty', render.load_fixtures()['no-bucket'], {}),
              ('Cycle empty', render.load_fixtures()['empty-rows'], cycle_objects('weekdayPanels')))
    for label, fx, objs in shapes:
        for vp in ('narrow', 'wide'):
            rig.mount(fx, objs, vp=vp)
            base = rig.ev(EMPTY_JS)
            check(base is not None and not base['cycle'], f'{label} {vp}: no empty state rendered')
            auto = base['box']
            # saved values equal to the automatic ones: the same text box as absent (default pixels unchanged)
            rig.mount(fx, merge(objs, pad_obj(**{k: round(v) for k, v in auto.items()})), vp=vp)
            same = rig.ev(EMPTY_JS)
            check(same['text'] == base['text'], f'{label} {vp}: saved = automatic {auto} moved the text {base["text"]} -> {same["text"]}')
            for sides in ({'top': 0, 'right': 0, 'bottom': 0, 'left': 0}, {'left': 48}, {'left': 64, 'right': 0}, {'top': 40, 'bottom': 0}):
                rig.mount(fx, merge(objs, pad_obj(**sides)), vp=vp)
                g = rig.ev(EMPTY_JS)
                # PA1: a saved side stops at the inside of the default corner brackets (4 px stroke, both corners;
                # the empty state paints no border), so a saved 0 sits 4 px in
                want = {k: max(sides[k], 4) if k in sides else auto[k] for k in SIDES}
                check(all(abs(g['box'][k] - want[k]) <= 0.5 for k in SIDES), f'{label} {vp} {sides}: padded box {g["box"]}, want {want}')
                check(abs(g['dx']) <= 1 and abs(g['dy']) <= 1, f'{label} {vp} {sides}: text off centre of the padded box by {g["dx"]}/{g["dy"]}')
            out.append(f'{label} {vp}: automatic {auto["top"]:g}/{auto["right"]:g}/{auto["bottom"]:g}/{auto["left"]:g}')
        # starvation: a 110 x 60 card with 64 all round keeps each side at its automatic value, not 0
        rig.mount(fx, merge(objs, all_sides(64)), vp=(110, 60))
        g = rig.ev(EMPTY_JS)
        rig.mount(fx, objs, vp=(110, 60))
        a = rig.ev(EMPTY_JS)['box']
        want_lr = rule_axis(64, 64, True, True, g['W'], 64, round(a['left']), round(a['right']))
        want_tb = rule_axis(64, 64, True, True, g['H'], 20, round(a['top']), round(a['bottom']))
        got = (g['box']['left'], g['box']['right'], g['box']['top'], g['box']['bottom'])
        check(got == want_lr + want_tb, f'{label} 110x60 all 64: got {got}, want {want_lr + want_tb} (automatic {a})')
        out.append(f'{label} 110x60 all 64 -> l/r {got[0]:g}/{got[1]:g} t/b {got[2]:g}/{got[3]:g}')
    return '; '.join(out)


# PA1 (ported from pbiKpiSparklineCard 3cc58fb): stroke boxes = the visual border (the card container's CSS border)
# and each corner-signature element's painted edges, its fill, or (Glass Tube) each painted arm inside it; content
# boxes = every visible text run (Range rects, glyphs only) and every SVG mark, each clipped to the scrollers it sits
# in (a row scrolled out of view is not on screen, so it cannot sit under a stroke).
PA1_PROBE = """() => {
  const h = document.querySelector('#host');
  const card = h.querySelector('.sparkline-table-container');
  const px = v => parseFloat(v) || 0;
  const visible = e => { for (let x = e; x && x !== h; x = x.parentElement) { const cs = getComputedStyle(x); if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false; } return true; };
  const painted = cs => cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || cs.backgroundImage !== 'none';
  const strokes = [];
  for (const e of [card, ...h.querySelectorAll('.codex-card-signature, .codex-card-signature *')]) {
    if (!visible(e)) continue;
    const cs = getComputedStyle(e), r = e.getBoundingClientRect();
    const kind = e === card ? 'border' : 'bracket';
    const t = px(cs.borderTopWidth), rr = px(cs.borderRightWidth), b = px(cs.borderBottomWidth), l = px(cs.borderLeftWidth);
    if (t) strokes.push([kind + ' top', r.left, r.top, r.right, r.top + t]);
    if (b) strokes.push([kind + ' bottom', r.left, r.bottom - b, r.right, r.bottom]);
    if (l) strokes.push([kind + ' left', r.left, r.top, r.left + l, r.bottom]);
    if (rr) strokes.push([kind + ' right', r.right - rr, r.top, r.right, r.bottom]);
    if (kind === 'bracket' && !t && !b && !l && !rr && painted(cs) && r.width > 0 && r.height > 0) strokes.push([kind + ' fill', r.left, r.top, r.right, r.bottom]);
  }
  const clip = (e, box) => {
    let [l, t, r, b] = box;
    for (let x = e.parentElement; x && x !== h; x = x.parentElement) {
      const cs = getComputedStyle(x);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const q = x.getBoundingClientRect();
      l = Math.max(l, q.left + px(cs.borderLeftWidth)); t = Math.max(t, q.top + px(cs.borderTopWidth));
      r = Math.min(r, q.left + px(cs.borderLeftWidth) + x.clientWidth); b = Math.min(b, q.top + px(cs.borderTopWidth) + x.clientHeight);
    }
    return r - l > 0.5 && b - t > 0.5 ? [l, t, r, b] : null;
  };
  const boxes = [];
  const tw = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    if (!n.textContent.trim() || !visible(n.parentElement) || n.parentElement.closest('svg title')) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) {
      const c = r.width > 0 && r.height > 0 ? clip(n.parentElement.closest('svg') || n.parentElement, [r.left, r.top, r.right, r.bottom]) : null;
      if (c) boxes.push(['text "' + n.textContent.trim().slice(0, 14) + '"', ...c]);
    }
  }
  for (const m of card.querySelectorAll('svg path, svg circle, svg rect, svg line, svg polyline, svg polygon')) {
    if (!visible(m) || m.closest('defs, clipPath, mask, marker')) continue;
    const r = m.getBoundingClientRect();
    const c = (r.width > 0 || r.height > 0) ? clip(m.closest('svg'), [r.left, r.top, r.right, r.bottom]) : null;
    if (c) boxes.push(['mark ' + m.tagName + (m.getAttribute('class') ? '.' + m.getAttribute('class').split(' ')[0] : ''), ...c]);
  }
  const hits = [];
  for (const s of strokes) for (const c of boxes) {
    const ox = Math.min(s[3], c[3]) - Math.max(s[1], c[1]), oy = Math.min(s[4], c[4]) - Math.max(s[2], c[2]);
    if (ox > 0.5 && oy > 0.5) hits.push(c[0] + ' x ' + s[0] + ' (' + ox.toFixed(1) + 'x' + oy.toFixed(1) + ')');
  }
  return { strokes: strokes.map(s => s[0]), hits, boxes: boxes.length };
}"""


@case('P17', 'PA1: at Content padding 0 with the visual border (2, 8 px) and corner signature on (Corner Brackets, Glass Tube, Accent Bar), no text or mark box intersects a border or bracket stroke (Table, three Cycle styles, empty state; light/dark/hc; narrow/wide)')
def p17(rig):
    shapes = [('table', render.load_fixtures()['multi'], {}), ('empty', render.load_fixtures()['no-bucket'], {}), ('cycle empty', render.load_fixtures()['empty-rows'], cycle_objects('weekdayPanels'))]
    shapes += [(st, cycle_fixtures()['weekday'], cycle_objects(st)) for st in STYLES]
    title = {'titleSettings': {'showTitle': True, 'titleText': 'Margin bridge North'}}
    n, bad = 0, []
    for name, fx, objs in shapes:
        for vp in ('narrow', 'wide'):
            for th in ('light', 'dark', 'hc'):
                for w in (2, 8):
                    for style in ('cornerBracket', 'glassTube', 'flatBar'):
                        extra = merge(objs, title, all_sides(0), {
                            'visualBorder': {'show': True, 'width': w, 'color': {'solid': {'color': '#aa0000'}}},
                            'cardSignature': {'show': True, 'style': style}})
                        rig.mount(fx, extra, theme=th, vp=vp)
                        r = rig.ev(PA1_PROBE)
                        n += 1
                        kinds = {k.split(' ')[0] for k in r['strokes']}
                        # the empty/setup states do not paint the visual border (renderEmpty never calls
                        # applyBorder, as at the pre-change head), so there only the bracket strokes exist
                        want = {'bracket'} if 'empty' in name else {'border', 'bracket'}
                        if r['hits'] or kinds != want or r['boxes'] == 0:
                            bad.append(f'{name} {vp} {th} w{w} {style}: strokes {sorted(kinds)} boxes {r["boxes"]} hits {r["hits"][:3]}')
    groups = {}
    for b in bad:
        head = re.split(r' w[28] ', b.split(':')[0])[0]
        why = 'hit' if "hits ['" in b else 'no border stroke' if "'border'" not in b else 'no bracket stroke' if "'bracket'" not in b else 'no boxes'
        key = (head.rsplit(' ', 2)[0], why)
        groups[key] = groups.get(key, 0) + 1
    check(not bad, f'{len(bad)} of {n} renders; by shape/reason {sorted(groups.items())}; first: '
          + ' | '.join([b for b in bad if "hits ['" in b][:4] or bad[:4]))
    # detector control: a run planted over the top-left bracket (inside a 2 px border) must be reported
    rig.mount(shapes[0][1], merge(title, all_sides(0), {'visualBorder': {'show': True, 'width': 2}, 'cardSignature': {'show': True}}))
    rig.ev("""() => { const s = document.createElement('span'); s.textContent = 'Margin'; s.style.cssText = 'position:absolute;left:0;top:0;font:12px sans-serif';
      document.querySelector('.sparkline-table-container').appendChild(s); }""")
    planted = rig.ev(PA1_PROBE)['hits']
    check(any('"Margin"' in x and 'bracket' in x for x in planted), f'control: a planted run over the bracket is not caught: {planted[:3]}')
    return f'{n} renders: border and bracket strokes found in each, no text or mark box intersects one; a planted run over the bracket is caught'


# ─── T6 ───────────────────────────────────────────────────────────

@case('P12', 'T6 odd values (brackets off; on, the clamped 0 is held at 4): -5 -> 0, 100 -> 64, 12.6 -> 13, 7.5 -> 8; NaN / Infinity / text / null / object -> auto (Table + Cycle)')
def p12(rig):
    tfx = render.load_fixtures()['multi']
    cfx = cycle_fixtures()['weekday']
    rows = []
    for mode, fx, base, auto in (('table', tfx, {}, {'top': 0, 'right': 16, 'bottom': 0, 'left': 16}),
                                 ('cycle', cfx, cycle_objects('tableRows'), CYCLE_AUTO)):
        rig.mount(fx, merge(base, pad_obj(top=-5, right=100, bottom=12.6, left=7.5)), vp='wide')
        p = rig.ev(PADS_JS)
        # default brackets on: the clamped 0 is held at the stroke's inside (PA1); brackets off: the bare clamp
        check([p[s] for s in SIDES] == [DEFAULT_CLEAR, 64, 13, 8], f'{mode} clamp (brackets on): {[p[s] for s in SIDES]}')
        rig.mount(fx, merge(base, NO_SIG, pad_obj(top=-5, right=100, bottom=12.6, left=7.5)), vp='wide')
        p = rig.ev(PADS_JS)
        check([p[s] for s in SIDES] == [0, 64, 13, 8], f'{mode} clamp (brackets off): {[p[s] for s in SIDES]}')
        for bad in ('@@NaN', '@@Inf', '@@-Inf', 'twelve', None, {'x': 1}, True):
            rig.mount(fx, merge(base, pad_obj(top=bad, right=bad, bottom=bad, left=bad)), vp='wide')
            p = rig.ev(PADS_JS)
            check([p[s] for s in SIDES] == [auto[s] for s in SIDES], f'{mode} {bad!r}: {[p[s] for s in SIDES]} want auto {auto}')
            check(not p['viewport'], f'{mode} {bad!r}: an unusable value created the Table viewport')
        rows.append(f'{mode} [-5,100,12.6,7.5] -> [0,64,13,8] (top held at {DEFAULT_CLEAR} under the default brackets); 7 unusable values -> auto')
    return '; '.join(rows)


# ─── T7 ───────────────────────────────────────────────────────────

@case('P13', 'T7 composition: a saved side replaces sidePadding / columnResize insets on that side, never adds; edge drag writes the owner')
def p13(rig):
    tfx = render.load_fixtures()['multi']
    sp30 = {'tableSettings': {'sidePadding': 30}}
    out = []
    rig.mount(tfx, sp30)
    p = rig.ev(PADS_JS)
    check((p['left'], p['right'], p['top'], p['bottom']) == (30, 30, 0, 0), f'sidePadding 30 alone: {p}')
    rig.mount(tfx, merge(sp30, pad_obj(left=8)))
    p = rig.ev(PADS_JS)
    check((p['left'], p['right']) == (8, 30), f'sidePadding 30 + left 8: {p["left"]}/{p["right"]} (want 8/30, never 38)')
    out.append('sidePadding 30 + left 8 -> 8/30')
    ins = {'columnResize': {'insetLeft': 50, 'insetRight': 40}}
    rig.mount(tfx, merge(sp30, ins, pad_obj(left=8, top=10)))
    p = rig.ev(PADS_JS)
    check((p['left'], p['right'], p['top'], p['bottom']) == (8, 40, 10, 0), f'insets 50/40 + left 8 top 10: {p}')
    out.append('insets 50/40 + left 8, top 10 -> 8/40, 10/0')
    rig.mount(tfx, ins)
    p = rig.ev(PADS_JS)
    check((p['left'], p['right']) == (50, 40), f'insets alone: {p["left"]}/{p["right"]}')
    # Cycle: Side Padding never applied to Cycle and still does not
    rig.mount(cycle_fixtures()['weekday'], merge(cycle_objects('weekdayPanels'), sp30))
    p = rig.ev(PADS_JS)
    check([p[s] for s in SIDES] == [8, 12, 6, 12], f'Cycle with sidePadding 30: {[p[s] for s in SIDES]}')
    out.append('Cycle ignores sidePadding (8/12/6/12)')
    # edge drag by keyboard (ArrowRight on the left edge handle = +2 px inward)
    drag = """() => { const h = document.querySelector('.col-resize-handle-left'); const rc = ST.instances.host.receipts;
        const n = rc.persisted.length; h.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true }));
        return rc.persisted.slice(n); }"""
    rig.mount(tfx, merge(sp30, pad_obj(left=8)))
    got = rig.ev(drag)
    want = [{'merge': [{'objectName': 'columnResize', 'selector': None, 'properties': {'insetRight': 30}},
                       {'objectName': 'contentPadding', 'selector': None, 'properties': {'left': 10}}]}]
    check(got == want, f'drag with saved left: {got}')
    rig.mount(tfx, sp30)
    got = rig.ev(drag)
    want = [{'merge': [{'objectName': 'columnResize', 'selector': None, 'properties': {'insetLeft': 32, 'insetRight': 30}}]}]
    check(got == want, f'drag without Content padding (pre-change payload): {got}')
    out.append('drag: saved left writes contentPadding.left 10; unsaved writes columnResize {insetLeft 32, insetRight 30} as before')
    return '; '.join(out)


# ─── pane ────────────────────────────────────────────────────────

def pane_values(rig):
    m = rig.ev('ST.instances.host.visual.getFormattingModel()')
    c = next((c for c in m.get('cards', []) if c.get('uid') == 'contentPadding-card'), None)
    check(c is not None, 'no contentPadding-card')
    sl = [s for g in c.get('groups', []) for s in g.get('slices', [])]
    vals = {s['control']['properties']['descriptor']['propertyName']: s['control']['properties']['value'] for s in sl}
    names = [s['displayName'] for s in sl]
    return c, vals, names


@case('P14', 'pane card: names from stringResources, values = what the visual uses, capabilities additive with displayNameKey')
def p14(rig):
    caps = json.loads((REPO / 'capabilities.json').read_text())
    obj = caps['objects']['contentPadding']
    check(obj['displayNameKey'] == 'ContentPadding_Card' and STR[obj['displayNameKey']] == 'Content padding', f'object {obj.get("displayNameKey")}')
    check(list(obj['properties']) == list(SIDES), f'properties {list(obj["properties"])}')
    for side, prop in obj['properties'].items():
        check(prop['type'] == {'numeric': True} and STR[prop['displayNameKey']] == prop['displayName'] == side.capitalize(), f'{side}: {prop}')
    tfx = render.load_fixtures()['multi']
    rig.mount(tfx, {})
    c, vals, names = pane_values(rig)
    check(c['displayName'] == STR['ContentPadding_Card'], f'card name {c["displayName"]!r}')
    check(names == [STR[f'ContentPadding_{s.capitalize()}'] for s in SIDES], f'slice names {names}')
    check(vals == {'top': 0, 'right': 16, 'bottom': 0, 'left': 16}, f'Table defaults shown {vals}')
    rig.mount(tfx, merge({'tableSettings': {'sidePadding': 30}, 'columnResize': {'insetRight': 44}}, pad_obj(top=100)))
    _, vals, _ = pane_values(rig)
    check(vals == {'top': 64, 'right': 44, 'bottom': 0, 'left': 30}, f'Table saved/auto shown {vals}')
    rig.mount(cycle_fixtures()['weekday'], cycle_objects('weekdayPanels'))
    _, vals, _ = pane_values(rig)
    check(vals == CYCLE_AUTO, f'Cycle defaults shown {vals}')
    return 'names from resjson; Table shows 0/16/0/16, saved 100 shows 64, insets/sidePadding shown; Cycle shows 8/12/6/12'


N_CASES = 17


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
    print(f'PADDING CASES: {passed}/{len(results)} passed{check_total}')
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1) + '\n')
    sys.exit(0 if passed == len(results) and results and (only or len(CASES) == N_CASES) else 1)


if __name__ == '__main__':
    main()
