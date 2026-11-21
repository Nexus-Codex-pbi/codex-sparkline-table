"""Growth gate (fix round 2, item B; round 1 fix 8, review Medium 6, ruling R1).

The one-pixel ladder: Table and the three Cycle styles x Content padding 0/8/32 x font 8/12/24 x 1/8/16/60
stations (positive data, so Share of Period draws), width 90..600 at heights 120/220/420 and height 48..420 at
widths 186/350/600, every pixel. One mount per ladder; each step is ST.updateVisual with the new viewport.

Each step reads one state and ranks it in R1's ONE total order (highest priority first):
  Table  (1) at least one whole row; (2) header row shown and every column reachable (drawn in view or reachable
         by the horizontal scrollbar); (3) whole rows in view; (4) furniture: title, sparkline column, the row
         label's visible characters.
  Cycle  (1) panels (Weekday, Share) or rows (Table rows) in view; (2) points in view and value texts shown;
         (3) panel/row labels, figures and numeric headers shown; (4) furniture: legend, no pager.
         Fix round 3 (ruling R3a): a panel counts only when it is readable (its plot at least RB4's minimum,
         max(40, 3.4 x font) high and 40 wide); a point hit target (.st-cycle-point, transparent) counts by its
         centre, a drawn bar by its whole box. The class steps are printed by kind (CLASS-KIND: which priority
         rose, which fell, how often).
A step n -> n+1 FALLS when any priority's value drops. The fall is class `yields-to-higher-priority` only when a
strictly higher priority rises at the same step (printed with both tuples); any other fall fails the gate.

No-blink: per ladder, the on-to-off transitions of each chrome element (header row, numeric headers, pager and its
"Panels a-b of n" cue, sparkline column, legend). Bar: at most 1 per element per ladder. Printed: the max per
ladder, ladders with 2 or more, and the worst ladder with its sizes. Elements admitted by room alone are listed
in BLINK_ADMITTED with the arrival step that names them (none unless a run shows the bar exceeded).

Usage: growth_check.py [--bundle B] [--quick] [--only table,weekdayPanels,...] [--json OUT]
  exit 1 when a fall outside the class or a blink over the bar remains.
"""
import argparse
import collections
import itertools
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402

MODES = ['table', 'tableRows', 'weekdayPanels', 'shareOfMonthBars']
PADS = [0, 8, 32]
FONTS = [8, 12, 24]
STATIONS = [1, 8, 16, 60]
LADDERS = [('width', h, range(90, 601)) for h in (120, 220, 420)] + [('height', w, range(48, 421)) for w in (186, 350, 600)]
CHROME = ['header', 'numericHeaders', 'pager', 'sparkline', 'legend']

