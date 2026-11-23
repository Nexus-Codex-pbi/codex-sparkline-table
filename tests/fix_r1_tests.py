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
import json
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
        # sweep 2 (registered SW4): the comparator comes before the sign
        return ('▲ >+' if up else '▼ <−') + '1.8E+310%'
    pct = mag * 100
    if pct < 10 ** 21:
        body = '{:.1f}'.format(float(mag) * 100)
        # sweep 2 (registered SW5, owner ruling 2026-11-23): a change that prints as zero reads as a true zero
        return '0.0%' if body == '0.0' else head + body + '%'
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
    # prior mean -1E+308, latest +1E+308: the change's numerator (last - mean) is 2E+308, past the double range,
    # while the change itself is +200% (the latest reading over the prior mean's magnitude, minus its sign)
    'swing': [-1e308, -1e308, 1e308, None],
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
    # the measure column sorts by the same exact total it prints: 'cancel' totals exactly 1 (a running sum gives 0),
    # so it sorts above 'half' (0.5)
    tot_series = {'half': [0.5, None, None], 'cancel': F1_SERIES['cancel'], 'neg': [-1, None, None]}
    tot = {}
    for d in ('desc', 'asc'):
        ctx, page, errors = rig.page(f1_fixture(tot_series), {'sortSettings': {'sortColumn': 1, 'sortDirection': d}}, 900, 400)
        tot[d] = [r['cells'][0] for r in page.evaluate(READ_ROWS)]
        ctx.close()
    totals = {n: exact(v)[0] for n, v in tot_series.items()}
    want_tdesc = sorted(tot_series, key=lambda n: -totals[n])
    check(tot['desc'] == want_tdesc, f'total desc {tot["desc"]} != exact {want_tdesc}')
    check(tot['asc'] == want_tdesc[::-1], f'total asc {tot["asc"]} != exact {want_tdesc[::-1]}')
    return f'Δ desc {got["desc"]}; Δ asc {got["asc"]}; total desc {tot["desc"]}; total asc {tot["asc"]}'


@case('F1c', 'beyond the double range: a total over 1.8E+308 and a change over 1.8E+310% print one explicit text')
def f1c(rig):
    rows, tips = f1_render(rig, {'over': [1e308, 1e308, None, None], 'neg': [-1e308, -1e308, -1e308, None]})
    texts = {r['cells'][0]: r for r in rows}
    check('> 1.8E+308' in texts['over']['cells'], f"over: {texts['over']['cells']}")
    check('< −1.8E+308' in texts['neg']['cells'], f"neg: {texts['neg']['cells']}")
    for r in rows:
        check('Infinity' not in r['text'] and 'NaN' not in r['text'], f'raw infinity in {r["text"]!r}')
    return f"over {texts['over']['cells']}; neg {texts['neg']['cells']}"


# ─── F2: colour names and every CSS colour form ──────────────────────────────────────────────────────
from desktop3_tests import FIX, TEAMS  # noqa: E402

RED_FORMS = ['Red', 'red', 'rgb(255, 0, 0)', 'hsl(0, 100%, 50%)', '#f00', '#f00f', '#ff0000ff']
# property -> (object, extra objects that make the property paint)
F2_PROPS = {
    'headerBackground': ('tableSettings', {}),
    'headerTextColor': ('tableSettings', {}),
    'rowColor': ('tableSettings', {}),
    'alternateRowColor': ('tableSettings', {}),
    'textColor': ('tableSettings', {}),
    'measureTextColor': ('tableSettings', {'tableSettings': {'bandTintValue': False}}),
    'sparklineColor': ('sparklineSettings', {}),
    'dotColor': ('sparklineSettings', {'sparklineSettings': {'showDot': True, 'bandTintDot': False}}),
    'backgroundColor': ('background', {'background': {'transparency': 0}}),
    'titleColor': ('titleSettings', {'titleSettings': {'showTitle': True, 'titleText': 'Codex Sparkline Table'}}),
    'neonColor': ('codexTheme', {'codexTheme': {'mode': 'neon', 'neon': True}}),
    'color@cardSignature': ('cardSignature', {'cardSignature': {'show': True, 'autoColor': False}}),
    'color@visualBorder': ('visualBorder', {'visualBorder': {'show': True, 'width': 4}}),
}


def dom_of(rig, fixture, objects, w=552, h=320, theme='light'):
    ctx, page, errors = rig.page(fixture, objects, w, h, theme)
    dom = page.evaluate('() => stSerialize()')
    ctx.close()
    check(not errors, f'page errors {errors}')
    return dom


def colour_obj(prop, value):
    obj, extra = F2_PROPS[prop]
    name = prop.split('@')[0]
    return merge(extra, {obj: {name: {'solid': {'color': value}}}})


@case('F2a', 'a static saved colour in any CSS form (name, rgb(), hsl(), 3/4/8-digit hex) paints exactly as its #rrggbb, for every colour property')
def f2a(rig):
    out, unexercised = [], []
    for prop, (obj, extra) in F2_PROPS.items():
        base = dom_of(rig, FIX, extra)
        hexdom = dom_of(rig, FIX, colour_obj(prop, '#ff0000'))
        if hexdom == base:
            unexercised.append(prop)
        for form in RED_FORMS:
            got = dom_of(rig, FIX, colour_obj(prop, form))
            check(got == hexdom, f'{prop} = {form!r}: DOM differs from #ff0000 (first diff {first_diff(hexdom, got)})')
        out.append(prop)
    check(not unexercised, f'#ff0000 paints like the default for {unexercised}: the case cannot see them')
    return f'{len(out)} properties x {len(RED_FORMS)} forms DOM-identical to #ff0000; every #ff0000 render differs from the default'


def first_diff(a, b):
    al, bl = a.splitlines(), b.splitlines()
    for i, (x, y) in enumerate(zip(al, bl)):
        if x != y:
            return f'line {i}: {x[:140]!r} -> {y[:140]!r}'
    return f'length {len(al)} vs {len(bl)}'


