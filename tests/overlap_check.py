#!/usr/bin/env python3
"""Cycle layout sanity: for every style x fixture x theme x viewport, no two text boxes overlap, no text
leaves the card horizontally, nothing scrolls horizontally, no number is truncated, every truncated label
carries its full text in a title, and no geometry is negative / NaN / Infinity. Truncated labels (panel
and row names, legend, notice, header cells: ellipsis by design) are counted, not failed.

  ST_OUT=/tmp/st-cycle-dev node tests/build.cjs && ST_OUT=/tmp/st-cycle-dev python3 tests/overlap_check.py
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
from cycle_fixtures import cycle_objects, fixtures  # noqa: E402

JS = """() => {
  const root = document.querySelector('.st-cycle-root');
  const card = document.querySelector('.sparkline-table-container');
  if (!root) return { problems: [], texts: 0, truncatedLabels: 0, diagnostic: (card && card.textContent || '').slice(0, 80) };
  const cb = card.getBoundingClientRect();
  const problems = [];
  const LABEL = ['st-cycle-panel-label', 'st-cycle-row-label', 'st-cycle-legend', 'st-cycle-notice', 'st-cycle-rows-hcell'];
  const leaves = Array.from(root.querySelectorAll('*')).filter(e =>
    Array.from(e.childNodes).some(n => n.nodeType === 3 && n.textContent.trim()));
  let truncatedLabels = 0;
  const boxes = [];
  for (const e of leaves) {
    const r = e.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.left < cb.left - 0.5 || r.right > cb.right + 0.5) problems.push('clipped-x "' + e.textContent.slice(0, 24) + '"');
    // clipped across (ellipsis) or down (a two-line clamp): either way the full text must ride in a title
    const truncated = (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1) && getComputedStyle(e).overflow === 'hidden';
    if (truncated) {
      if (LABEL.some(c => e.classList.contains(c))) {
        truncatedLabels++;
        if (!e.title || e.title !== e.textContent) problems.push('truncated label without full title "' + e.textContent.slice(0, 24) + '"');
      } else problems.push('truncated "' + e.textContent.slice(0, 24) + '"');
    }
    // a scrolled-out row is not visible, so it cannot collide
    // and a partly scrolled row is clipped by its scroller, so compare only the visible part of its box
    let vis = { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    const scroller = e.closest('.st-cycle-plot, .st-cycle-rows-body');
    if (scroller) {
      const sb = scroller.getBoundingClientRect();
      if (r.bottom <= sb.top || r.top >= sb.bottom) continue;
      vis = { left: r.left, right: r.right, top: Math.max(r.top, sb.top), bottom: Math.min(r.bottom, sb.bottom) };
    }
    boxes.push([e, vis]);
  }
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const [ea, a] = boxes[i], [eb, b] = boxes[j];
    if (ea.contains(eb) || eb.contains(ea)) continue;
    const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (w > 1 && h > 1) problems.push('overlap "' + ea.textContent.slice(0, 20) + '" x "' + eb.textContent.slice(0, 20) + '"');
  }
  for (const s of root.querySelectorAll('.st-cycle-plot, .st-cycle-rows-body, .st-cycle-root')) {
    if (s.scrollWidth > s.clientWidth + 1) problems.push('horizontal overflow in ' + s.className);
  }
  for (const e of root.querySelectorAll('*')) {
    const s = e.getAttribute('style') || '';
    if (/NaN|Infinity/.test(s)) problems.push('bad style ' + s.slice(0, 60));
    for (const m of s.matchAll(/(?:^|;)\\s*(width|height|left|top):\\s*(-[\\d.]+)/g)) problems.push('negative ' + m[1] + ' ' + m[2]);
    for (const a of ['x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'd', 'x1', 'x2', 'y1', 'y2']) {
      const v = e.getAttribute(a);
      if (v !== null && /NaN|Infinity/.test(v)) problems.push('bad ' + a + ' on ' + e.tagName);
      if (v !== null && ['width', 'height', 'r'].includes(a) && parseFloat(v) < 0) problems.push('negative ' + a + ' on ' + e.tagName);
    }
  }
  if (/NaN|Infinity|undefined|\u221e/.test(root.textContent)) problems.push('NaN/Infinity/undefined/infinity sign in text');
  return { problems, texts: boxes.length, truncatedLabels };
}"""


def main():
    bundle = render.OUT_ROOT / 'bundle' / 'visual.js'
    results = []
    cases = 0
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'])
        for style in ('weekdayPanels', 'tableRows', 'shareOfMonthBars'):
            for fname, fixture in fixtures().items():
                for theme in ('light', 'dark', 'hc'):
                    for vp in ('narrow', 'wide', (360, 300), (1280, 720)):
                        config = render.config_for(fixture, theme, vp, cycle_objects(style))
                        ctx, page, errors = render.make_page(browser, config['width'], config['height'], bundle)
                        try:
                            page.evaluate('c => ST.mountVisual(c)', config)
                            page.evaluate('ST.settle()')
                            r = page.evaluate(JS)
                        finally:
                            ctx.close()
                        if errors:
                            r['problems'].append(f'page errors {errors}')
                        cases += 1
                        r['case'] = f'{style}/{fname}/{theme}/{vp if isinstance(vp, str) else "x".join(map(str, vp))}'
                        results.append(r)
        browser.close()
    bad = [r for r in results if r['problems']]
    print(f'OVERLAP: {cases} cases, {len(bad)} with problems, '
          f'{sum(r["truncatedLabels"] for r in results)} truncated labels (ellipsis + title), '
          f'{sum(1 for r in results if "diagnostic" in r)} diagnostic states')
    for r in bad[:25]:
        print('  ', r['case'], r['problems'][:4])
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(results, indent=1))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
