#!/usr/bin/env python3
"""Scroll cue cases (owner rule 2026-11-24, registered U1): no whole-row scroll snap. When the rows overflow, the
body fills the room down to the card's inner bottom edge and the last row in view is partly cut, as in Power BI's own
table: that cut row is the cue there is more. No blank strip below the last whole row.

  python3 tests/cue_tests.py [--bundle PATH]      # CUE n/n passed

U01  fixture `many` (16+ rows), dark at the control's wide size 1024 x 560 and at 400 x 250, 600 x 300, 760 x 400,
     light at the three smaller sizes: the body scrolls; the last row in view ends beyond the body's visible bottom
     (a partly cut row); the gap from the body's bottom to the card's inner bottom (inside border and padding) is
     under 2 px; the header does not move on a scroll; the focused cut row (ArrowDown from the row above) scrolls
     fully into view; End brings the last row fully into view; a click on a row selects it.
Expected values are literals (the rule), never read from the production module.
"""
import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402
from desktop3_tests import new_page  # noqa: E402

SIZES = [('dark', 1024, 560), ('dark', 400, 250), ('dark', 600, 300), ('dark', 760, 400),
         ('light', 400, 250), ('light', 600, 300), ('light', 760, 400)]

STATE = """() => {
  const b = document.querySelector('.st-table-body'); if (!b) return null;
  const r = b.getBoundingClientRect(), hbar = b.offsetHeight - b.clientHeight, viewBottom = r.bottom - hbar;
  const grid = b.closest('.st-grid'), box = grid.parentElement, bs = getComputedStyle(box), br = box.getBoundingClientRect();
  const inner = br.bottom - (parseFloat(bs.borderBottomWidth) || 0) - (parseFloat(bs.paddingBottom) || 0);
  const rows = [...b.querySelectorAll('tbody tr')].map(tr => tr.getBoundingClientRect());
  let lastIdx = -1; rows.forEach((x, i) => { if (x.top < viewBottom - 0.5) lastIdx = i; });
  const head = document.querySelector('.st-table-head');
  return { overflow: b.scrollHeight > b.clientHeight + 0.5, viewTop: r.top, viewBottom, bodyBottom: r.bottom,
           inner, gap: inner - r.bottom, lastIdx, n: rows.length,
           lastTop: lastIdx >= 0 ? rows[lastIdx].top : null, lastBottom: lastIdx >= 0 ? rows[lastIdx].bottom : null,
           headTop: head ? head.getBoundingClientRect().top : null, st: b.scrollTop };
}"""

ROW_IN_VIEW = """i => { const b = document.querySelector('.st-table-body'), r = b.getBoundingClientRect();
  const vb = r.bottom - (b.offsetHeight - b.clientHeight), x = b.querySelectorAll('tbody tr')[i].getBoundingClientRect();
  return { whole: x.top >= r.top - 0.5 && x.bottom <= vb + 0.5, top: x.top - r.top, bottom: x.bottom - vb,
           focused: document.activeElement === b.querySelectorAll('tbody tr')[i] }; }"""


def settle(page):
    page.evaluate("""() => new Promise(res => { const b = document.querySelector('.st-table-body'); let last = -1, same = 0;
      const tick = () => { const v = b.scrollTop; same = v === last ? same + 1 : 0; last = v; if (same >= 6) res(); else requestAnimationFrame(tick); };
      setTimeout(() => requestAnimationFrame(tick), 60); })""")


def u01(browser, bundle):
    fixture = render.load_fixtures()['many']
    out, bad = [], []
    for theme, w, h in SIZES:
        ctx, page, errors = new_page(browser, bundle, w, h)
        page.evaluate('c => ST.mountVisual(c)', render.config_for(fixture, theme, (w, h), {}))
        page.evaluate('ST.settle()')
        s = page.evaluate(STATE)
        tag = f'{theme} {w}x{h}'
        if not s:
            bad.append(f'{tag}: no body')
            ctx.close()
            continue
        cut = s['lastBottom'] - s['viewBottom'] if s['lastBottom'] is not None else 0
        line = (f"{tag}: overflow {s['overflow']}, last row in view {s['lastIdx']} of {s['n']} ends {cut:+.2f} px past the "
                f"body's visible bottom, body-to-card gap {s['gap']:.2f} px")
        if not s['overflow']:
            bad.append(f'{tag}: rows do not overflow (the case needs overflow)')
        if cut <= 0.5:
            bad.append(f'{tag}: last row in view is whole ({cut:+.2f} px), no partly cut row')
        if not (-0.5 <= s['gap'] < 2):
            bad.append(f"{tag}: gap {s['gap']:.2f} px between the body and the card's inner bottom")
        # the focused cut row scrolls fully into view; the header stays put
        i = s['lastIdx']
        page.evaluate("i => document.querySelectorAll('.st-table-body tbody tr')[i].focus({ preventScroll: true })", i - 1)
        page.keyboard.press('ArrowDown')
        settle(page)
        f = page.evaluate(ROW_IN_VIEW, i)
        s2 = page.evaluate(STATE)
        line += f"; ArrowDown to row {i}: focused {f['focused']}, whole {f['whole']} (scrollTop {s2['st']})"
        if not (f['focused'] and f['whole']):
            bad.append(f"{tag}: focused cut row {i} not whole in view ({f})")
        if abs(s2['headTop'] - s['headTop']) > 0.5:
            bad.append(f"{tag}: header moved {s['headTop']} -> {s2['headTop']}")
        page.keyboard.press('End')
        settle(page)
        e = page.evaluate(ROW_IN_VIEW, s['n'] - 1)
        line += f"; End: last row whole {e['whole']}"
        if not (e['focused'] and e['whole']):
            bad.append(f'{tag}: End did not bring the last row whole into view ({e})')
        # a click on a row still selects it
        page.evaluate("() => { const b = document.querySelector('.st-table-body'); b.scrollTop = 0; }")
        settle(page)
        page.click('.st-table-body tbody tr:nth-child(2) td')
        page.evaluate('ST.settle()')
        sel = page.evaluate('() => JSON.stringify(ST.instances.host.receipts.select || ST.instances.host.receipts.selections || null)')
        dimmed = page.evaluate("() => [...document.querySelectorAll('.st-table-body tbody tr')].filter(tr => parseFloat(getComputedStyle(tr).opacity) < 1).length")
        line += f'; click row 2: {dimmed} rows dimmed'
        if dimmed < 1:
            bad.append(f'{tag}: a row click selected nothing ({sel})')
        if errors:
            bad.append(f'{tag}: page errors {errors[:1]}')
        ctx.close()
        out.append(line)
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    args = ap.parse_args()
    with sync_playwright() as runner:
        b = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'],
                                   ignore_default_args=['--hide-scrollbars'])
        try:
            out, bad = u01(b, Path(args.bundle))
        except Exception as e:  # the harness itself broke: not a verdict
            import traceback
            traceback.print_exc()
            print(f'HARNESS ERROR U01: {type(e).__name__}: {e}', flush=True)
            sys.exit(3)
        finally:
            b.close()
    for line in out:
        print('  ' + line)
    if bad:
        print('FAIL U01: ' + '; '.join(bad[:8]))
        print('CUE 0/1 passed')
        sys.exit(1)
    print('PASS U01 the last row in view is partly cut as the scroll cue; the body fills to the card bottom')
    print('CUE 1/1 passed')


if __name__ == '__main__':
    main()