PAINTED = r"""() => {
    const cs = e => e ? getComputedStyle(e) : null;
    const path = [...document.querySelectorAll('tbody tr svg path')].find(p => p.getAttribute('stroke'));
    const card = document.querySelector('.sparkline-table-container');
    return { stroke: path ? cs(path).stroke : null, cardBg: cs(card).backgroundColor };
}"""


@case('F2b', 'the reviewer\'s painted elements: Orange Sparkline Color draws an orange stroke (static and per-row rule); an Orange Background paints the card orange')
def f2b(rig):
    res = {}
    ctx, page, _ = rig.page(FIX, {'sparklineSettings': {'sparklineColor': {'solid': {'color': 'Orange'}}}})
    res['static spark'] = page.evaluate(PAINTED)['stroke']
    ctx.close()
    per = {str(i): {'sparklineSettings': {'sparklineColor': {'solid': {'color': 'Orange'}}}} for i in range(len(FIX['rows']))}
    ctx, page, _ = rig.page(dict(FIX, categoryObjects={'team': per}), {})
    res['rule spark'] = page.evaluate(PAINTED)['stroke']
    ctx.close()
    ctx, page, _ = rig.page(FIX, {'background': {'transparency': 0, 'backgroundColor': {'solid': {'color': 'Orange'}}}})
    res['background'] = page.evaluate(PAINTED)['cardBg']
    ctx.close()
    check(res['static spark'] == 'rgb(255, 165, 0)', f'static spark stroke {res["static spark"]}')
    check(res['rule spark'] == 'rgb(255, 165, 0)', f'rule spark stroke {res["rule spark"]}')
    check(res['background'] == 'rgb(255, 165, 0)', f'card background {res["background"]}')
    return '; '.join(f'{k} {v}' for k, v in res.items())


F2_FX = {'rowColor': 'tableSettings', 'textColor': 'tableSettings', 'measureTextColor': 'tableSettings', 'sparklineColor': 'sparklineSettings'}


@case('F2c', 'a per-row rule result in any CSS form paints exactly as its #rrggbb, for every per-row colour property')
def f2c(rig):
    rows_of = {}
    for i, r in enumerate(FIX['rows']):
        rows_of.setdefault(r['team'], []).append(i)
    n = 0
    for prop, obj in F2_FX.items():
        def fx(value):
            per = {str(i): {obj: {prop: {'solid': {'color': value}}}} for i in rows_of['Bravo']}
            return dict(FIX, categoryObjects={'team': per})
        base = dom_of(rig, FIX, {})
        hexdom = dom_of(rig, fx('#ff0000'), {})
        check(hexdom != base, f'{prop}: a #ff0000 rule paints like no rule')
        for form in RED_FORMS:
            got = dom_of(rig, fx(form), {})
            check(got == hexdom, f'{prop} rule = {form!r}: DOM differs from #ff0000 ({first_diff(hexdom, got)})')
            n += 1
    return f'{len(F2_FX)} properties x {len(RED_FORMS)} forms per-row = #ff0000 ({n} renders)'


# ─── F3: author inks as set (fix round 3: Keep report colours removed), Alternate Row / Dot rules, saved-equal-default ──
from desktop3_tests import RAW, rgb, over, contrast  # noqa: E402

ROW_INKS = r"""() => Array.from(document.querySelectorAll('tbody tr')).map(tr => {
  const dot = tr.querySelector('svg circle');
  return { name: tr.cells[0].textContent.trim(), fill: getComputedStyle(tr).backgroundColor,
    label: getComputedStyle(tr.cells[0]).color, value: getComputedStyle(tr.cells[2]).color,
    dot: dot ? (dot.getAttribute('fill') || getComputedStyle(dot).fill) : null,
    card: getComputedStyle(document.querySelector('.sparkline-table-container')).backgroundColor,
    page: getComputedStyle(document.body).backgroundColor }; })"""


def per_row(props_by_team, fixture=None):
    fixture = fixture or FIX
    per = {}
    for team, props in props_by_team.items():
        for i, r in enumerate(fixture['rows']):
            if r['team'] == team:
                for obj, kv in props.items():
                    per.setdefault(str(i), {}).setdefault(obj, {}).update({k: {'solid': {'color': v}} for k, v in kv.items()})
    return dict(fixture, categoryObjects={'team': per})


def row_inks(rig, fixture, objects, theme='light'):
    ctx, page, errors = rig.page(fixture, objects, 552, 320, theme)
    got = {r['name']: r for r in page.evaluate(ROW_INKS)}
    ctx.close()
    check(not errors, f'page errors {errors}')
    return got


@case('F3a', 'forced Dark, white row fill by rule, a static #ffff00 Text / Measure Text colour: judged by the shared forcedInk against that row fill (yellow on white reads 1.07:1, so it flips to a mode ink that reads >= 4.5:1 on the fill); Automatic paints it as set; a legacy saved keepReportColours absent, false or true changes nothing (coordinator ruling desk7)')
def f3a(rig):
    # desk7 ruling: the standing forcedInk rule (owner 2026-11-23) replaces fix round 3's "painted as set in Dark".
    # The judge is the row's own fill (white here), not the dark card: on the card #ffff00 reads ~17:1 and would be
    # kept, so a flip proves the ink is judged on the fill it sits on.
    fx = per_row({'Bravo': {'tableSettings': {'rowColor': '#ffffff'}}})
    out = []
    for prop in ('textColor', 'measureTextColor'):
        part = 'label' if prop == 'textColor' else 'value'
        for mode, keep in (('dark', None), ('dark', True), ('dark', False), ('auto', None), ('auto', False), ('auto', True)):
            objs = {'codexTheme': {'mode': mode} if keep is None else {'mode': mode, 'keepReportColours': keep},
                    'tableSettings': {prop: {'solid': {'color': '#ffff00'}}, 'bandTintValue': False}}
            row = row_inks(rig, fx, objs)['Bravo']
            ink, fill = row[part], row['fill']
            check(fill == 'rgb(255, 255, 255)', f'{prop} {mode} keep {keep}: Bravo row fill {fill}, want the rule fill rgb(255, 255, 255)')
            if mode == 'auto':
                check(ink == 'rgb(255, 255, 0)', f'{prop} {mode} keep {keep}: {ink}, want rgb(255, 255, 0) as set')
            else:
                ratio = contrast(over(rgb(ink), rgb(fill)), rgb(fill))
                check(ink != 'rgb(255, 255, 0)', f'{prop} {mode} keep {keep}: painted #ffff00 as set on the white row fill (1.07:1), want the mode ink')
                check(ratio >= 4.5, f'{prop} {mode} keep {keep}: flipped to {ink} at {ratio:.2f}:1 on the row fill, want >= 4.5')
            out.append(f'{prop} {mode}/keep {keep}: {ink} on {fill}')
    return '; '.join(out)