# one state per step; values that the order compares are numbers (higher is better)
STATE_JS = r"""(plotMinH) => {
  const root = document.querySelector('#host');
  const R = root.getBoundingClientRect();
  const els = s => [...root.querySelectorAll(s)];
  const shown = e => { const b = e.getBoundingClientRect(); if (b.width <= .5 || b.height <= .5) return false;
    for (let p = e; p && p !== root; p = p.parentElement) if (getComputedStyle(p).display === 'none' || getComputedStyle(p).visibility === 'hidden') return false;
    return true; };
  // the area a row must sit in whole: its scroller's client box, clipped to the card
  const inView = (e, box) => { const b = e.getBoundingClientRect();
    const top = Math.max(R.top, box.top), bottom = Math.min(R.bottom, box.bottom), left = Math.max(R.left, box.left), right = Math.min(R.right, box.right);
    // a Table row under the header starts 1 px above the body (the pull-up that shares the header's grid line)
    return b.top >= top - 1.1 && b.bottom <= bottom + .6 && b.left < right && b.right > left; };
  const clientBox = s => { if (!s) return R; const b = s.getBoundingClientRect();
    return { top: b.top + s.clientTop, left: b.left + s.clientLeft, bottom: b.top + s.clientTop + s.clientHeight, right: b.left + s.clientLeft + s.clientWidth }; };
  const table = root.querySelector('table');
  if (table) {
    const body = root.querySelector('.st-table-body');
    const box = clientBox(body);
    const rows = els('tbody tr').filter(tr => tr.querySelector('td') && shown(tr) && !tr.classList.contains('st-spacer') && inView(tr, box));
    const ths = els('thead th').filter(shown);
    const head = root.querySelector('.st-table-head');
    const headerShown = !!(ths.length && head && shown(head) && head.getBoundingClientRect().bottom <= R.bottom + .6);
    // every column reachable: each header cell (or first-row cell when the header is not drawn) lies inside the
    // horizontal scroll range of the body, which is reachable only when the body can scroll sideways or is wide enough
    const first = root.querySelector('tbody tr td') ? [...root.querySelector('tbody tr').querySelectorAll('td')] : [];
    const cols = ths.length || first.length;
    const sx = body ? body.scrollWidth - body.clientWidth : 0;
    const canScrollX = body && /auto|scroll/.test(getComputedStyle(body).overflowX) && getComputedStyle(body).scrollbarWidth !== 'none';
    const allReachable = cols > 0 && (sx <= 1 || canScrollX);
    const title = els('.st-title, .sparkline-title, .card-title').filter(shown).length > 0;
    const spark = els('tbody tr:first-child svg.sparkline-svg').filter(shown).length > 0;
    const label = (() => { const td = root.querySelector('tbody tr td'); if (!td) return 0; const t = (td.innerText || '').replace('…', ''); return t.length; })();
    return { kind: 'table', p: [rows.length >= 1 ? 1 : 0, headerShown && allReachable ? 1 : 0, rows.length, (title ? 1 : 0) + (spark ? 1 : 0)],
      label, chrome: { header: headerShown, numericHeaders: false, pager: false, sparkline: spark, legend: false },
      cue: '', strings: ths.map(t => t.innerText) };
  }
  const plot = root.querySelector('.st-cycle-rows-body') || root.querySelector('.st-cycle-plot') || root;
  const box = clientBox(plot);
  // fix round 3 (R3a): a panel counts as shown only when it is readable, its plot at least RB4's minimum
  // (max(40, 3.4 x font) high, 40 wide); a row counts when it is whole in view
  const readable = e => { if (!e.classList.contains('st-cycle-panel')) return true; const s = e.querySelector('svg.st-cycle-svg');
    if (!s) return false; const b = s.getBoundingClientRect(); return b.width >= 40 - .5 && b.height >= plotMinH - .5; };
  const units = els('.st-cycle-panel, .st-cycle-row').filter(e => shown(e) && inView(e, box) && readable(e));
  // a point counts by its centre (fix round 3): .st-cycle-point is the transparent hit target over the data point
  // (radius up to 9 px), not a drawn mark, and its box reaches past a row at the top or bottom of the domain (fix
  // round 1's F4 rule: transparent hit targets are not marks); a drawn bar counts by its whole box
  const centred = e => { const b = e.getBoundingClientRect(), x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
    return b.width > .5 && x >= Math.max(R.left, box.left) - .6 && x <= Math.min(R.right, box.right) + .6 && y >= Math.max(R.top, box.top) - .6 && y <= Math.min(R.bottom, box.bottom) + .6; };
  const pts = els('.st-cycle-point').filter(e => shown(e) && centred(e)).length + els('rect.st-cycle-bar').filter(e => shown(e) && inView(e, box)).length;
  // R1 (2) points and their value text; (3) labels, headers and figures (fix round 3: the panel figure and the
  // numeric header cells were counted in (2), the header cells a second time in (3))
  const vals = els('.st-cycle-row-value').filter(shown).length;
  const labels = els('.st-cycle-panel-label, .st-cycle-row-label, .st-cycle-panel-figure').filter(shown).length;
  const hcells = els('.st-cycle-rows-hcell').filter(shown).length;
  const pager = els('.st-cycle-pager').filter(shown);
  const cue = pager.length ? (pager[0].innerText || '').replace(/\s+/g, ' ').trim() : '';
  const legend = els('.st-cycle-legend').filter(shown).length > 0;
  return { kind: 'cycle', p: [units.length, pts + vals, labels + hcells, (legend ? 1 : 0) + (pager.length ? 0 : 1)], label: 0,
    chrome: { header: false, numericHeaders: hcells > 0, pager: pager.length > 0, sparkline: els('.st-cycle-row-spark svg, .st-cycle-svg').filter(shown).length > 0, legend },
    cue, strings: [] };
}"""


