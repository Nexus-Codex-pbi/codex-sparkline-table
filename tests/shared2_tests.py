#!/usr/bin/env python3
"""Shared-code round 2 cases (owner, 2026-11-20; home 3447cf67 vendored as src/shared at this repo's round commit).
Standards page, real scrollbars with the 17 px Windows bar of tests/desktop3_tests.py. Every render is compared
with the same render of the pre-round head (PRE_SHA, built from `git archive` into $ST_OUT/pre-shared2).

  python3 tests/shared2_tests.py [--bundle PATH] [--only ID,ID] [--oracle DIR]

Cases:
  S01  rule 1, Table: Automatic on a dark page (#07071a, #1b1a2e) with a painted Background (transparency 0, 40,
       99) and no Background colour saved paints the Codex Dark card (#0d0d24) at that transparency, and renders
       exactly as the pre-round head renders the same card with #0d0d24 SAVED (the dark tokens Automatic already
       gives a dark Background); text >= 4.5:1 and sparkline lines / dots >= 3:1 against what is behind them,
       on default rows and on Row Background fx rows (the B4 rule), with and without a title.
  S02  rule 1, Cycle: the same for every Cycle style.
  S03  rule 1, setup / empty state: the same for the no-bucket and no-rows messages.
  S04  rule 1 does not fire where the author saved a Background colour (#ffffff, and a non-white #3a7bd5 standing
       for a conditional-formatting result, which arrives in the same metadata field): pre-round head DOM.
  S05  rule 1 does not fire on a light page, under forced Dark / Light / Neon, at transparency 100 (unpainted,
       with and without a set Row colour), with Show Background off, or in high contrast: pre-round head DOM.
  S06  rule 2: the corner accent arm is min(52, max(12, floor(shorter inner side / 3))) on a size ladder down
       to 90x60 (plus 40x30 and 30x14 for B8's cap) with a visual border of 0 and 8 px; never larger than at the pre-round head, never outside the
       card, no scroller added; identical to the pre-round head at 156 px and up; Accent Bar untouched.
  S07  rule 3: formatModelNumber against Microsoft's formatter (literals measured with
       powerbi-visuals-utils-formattingutils; --oracle DIR re-measures them): scaling formats print what
       Microsoft prints and the pre-round head did not; formats Microsoft does not scale are byte-identical to
       the pre-round head; two shared-code divergences are pinned as OPEN (they turn red the day they close);
       B8: quoted literals print as Microsoft prints them.
  S08  rule 3 in a render: a Table measure formatted `#,0,` and `#,0,,.0"M"` prints the scaled value; `#,0.0,,"M"`
       prints exactly what the pre-round head prints.

Prints "PASS <id> ..." / "FAIL <id> ..." per case and "SHARED2 N/M passed"; exit 1 on a failure, 3 on a harness
error.
"""
import argparse
import json
import re
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402
import legacy_view  # noqa: E402
from cycle_fixtures import cycle_objects, fixtures as cycle_fixtures  # noqa: E402
from desktop3_tests import SB17, FIX, COLUMNS, fx_rows  # noqa: E402

PRE_SHA = 'd725a56'
DARK_CARD = (13, 13, 36)
STYLES = ('weekdayPanels', 'tableRows', 'shareOfMonthBars')
DARK_PAGES = {'#07071a': {'pageBackground': '#07071a', 'paletteForeground': '#f0f0f0'},
              '#1b1a2e': {'pageBackground': '#1b1a2e', 'paletteForeground': '#f0f0f0'}}
LIGHT_PAGE = {'pageBackground': '#ffffff'}
TITLE = {'titleSettings': {'showTitle': True, 'titleText': 'Codex Sparkline Table'}}

CASES = []


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def merge(*objs):
    out = {}
    for o in objs:
        for k, v in o.items():
            out[k] = {**out.get(k, {}), **v} if isinstance(v, dict) else v
    return out


def painted(t, colour=None):
    bg = {'transparency': t}
    if colour:
        bg['backgroundColor'] = {'solid': {'color': colour}}
    return {'background': bg}


def pre_bundle():
    out = render.OUT_ROOT / 'pre-shared2'
    bundle = out / 'bundle' / 'visual.js'
    stamp = out / 'source-sha.txt'
    if bundle.exists() and stamp.exists() and stamp.read_text().strip() == PRE_SHA:
        return bundle
    src = render.OUT_ROOT / 'pre-shared2-src'
    shutil.rmtree(src, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    src.mkdir(parents=True)
    archive = subprocess.run(['git', '-C', str(REPO), 'archive', PRE_SHA], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(src)], input=archive, check=True)
    os.symlink(REPO / 'node_modules', src / 'node_modules')
    subprocess.run(['node', str(src / 'tests' / 'build.cjs')], env=dict(os.environ, ST_OUT=str(out)), check=True, capture_output=True)
    stamp.write_text(PRE_SHA + '\n')
    shutil.rmtree(src, ignore_errors=True)
    return bundle


