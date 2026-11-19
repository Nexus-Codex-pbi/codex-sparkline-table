#!/usr/bin/env python3
"""Desktop fix round 2 gates (2026-11-20): selection set, per-row fx, Δ sort, setup and no-rows messages,
resize-handle tooltip. Standards page, real scrollbars, the owner's Desktop shape (Team x Month, Total Revenue).

  python3 tests/desktop2_tests.py [--bundle PATH] [--only ID,ID]

Prints one line per named case ("PASS S01 ..." / "FAIL S01 ...") and "DESKTOP2 N/M passed"; exit 1 on any
failure, 3 on a harness error (the page could not mount).
"""
import argparse
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402

TEAMS = {
    'Alpha': [40000, 45000, 50000, 52000, 55000, 66000],
    'Bravo': [60000, 55000, 52000, 50000, 48000, 40000],
    'Charlie': [45000, 46000, 47000, 48000, 49000, 50000],
    'Delta': [30000, 35000, 40000, 45000, 50000, 67000],
}
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun']
COLUMNS = [
    {'key': 'team', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Team'},
    {'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Month'},
    {'key': 'rev', 'roles': ['measures'], 'place': 'value', 'type': 'numeric', 'name': 'Total Revenue', 'format': '$#,0'},
]
ROWS = [{'team': t, 'month': m, 'rev': v} for t, vals in TEAMS.items() for m, v in zip(MONTHS, vals)]
FIX = {'columns': COLUMNS, 'rows': ROWS}
RAW = {t: [i for i, r in enumerate(ROWS) if r['team'] == t] for t in TEAMS}
KEYS = {t: sorted(f't.team#{i}' for i in RAW[t]) for t in TEAMS}

CASES = []


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


class Page:
    def __init__(self, browser, bundle, fixture, objects, w=552, h=320):
        os.environ['ST_DOCTYPE'] = '1'
        config = render.config_for(fixture, 'light', (w, h), objects)
        self.ctx, self.page, self.errors = render.make_page(browser, w, h, bundle)
        self.page.evaluate('c => ST.mountVisual(c)', config)
        self.page.evaluate('ST.settle()')

    def rows(self):
        return self.page.evaluate("() => Array.from(document.querySelectorAll('tbody tr')).map(t => ({name: t.cells[0].textContent.trim(), "
                                  "bg: getComputedStyle(t).backgroundColor, ink: getComputedStyle(t.cells[0]).color, "
                                  "op: getComputedStyle(t).opacity, sel: t.getAttribute('aria-selected'), outline: t.style.outline, "
                                  "delta: t.cells[t.cells.length - 1].textContent.trim()}))")

    def row(self, name):
        loc = self.page.locator('tbody tr')
        for i in range(loc.count()):
            if loc.nth(i).locator('td').first.inner_text().strip() == name:
                return loc.nth(i)
        raise AssertionError(f'no row {name}')

    def receipts(self):
        return self.page.evaluate('() => ST.instances.host.receipts')

    def close(self):
        self.ctx.close()


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


# ─── Finding 12: a row selects every data row of its Row Category ─────────────────────────────────────
@case('S01', 'click selects every data row of the clicked Row Category')
def s01(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    call = p.receipts()['selectCalls'][-1]
    p.close()
    check(sorted(call['keys']) == KEYS['Bravo'] and call['isArray'] and not call['multi'], f'select({call})')
    return f"select({len(call['keys'])} ids = all Bravo data rows, multi false)"


@case('S02', 'Ctrl+click adds the whole set (multi)')
def s02(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    p.row('Delta').click(modifiers=['Control'])
    call = p.receipts()['selectCalls'][-1]
    p.close()
    check(sorted(call['keys']) == KEYS['Delta'] and call['multi'], f'select({call})')
    return f"select({len(call['keys'])} ids = all Delta data rows, multi true)"


@case('S03', 'keyboard Enter selects the whole set')
def s03(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Charlie').focus()
    p.page.keyboard.press('Enter')
    call = p.receipts()['selectCalls'][-1]
    p.close()
    check(sorted(call['keys']) == KEYS['Charlie'], f'select({call})')
    return f"Enter: select({len(call['keys'])} ids = all Charlie data rows)"


@case('S04', 'right-click: the context menu gets one identity of the row (API takes one), and hover tooltips carry the set')
def s04(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click(button='right')
    p.row('Bravo').hover()
    p.page.evaluate('ST.settle()')
    r = p.receipts()
    p.close()
    menu = r['contextMenus'][-1]['keys']
    tip = sorted(r['tooltipShows'][-1]['keys']) if r['tooltipShows'] else None
    check(len(menu) == 1 and menu[0] in KEYS['Bravo'], f'context menu {menu}')
    check(tip == KEYS['Bravo'], f'tooltip identities {tip}')
    return f'context menu {menu} (a Bravo data row); tooltip identities = all {len(tip)} Bravo data rows'


@case('S05', 'the selected row is outlined and every other row dims to 0.45; clearing restores them')
def s05(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    p.page.evaluate('ST.settle()')
    rows = {r['name']: r for r in p.rows()}
    p.row('Bravo').focus()
    p.page.keyboard.press('Escape')
    p.page.evaluate('ST.settle()')
    after = {r['name']: r for r in p.rows()}
    p.close()
    check(rows['Bravo']['sel'] == 'true' and rows['Bravo']['outline'] and rows['Bravo']['op'] == '1', f"Bravo {rows['Bravo']}")
    others = [n for n in rows if n != 'Bravo']
    check(all(rows[n]['sel'] == 'false' and rows[n]['op'] == '0.45' and not rows[n]['outline'] for n in others), f'others {[rows[n] for n in others]}')
    check(all(after[n]['op'] == '1' for n in after), f'after clear {after}')
    return f"Bravo selected, outlined; {len(others)} others at opacity 0.45; after clear all at 1"


# ─── Findings 5, 6: Row Background and Text Color fx per row ─────────────────────────────────────────
def planted(team, row_hex=None, text_hex=None):
    props = {}
    if row_hex:
        props['rowColor'] = {'solid': {'color': row_hex}}
    if text_hex:
        props['textColor'] = {'solid': {'color': text_hex}}
    return dict(FIX, categoryObjects={'team': {str(i): {'tableSettings': props} for i in RAW[team]}})


def fx_case(b, bundle, objects, row_hex, text_hex, label):
    p = Page(b, bundle, FIX, objects)
    base = {r['name']: r for r in p.rows()}
    p.close()
    p = Page(b, bundle, planted('Bravo', row_hex, text_hex), objects)
    got = {r['name']: r for r in p.rows()}
    p.close()
    want_bg = 'rgb({}, {}, {})'.format(*(int(row_hex[i:i + 2], 16) for i in (1, 3, 5))) if row_hex else base['Bravo']['bg']
    want_ink = 'rgb({}, {}, {})'.format(*(int(text_hex[i:i + 2], 16) for i in (1, 3, 5))) if text_hex else base['Bravo']['ink']
    check(got['Bravo']['bg'] == want_bg, f"{label}: Bravo background {got['Bravo']['bg']} != {want_bg}")
    check(got['Bravo']['ink'] == want_ink, f"{label}: Bravo text {got['Bravo']['ink']} != {want_ink}")
    for n in got:
        if n != 'Bravo':
            check(got[n]['bg'] == base[n]['bg'] and got[n]['ink'] == base[n]['ink'], f'{label}: {n} changed {got[n]} vs {base[n]}')
    return f"Bravo {got['Bravo']['bg']} / {got['Bravo']['ink']}; Alpha, Charlie, Delta unchanged"


@case('K01', 'Row Background fx rule colours only its row')
def k01(b, bundle):
    return fx_case(b, bundle, {}, '#ffd8a8', None, 'row fx')


@case('K02', 'Text Color fx rule colours only its row')
def k02(b, bundle):
    return fx_case(b, bundle, {}, None, '#c92a2a', 'text fx')


@case('K03', 'both fx rules hold under a forced Codex mode (Dark)')
def k03(b, bundle):
    return fx_case(b, bundle, {'codexTheme': {'mode': 'dark'}}, '#a5d8ff', '#1864ab', 'forced dark')


@case('K04', 'both fx rules hold under Neon')
def k04(b, bundle):
    return fx_case(b, bundle, {'codexTheme': {'mode': 'neon'}}, '#ffd8a8', '#c92a2a', 'neon')


@case('K05', 'a constant Row Background / Text Color still applies to every row (fallback)')
def k05(b, bundle):
    p = Page(b, bundle, FIX, {'tableSettings': {'rowColor': {'solid': {'color': '#e7f5ff'}}, 'textColor': {'solid': {'color': '#5f3dc4'}},
                                                'alternateRowColor': {'solid': {'color': '#e7f5ff'}}}})
    got = p.rows()
    p.close()
    check(all(r['bg'] == 'rgb(231, 245, 255)' for r in got), f'backgrounds {[r["bg"] for r in got]}')
    check(all(r['ink'] == 'rgb(95, 61, 196)' for r in got), f'inks {[r["ink"] for r in got]}')
    return 'all 4 rows rgb(231, 245, 255) / rgb(95, 61, 196)'


# ─── Finding 7: Sort Column Index ─────────────────────────────────────────────────────────────────────
def order(b, bundle, index, direction):
    p = Page(b, bundle, FIX, {'sortSettings': {'sortColumn': index, 'sortDirection': direction}})
    got = p.rows()
    p.close()
    return got


def pct(text):
    t = text.replace('−', '-').replace('%', '').split()[-1]
    return float(t)


@case('O01', 'index 3 (Δ, one Measure, no Text Columns) sorts by Δ, descending and ascending')
def o01(b, bundle):
    d = order(b, bundle, 3, 'desc')
    a = order(b, bundle, 3, 'asc')
    dv, av = [pct(r['delta']) for r in d], [pct(r['delta']) for r in a]
    check(dv == sorted(dv, reverse=True) and dv != [pct(r['delta']) for r in order(b, bundle, 99, 'desc')], f'desc {dv}')
    check(av == sorted(av), f'asc {av}')
    return f"desc {[r['name'] for r in d]} {dv}; asc {[r['name'] for r in a]}"


@case('O02', 'indexes 0, 1, 2 keep their meaning (Team, Total Revenue, latest value)')
def o02(b, bundle):
    names0 = [r['name'] for r in order(b, bundle, 0, 'desc')]
    names1 = [r['name'] for r in order(b, bundle, 1, 'desc')]
    names2 = [r['name'] for r in order(b, bundle, 2, 'desc')]
    totals = {t: sum(v) for t, v in TEAMS.items()}
    latest = {t: v[-1] for t, v in TEAMS.items()}
    check(names0 == sorted(TEAMS, reverse=True), f'0 desc {names0}')
    check(names1 == sorted(TEAMS, key=lambda t: -totals[t]), f'1 desc {names1}')
    check(names2 == sorted(TEAMS, key=lambda t: -latest[t]), f'2 desc {names2}')
    return f'0 {names0}; 1 {names1}; 2 {names2}'


@case('O03', 'an index naming no column (4, 99) keeps the data order')
def o03(b, bundle):
    out = []
    for i in (4, 99):
        names = [r['name'] for r in order(b, bundle, i, 'desc')]
        check(names == list(TEAMS), f'{i}: {names}')
        out.append(f'{i} {names}')
    return '; '.join(out)


# ─── Findings 13, 14: messages ────────────────────────────────────────────────────────────────────────
def message(b, bundle, fixture, objects=None):
    p = Page(b, bundle, fixture, objects or {})
    m = p.page.evaluate("() => ({empty: (document.querySelector('.empty-state') || {}).textContent || null, "
                        "body: (document.querySelector('.st-body-message') || {}).textContent || null, "
                        "head: !!document.querySelector('thead th'), rows: document.querySelectorAll('tbody tr').length})")
    p.close()
    return m


@case('M01', 'only Team bound: the prompt names only the missing fields')
def m01(b, bundle):
    m = message(b, bundle, {'columns': [COLUMNS[0]], 'rows': [{'team': t} for t in TEAMS], 'noValues': True})
    check(m['empty'] == 'Drop a Sparkline Category and Measures', m)
    return repr(m['empty'])


@case('M02', 'Team + Month bound: asks for Measures only; Team + Revenue: asks for a Sparkline Category only')
def m02(b, bundle):
    a = message(b, bundle, {'columns': COLUMNS[:2], 'rows': [{'team': r['team'], 'month': r['month']} for r in ROWS], 'noValues': True})
    c = message(b, bundle, {'columns': [COLUMNS[0], COLUMNS[2]], 'rows': [{'team': r['team'], 'rev': r['rev']} for r in ROWS]})
    check(a['empty'] == 'Drop Measures', a)
    check(c['empty'] == 'Drop a Sparkline Category', c)
    return f"{a['empty']!r}; {c['empty']!r}"


@case('M03', 'nothing bound: the full prompt is unchanged')
def m03(b, bundle):
    os.environ['ST_DOCTYPE'] = '1'
    config = render.config_for(FIX, 'light', (552, 233), {})
    config['noDataView'] = True
    ctx, page, _ = render.make_page(b, 552, 233, bundle)
    page.evaluate('c => ST.mountVisual(c)', config)
    page.evaluate('ST.settle()')
    text = page.evaluate("() => (document.querySelector('.empty-state') || {}).textContent || null")
    ctx.close()
    check(text == 'Drop a Row Category, Sparkline Category, and Measures', text)
    return repr(text)


@case('M04', 'a filter that leaves no rows: headers stay and the body says "No data for the current filters"')
def m04(b, bundle):
    m = message(b, bundle, {'columns': COLUMNS, 'rows': []})
    check(m['head'] and m['rows'] == 0 and m['body'] == 'No data for the current filters', m)
    return f"header shown, 0 rows, body {m['body']!r}"


# ─── Minor list ───────────────────────────────────────────────────────────────────────────────────────
@case('H01', 'resize handles carry no native tooltip (it drew outside the card); their accessible names stay')
def h01(b, bundle):
    p = Page(b, bundle, FIX, {})
    h = p.page.evaluate("() => Array.from(document.querySelectorAll('.col-resize-handle')).map(x => [x.getAttribute('title'), x.getAttribute('aria-label')])")
    p.close()
    check(h and all(t is None and a for t, a in h), h)
    return f'{len(h)} handles, title none, aria-labels {[a for _, a in h]}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    ap.add_argument('--only', default='')
    args = ap.parse_args()
    only = set(x for x in args.only.split(',') if x)
    passed, failed = 0, []
    with sync_playwright() as runner:
        b = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'],
                                   ignore_default_args=['--hide-scrollbars'])
        try:
            for cid, title, fn in CASES:
                if only and cid not in only:
                    continue
                try:
                    detail = fn(b, Path(args.bundle))
                    passed += 1
                    print(f'PASS {cid} {title}: {detail}')
                except AssertionError as e:
                    failed.append(cid)
                    print(f'FAIL {cid} {title}: {e}')
                except Exception as e:  # the harness itself broke: not a verdict
                    print(f'HARNESS ERROR {cid}: {type(e).__name__}: {e}')
                    sys.exit(3)
        finally:
            b.close()
    total = passed + len(failed)
    print(f'DESKTOP2 {passed}/{total} passed' + (f'; failed {failed}' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