@case('F3b', 'Alternate Row Color and Dot Color rules colour their own row (original category identity) through sort and a data update; static values unchanged')
def f3b(rig):
    alt = {'Alpha': '#ff8800', 'Bravo': '#00aa55', 'Charlie': '#3355ff', 'Delta': '#aa00aa'}
    dots = {'Alpha': '#111111', 'Bravo': '#ff8800', 'Charlie': '#00aa55', 'Delta': '#3355ff'}
    fx = per_row({t: {'tableSettings': {'alternateRowColor': alt[t]}, 'sparklineSettings': {'dotColor': dots[t]}} for t in alt})
    out = []
    for sort in (None, 'desc'):
        objs = {'sparklineSettings': {'showDot': True}}
        if sort:
            objs['sortSettings'] = {'sortColumn': 0, 'sortDirection': sort}
        got = row_inks(rig, fx, objs)
        names = list(got)
        for r, name in enumerate(names):
            want_fill = hex_rgb(alt[name]) if r % 2 == 1 else None
            if want_fill:
                check(got[name]['fill'] == want_fill, f'sort {sort}: alternate row {name} fill {got[name]["fill"]}, want {want_fill}')
            else:
                check(got[name]['fill'] not in [hex_rgb(v) for v in alt.values()], f'sort {sort}: even row {name} took an alternate rule {got[name]["fill"]}')
            check(norm(got[name]['dot']) == dots[name], f'sort {sort}: {name} dot {got[name]["dot"]}, want {dots[name]}')
        out.append(f'sort {sort}: order {names}')
    # live data update: reverse the rows (raw indexes move), rules follow the category
    ctx, page, _ = rig.page(fx, {'sparklineSettings': {'showDot': True}})
    rev = dict(fx, rows=list(reversed(fx['rows'])))
    n = len(fx['rows'])
    rev['categoryObjects'] = {'team': {str(n - 1 - int(i)): v for i, v in fx['categoryObjects']['team'].items()}}
    page.evaluate('f => { ST.updateVisual("host", { fixture: f }); }', rev)
    page.evaluate('ST.settle()')
    got = {r['name']: r for r in page.evaluate(ROW_INKS)}
    ctx.close()
    for name in got:
        check(norm(got[name]['dot']) == dots[name], f'after update: {name} dot {got[name]["dot"]}')
    out.append(f'after a reversing update the dots follow their rows {list(got)}')
    # static values unchanged: a static Orange dot (no rule) paints every dot orange with band tint off
    static = row_inks(rig, FIX, {'sparklineSettings': {'showDot': True, 'bandTintDot': False, 'dotColor': {'solid': {'color': '#ffa500'}}}})
    check(all(norm(v['dot']) == '#ffa500' for v in static.values()), f'static dot {[v["dot"] for v in static.values()]}')
    return '; '.join(out) + '; static dot unchanged'


def hex_rgb(h):
    return 'rgb({}, {}, {})'.format(*(int(h[i:i + 2], 16) for i in (1, 3, 5)))


def norm(c):
    if c is None:
        return None
    if c.startswith('#'):
        return c.lower()
    v = rgb(c)
    return '#%02x%02x%02x' % tuple(int(round(x)) for x in v[:3])


@case('F3c', 'R2: a saved colour equal to its pane default counts as set, judged by the shared forcedInk (forced Dark: a saved #333333 Text colour is judged on its row and flips there, a saved row fill is kept as saved; forced Light: the saved #333333 reads on its row and is kept)')
def f3c(rig):
    # desk7 ruling: a saved default counts as SET and goes through forcedInk (kept where it reads >= 4.5:1 on its row
    # fill, else the mode ink). Fills (Row / Alternate Row Color) are chrome painted as saved (fxbg K05).
    out = []
    for mode in ('dark', 'light'):
        keep = {'codexTheme': {'mode': mode}}
        absent = row_inks(rig, FIX, keep)
        rows = (('textColor', '#333333', 'label', 'Alpha'),) + ((('rowColor', '#ffffff', 'fill', 'Alpha'),
                                                                 ('alternateRowColor', '#faf9f5', 'fill', 'Bravo')) if mode == 'dark' else ())
        for prop, value, part, team in rows:
            saved = row_inks(rig, FIX, merge(keep, {'tableSettings': {prop: {'solid': {'color': value}}}}))
            got = saved[team][part]
            if part == 'fill':
                check(got == hex_rgb(value), f'{mode} {prop} saved {value}: {got}')
                check(absent[team][part] != hex_rgb(value), f'{mode} {prop} absent already paints {value}: the case cannot see R2')
            else:
                fill = saved[team]['fill']
                reads = contrast(rgb(value), over(rgb(fill), rgb(saved[team]['card']))) >= 4.5
                if reads:
                    check(got == hex_rgb(value), f'{mode} {prop} saved {value} reads on {fill}: painted {got}, want it kept as set')
                    # (desk7 run: forced Light's own row ink is #333333 too, so here saved and absent paint alike; the
                    # Row / Alternate Row fills above are the parts that tell saved from absent)
                else:
                    check(got != hex_rgb(value), f'{mode} {prop} saved {value} on {fill}: painted as set, want the mode ink (forcedInk)')
                    ratio = contrast(over(rgb(got), rgb(fill)), over(rgb(fill), rgb(saved[team]['card'])))
                    check(ratio >= 4.5, f'{mode} {prop} saved {value}: flipped to {got} at {ratio:.2f}:1, want >= 4.5')
                out.append(f'{mode} {prop}: saved {got} on {fill} ({"kept" if reads else "flipped"}) vs absent {absent[team][part]}')
                continue
            out.append(f'{mode} {prop}: saved {got} vs absent {absent[team][part]}')
    return '; '.join(out)


