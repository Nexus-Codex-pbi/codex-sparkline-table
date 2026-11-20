#!/usr/bin/env python3
"""Fix round 1 gates (2026-11-20, independent review 1 of c98f87e). Standards page, 17 px scrollbars (as
desktop3_tests.py). Expected values come from independent calculations here (exact fractions, literal colours),
never from the production module.

  python3 tests/fix_r1_tests.py [--bundle PATH] [--only ID,ID] [--expect-fail]

Cases:
  F1a-F1c  Table totals, prior means and changes on extreme finite data (review High 1): the total cell, the Δ pill,
           the tooltip's Prior mean / Latest / Δ, the row's accessible text and the Δ SORT order all come from one
           calculation, checked against exact rational arithmetic; a result beyond the double range has one
           explicit presentation (never "Infinity", never blank); ordinary data prints as before.

Prints "PASS <id> ..." / "FAIL <id> ..." per case and "FIXR1 N/M passed"; exit 1 on a failure, 3 on a harness
error.
"""
import argparse
import sys
from fractions import Fraction
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render  # noqa: E402
from desktop3_tests import new_page, mount, merge, check, Env, SB17  # noqa: E402,F401

CASES = []


def case(cid, title):
    def wrap(fn):
        CASES.append((cid, title, fn))
        return fn
    return wrap


class Rig:
    """One browser; a page per mount (closed after reading)."""
    def __init__(self, browser, bundle):
        self.b, self.bundle = browser, bundle

    def page(self, fixture, objects, w=552, h=320, theme='light', extra=None):
        ctx, page, errors = new_page(self.b, self.bundle, w, h)
        config = render.config_for(fixture, theme, (w, h), objects, extra)
        page.evaluate('c => ST.mountVisual(c)', config)
        page.evaluate('ST.settle()')
        return ctx, page, errors