class Rig:
    """Two pages on one browser (one Chromium process): the pre-round head and the bundle under test."""

    def __init__(self, browser, head, pre):
        os.environ['ST_DOCTYPE'] = '1'
        self.pages = {}
        for tag, bundle in (('head', head), ('pre', pre)):
            ctx, page, errors = render.make_page(browser, 552, 233, bundle)
            page.add_style_tag(content=SB17)
            self.pages[tag] = (ctx, page, errors)
        self.renders = 0

    def mount(self, tag, fixture, objects, w=552, h=233, page_cfg=None, hc=False):
        _, page, errors = self.pages[tag]
        config = render.config_for(fixture, 'light', (w, h), objects)
        config.update(page_cfg or LIGHT_PAGE)
        if hc:
            config.update({'pageBackground': '#000000', 'highContrast': True})
        page.evaluate("() => { const h = document.getElementById('host'); if (h) h.remove(); }")
        page.set_viewport_size({'width': w, 'height': h})
        page.evaluate('c => ST.mountVisual(c)', config)
        page.evaluate('ST.settle()')
        if errors:
            raise RuntimeError(f'page errors in {tag}: {errors[:2]}')
        self.renders += 1
        return page

    def dom(self, tag, *a, **k):
        return self.mount(tag, *a, **k).evaluate('stSerialize()')

    def view(self, *a, **k):
        """Fix round 2: the head's DOM through the legacy view for PRE_SHA (tests/legacy_view.py): the registered
        DOM deltas made after PRE_SHA are undone, nothing else."""
        return legacy_view.view(self.mount('head', *a, **k), PRE_SHA)[0]

    def close(self):
        for ctx, _, _ in self.pages.values():
            ctx.close()


def first_diff(a, b):
    la, lb = a.splitlines(), b.splitlines()
    for i, (x, y) in enumerate(zip(la, lb)):
        if x != y:
            return f'line {i}: {x.strip()[:110]!r} vs {y.strip()[:110]!r}'
    return f'length {len(la)} vs {len(lb)}'


# Text and marks against what is really behind them (each ancestor's background composited over the page).
CONTRAST_JS = r"""([page]) => {
  const parse = c => { const m = /rgba?\(([^)]+)\)/.exec(c || ''); if (!m) return null; const p = m[1].split(',').map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const over = (t, u) => [0, 1, 2].map(i => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const host = document.getElementById('host');
  const base = [1, 3, 5].map(i => parseInt(page.slice(i, i + 2), 16)).concat(1);
  const bgOf = e => { const chain = []; for (let x = e; x && x !== host.parentElement; x = x.parentElement) chain.push(x);
    let c = base; for (const x of chain.reverse()) { if (x instanceof SVGElement && x.tagName !== 'svg') continue; const b = parse(getComputedStyle(x).backgroundColor); if (b && b[3] > 0) c = over(b, c); } return c; };
  const shown = e => { for (let x = e; x && x !== host; x = x.parentElement) { const cs = getComputedStyle(x); if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false; } return true; };
  const out = { text: [], marks: [], chrome: [], card: getComputedStyle(host.querySelector(':scope > div:not(.codex-card-signature)')).backgroundColor };
  const tw = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const e = n.parentElement;
    if (!n.textContent.trim() || !shown(e) || e.closest('title, .codex-card-signature')) continue;
    const r = document.createRange(); r.selectNodeContents(n); if (!r.getClientRects().length) continue;
    const cs = getComputedStyle(e), svg = e.closest('svg');
    const ink = parse(svg ? cs.fill : cs.color); if (!ink || ink[3] === 0) continue;
    const behind = bgOf(svg ? svg : e);
    out.text.push([n.textContent.trim().slice(0, 16) + ' <' + (e.getAttribute('class') || e.tagName) + '>', ratio(over(ink, behind), behind)]);
  }
  // sparkline marks: the line (a stroked path with no fill) and the dots
  for (const e of host.querySelectorAll('svg.sparkline-svg path, svg.sparkline-svg circle')) {
    if (!shown(e)) continue;
    const cs = getComputedStyle(e), isLine = e.tagName === 'path';
    if (isLine && cs.fill !== 'none') continue;
    const col = parse(isLine ? cs.stroke : cs.fill); if (!col) continue;
    col[3] *= parseFloat(isLine ? cs.strokeOpacity : cs.fillOpacity) * (parseFloat(cs.opacity) || 1);
    const behind = bgOf(e.closest('svg'));
    out.marks.push([e.tagName, ratio(over(col, behind), behind)]);
  }
  // reported, not gated: the period ticks and the CSS borders (gridlines, header rule)
  for (const e of host.querySelectorAll('svg.sparkline-svg line')) {
    if (!shown(e)) continue;
    const cs = getComputedStyle(e), col = parse(cs.stroke) || parse(e.getAttribute('stroke')); if (!col) continue;
    col[3] *= (parseFloat(cs.opacity) || 1) * (parseFloat(cs.strokeOpacity) || 1);
    const behind = bgOf(e.closest('svg'));
    out.chrome.push(['tick', ratio(over(col, behind), behind)]);
  }
  for (const e of host.querySelectorAll('td, th, tr')) {
    if (!shown(e)) continue;
    const cs = getComputedStyle(e);
    for (const side of ['Top', 'Bottom']) {
      if (cs['border' + side + 'Style'] === 'none' || !(parseFloat(cs['border' + side + 'Width']) > 0)) continue;
      const col = parse(cs['border' + side + 'Color']); if (!col || col[3] === 0) continue;
      const behind = bgOf(e);
      out.chrome.push(['border-' + side.toLowerCase(), ratio(over(col, behind), behind)]);
    }
  }
  return out;
}"""