# ─── F4: default inks and marks on the surface actually behind them (R3) ──────────────────────────────
# Every visible text with its own text node, and every default mark (stroked path, dot, tick / mean / zero line,
# bar) and point focus colour, is measured against the surface composited behind it: the page, then every
# ancestor's background, then (inside a Cycle panel) the panel track at its fill-opacity. Text >= 4.5:1, marks and
# focus strokes >= 3:1 (WCAG 2.x relative luminance). Decorative area washes, transparent hit targets, the halo
# ring around a dot and the tracks themselves are not marks.
SURFACE_JS = r"""(limits) => {
  const P = s => { const m = (s || '').match(/rgba?\(([^)]+)\)/); if (!m) return null; const v = m[1].split(',').map(Number); return [v[0], v[1], v[2], v.length > 3 ? v[3] : 1]; };
  const hex = s => { if (!s || s[0] !== '#') return P(s); const h = s.slice(1); return [0, 2, 4].map(i => parseInt(h.substr(i, 2), 16)).concat([1]); };
  const over = (t, u, a) => { a = (a === undefined ? t[3] : a); return [0, 1, 2].map(i => t[i] * a + u[i] * (1 - a)).concat([1]); };
  const L = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const cr = (a, b) => { const x = L(a), y = L(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const page = P(getComputedStyle(document.body).backgroundColor);
  const htmlSurface = el => { const chain = []; for (let e = el; e && e !== document.body; e = e.parentElement) chain.push(e);
    let s = page; for (const e of chain.reverse()) { if (e instanceof SVGElement) continue; const c = P(getComputedStyle(e).backgroundColor); if (c && c[3] > 0) s = over(c, s); } return s; };
  const markSurface = el => { let s = htmlSurface(el); const g = el.closest('g');
    const track = g ? (g.querySelector(':scope > rect.st-cycle-track') || (g.parentNode && g.parentNode.querySelector && g.parentNode.querySelector(':scope > rect.st-cycle-track'))) : null;
    if (track && getComputedStyle(track).fill !== 'none') s = over(P(getComputedStyle(track).fill), s, Number(track.getAttribute('fill-opacity') || 1));
    return s; };
  const root = document.getElementById('host'); const out = { text: [], mark: [] };
  const visible = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0; };
  for (const el of root.querySelectorAll('*')) {
    if (el instanceof SVGElement) continue;
    if (!Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    if (!visible(el)) continue;
    const ink = P(getComputedStyle(el).color); const s = htmlSurface(el); const r = cr(over(ink, s), s);
    if (r < limits.text) out.text.push([el.className && el.className.baseVal === undefined ? String(el.className) : el.tagName, el.textContent.trim().slice(0, 20), getComputedStyle(el).color, Math.round(r * 100) / 100]);
  }
  const marks = root.querySelectorAll('svg path, svg circle, svg line, svg rect');
  for (const el of marks) {
    if (!visible(el) && el.tagName !== 'line') continue;
    const cls = el.getAttribute('class') || '';
    if (/st-cycle-track/.test(cls)) continue;
    const cs = getComputedStyle(el); const op = Number(cs.opacity) || 1;
    const s = markSurface(el);
    const check = (paint, alpha, what) => { const c = P(paint) || hex(paint); if (!c || c[3] === 0) return; const r = cr(over(c, s, alpha * c[3]), s); if (r < limits.mark) out.mark.push([el.tagName + '.' + cls + ' ' + what, paint, Math.round(r * 100) / 100]); };
    if (/st-cycle-point/.test(cls)) { check(cs.color, 1, 'focus'); continue; }
    const stroke = cs.stroke, fill = cs.fill;
    // a dot is its fill; the ring some dots carry (stroke = the card surface) is a separating halo, not a mark
    if (el.tagName === 'circle' && fill && fill !== 'none') check(fill, op * Number(cs.fillOpacity || 1), 'fill');
    else if (stroke && stroke !== 'none') check(stroke, op * Number(cs.strokeOpacity || 1), 'stroke');
    else if (el.tagName !== 'path' && fill && fill !== 'none') check(fill, op * Number(cs.fillOpacity || 1), 'fill');
  }
  return out; }"""


def surface_sweep(rig, views, greys, transparencies, limits=(4.5, 3.0)):
    fails, n = [], 0
    # the page colour reaches the visual through the host palette, which the fake host builds at mount: a new
    # mount per page grey (a live update would leave the palette on the old page), transparency by live update
    for name, fixture, objects in views:
        for g in greys:
            hx = '#%02x%02x%02x' % (g, g, g)
            ctx, page, errors = rig.page(fixture, objects, 552, 320, extra={'pageBackground': hx})
            for t in transparencies:
                objs = merge(objects, {'background': {'transparency': t}})
                page.evaluate('c => ST.updateVisual("host", c)', {'objects': objs})
                page.evaluate('ST.settle()')
                got = page.evaluate(SURFACE_JS, {'text': limits[0], 'mark': limits[1]})
                n += 1
                for kind in ('text', 'mark'):
                    for f in got[kind]:
                        fails.append((name, hx, t, kind, *f))
            ctx.close()
            check(not errors, f'{name} {hx}: page errors {errors[:2]}')
    return fails, n