# ─── F1: extreme finite data ─────────────────────────────────────────────────────────────────────────
F1_COLUMNS = [
    {'key': 'station', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Station'},
    {'key': 'bucket', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Bucket'},
    {'key': 'reading', 'roles': ['measures', 'sparklineValue'], 'place': 'value', 'type': 'numeric', 'name': 'Reading', 'format': '#,0'},
]


def f1_fixture(series):
    rows = []
    for name, vals in series.items():
        for i, v in enumerate(vals):
            rows.append({'station': name, 'bucket': f'B{i + 1}', 'reading': v})
    return {'columns': F1_COLUMNS, 'rows': rows}


MAX = Fraction(1.7976931348623157e308)


def exact(vals):
    """Independent: exact total, prior mean, ratio of a series (None = gap)."""
    obs = [Fraction(v) for v in vals if v is not None]
    total = sum(obs, Fraction(0))
    idx = max(i for i, v in enumerate(vals) if v is not None)
    prior = [Fraction(v) for v in vals[:idx] if v is not None]
    last = Fraction(vals[idx])
    mean = sum(prior, Fraction(0)) / len(prior) if prior else None
    ratio = None if mean in (None, 0) else (last - mean) / abs(mean)
    return total, mean, ratio


def pill_for(ratio):
    """Independent presentation of the Δ pill (fix round 1 rule)."""
    if ratio is None:
        return '—'
    if ratio == 0:
        return '0.0%'
    up = ratio > 0
    head = ('▲ +' if up else '▼ −')
    mag = abs(ratio)
    if mag > MAX:
        return head + '>1.8E+310%'
    pct = mag * 100
    if pct < 10 ** 21:
        return head + '{:.1f}%'.format(float(mag) * 100)
    m, e = '{:.1e}'.format(float(mag)).split('e')
    return f'{head}{m}E+{int(e) + 2}%'


def total_text(total):
    if abs(total) > MAX:
        return '> 1.8E+308' if total > 0 else '< −1.8E+308'
    return None


def fr(v):
    return 'None' if v is None else (total_text(v) if abs(v) > MAX else repr(float(v)))


def same_number(text, value):
    """A '#,0' text against an exact value: the text reads back to the double nearest the value, rounded to 0 dp."""
    if text is None:
        return False
    if abs(value) > MAX:
        return text == total_text(value)
    try:
        got = float(text.replace(',', '').replace('−', '-'))
    except ValueError:
        return False
    want = float(round(value))
    return got == want or (want != 0 and abs(got - want) / abs(want) < 1e-15)


READ_ROWS = r"""() => [...document.querySelectorAll('tbody tr')].map(tr => ({
    cells: [...tr.querySelectorAll('td')].map(td => td.textContent.trim()), text: tr.textContent }))"""


def hover_all(page):
    return page.evaluate(r"""async () => {
        const out = [];
        for (const tr of document.querySelectorAll('tbody tr')) {
            const r = tr.getBoundingClientRect();
            tr.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: r.left + 4, clientY: r.top + 4 }));
            const shows = ST.instances.host.receipts.tooltipShows;
            out.push(Object.fromEntries(shows[shows.length - 1].items));
        }
        return out; }""")


def f1_render(rig, series, objects=None):
    ctx, page, errors = rig.page(f1_fixture(series), objects or {}, 900, 400)
    rows = page.evaluate(READ_ROWS)
    tips = hover_all(page)
    ctx.close()
    check(not errors, f'page errors {errors}')
    return rows, tips


F1_SERIES = {
    'tiny': [1e-308, 1e-308, 12, None],
    'huge-last': [1, 1, 1e307, None],
    'flat-max': [1e308, 1e308, 1e308, None],
    'cancel': [1e16, 1, -1e16],
    'control': [5, 1, 9, 7],
}


@case('F1a', 'extreme finite data: total, Δ pill, tooltip Prior mean / Δ and row text from one calculation, against exact arithmetic')
def f1a(rig):
    out = []
    for name, vals in F1_SERIES.items():
        rows, tips = f1_render(rig, {name: vals})
        check(len(rows) == 1, f'{name}: {len(rows)} rows')
        cells, tip = rows[0]['cells'], tips[0]
        total, mean, ratio = exact(vals)
        want_pill = pill_for(ratio)
        pill = cells[-1]
        total_cell = [c for c in cells[1:-1] if c and c != name]
        check('Infinity' not in rows[0]['text'] and '∞' not in rows[0]['text'], f'{name}: row text {rows[0]["text"]!r}')
        check(pill == want_pill, f'{name}: pill {pill!r} != exact {want_pill!r}')
        check(tip.get('Δ') == want_pill, f'{name}: tooltip Δ {tip.get("Δ")!r} != {want_pill!r}')
        check(want_pill in rows[0]['text'], f'{name}: accessible row text lacks {want_pill!r}')
        check(same_number(tip.get('Reading'), total), f'{name}: tooltip total {tip.get("Reading")!r} != exact {fr(total)}')
        check(any(same_number(c, total) for c in total_cell), f'{name}: total cell {total_cell} != exact {fr(total)}')
        check(mean is not None and same_number(tip.get('Prior mean'), mean), f'{name}: Prior mean {tip.get("Prior mean")!r} != exact {fr(mean)}')
        out.append(f'{name}: total {total_cell[0][:14]!r}, pill {pill!r}, prior mean {tip.get("Prior mean")[:14]!r}')
    return '; '.join(out)


@case('F1b', 'the Δ SORT order follows the exact change (descending and ascending), ties and nulls as before')
def f1b(rig):
    series = {'tiny': F1_SERIES['tiny'], 'huge-last': F1_SERIES['huge-last'], 'flat-max': F1_SERIES['flat-max'],
              'control': F1_SERIES['control'], 'falling': [10, 10, 1, None], 'gap': [None, None, None, 4]}
    # Δ is the index after the last text column: 0 label, 1 Reading, 2 trend, 3 Δ
    got = {}
    for d in ('desc', 'asc'):
        ctx, page, errors = rig.page(f1_fixture(series), {'sortSettings': {'sortColumn': 3, 'sortDirection': d}}, 900, 400)
        got[d] = [r['cells'][0] for r in page.evaluate(READ_ROWS)]
        ctx.close()
    ratios = {n: exact(v)[2] for n, v in series.items()}
    keyed = [n for n in series if ratios[n] is not None]
    nulls = [n for n in series if ratios[n] is None]
    want_desc = sorted(keyed, key=lambda n: -ratios[n]) + nulls
    want_asc = sorted(keyed, key=lambda n: ratios[n]) + nulls
    check(got['desc'] == want_desc, f'desc {got["desc"]} != exact {want_desc}')
    check(got['asc'] == want_asc, f'asc {got["asc"]} != exact {want_asc}')
    return f'desc {got["desc"]}; asc {got["asc"]}'


@case('F1c', 'beyond the double range: a total over 1.8E+308 and a change over 1.8E+310% print one explicit text')
def f1c(rig):
    rows, tips = f1_render(rig, {'over': [1e308, 1e308, None, None], 'neg': [-1e308, -1e308, -1e308, None]})
    texts = {r['cells'][0]: r for r in rows}
    check('> 1.8E+308' in texts['over']['cells'], f"over: {texts['over']['cells']}")
    check('< −1.8E+308' in texts['neg']['cells'], f"neg: {texts['neg']['cells']}")
    for r in rows:
        check('Infinity' not in r['text'] and 'NaN' not in r['text'], f'raw infinity in {r["text"]!r}')
    return f"over {texts['over']['cells']}; neg {texts['neg']['cells']}"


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
        rig = Rig(b, Path(args.bundle))
        try:
            for cid, title, fn in CASES:
                if only and not any(cid == o or (o.endswith('*') and cid.startswith(o[:-1])) for o in only):
                    continue
                try:
                    detail = fn(rig)
                    passed += 1
                    print(f'PASS {cid} {title}: {detail}', flush=True)
                except AssertionError as e:
                    failed.append(cid)
                    print(f'FAIL {cid} {title}: {e}', flush=True)
                except Exception as e:  # the harness itself broke: not a verdict
                    import traceback
                    traceback.print_exc()
                    print(f'HARNESS ERROR {cid}: {type(e).__name__}: {e}', flush=True)
                    sys.exit(3)
        finally:
            b.close()
    total = passed + len(failed)
    print(f'FIXR1 {passed}/{total} passed' + (f'; failed {failed}' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