def rgba_of(css):
    p = [float(x) for x in css[css.index('(') + 1:css.index(')')].split(',')]
    return tuple(int(x) for x in p[:3]), (p[3] if len(p) > 3 else 1.0)


def rule1_matrix():
    """(label, fixture, base objects) for the three call sites."""
    t = FIX
    cy = cycle_fixtures()['weekday']
    fx = render.load_fixtures()
    return {
        'table': [('table', t, {}), ('table+title', t, TITLE),
                  ('table fx rows', fx_rows({'Alpha': '#e0405a', 'Bravo': '#2d8cf0', 'Charlie': '#ffd400'}), {})],
        'cycle': [(f'cycle {s}', cy, cycle_objects(s)) for s in STYLES] + [(f'cycle {STYLES[0]}+title', cy, merge(cycle_objects(STYLES[0]), TITLE))],
        'empty': [('setup message', fx['no-bucket'], {}), ('no rows', fx['empty-rows'], {})],
    }


def rule1_fires(rig, shapes, worst):
    n = 0
    for pname, page in DARK_PAGES.items():
        for label, fixture, base in shapes:
            for t in (0, 40, 99):
                head_page = rig.mount('head', fixture, merge(base, painted(t)), page_cfg=page)
                head = head_page.evaluate('stSerialize()')
                head_view = legacy_view.view(head_page, PRE_SHA)[0]
                measured = head_page.evaluate(CONTRAST_JS, [page['pageBackground']])
                want = rig.dom('pre', fixture, merge(base, painted(t, '#0d0d24')), page_cfg=page)
                old = rig.dom('pre', fixture, merge(base, painted(t)), page_cfg=page)
                n += 1
                where = f'{label} page {pname} T{t}'
                verdict, _, detail = legacy_view.explain(want, head_view, f'shared2:{where}', PRE_SHA)
                check(verdict != 'unexplained', f'{where}: not the pre-round render of a saved #0d0d24 card (legacy view): {detail}')
                check(head != old, f'{where}: identical to the pre-round render (rule 1 did not fire)')
                rgb, a = rgba_of(measured['card'])
                check(rgb == DARK_CARD and abs(a - (100 - t) / 100) < 0.011, f'{where}: card {measured["card"]}')
                for kind, floor in (('text', 4.5), ('marks', 3.0)):
                    # an author's Row Background fx fill may equal the sparkline colour: marks there are reported,
                    # not gated (the B4 rule covers the row's text); on the card's own rows they are gated
                    gated = kind == 'text' or 'fx' not in label
                    key = kind if gated else 'fx marks'
                    for name, r in measured[kind]:
                        if r < worst.setdefault(key, (99, ''))[0]:
                            worst[key] = (round(r, 2), where, name)
                        check(not gated or r >= floor, f'{where}: {kind} {name} {r:.2f}:1 under {floor}:1')
                for name, r in measured['chrome']:
                    if r < worst['chrome'][0]:
                        worst['chrome'] = (round(r, 2), where, name)
    return n