def fixture(n):
    cols = [{'key': 'Station', 'name': 'Station', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text'},
            {'key': 'Day', 'name': 'Day', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'date'},
            {'key': 'Output', 'name': 'Output', 'roles': ['measures', 'sparklineValue'], 'place': 'value', 'type': 'numeric', 'format': '#,0'},
            {'key': 'Units', 'name': 'Units', 'roles': ['measures'], 'place': 'value', 'type': 'numeric', 'format': '#,0'}]
    rows = []
    for i in range(n):
        for d in range(14):  # two weeks of days: 7 weekday buckets, 2 periods (positive data for the share style)
            day = f'@@date:2026-03-{d + 2:02d}'
            rows.append({'Station': f'Kiln {i:02d}', 'Day': day, 'Output': 10 + (i * 7 + d * 3) % 29, 'Units': 1 + (i + d) % 9})
    return {'columns': cols, 'rows': rows}


def objects(mode, pad, font):
    o = {'tableSettings': {'fontSize': font}, 'contentPadding': {k: pad for k in ('left', 'right', 'top', 'bottom')}}
    if mode != 'table':
        o['cycleSettings'] = {'mode': 'cycle', 'style': mode}
    return o


def rank_step(a, b):
    """(category, detail) for the step a -> b: None (no fall), 'class' (yields to a higher priority), 'fall'."""
    fell = [i for i in range(4) if b['p'][i] < a['p'][i]]
    if not fell:
        return None
    top = min(fell)
    rose = [i for i in range(top) if b['p'][i] > a['p'][i]]
    return 'class' if rose else 'fall'


def blinks(states):
    out = {}
    for el in CHROME:
        on = [s['chrome'][el] for s in states]
        out[el] = sum(1 for x, y in zip(on, on[1:]) if x and not y)
    return out


def run(bundle, quick=False, only=None, out_json=None):
    t0 = time.time()
    modes = [m for m in MODES if not only or m in only]
    falls = collections.Counter()
    steps = collections.Counter()
    examples = collections.defaultdict(list)
    class_steps = []
    blink_rows = []
    witnesses = []
    stations = [8] if quick else STATIONS
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'], ignore_default_args=['--hide-scrollbars'])
        ctx, page, errors = render.make_page(br, 640, 440, bundle)
        for mode, pad, font, n in itertools.product(modes, PADS, FONTS, stations):
            fx = fixture(n)
            for axis, other, values in LADDERS:
                values = list(values)
                w0, h0 = (values[0], other) if axis == 'width' else (other, values[0])
                cfg = render.config_for(fx, 'light', (w0, h0), objects(mode, pad, font))
                page.evaluate("() => { const h = document.getElementById('host'); if (h) h.remove(); }")
                page.evaluate('c => ST.mountVisual(c)', cfg)
                page.evaluate('ST.settle()')
                states = page.evaluate("""([ax, vs, js, mh]) => { const f = eval(js); return vs.map(v => { ST.updateVisual('host', {[ax]: v}); return f(mh); }); }""",
                                       [axis, values, STATE_JS, max(40, 3.4 * font)])
                key = f'{mode} pad {pad} font {font} n {n} {axis} @{other}'
                for v, (a, b) in zip(values[1:], zip(states, states[1:])):
                    steps[mode] += 1
                    c = rank_step(a, b)
                    if c is None:
                        continue
                    falls[(mode, c)] += 1
                    rec = (key, v - 1, v, a['p'], b['p'], a['cue'], b['cue'])
                    if c == 'class':
                        class_steps.append(rec)
                    elif len(examples[mode]) < 6:
                        examples[mode].append(rec)
                    if c == 'fall':
                        witnesses.append(rec)
                bl = blinks(states)
                worst_el = max(bl, key=bl.get)
                blink_rows.append((key, bl, worst_el, [values[i + 1] for i, (x, y) in enumerate(zip(states, states[1:]))
                                                       if x['chrome'][worst_el] and not y['chrome'][worst_el]]))
        ctx.close()
        br.close()
    if errors:
        print(f'GROWTH page errors: {errors[:3]}')
    for mode in modes:
        print(f'GROWTH {mode}: {steps[mode]} steps; falls outside the class {falls[(mode, "fall")]}; yields-to-higher-priority {falls[(mode, "class")]}')
        for rec in examples[mode]:
            print(f'  FALL {rec[0]} {rec[1]}->{rec[2]}: {rec[3]} -> {rec[4]} cue {rec[5]!r} -> {rec[6]!r}')
    print(f'GROWTH class steps (yields-to-higher-priority): {len(class_steps)}')
    kinds = collections.Counter((r[0].split()[0], min(i for i in range(4) if r[4][i] > r[3][i]), tuple(i for i in range(4) if r[4][i] < r[3][i]))
                                for r in class_steps)
    for (m, rose, fell), c in sorted(kinds.items()):
        print(f'  CLASS-KIND {m}: priority {rose + 1} rose, {[f + 1 for f in fell]} fell: {c}')
    for rec in class_steps[:40]:
        print(f'  CLASS {rec[0]} {rec[1]}->{rec[2]}: {rec[3]} -> {rec[4]}')
    over = [r for r in blink_rows if max(r[1].values()) >= 2]
    dist = collections.Counter(max(r[1].values()) for r in blink_rows)
    per_el = {el: sum(1 for r in blink_rows if r[1][el] >= 2) for el in CHROME}
    print(f'BLINK distribution of max on-to-off per ladder: {dict(sorted(dist.items()))}; ladders with 2 or more: {len(over)} of {len(blink_rows)}; by element {per_el}')
    if over:
        w = max(over, key=lambda r: max(r[1].values()))
        print(f'BLINK worst ladder: {w[0]} {w[1]} element {w[2]} turns off at {w[3][:12]}')
    total_fall = sum(v for (m, c), v in falls.items() if c == 'fall')
    ok = total_fall == 0 and not errors and not over
    print(f'GROWTH {"PASS" if ok else "FAIL"}: {sum(steps.values())} steps, {total_fall} falls outside the class, '
          f'{len(class_steps)} in yields-to-higher-priority, {len(over)} ladders over the blink bar, in {time.time() - t0:.0f}s')
    if out_json:
        Path(out_json).write_text(json.dumps({'falls': {f'{m}|{c}': v for (m, c), v in falls.items()}, 'steps': steps,
                                              'witnesses': witnesses, 'class': class_steps, 'blinks': blink_rows}))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    ap.add_argument('--quick', action='store_true', help='8 stations only')
    ap.add_argument('--only', default='')
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    ok = run(a.bundle, a.quick, set(x for x in a.only.split(',') if x), a.json or None)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