def cycle_view(style):
    from cycle_fixtures import cycle_objects
    return cycle_objects(style)['cycleSettings']


@case('F4a', "the reviewer's inputs: Table rows filled #1f8a3b by fx with rising readings (line and dot 1.00:1 before); Cycle Row view on a #8c8c8c page at transparency 100 ('-5' at 1.01:1 before)")
def f4a(rig):
    green = per_row({t: {'tableSettings': {'rowColor': '#1f8a3b'}} for t in ('Alpha', 'Bravo', 'Charlie')})
    rising = dict(green, rows=[dict(r, rev=1000 * (1 + i % 6)) for i, r in enumerate(green['rows'])])
    fails, n = surface_sweep(rig, [('table green fx rising', rising, {'sparklineSettings': {'showDot': True}})], [255], [0])
    shape = json.loads((HERE / 'fixtures.json').read_text())['cycle-shape']
    f2, n2 = surface_sweep(rig, [('cycle tableRows', shape, {'cycleSettings': cycle_view('tableRows')})], [0x8c], [100])
    fails += f2
    check(not fails, f'{len(fails)} under the bar, first {fails[:4]}')
    return f'{n + n2} renders, every default text >= 4.5:1 and every default mark >= 3:1 on its own surface'


@case('F4b', 'grey-page sweep: page greys 0-255 step 5 x transparency 0/30/70/100, Table (no fill; green, white, black, grey fx fills) and Cycle (Panels, Rows, Share bars): default text >= 4.5:1, default marks and focus strokes >= 3:1')
def f4b(rig):
    shape = json.loads((HERE / 'fixtures.json').read_text())['cycle-shape']
    def fx(c):
        return per_row({t: {'tableSettings': {'rowColor': c}} for t in ('Alpha', 'Charlie')})
    dot = {'sparklineSettings': {'showDot': True}}
    views = [('table', FIX, dot), ('table green', fx('#1f8a3b'), dot), ('table white', fx('#ffffff'), dot),
             ('table black', fx('#000000'), dot), ('table grey', fx('#808080'), dot)]
    views += [(f'cycle {st}', shape, {'cycleSettings': cycle_view(st)}) for st in ('weekdayPanels', 'tableRows', 'shareOfMonthBars')]
    fails, n = surface_sweep(rig, views, list(range(0, 256, 5)), [0, 30, 70, 100])
    by = {}
    for f in fails:
        by.setdefault((f[0], f[3]), []).append(f)
    check(not fails, f'{len(fails)} under the bar in {n} renders: ' + '; '.join(f'{k}: {len(v)} e.g. {v[0][1:]}' for k, v in list(by.items())[:8]))
    return f'{n} renders: every default text >= 4.5:1, every default mark and focus stroke >= 3:1'