@case('S01', 'rule 1 Table: dark page, painted Background, no colour saved -> the #0d0d24 card, exactly the pre-round render of that card saved; text 4.5:1, marks 3:1')
def s01(rig, ctx):
    worst = {'text': (99, ''), 'marks': (99, ''), 'chrome': (99, '')}
    n = rule1_fires(rig, rule1_matrix()['table'], worst)
    check(worst['text'][0] < 99 and worst['marks'][0] < 99, f'nothing measured: {worst}')
    return (f"{n} renders; lowest text {worst['text']}; lowest mark {worst['marks']}; reported, not gated: marks on fx row fills "
            f"lowest {worst.get('fx marks')}, ticks and borders lowest {worst['chrome']}")


@case('S02', 'rule 1 Cycle: every style on a dark page with no colour saved -> the #0d0d24 card as the pre-round head paints it saved; text 4.5:1')
def s02(rig, ctx):
    worst = {'text': (99, ''), 'marks': (99, ''), 'chrome': (99, '')}
    n = rule1_fires(rig, rule1_matrix()['cycle'], worst)
    return f"{n} renders; lowest text {worst['text']}"


@case('S03', 'rule 1 setup and no-rows messages: dark page, no colour saved -> the #0d0d24 card as the pre-round head paints it saved; text 4.5:1')
def s03(rig, ctx):
    worst = {'text': (99, ''), 'marks': (99, ''), 'chrome': (99, '')}
    n = rule1_fires(rig, rule1_matrix()['empty'], worst)
    check(worst['text'][0] < 99, 'no message text measured')
    return f"{n} renders; lowest text {worst['text']}"


def same_as_pre(rig, fixture, objects, where, **k):
    head = rig.view(fixture, objects, **k)
    pre = rig.dom('pre', fixture, objects, **k)
    verdict, _, detail = legacy_view.explain(pre, head, f'shared2:{where}', PRE_SHA)
    check(verdict != 'unexplained', f'{where}: differs from the pre-round head (legacy view): {detail}')


@case('S04', 'rule 1 does not fire where a Background colour is saved: #ffffff, or a #3a7bd5 conditional-formatting result (same metadata field)')
def s04(rig, ctx):
    n = 0
    for shapes in rule1_matrix().values():
        for label, fixture, base in shapes:
            for colour in ('#ffffff', '#3a7bd5'):
                for t in (0, 40):
                    same_as_pre(rig, fixture, merge(base, painted(t, colour)), f'{label} saved {colour} T{t}', page_cfg=DARK_PAGES['#07071a'])
                    n += 1
    return f'{n} renders identical to the pre-round head (Table, Cycle x3 styles, setup and no-rows; dark page)'


@case('S05', 'rule 1 does not fire on a light page, forced modes, transparency 100, Show Background off or high contrast')
def s05(rig, ctx):
    n = 0
    dark = DARK_PAGES['#07071a']
    for shapes in rule1_matrix().values():
        for label, fixture, base in shapes:
            variants = [
                ('light page T0', merge(base, painted(0)), LIGHT_PAGE, False),
                ('light page T40', merge(base, painted(40)), LIGHT_PAGE, False),
                ('forced dark T0', merge(base, painted(0), {'codexTheme': {'mode': 'dark'}}), dark, False),
                ('forced light T0', merge(base, painted(0), {'codexTheme': {'mode': 'light'}}), dark, False),
                ('forced dark + neon T0', merge(base, painted(0), {'codexTheme': {'mode': 'dark', 'neon': True}}), dark, False),
                ('unpainted (default T100)', base, dark, False),
                ('T100 saved', merge(base, painted(100)), dark, False),
                ('T100 + light Row colour', merge(base, painted(100), {'tableSettings': {'rowColor': {'solid': {'color': '#f1f3ff'}}}}), dark, False),
                ('Show Background off, T0', merge(base, painted(0), {'background': {'show': False}}), dark, False),
                ('high contrast T0', merge(base, painted(0)), dark, True),
            ]
            for vname, objects, page, hc in variants:
                same_as_pre(rig, fixture, objects, f'{label} {vname}', page_cfg=page, hc=hc)
                n += 1
    return f'{n} renders identical to the pre-round head'


