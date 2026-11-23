#!/usr/bin/env python3
"""Class-sweep cases (2026-11-23, Codex class sweep): every number the Table prints goes through the shared
formatter (src/shared/numberFormat.ts) with the REPORT locale (host.locale), never the browser locale.

  python3 tests/sweep_tests.py [--bundle PATH] [--only ID,ID]

Cases (each run under host locale en-US and de-DE; the page's browser locale stays en-US, and X02 swaps them):
  D01  the Δ pill and its tooltip line: one decimal, the locale's decimal mark, one arrow and one sign, zero as
       "0.0%", a percentage from 1E+21 in the exponent form 0.0E+0 from the ratio's own digits, a ratio past the
       double range as ">+1.8E+310%" (sweep 2) (certified 0af0328 printed "." under de-DE: toFixed and a hand-built exponent).
  D02  (sweep 2) a change past the double range puts the comparator before the sign: "▲ >+1.8E+310%" and
       "▼ <−1.8E+310%" (",8" in de-DE), pill and tooltip (2e61eff read "▲ +>1.8E+310%" and "▼ −>1.8E+310%"). D01's
       'Past' expectation moved with it.
  D03  (sweep 2, owner ruling 2026-11-23, as Now vs Then) a change that prints as zero (+0.004%, -0.004%) reads
       "0.0%" / "0,0%" with no arrow and no sign, and its pill has the true zero's neutral style (no band fill, the
       row text ink), light and dark; +0.1% / -0.1% keep arrow, sign and band pill (control). 2e61eff read
       "▲ +0.0%" / "▼ −0.0%" in a band-tinted pill.
  N01  a numeric Row Category, numeric Text field and numeric Sparkline Category with NO format string print as
       Power BI's General (formatModelNumber with no format): 1234.56789 -> "1234.568" / "1234,568" in the cell,
       the row tooltip, the Trend header title and the Period / Latest category tooltip lines (0af0328: String(),
       "1234.56789" in both locales). A numeric Text field WITH a format ("0.0") prints as before (control).
  O01  (sweep 2) a measure total beyond the double range: "> 1.8E+308" / "< −1.8E+308" in en-US and "> 1,8E+308" /
       "< −1,8E+308" in de-DE, cell and row tooltip (2e61eff printed "1.8" in every locale).
  X02  host locale en-US on a de-DE browser: the en-US marks (the browser locale never leaks in).
Expected texts are literals (the General outputs are the shared formatter's documented no-format rule, owner
ruling 2026-11-23), never computed from the production module.
Prints "PASS <id> ..." / "FAIL <id> ..." and "SWEEP N/M passed"; exit 1 on a failure, 3 on a harness error.
"""
import argparse
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402

W, H = 760, 400