# ─── F6 / F7: scrolling Tables (review Medium 7 and 8) ────────────────────────────────────────────────
def grid_fixture(names, periods, measures):
    cols = [{'key': 'res', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Resource'},
            {'key': 'per', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'text', 'name': 'Period'}]
    cols += [{'key': f'm{k}', 'roles': ['measures'] + (['sparklineValue'] if k == 0 else []), 'place': 'value',
              'type': 'numeric', 'name': f'Measure {k + 1}', 'format': '#,0'} for k in range(measures)]
    rows = [dict({'res': n, 'per': f'P{j + 1}'}, **{f'm{k}': 100 + 7 * i + 3 * j + k for k in range(measures)})
            for i, n in enumerate(names) for j in range(periods)]
    return {'columns': cols, 'rows': rows}


SCROLL_STATE = r"""() => { const b = document.querySelector('.st-table-body'); if (!b) return null;
  // the body table is pulled up under the header by the 1 px border the two share (margin-top -1px): a row's
  // top pixel under that border is the shared border, not a cut
  const pull = -(parseFloat(getComputedStyle(b.querySelector('table')).marginTop) || 0);
  // fractional edges: clientHeight is rounded, the view may end on a half pixel (the bottom bar is a whole number)
  const r = b.getBoundingClientRect(), top = r.top + b.clientTop - pull,
    bottom = r.bottom - parseFloat(getComputedStyle(b).borderBottomWidth) - (b.offsetHeight - b.clientHeight - b.clientTop - parseFloat(getComputedStyle(b).borderBottomWidth));
  const rows = [...b.querySelectorAll('tbody tr')].map(tr => tr.getBoundingClientRect());
  const vis = rows.filter(x => x.bottom > top + 0.5 && x.top < bottom - 0.5);
  const head = document.querySelector('.st-table-head');
  return { st: b.scrollTop, max: b.scrollHeight - b.clientHeight, oy: getComputedStyle(b).overflowY, n: rows.length,
    firstCut: vis.length ? Math.max(0, top - vis[0].top) : 0, lastCut: vis.length ? Math.max(0, vis[vis.length - 1].bottom - bottom) : 0,
    lastIn: rows.length ? rows[rows.length - 1].bottom <= bottom + 0.5 && rows[rows.length - 1].top >= top - 0.5 : false,
    sl: [b.scrollLeft, head ? head.scrollLeft : b.scrollLeft] }; }"""


def settle_scroll(page):
    page.evaluate("""() => new Promise(res => { const b = document.querySelector('.st-table-body'); let last = -1, same = 0;
      const tick = () => { const v = b.scrollTop; same = v === last ? same + 1 : 0; last = v; if (same >= 6) res(); else requestAnimationFrame(tick); };
      setTimeout(() => requestAnimationFrame(tick), 60); })""")
    return page.evaluate(SCROLL_STATE)


def scroll_walk(page, plant=False):
    """Wheel, PageDown / PageUp, arrows, Home, End from a focused row; every resting position measured."""
    if plant:
        page.evaluate("() => { const b = document.querySelector('.st-table-body'); b.style.height = (b.offsetHeight + 2) + 'px'; }")
    b = page.query_selector('.st-table-body')
    box = b.bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    stops = [('rest', settle_scroll(page))]
    for k in range(8):
        page.mouse.wheel(0, 100)
        stops.append((f'wheel {k + 1}', settle_scroll(page)))
    page.mouse.wheel(0, 100000)
    stops.append(('wheel to end', settle_scroll(page)))
    page.evaluate("() => { const b = document.querySelector('.st-table-body'); b.scrollTop = 0; }")
    settle_scroll(page)
    # keys go where a user's would: the focused row (rows are the visual's tab stops; arrows, Home and End move the
    # focus row by row, PageDown / PageUp scroll the body)
    page.evaluate("() => document.querySelector('.st-table-body tbody tr').focus({ preventScroll: true })")
    for key, n in (('PageDown', 3), ('PageUp', 1), ('ArrowDown', 4), ('ArrowUp', 1), ('End', 1), ('Home', 1), ('End', 1)):
        for k in range(n):
            page.keyboard.press(key)
            stops.append((f'{key} {k + 1}', settle_scroll(page)))
    return stops


def walk_problems(stops):
    bad = []
    for name, s in stops:
        if s['firstCut'] > 0.5 or s['lastCut'] > 0.5:
            bad.append(f"{name}: first row cut {s['firstCut']:.1f} px, last {s['lastCut']:.1f} px at {s['st']}")
        if abs(s['sl'][0] - s['sl'][1]) > 0.5:
            bad.append(f"{name}: header offset {s['sl'][1]} vs body {s['sl'][0]}")
    return bad


@case('F6', 'narrow Table, 12 long labels, font 24, padding 0 and 8: at 90 x 60 a body with a drawn vertical scroller and every row reachable, or no grid at all (R3d: the label must read beside the bar, never over a hidden one); at 110 x 60 (the label reads beside the 17 px bar at both paddings) the body keeps its scroller and every row is reachable by wheel, PageDown, arrows and End')
def f6(rig):
    fx = grid_fixture([f'Wide WWW Kiln {i:02d}' for i in range(12)], 4, 1)
    out, bad = [], []
    for pad, w in ((0, 90), (8, 90), (0, 110), (8, 110)):
        objs = {'tableSettings': {'fontSize': 24}, 'contentPadding': {'top': pad, 'right': pad, 'bottom': pad, 'left': pad}}
        ctx, page, errors = rig.page(fx, objs, w, 60)
        s0 = page.evaluate(SCROLL_STATE)
        box = page.query_selector('.st-table-body')
        b = box.bounding_box() if box else None
        drawn = page.evaluate("() => { const b = document.querySelector('.st-table-body'); return !!b && b.getClientRects().length > 0 && b.offsetWidth - b.clientWidth > 0 && getComputedStyle(b).scrollbarWidth !== 'none'; }")
        if not s0 or not b:
            # fix round 3 (R3d): where the lone label cannot read beside the drawn bar no grid is drawn; at 110 the
            # label reads beside it at both paddings, so a missing body there is a failure
            texts = page.evaluate("() => [...document.querySelectorAll('tbody td, .st-table-head th')].filter(e => e.getClientRects().length > 0).length")
            out.append(f'pad {pad} {w}x60: no grid (R3d), {texts} cells shown')
            if w != 90 or texts:
                bad.append(out[-1])
            ctx.close()
            continue
        if not drawn:
            bad.append(f'pad {pad} {w}x60: a body without a drawn vertical scroller (hidden bar)')
        # text whole or absent (R3d): the label beside the drawn bar shows at least three characters and the ellipsis
        whole = page.evaluate("""() => { const td = document.querySelector('tbody td.category-cell'); if (!td) return [false, 0, 0];
          const s = getComputedStyle(td), inner = td.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
          const c = document.createElement('canvas').getContext('2d'); c.font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
          const t = td.textContent.trim(), need = td.scrollWidth <= td.clientWidth + 0.5 ? 0 : c.measureText(t.slice(0, 3) + '\u2026').width;
          const box = document.querySelector('.st-table-body').getBoundingClientRect(), r = td.getBoundingClientRect();
          return [inner + 0.5 >= need && r.right <= box.right - (document.querySelector('.st-table-body').offsetWidth - document.querySelector('.st-table-body').clientWidth) + 0.5, Math.round(inner), Math.round(need)]; }""")
        if not whole[0]:
            bad.append(f'pad {pad} {w}x60: the label beside the bar is cut (inner {whole[1]} px, three characters and the ellipsis need {whole[2]} px)')
        page.mouse.move(b['x'] + b['width'] / 2, b['y'] + b['height'] / 2)
        page.mouse.wheel(0, 900)
        w1 = settle_scroll(page)
        page.mouse.wheel(0, 100000)
        w2 = settle_scroll(page)
        page.evaluate("() => { const b = document.querySelector('.st-table-body'); b.scrollTop = 0; b.querySelector('tbody tr').focus({ preventScroll: true }); }")
        settle_scroll(page)
        pd = None
        for _ in range(30):  # a key at a time, each scroll left to come to rest (as a person presses it)
            page.keyboard.press('PageDown')
            pd = settle_scroll(page)
            if pd['st'] >= pd['max'] - 0.5:
                break
        page.evaluate("() => { const b = document.querySelector('.st-table-body'); b.scrollTop = 0; b.querySelector('tbody tr').focus({ preventScroll: true }); }")
        settle_scroll(page)
        ad = None
        for _ in range(30):
            page.keyboard.press('ArrowDown')
            ad = settle_scroll(page)
            if ad['st'] >= ad['max'] - 0.5:
                break
        page.keyboard.press('End')
        en = settle_scroll(page)
        ctx.close()
        out.append(f"pad {pad} {w}x60: overflow-y {s0['oy']}, range {s0['max']}; wheel 900 -> {w1['st']}; wheel to end {w2['st']} last row in {w2['lastIn']}; PageDown {pd['st']} {pd['lastIn']}; arrows {ad['st']} {ad['lastIn']}; End {en['st']} {en['lastIn']}")
        if s0['max'] > 0 and (s0['oy'] not in ('auto', 'scroll') or w1['st'] <= 0 or not all(x['lastIn'] for x in (w2, pd, ad, en))):
            bad.append(out[-1])
        if errors:
            bad.append(f'pad {pad}: errors {errors[:1]}')
    check(not bad, '; '.join(bad))
    return '; '.join(out)


# Coordinator ruling desk5 (2026-11-24): F7 asked for whole first and last rows at every resting position; the owner
# rule of 2026-11-24 (registered U1, 344cc1b) is the opposite at rest: the last row in view is partly cut as the
# scroll cue and the body fills to the card's inner bottom (no blank strip). F7 now asserts that cue instead of being
# deleted; its other checks (End shows the last row whole, the header tracks the body) are kept.
CUE_GAP = r"""() => { const b = document.querySelector('.st-table-body'); if (!b) return null;
  const box = b.closest('.st-grid').parentElement, bs = getComputedStyle(box), br = box.getBoundingClientRect();
  const inner = br.bottom - (parseFloat(bs.borderBottomWidth) || 0) - (parseFloat(bs.paddingBottom) || 0);
  return inner - b.getBoundingClientRect().bottom; }"""


@case('F7', '60 rows x 9 measures at 588 x 617, 302 x 198, 110 x 420: at rest the last row in view is partly cut (the U1 scroll cue) and the body reaches the card\'s inner bottom (no blank strip, < 2 px); End shows the last row whole; header offset = body offset at every resting position by wheel, PageDown / PageUp, arrows, Home, End; a body cut back to whole rows (the old snap) is caught')
def f7(rig):
    fx = grid_fixture([f'Row {i:02d}' for i in range(60)], 4, 9)
    out, bad = [], []

    def cue_problems(page, tag):
        s = settle_scroll(page)
        gap = page.evaluate(CUE_GAP)
        p = []
        if s['lastCut'] <= 0.5:
            p.append(f'{tag}: last row in view whole at rest ({s["lastCut"]:.1f} px cut), no scroll cue')
        if gap is None or not (-0.5 <= gap < 2):
            p.append(f'{tag}: blank strip of {gap} px between the body and the card\'s inner bottom')
        return s, gap, p

    for w, h in ((588, 617), (302, 198), (110, 420)):
        ctx, page, errors = rig.page(fx, {}, w, h)
        if not page.evaluate(SCROLL_STATE):
            bad.append(f'{w}x{h}: no body')
            ctx.close()
            continue
        s0, gap, p = cue_problems(page, f'{w}x{h} rest')
        stops = scroll_walk(page)
        ctx.close()
        p += [f'{w}x{h} {x}' for x in walk_problems(stops) if 'header offset' in x]
        ends = [s for n, s in stops if n.startswith('End')]
        p += [f'{w}x{h}: End leaves the last row cut ({e["lastCut"]:.1f} px) at {e["st"]}' for e in ends if not e['lastIn']]
        out.append(f'{w}x{h}: at rest the last row in view is cut {s0["lastCut"]:.1f} px, body-to-card gap {gap:.2f} px; '
                   f'{len(stops)} resting positions; End at {ends[0]["st"]} of {stops[0][1]["max"]}, last row whole {ends[0]["lastIn"]}')
        bad += p[:3] + ([f'{w}x{h} errors {errors[:1]}'] if errors else [])
    # planted control: the body cut back to whole rows (the retired snap) leaves no cue and a blank strip
    ctx, page, _ = rig.page(fx, {}, 588, 617)
    page.evaluate("""() => { const b = document.querySelector('.st-table-body'), r = b.getBoundingClientRect();
      const rows = [...b.querySelectorAll('tbody tr')].map(t => t.getBoundingClientRect()).filter(x => x.bottom <= r.bottom - (b.offsetHeight - b.clientHeight));
      b.style.height = (rows[rows.length - 1].bottom - r.top + (b.offsetHeight - b.clientHeight)) + 'px'; b.style.flex = 'none'; }""")
    _, _, planted = cue_problems(page, 'planted')
    ctx.close()
    check(planted, 'the planted control (body cut back to whole rows) was NOT caught')
    check(not bad, '; '.join(bad[:6]))
    return '; '.join(out) + f'; planted whole-row body caught ({len(planted)} findings)'


# ─── F9: one divisor (R4) ─────────────────────────────────────────────────────────────────────────────
F9_UNITS = {'thousands': (1e3, 'K'), 'millions': (1e6, 'M'), 'billions': (1e9, 'B')}


def scale_power(fmt):
    """Independent: scaling commas (unquoted, immediately left of the point or closing the first section)."""
    if not fmt:
        return 0
    sec = fmt.split(';')[0]
    anchor = sec.index('.') if '.' in sec else len(sec)
    k = anchor
    while k > 0 and sec[k - 1] == ',':
        k -= 1
    return anchor - k if k < anchor and k > 0 and sec[k - 1] in '0#' else 0


def f9_expect(units, decimals, fmt, value):
    """(divisor, suffix) R4 gives: an explicit K / M / B wins; None and Auto keep the format's scaling; Auto without
    a scaling format adds the auto unit only when Decimal Places is explicit."""
    if units in F9_UNITS:
        return F9_UNITS[units]
    p = scale_power(fmt)
    if p:
        return 1000 ** p, ''
    if units == 'auto' and decimals != 'auto':
        return (1e9, 'B') if abs(value) >= 1e9 else (1e6, 'M') if abs(value) >= 1e6 else (1, '')
    return 1, ''


@case('F9', 'one divisor: 4,500,000 under Thousands / Millions / Billions / None / Auto (and Auto, Thousands with 1 decimal) x formats #,0, 0,,.0 #,0 and none: the text reads back to the value through ONE divisor')
def f9(rig):
    value = 4500000
    combos = [(u, 'auto') for u in ('thousands', 'millions', 'billions', 'none', 'auto')] + [('auto', '1'), ('thousands', '1')]
    out, bad = [], []
    for fmt in ('#,0,', '0,,.0', '#,0', None):
        cols = [dict(c) for c in F1_COLUMNS]
        if fmt is None:
            cols[2].pop('format')
        else:
            cols[2]['format'] = fmt
        fx = {'columns': cols, 'rows': [{'station': 'A', 'bucket': 'B1', 'reading': value}]}
        for units, dec in combos:
            ctx, page, errors = rig.page(fx, {'tableSettings': {'displayUnits': units, 'decimalPlaces': dec}})
            text = page.evaluate("() => { const td = document.querySelector('tbody td.measure-cell'); return td ? td.textContent.trim() : null; }")
            ctx.close()
            div, suf = f9_expect(units, dec, fmt, value)
            out.append(f'{fmt}/{units}/{dec}: {text!r}')
            ok = text is not None and text.endswith(suf) if suf else (text is not None and text[-1:].isdigit())
            if ok:
                num = text[:-len(suf)] if suf else text
                dp = len(num.split('.')[1]) if '.' in num else 0
                got = float(num.replace(',', '')) * div
                ok = abs(got - value) <= 0.5 * 10 ** -dp * div + 1e-6
            if not ok or errors:
                bad.append(f'{fmt}/{units}/{dec}: {text!r} (want ONE divisor {div:g}{suf})')
    check(not bad, '; '.join(bad[:6]))
    return f'{len(out)} renders through one divisor: ' + '; '.join(out)


@case('F4c', 'fix round 2: an author-set Sparkline Color is never changed: #8aff2b on the light #f1f3ff rows of explicit-settings under forced Dark and Neon (the default line there is darkened, F4 group)')
def f4c(rig):
    fx = json.loads((HERE / 'fixtures.json').read_text())['explicit-settings']
    out = []
    for mode in ({'mode': 'dark'}, {'mode': 'dark', 'neon': True}):
        for colour in ('#8aff2b', None):
            obj = {'codexTheme': mode}
            if colour:
                obj['sparklineSettings'] = {'sparklineColor': {'solid': {'color': colour}}}
            ctx, page, errors = rig.page(fx, obj)
            strokes = page.evaluate("() => [...document.querySelectorAll('svg.sparkline-svg path[fill=\"none\"]')].map(p => p.getAttribute('stroke'))")
            ctx.close()
            check(not errors and strokes, f'{mode} {colour}: errors {errors}, {len(strokes)} lines')
            name = 'neon' if mode.get('neon') else 'dark'
            if colour:
                bad = [s for s in strokes if not s.startswith('rgba(138,255,43,')]
                check(not bad, f'{name} author {colour}: {len(bad)}/{len(strokes)} lines changed, e.g. {bad[:2]}')
                out.append(f'{name} author: {len(strokes)}/{len(strokes)} lines {strokes[0]}')
            else:
                out.append(f'{name} default: {strokes[0]}')
    return '; '.join(out)


D1_COLUMNS = [
    {'key': 'code', 'roles': ['rowCategory'], 'place': 'category', 'type': 'numeric', 'name': 'Cost centre', 'format': '#,0.00'},
    {'key': 'wk', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'numeric', 'name': 'Week', 'format': '0.0'},
    {'key': 'amt', 'roles': ['measures', 'sparklineValue'], 'place': 'value', 'type': 'numeric', 'name': 'Amount', 'format': '#,0'},
    {'key': 'qty', 'roles': ['textColumns'], 'place': 'value', 'type': 'numeric', 'name': 'Qty', 'format': '#,0'},
]


@case('D1', 'fix round 2 (item D): a number in Row Category, Sparkline Category or a Text column prints in its column format string (cells, sort text unchanged, tooltip Period); an unformatted number prints as before')
def d1(rig):
    rows = [{'code': c, 'wk': w, 'amt': 100 * w + c % 7, 'qty': q} for c, q in ((1234.5, 12000), (20000, 7)) for w in (1, 2, 3)]
    out = []
    for fmt in (True, False):
        cols = [dict(c) for c in D1_COLUMNS]
        if not fmt:
            for c in cols:
                if c['key'] != 'amt':
                    c['format'] = ''  # an empty format string (the harness gives a numeric column '#,0' when the key is absent)
        ctx, page, errors = rig.page({'columns': cols, 'rows': rows}, {})
        cells = page.evaluate("() => [...document.querySelectorAll('tbody tr')].map(tr => [...tr.querySelectorAll('td')].map(td => td.textContent.trim()))")
        tips = hover_all(page)
        ctx.close()
        check(not errors and len(cells) == 2, f'errors {errors}, {len(cells)} rows')
        flat = [c for r in cells for c in r]
        periods = sorted(t['Period'] for t in tips)
        if fmt:
            want = ['1,234.50', '20,000.00', '12,000', '7']
            miss = [w for w in want if w not in flat]
            check(not miss and periods == ['1.0 – 3.0', '1.0 – 3.0'], f'formatted: missing {miss} in {cells}; periods {periods}')
        else:
            want = ['1234.5', '20000', '12000', '7']
            miss = [w for w in want if w not in flat]
            check(not miss and periods == ['1 – 3', '1 – 3'], f'unformatted: missing {miss} in {cells}; periods {periods}')
        out.append(f"{'formatted' if fmt else 'unformatted'}: rows {[r[0] for r in cells]}, Qty {[r[-2] for r in cells] if cells else []}, Period {periods[0]}")
    return '; '.join(out)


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