ACCENT_JS = r"""() => {
  const host = document.getElementById('host');
  const hr = host.getBoundingClientRect();
  const one = cls => { const e = host.querySelector(cls); if (!e) return null; const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return { display: cs.display, w: e.style.width, h: e.style.height, style: e.getAttribute('style'),
             l: r.left - hr.left, t: r.top - hr.top, r: r.right - hr.left, b: r.bottom - hr.top }; };
  const scrolls = [];
  for (const e of [document.scrollingElement, host, ...host.querySelectorAll('*')]) {
    if (e.scrollWidth > e.clientWidth + 0.5 || e.scrollHeight > e.clientHeight + 0.5) {
      const cs = getComputedStyle(e);
      const ox = e === document.scrollingElement ? 'doc' : cs.overflowX, oy = e === document.scrollingElement ? 'doc' : cs.overflowY;
      if (/auto|scroll|doc/.test(ox + oy)) scrolls.push((e.className && e.className.baseVal === undefined ? e.className : e.tagName) + ' ' + (e.scrollWidth > e.clientWidth + 0.5 ? 'x' : '') + (e.scrollHeight > e.clientHeight + 0.5 ? 'y' : ''));
    }
  }
  return { tl: one('.codex-card-signature-tl'), br: one('.codex-card-signature-br'), cw: host.clientWidth, ch: host.clientHeight,
           W: hr.width, H: hr.height, scrolls: scrolls.filter(s => !s.startsWith('st-table-body')) };
}"""

LADDER = [(552, 233), (400, 300), (300, 200), (240, 160), (200, 156), (200, 155), (180, 120), (150, 100),
          (120, 80), (100, 70), (90, 60), (40, 30), (30, 14)]


def arm_formula(cw, ch, size=52):
    return min(size, max(12, math.floor(min(cw, ch) / 3)))


@case('S06', 'rule 2: corner accent arm = min(52, max(12, floor(shorter inner side / 3))) down to 90x60, border 0/8; never larger, never outside, no scroller added; Accent Bar untouched')
def s06(rig, ctx):
    n, shrunk, fx = 0, 0, render.load_fixtures()
    shapes = [('table', FIX, {}), ('setup message', fx['no-bucket'], {}), ('cycle', cycle_fixtures()['weekday'], cycle_objects(STYLES[0]))]
    for label, fixture, base in shapes:
        for border in (0, 8):
            bobj = {'visualBorder': {'show': True, 'width': border}} if border else {}
            for style in ('cornerBracket', 'glassTube', 'flatBar'):
                sobj = {'cardSignature': {'style': style}} if style != 'cornerBracket' else {}
                for (w, h) in LADDER:
                    objects = merge(base, bobj, sobj)
                    where = f'{label} {style} border {border} {w}x{h}'
                    hp = rig.mount('head', fixture, objects, w=w, h=h)
                    head, head_dom = hp.evaluate(ACCENT_JS), legacy_view.view(hp, PRE_SHA)[0]
                    pp = rig.mount('pre', fixture, objects, w=w, h=h)
                    pre, pre_dom = pp.evaluate(ACCENT_JS), pp.evaluate('stSerialize()')
                    n += 1
                    for corner in ('tl', 'br'):
                        a, b = head[corner], pre[corner]
                        if b is None or b['display'] == 'none':
                            check(a is None or a['display'] == 'none', f'{where} {corner}: shown, hidden before')
                            continue
                        if style == 'flatBar':
                            check(a['style'] == b['style'], f'{where} {corner}: flat bar style moved {b["style"]} -> {a["style"]}')
                            continue
                        arm = arm_formula(head['cw'], head['ch'])
                        check(a['w'] == f'{arm}px' and a['h'] == f'{arm}px', f'{where} {corner}: arm {a["w"]}x{a["h"]}, formula {arm}px (inner {head["cw"]}x{head["ch"]})')
                        check(float(a['w'][:-2]) <= float(b['w'][:-2]), f'{where} {corner}: arm {a["w"]} larger than before {b["w"]}')
                        check(a['l'] >= -0.5 and a['t'] >= -0.5 and a['r'] <= head['W'] + 0.5 and a['b'] <= head['H'] + 0.5,
                              f'{where} {corner}: outside the card {a}')
                        if arm < 52:
                            shrunk += 1
                    check(set(head['scrolls']) <= set(pre['scrolls']), f'{where}: scroller added {set(head["scrolls"]) - set(pre["scrolls"])}')
                    if min(head['cw'], head['ch']) >= 156:
                        verdict, _, detail = legacy_view.explain(pre_dom, head_dom, f'shared2:{where}', PRE_SHA)
                        check(verdict != 'unexplained', f'{where}: DOM differs at 156 px and up (legacy view): {detail}')
    check(shrunk > 0, 'no accent ever shrank: the ladder never reached the rule')
    return f'{n} renders (3 shapes x border 0/8 x 3 styles x {len(LADDER)} sizes); {shrunk} shrunk corners all on the formula, none larger, none outside, no scroller added; 156 px and up DOM-identical; Accent Bar style identical'