# ─── D01: the Δ pill ─────────────────────────────────────────────────────────────────────────────────
DELTA_TEAMS = {
    'Up': [100, 112.34],          # ratio 0.1234 -> 12.3%
    'Down': [200, 150],           # -25.0%
    'Flat': [50, 50],             # exactly 0
    'Huge': [1, 1e20],            # ratio 1e20: percentage 1e22, exponent form
    'Big': [1e-300, 1e8],         # ratio 1e308: ratio x 100 overflows, exponent from the ratio's digits
    'Past': [1e-300, 1e10],       # ratio beyond the double range
}
DELTA_FIX = {
    'columns': [
        {'key': 'team', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Team'},
        {'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Month'},
        {'key': 'rev', 'roles': ['measures'], 'place': 'value', 'type': 'numeric', 'name': 'Revenue', 'format': '$#,0'},
    ],
    'rows': [{'team': t, 'month': m, 'rev': v} for t, vals in DELTA_TEAMS.items() for m, v in zip(['Jan', 'Feb'], vals)],
}
DELTA_EXPECT = {
    'en-US': {'Up': '▲ +12.3%', 'Down': '▼ −25.0%', 'Flat': '0.0%', 'Huge': '▲ +1.0E+22%',
              'Big': '▲ +1.0E+310%', 'Past': '▲ >+1.8E+310%'},
    'de-DE': {'Up': '▲ +12,3%', 'Down': '▼ −25,0%', 'Flat': '0,0%', 'Huge': '▲ +1,0E+22%',
              'Big': '▲ +1,0E+310%', 'Past': '▲ >+1,8E+310%'},
}

# ─── N01: numeric captions with no format string ────────────────────────────────────────────────────
NUM_FIX = {
    'columns': [
        {'key': 'id', 'roles': ['rowCategory'], 'place': 'category', 'type': 'numeric', 'name': 'Id', 'format': None},
        {'key': 'step', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'numeric', 'name': 'Step', 'format': None},
        {'key': 'code', 'roles': ['textColumns'], 'place': 'category', 'type': 'numeric', 'name': 'Code', 'format': None},
        {'key': 'ratio', 'roles': ['textColumns'], 'place': 'category', 'type': 'numeric', 'name': 'Ratio', 'format': '0.0'},
        {'key': 'rev', 'roles': ['measures'], 'place': 'value', 'type': 'numeric', 'name': 'Revenue', 'format': '$#,0'},
    ],
    'rows': [{'id': i, 'step': s, 'code': c, 'ratio': 77.77, 'rev': v}
             for i, c in ((1234.56789, 4321.98765), (2024, 7)) for s, v in ((1001.5, 100), (1002.25, 120))],
}
NUM_EXPECT = {
    'en-US': {'ids': ['1234.568', '2024'], 'codes': ['4321.988', '7'], 'ratio': '77.8', 'period': '1001.5 – 1002.25',
              'latest': '1002.25', 'header': '1001.5–1002.25'},
    'de-DE': {'ids': ['1234,568', '2024'], 'codes': ['4321,988', '7'], 'ratio': '77,8', 'period': '1001,5 – 1002,25',
              'latest': '1002,25', 'header': '1001,5–1002,25'},
}

# ─── O01: a total beyond the double range (sweep 2) ─────────────────────────────────────────────────
OVER_FIX = {
    'columns': DELTA_FIX['columns'],
    'rows': [{'team': t, 'month': m, 'rev': v} for t, vals in (('Over', [1e308, 1e308]), ('Under', [-1e308, -1e308]))
             for m, v in zip(['Jan', 'Feb'], vals)],
}
OVER_EXPECT = {'en-US': {'Over': '> 1.8E+308', 'Under': '< −1.8E+308'},
               'de-DE': {'Over': '> 1,8E+308', 'Under': '< −1,8E+308'}}

# ─── D02: the comparator before the sign past the double range, both sides (sweep 2) ────────────────
PAST_FIX = {
    'columns': DELTA_FIX['columns'],
    'rows': [{'team': t, 'month': m, 'rev': v} for t, vals in (('PastUp', [1e-300, 1e10]), ('PastDown', [1e-300, -1e10]))
             for m, v in zip(['Jan', 'Feb'], vals)],
}
PAST_EXPECT = {'en-US': {'PastUp': '▲ >+1.8E+310%', 'PastDown': '▼ <−1.8E+310%'},
               'de-DE': {'PastUp': '▲ >+1,8E+310%', 'PastDown': '▼ <−1,8E+310%'}}

# ─── D03: a change that prints as zero reads and looks as a true zero (sweep 2) ─────────────────────
ZERO_TEAMS = {'Flat': [50, 50], 'TinyUp': [10000, 10000.4], 'TinyDown': [10000, 9999.6], 'Small': [1000, 1001],
              'SmallDown': [1000, 999]}
ZERO_FIX = {
    'columns': DELTA_FIX['columns'],
    'rows': [{'team': t, 'month': m, 'rev': v} for t, vals in ZERO_TEAMS.items() for m, v in zip(['Jan', 'Feb'], vals)],
}
ZERO_EXPECT = {'en-US': {'Flat': '0.0%', 'TinyUp': '0.0%', 'TinyDown': '0.0%', 'Small': '▲ +0.1%', 'SmallDown': '▼ −0.1%'},
               'de-DE': {'Flat': '0,0%', 'TinyUp': '0,0%', 'TinyDown': '0,0%', 'Small': '▲ +0,1%', 'SmallDown': '▼ −0,1%'}}
PILL_STYLE = """() => Array.from(document.querySelectorAll('tbody tr')).map(t => {
  const p = t.cells[t.cells.length - 1].querySelector('span');
  return [t.cells[0].textContent.trim(), p ? [p.style.backgroundColor, p.style.color, p.style.boxShadow] : null]; })"""

CASES = []


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


class Page:
    def __init__(self, browser, bundle, fixture, locale, browser_locale='en-US', theme='light'):
        config = render.config_for(fixture, theme, (W, H), {}, {'locale': locale})
        self.ctx = browser.new_context(viewport={'width': W, 'height': H}, device_scale_factor=1, reduced_motion='reduce',
                                       timezone_id='UTC', locale=browser_locale)
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        self.page.set_content('<!doctype html><html><head></head><body style="margin:0"></body></html>')
        self.page.add_script_tag(path=str(bundle))
        self.page.add_script_tag(path=str(HERE / 'host.js'))
        self.page.evaluate('c => ST.mountVisual(c)', config)
        self.page.evaluate('ST.settle()')

    def cells(self):
        return self.page.evaluate("() => Array.from(document.querySelectorAll('tbody tr')).map(t => Array.from(t.cells).map(c => c.textContent.trim()))")

    def headers(self):
        return self.page.evaluate("() => Array.from(document.querySelectorAll('th')).map(t => t.getAttribute('title') || t.textContent.trim())")

    def tooltip(self, row_index):
        self.page.locator('tbody tr').nth(row_index).hover()
        self.page.evaluate('ST.settle()')
        shows = self.page.evaluate('() => ST.instances.host.receipts.tooltipShows')
        return dict(shows[-1]['items']) if shows else {}

    def close(self):
        self.ctx.close()


def delta_case(b, bundle, locale, browser_locale='en-US', fixture=None, expect=None):
    p = Page(b, bundle, fixture or DELTA_FIX, locale, browser_locale)
    rows = p.cells()
    got, tips = {}, {}
    for i, r in enumerate(rows):
        got[r[0]] = r[-1]
        tips[r[0]] = p.tooltip(i).get('Δ')
    errors = p.errors
    p.close()
    check(not errors, f'page errors {errors}')
    want = (expect or DELTA_EXPECT)[locale]
    bad = {k: (got.get(k), tips.get(k), v) for k, v in want.items() if got.get(k) != v or tips.get(k) != v}
    check(not bad, f'{locale}: pill/tooltip vs expected {bad}')
    return f"{locale} pills {[got[k] for k in want]}"


def num_case(b, bundle, locale, browser_locale='en-US'):
    p = Page(b, bundle, NUM_FIX, locale, browser_locale)
    rows = p.cells()
    heads = p.headers()
    tip = p.tooltip(0)
    errors = p.errors
    p.close()
    check(not errors, f'page errors {errors}')
    want = NUM_EXPECT[locale]
    ids = [r[0] for r in rows]
    check(ids == want['ids'], f'{locale}: row cells {ids} != {want["ids"]}')
    # the Code and Ratio cells, wherever the text columns sit in the row
    texts = [[c for c in r if c in want['codes'] or c == want['ratio']] for r in rows]
    check([t[:1] for t in texts] == [[c] for c in want['codes']], f'{locale}: Code cells {rows}')
    check(all(want['ratio'] in r for r in rows), f'{locale}: Ratio cells (format 0.0, control) {rows}')
    check(any(want['header'] in h for h in heads), f'{locale}: Trend header {heads} lacks {want["header"]}')
    check(tip.get('Code') == want['codes'][0], f'{locale}: tooltip Code {tip.get("Code")!r}')
    check(tip.get('Ratio') == want['ratio'], f'{locale}: tooltip Ratio {tip.get("Ratio")!r}')
    check(tip.get('Period') == want['period'], f'{locale}: tooltip Period {tip.get("Period")!r}')
    check(tip.get('Latest category') == want['latest'], f'{locale}: tooltip Latest category {tip.get("Latest category")!r}')
    return f"{locale} rows {ids}, Code {tip.get('Code')!r}, Period {tip.get('Period')!r}"


def over_case(b, bundle, locale):
    p = Page(b, bundle, OVER_FIX, locale)
    rows = p.cells()
    tips = [p.tooltip(i) for i in range(len(rows))]
    errors = p.errors
    p.close()
    check(not errors, f'page errors {errors}')
    want = OVER_EXPECT[locale]
    got = {r[0]: next((c for c in r[1:] if 'E+308' in c), None) for r in rows}
    tip = {r[0]: t.get('Revenue') for r, t in zip(rows, tips)}
    bad = {k: (got.get(k), tip.get(k), v) for k, v in want.items() if got.get(k) != v or tip.get(k) != v}
    check(not bad, f'{locale}: total cell/tooltip vs expected {bad}')
    return f"{locale} totals {[got[k] for k in want]}"


@case('O01', 'a total beyond the double range prints its digits through the shared formatter in the report locale')
def o01(b, bundle):
    return '; '.join(over_case(b, bundle, loc) for loc in ('en-US', 'de-DE'))


@case('D01', 'the delta pill and its tooltip line print through the shared formatter in the report locale')
def d01(b, bundle):
    return '; '.join(delta_case(b, bundle, loc) for loc in ('en-US', 'de-DE'))


@case('D02', 'a change past the double range reads comparator then sign: ▲ >+1.8E+310% and ▼ <−1.8E+310%')
def d02(b, bundle):
    return '; '.join(delta_case(b, bundle, loc, fixture=PAST_FIX, expect=PAST_EXPECT) for loc in ('en-US', 'de-DE'))


@case('D03', 'a change that prints as zero has no arrow, no sign and the neutral pill of a true zero')
def d03(b, bundle):
    out = []
    for loc in ('en-US', 'de-DE'):
        out.append(delta_case(b, bundle, loc, fixture=ZERO_FIX, expect=ZERO_EXPECT))
        for theme in ('light', 'dark'):
            p = Page(b, bundle, ZERO_FIX, loc, theme=theme)
            st = dict(p.page.evaluate(PILL_STYLE))
            p.close()
            for k in ('TinyUp', 'TinyDown'):
                check(st[k] == st['Flat'], f'{loc} {theme}: {k} pill style {st[k]} != the true zero pill {st["Flat"]}')
            for k in ('Small', 'SmallDown'):  # control: a printed change keeps its band pill
                check(st[k][0] and st[k] != st['Flat'], f'{loc} {theme}: {k} pill style {st[k]} lost its band')
    return '; '.join(out) + f"; light/dark tiny pills == zero pill {st['Flat']}"


@case('N01', 'numeric Row Category / Text field / Sparkline Category with no format print as General')
def n01(b, bundle):
    return '; '.join(num_case(b, bundle, loc) for loc in ('en-US', 'de-DE'))


@case('X02', 'host locale en-US on a de-DE browser keeps the en-US marks')
def x02(b, bundle):
    return delta_case(b, bundle, 'en-US', 'de-DE') + '; ' + num_case(b, bundle, 'en-US', 'de-DE')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default='')
    ap.add_argument('--only', default='')
    args = ap.parse_args()
    bundle = Path(args.bundle) if args.bundle else render.OUT_ROOT / 'bundle' / 'visual.js'
    if not bundle.exists():
        print(f'ERROR: missing bundle {bundle}')
        sys.exit(3)
    only = [c for c in args.only.split(',') if c]
    passed = total = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'])
        for cid, title, fn in CASES:
            if only and cid not in only:
                continue
            total += 1
            try:
                print(f'PASS {cid} {title} :: {fn(b, bundle)}')
                passed += 1
            except AssertionError as e:
                print(f'FAIL {cid} {title} :: FAIL: {e}')
            except Exception as e:  # noqa: BLE001
                print(f'ERROR: {cid} {e}')
                b.close()
                sys.exit(3)
        b.close()
    print(f'SWEEP {passed}/{total} passed')
    sys.exit(0 if passed == total else 1)


if __name__ == '__main__':
    os.environ.setdefault('ST_DOCTYPE', '1')
    main()