# Microsoft's output (powerbi-visuals-utils-formattingutils, valueFormatter.format(v, fmt, undefined, 'en-US')),
# measured 2026-11-20 with the round's oracle. SCALED: Microsoft divides by 1000 per scaling comma.
VALUES = [0, 12345, 4567890, -1234567, 999, -0.4, 1234.5678]
SCALED = {
    '#,0,': ['0', '12', '4,568', '-1,235', '1', '0', '1'],
    '#,0,,': ['0', '0', '5', '-1', '0', '0', '0'],
    '#,##0,,': ['0', '0', '5', '-1', '0', '0', '0'],
    '#,0,,.0"M"': ['0.0M', '0.0M', '4.6M', '-1.2M', '0.0M', '0.0M', '0.0M'],
    '#,0,.00': ['0.00', '12.35', '4,567.89', '-1,234.57', '1.00', '0.00', '1.23'],
    '#,0,.0"K"': ['0.0K', '12.3K', '4,567.9K', '-1,234.6K', '1.0K', '0.0K', '1.2K'],
    '$#,0,': ['$0', '$12', '$4,568', '-$1,235', '$1', '$0', '$1'],
    '$#,0,.0': ['$0.0', '$12.3', '$4,567.9', '-$1,234.6', '$1.0', '$0.0', '$1.2'],
}
# Not scaled by Microsoft. Until fix round 2 Step S these were pinned byte-identical to the pre-round head; Step S
# copied the canonical shared formatter (sha256 9109c824...), which prints Microsoft's text for every one of them,
# so they are now pinned to Microsoft's output (measured with the round's oracle, re-measured with --oracle).
# `#,0.0,,"M"` and `0.0,,"M"`: Microsoft does not scale a comma that a literal follows and prints it (",,M").
UNSCALED_MS = {
    '#,0.0,,"M"': ['0.0,,M', '12,345.0,,M', '4,567,890.0,,M', '-1,234,567.0,,M', '999.0,,M', '-0.4,,M', '1,234.6,,M'],
    '0.0,,"M"': ['0.0,,M', '12345.0,,M', '4567890.0,,M', '-1234567.0,,M', '999.0,,M', '-0.4,,M', '1234.6,,M'],
    '#,0,,"M"': ['0M', '12,345M', '4,567,890M', '-1,234,567M', '999M', '0M', '1,235M'],
    '$#,0,"K"': ['$0K', '$12,345K', '$4,567,890K', '-$1,234,567K', '$999K', '$0K', '$1,235K'],
    '#,0': ['0', '12,345', '4,567,890', '-1,234,567', '999', '0', '1,235'],
    '$#,0': ['$0', '$12,345', '$4,567,890', '-$1,234,567', '$999', '$0', '$1,235'],
    '#,0.00': ['0.00', '12,345.00', '4,567,890.00', '-1,234,567.00', '999.00', '-0.40', '1,234.57'],
    '0.0%': ['0.0%', '1234500.0%', '456789000.0%', '-123456700.0%', '99900.0%', '-40.0%', '123456.8%'],
    '#,0;(#,0)': ['0', '12,345', '4,567,890', '(1,234,567)', '999', '(0)', '1,235'],
}
UNSCALED = list(UNSCALED_MS)
# B8 (shared round 1 carried in): quoted literals around the digits print, as Microsoft prints them. `0.0" kg"`
# only at values under 1000: the legacy path groups a format with no grouping comma (OPEN below covers `0,`).
LITERALS = {
    '#,0.00 "hrs"': ([0, 12345, 4567890, -1234567, 999, -0.4, 1234.5678],
                     ['0.00 hrs', '12,345.00 hrs', '4,567,890.00 hrs', '-1,234,567.00 hrs', '999.00 hrs', '-0.40 hrs', '1,234.57 hrs']),
    '0.0" kg"': ([0, 999, -0.4, 12.25], ['0.0 kg', '999.0 kg', '-0.4 kg', '12.3 kg']),
}
# Shared-code divergences from Microsoft, pinned at today's output (OPEN: red the day the shared code changes).
# Fix round 1 (Step 0, home eaaa4f22): the two `0,` pins ("ours groups, Microsoft does not") are WITHDRAWN: the
# shared code now groups only where the pattern has a grouping comma, so they moved to GROUPING below.
OPEN = {
    # a negative section whose comma is followed by a literal: Microsoft does not scale it, the shared code scales
    # every section by the positive section's power
    ('#,0,;(#,0,)', -1234567): ('(1,235)', '(1,234,567)'),
}
# Step 0 (registered grouping-follows-pattern): separators only where the pattern's integer part has a grouping comma.
# Literals measured with Microsoft's formatter (re-measured with --oracle); the head prints them, c98f87e did not.
GROUPING = {
    ('0,', 4567890): '4568',
    ('0,', -1234567): '-1235',
    ('0.0" kg"', 12345): '12345.0 kg',
    ('0', 1234.5): '1235',
    ('', 1234.5): '1234.5',
    ('#,0.0%', 123.4): '12,340.0%',
}
GROUPING_PRE = 'c98f87e'


def fmt_eval(pairs, rev=None, out=None):
    cmd = ['node', str(HERE / 'shared2_format.cjs')] + ([rev] if rev else [])
    r = subprocess.run(cmd, input=json.dumps(pairs), capture_output=True, text=True, env=dict(os.environ, **({'ST_OUT': out} if out else {})))
    if r.returncode != 0:
        raise RuntimeError(f'shared2_format.cjs failed: {r.stderr[-400:]}')
    return json.loads(r.stdout)


def oracle_eval(pairs, oracle):
    probe = r"""globalThis.window = globalThis; globalThis.document = globalThis.document || { documentElement: {} };
const vf = require(process.argv[1] + '/lib/src/index.js').valueFormatter;
const out = JSON.parse(require('fs').readFileSync(0, 'utf8')).map(([v, f]) => vf.format(v, f, undefined, 'en-US'));
process.stdout.write(JSON.stringify(out));"""
    r = subprocess.run(['node', '--no-warnings', '-e', probe, oracle], input=json.dumps(pairs), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'oracle failed: {r.stderr[-400:]}')
    return json.loads(r.stdout)


@case('S07', 'rule 3: scaling commas print what Microsoft prints (and did not before); unscaled formats print Microsoft\'s text (Step S); one divergence pinned OPEN')
def s07(rig, ctx):
    lit = [[v, f] for f, (vals, _) in LITERALS.items() for v in vals]
    pairs = [[v, f] for f in SCALED for v in VALUES] + [[v, f] for f in UNSCALED for v in VALUES] + [[v, f] for (f, v) in OPEN] + lit
    gpairs = [[v, f] for (f, v) in GROUPING]
    ghead, gpre = fmt_eval(gpairs), fmt_eval(gpairs, GROUPING_PRE)
    if ctx.oracle:
        check(oracle_eval(gpairs, ctx.oracle) == list(GROUPING.values()), 'GROUPING oracle values moved')
    for (k, want), got, old in zip(GROUPING.items(), ghead, gpre):
        check(got == want, f'GROUPING {k}: {got!r} vs Microsoft {want!r}')
        check(old != want, f'GROUPING {k}: {GROUPING_PRE} already printed {want!r} (the case cannot see Step 0)')
    head = fmt_eval(pairs)
    pre = fmt_eval(pairs, PRE_SHA)
    if ctx.oracle:
        ms = oracle_eval(pairs, ctx.oracle)
        want = [x for f in SCALED for x in SCALED[f]]
        check(ms[:len(want)] == want, 'the recorded Microsoft outputs no longer match the oracle')
        u0 = len(SCALED) * len(VALUES)
        check(ms[u0:u0 + len(UNSCALED) * len(VALUES)] == [x for f in UNSCALED for x in UNSCALED_MS[f]], 'the recorded unscaled Microsoft outputs no longer match the oracle')
        o0 = len(SCALED) * len(VALUES) + len(UNSCALED) * len(VALUES)
        check(ms[o0:o0 + len(OPEN)] == [m for (_, m) in OPEN.values()], 'OPEN oracle values moved')
        check(ms[o0 + len(OPEN):] == [x for _, (_, w) in LITERALS.items() for x in w], 'the recorded literal outputs no longer match the oracle')
    i, before_wrong = 0, 0
    for f, expect in SCALED.items():
        got, old = head[i:i + len(VALUES)], pre[i:i + len(VALUES)]
        check(got == expect, f'{f}: {got} vs Microsoft {expect}')
        wrong = sum(1 for o, e in zip(old, expect) if o != e)
        check(wrong > 0, f'{f}: the pre-round head already printed Microsoft\'s output (the case cannot see rule 3)')
        before_wrong += wrong
        i += len(VALUES)
    unscaled_moved = 0
    for f in UNSCALED:
        got, old = head[i:i + len(VALUES)], pre[i:i + len(VALUES)]
        check(got == UNSCALED_MS[f], f'{f}: {got} vs Microsoft {UNSCALED_MS[f]}')
        unscaled_moved += sum(1 for o, e in zip(old, UNSCALED_MS[f]) if o != e)
        i += len(VALUES)
    for (f, v), (pinned, ms) in OPEN.items():
        check(head[i] == pinned, f'OPEN {f} {v}: now {head[i]!r} (pinned {pinned!r}, Microsoft {ms!r}): update the pin and the report')
        i += 1
    for f, (vals, want) in LITERALS.items():
        got, old = head[i:i + len(vals)], pre[i:i + len(vals)]
        check(got == want, f'B8 {f}: {got} vs Microsoft {want}')
        check(old != want, f'B8 {f}: the pre-round head already printed the literal')
        i += len(vals)
    src = 'live oracle' if ctx.oracle else 'recorded literals'
    return (f'{len(SCALED)} scaling formats x {len(VALUES)} values = Microsoft ({src}); pre-round head wrong on {before_wrong} of '
            f'{len(SCALED) * len(VALUES)}; {len(UNSCALED)} unscaled formats x {len(VALUES)} = Microsoft ({unscaled_moved} differ from the pre-round head);{len(OPEN)} OPEN pins hold; '
            f'B8 literals: {len(lit)} outputs = Microsoft, pre-round head without the unit; GROUPING {len(GROUPING)} = Microsoft, {GROUPING_PRE} grouped')


def measure_fixture(fmt):
    cols = [dict(c, format=fmt) if c['key'] == 'rev' else c for c in COLUMNS]
    return {**FIX, 'columns': cols}


CELL_JS = "() => [...document.querySelectorAll('tbody tr td.measure-cell')].map(td => td.textContent.trim()).filter(t => !/[▲▼]/.test(t))"


@case('S08', 'rule 3 in a render: `#,0,` and `#,0,,.0"M"` print the scaled value; `#,0.0,,"M"` prints Microsoft\'s text (Step S)')
def s08(rig, ctx):
    out = []
    # the value column is each team's total (tests/desktop3_tests.py TEAMS): 308000, 305000, 285000, 267000
    # Step S (canonical shared formatter): `#,0.0,,"M"` prints what Microsoft prints, the unscaled value and ",,M"
    for fmt, want in (('#,0,', ['308', '305', '285', '267']), ('#,0,,.0"M"', ['0.3M', '0.3M', '0.3M', '0.3M']),
                      ('#,0.0,,"M"', ['308,000.0,,M', '305,000.0,,M', '285,000.0,,M', '267,000.0,,M'])):
        head = rig.mount('head', measure_fixture(fmt), {}, w=552, h=320).evaluate(CELL_JS)
        pre = rig.mount('pre', measure_fixture(fmt), {}, w=552, h=320).evaluate(CELL_JS)
        check(head == want, f'{fmt}: {head} vs {want}')
        check(pre != want, f'{fmt}: the pre-round head already printed {pre}')
        out.append(f'{fmt} {pre} -> {head}')
    return '; '.join(out)


class Ctx:
    oracle = None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    ap.add_argument('--only', default='')
    ap.add_argument('--oracle', default=None, help='a powerbi-visuals-utils-formattingutils package directory to re-measure S07 against')
    args = ap.parse_args()
    ctx = Ctx()
    ctx.oracle = args.oracle
    only = set(x for x in args.only.split(',') if x)
    try:
        pre = pre_bundle()
    except Exception as e:
        print(f'HARNESS ERROR: pre-round bundle: {e}')
        sys.exit(3)
    passed, failed = 0, []
    with sync_playwright() as runner:
        b = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'],
                                   ignore_default_args=['--hide-scrollbars'])
        rig = None
        try:
            rig = Rig(b, Path(args.bundle), pre)
            for cid, title, fn in CASES:
                if only and cid not in only:
                    continue
                try:
                    detail = fn(rig, ctx)
                    passed += 1
                    print(f'PASS {cid} {title}: {detail}', flush=True)
                except AssertionError as e:
                    failed.append(cid)
                    print(f'FAIL {cid} {title}: {e}', flush=True)
                except Exception as e:  # the harness itself broke: not a verdict
                    print(f'HARNESS ERROR {cid}: {type(e).__name__}: {e}')
                    sys.exit(3)
            print(f'renders: {rig.renders}')
        finally:
            if rig:
                rig.close()
            b.close()
    total = passed + len(failed)
    print(f'SHARED2 {passed}/{total} passed' + (f'; failed {failed}' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
