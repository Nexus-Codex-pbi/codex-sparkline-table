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


# ─── Fix round 3, R3f (owner 2026-11-21): selection behaves as Power BI's own visuals ───────────────────
# Selected rows / points at full strength, the rest dimmed while a selection exists; a click on empty space or
# padding clears; Ctrl / Shift click multi-selects; the selection follows the selection manager on every update
# and on a fresh mount; the context menu works on empty space. Table (the owner's Team x Month shape) and Cycle
# (Weekday panels, 90-day fixture). The host mock's select() accumulates with multi, as the host does; its
# selection can be preset (config.selectedKeys: a fresh mount reading the host's selection) or pushed through the
# registered callback (ST.instances.host.onSelect).
from cycle_fixtures import cycle_objects, fixtures as cycle_fixtures  # noqa: E402

PADDED = {'contentPadding': {'top': 24, 'right': 24, 'bottom': 24, 'left': 24}}
CYCLE_STATE = r"""() => {
  const op = e => getComputedStyle(e).opacity;
  const panels = Array.from(document.querySelectorAll('#host .st-cycle-panel')).filter(p => getComputedStyle(p).display !== 'none');
  return panels.map(p => ({ op: op(p), ring: !!p.style.outline,
    points: Array.from(p.querySelectorAll('.st-cycle-point')).map(c => ({ op: op(c), pressed: c.getAttribute('aria-pressed'), ring: c.getAttribute('stroke-width') === '2' })),
    bars: Array.from(p.querySelectorAll('rect.st-cycle-bar')).map(r => ({ op: op(r), x: +r.getAttribute('x'), w: +r.getAttribute('width') })) })); }"""


class CyclePage(Page):
    def __init__(self, browser, bundle, objects=None, w=640, h=420, extra=None, style='weekdayPanels'):
        os.environ['ST_DOCTYPE'] = '1'
        config = render.config_for(cycle_fixtures()['weekday'], 'light', (w, h), dict(cycle_objects(style), **(objects or {})))
        config.update(extra or {})
        self.ctx, self.page, self.errors = render.make_page(browser, w, h, bundle)
        self.page.evaluate('c => ST.mountVisual(c)', config)
        self.page.evaluate('ST.settle()')

    def state(self):
        return self.page.evaluate(CYCLE_STATE)


def mount_with(b, bundle, objects, extra):
    os.environ['ST_DOCTYPE'] = '1'
    p = Page.__new__(Page)
    config = render.config_for(FIX, 'light', (552, 320), objects)
    config.update(extra)
    p.ctx, p.page, p.errors = render.make_page(b, 552, 320, bundle)
    p.page.evaluate('c => ST.mountVisual(c)', config)
    p.page.evaluate('ST.settle()')
    return p


def click_padding(p, button='left'):
    """A click inside the visual's padding: 8 px in from the host's top-left corner."""
    box = p.page.evaluate("() => { const r = document.getElementById('host').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }")
    p.page.mouse.click(box[0] + 8, box[3] - 8, button=button)
    p.page.evaluate('ST.settle()')


def dims(rows, picked):
    """Table: the picked rows at 1 and outlined, every other row at 0.45; nothing picked: every row at 1."""
    if not picked:
        return all(r['op'] == '1' and r['sel'] == 'false' for r in rows.values())
    return all((r['op'] == '1' and r['sel'] == 'true') if n in picked else (r['op'] == '0.45' and r['sel'] == 'false') for n, r in rows.items())


@case('S06', 'Ctrl / Shift click multi-selects: Table rows and Cycle points add to the selection; a plain click replaces it (R3f)')
def s06(b, bundle):
    out = []
    for mod in ('Control', 'Shift'):
        p = Page(b, bundle, FIX, {})
        p.row('Bravo').click()
        p.row('Delta').click(modifiers=[mod])
        p.page.evaluate('ST.settle()')
        call = p.receipts()['selectCalls'][-1]
        rows = {r['name']: r for r in p.rows()}
        p.close()
        check(call['multi'] and sorted(call['keys']) == KEYS['Delta'], f'Table {mod}+click: select({call})')
        check(dims(rows, {'Bravo', 'Delta'}), f'Table {mod}+click: rows {rows}')
        p = CyclePage(b, bundle)
        pts = p.page.locator('#host .st-cycle-point')
        pts.nth(0).click()
        pts.nth(1).click(modifiers=[mod])
        p.page.evaluate('ST.settle()')
        call = p.receipts()['selectCalls'][-1]
        st = p.state()
        p.close()
        pressed = sum(1 for pn in st for pt in pn['points'] if pt['pressed'] == 'true')
        check(call['multi'] and pressed == 2, f'Cycle {mod}+click: select multi {call["multi"]}, {pressed} points pressed')
        out.append(f'{mod}: Table select(multi true), Bravo + Delta full, others 0.45; Cycle 2 points pressed')
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    p.row('Delta').click()
    rows = {r['name']: r for r in p.rows()}
    p.close()
    check(dims(rows, {'Delta'}), f'plain click did not replace: {rows}')
    return '; '.join(out) + '; a plain click replaces (Delta only)'


@case('S07', 'a click on empty space or padding clears the selection and restores full strength (Table and Cycle) (R3f)')
def s07(b, bundle):
    out = []
    p = Page(b, bundle, FIX, PADDED)
    p.row('Bravo').click()
    before = p.receipts()['clearCalls']
    click_padding(p)
    rows = {r['name']: r for r in p.rows()}
    r = p.receipts()
    p.close()
    check(r['clearCalls'] == before + 1 and dims(rows, set()), f'Table padding click: clear {r["clearCalls"] - before}, rows {rows}')
    out.append('Table padding: cleared, every row at 1')
    # empty space under the rows (the owner's 4 rows in a 552 x 320 card leave the body's lower part empty)
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    box = p.page.evaluate("() => { const r = document.getElementById('host').getBoundingClientRect(), t = document.querySelector('tbody tr:last-child').getBoundingClientRect(); return [r.left + r.width / 2, (t.bottom + r.bottom) / 2, r.bottom - t.bottom]; }")
    check(box[2] > 20, f'no empty space under the rows ({box[2]} px)')
    before = p.receipts()['clearCalls']
    p.page.mouse.click(box[0], box[1])
    p.page.evaluate('ST.settle()')
    rows = {r['name']: r for r in p.rows()}
    r = p.receipts()
    p.close()
    check(r['clearCalls'] == before + 1 and dims(rows, set()), f'Table empty-space click: clear {r["clearCalls"] - before}, rows {rows}')
    out.append('Table empty space under the rows: cleared')
    p = CyclePage(b, bundle, PADDED)
    p.page.locator('#host .st-cycle-point').nth(0).click()
    before = p.receipts()['clearCalls']
    click_padding(p)
    st = p.state()
    r = p.receipts()
    p.close()
    check(r['clearCalls'] == before + 1 and all(pn['op'] == '1' and all(pt['op'] == '1' for pt in pn['points']) for pn in st),
          f'Cycle padding click: clear {r["clearCalls"] - before}; {st[:2]}')
    out.append('Cycle padding: cleared, every panel and point at 1')
    return '; '.join(out)


@case('S08', 'the selection follows the selection manager: kept through an update (resize, data), applied on a fresh mount, and changed by the host callback (Table and Cycle) (R3f)')
def s08(b, bundle):
    out = []
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    p.page.evaluate("() => ST.updateVisual('host', { width: 500, height: 300 })")
    p.page.evaluate('ST.settle()')
    after_resize = {r['name']: r for r in p.rows()}
    # a data update: the same rows with every measure doubled (the harness keys a row's identity by its index, so
    # the rows keep their order; in Power BI the identity follows the category value)
    num = {c['key'] for c in FIX['columns'] if c.get('type') == 'numeric'}
    p.page.evaluate("f => ST.updateVisual('host', { fixture: f })", dict(FIX, rows=[{k: (v * 2 if k in num and isinstance(v, (int, float)) else v) for k, v in r.items()} for r in FIX['rows']]))
    p.page.evaluate('ST.settle()')
    after_data = {r['name']: r for r in p.rows()}
    p.page.evaluate("() => ST.instances.host.onSelect([])")
    p.page.evaluate('ST.settle()')
    after_host = {r['name']: r for r in p.rows()}
    p.close()
    check(dims(after_resize, {'Bravo'}), f'Table after a resize: {after_resize}')
    check(after_data['Bravo']['sel'] == 'true', f'Table after a data update: {after_data}')
    check(dims(after_host, set()), f'Table after the host cleared: {after_host}')
    p = mount_with(b, bundle, {}, {'selectedKeys': KEYS['Delta']})
    fresh = {r['name']: r for r in p.rows()}
    p.close()
    check(dims(fresh, {'Delta'}), f'Table fresh mount with Delta selected: {fresh}')
    out.append('Table: kept through a resize and a data update, applied on a fresh mount, cleared by the host')
    p = CyclePage(b, bundle)
    p.page.locator('#host .st-cycle-point').nth(0).click()
    keys = p.receipts()['selectCalls'][-1]['keys']
    p.page.evaluate("() => ST.updateVisual('host', { width: 600, height: 400 })")
    p.page.evaluate('ST.settle()')
    st = p.state()
    p.close()
    pressed = sum(1 for pn in st for pt in pn['points'] if pt['pressed'] == 'true')
    check(pressed == 1 and any(pn['op'] == '0.45' for pn in st), f'Cycle after a resize: {pressed} pressed; {st[:2]}')
    p = CyclePage(b, bundle, extra={'selectedKeys': keys})
    st = p.state()
    p.close()
    pressed = sum(1 for pn in st for pt in pn['points'] if pt['pressed'] == 'true')
    check(pressed == 1 and any(pn['op'] == '0.45' for pn in st), f'Cycle fresh mount with a point selected: {pressed} pressed; {st[:2]}')
    out.append('Cycle: kept through a resize, applied on a fresh mount')
    return '; '.join(out)


@case('S11', 'a bookmark restore (the Desktop class of Variance Waterfall 25aa359): ids rebuilt from saved selectors, equal to the rows\' ids but with another getKey() text, select exactly that Table row and that Cycle point, from the callback and after an update with no click (desk5)')
def s11(b, bundle):
    p = Page(b, bundle, FIX, {})
    p.row('Bravo').click()
    keys = p.receipts()['selectCalls'][-1]['keys']
    p.page.evaluate("() => ST.instances.host.onSelect([])")
    p.page.evaluate('ST.settle()')
    cleared = {r['name']: r for r in p.rows()}
    p.page.evaluate("k => ST.instances.host.onRestore(k)", keys)
    p.page.evaluate('ST.settle()')
    after_cb = {r['name']: r for r in p.rows()}
    p.page.evaluate("() => ST.updateVisual('host', {})")
    p.page.evaluate('ST.settle()')
    after_up = {r['name']: r for r in p.rows()}
    p.close()
    check(dims(cleared, set()), f'Table cleared before the restore: {cleared}')
    check(dims(after_cb, {'Bravo'}), f'Table after the restore callback: {after_cb}')
    check(dims(after_up, {'Bravo'}), f'Table after an update with no click: {after_up}')
    p = CyclePage(b, bundle)
    p.page.locator('#host .st-cycle-point').nth(0).click()
    ckeys = p.receipts()['selectCalls'][-1]['keys']
    p.page.evaluate("() => ST.instances.host.onSelect([])")
    p.page.evaluate('ST.settle()')
    p.page.evaluate("k => ST.instances.host.onRestore(k)", ckeys)
    p.page.evaluate('ST.settle()')
    st_cb = p.state()
    p.page.evaluate("() => ST.updateVisual('host', {})")
    p.page.evaluate('ST.settle()')
    st_up = p.state()
    p.close()
    for when, st in (('after the restore callback', st_cb), ('after an update with no click', st_up)):
        pressed = sum(1 for pn in st for pt in pn['points'] if pt['pressed'] == 'true')
        check(pressed == 1 and any(pn['op'] == '0.45' for pn in st), f'Cycle {when}: {pressed} pressed; {st[:2]}')
    return f'Table: Bravo ({len(keys)} ids, restored with another getKey text) held after the callback and an update; Cycle: 1 point pressed, other panels dim, both times'


@case('S09', 'the context menu works on empty space and padding (Table and Cycle): one call with the empty identity (R3f)')
def s09(b, bundle):
    out = []
    for name, p in (('Table', Page(b, bundle, FIX, PADDED)), ('Cycle', CyclePage(b, bundle, PADDED))):
        before = len(p.receipts()['contextMenus'])
        click_padding(p, button='right')
        r = p.receipts()
        p.close()
        check(len(r['contextMenus']) == before + 1 and r['contextMenus'][-1]['empty'], f'{name}: {r["contextMenus"][before:]}')
        out.append(f'{name}: showContextMenu(empty identity) once')
    return '; '.join(out)


@case('S10', 'dimming as in Power BI: a selected Weekday point is ringed in its full-strength panel, other panels 0.45; a selected Share bar stays at full strength and every other bar (its panel and the rest) dims to 0.45; a selected panel keeps its marks; Escape restores (R3f)')
def s10(b, bundle):
    p = CyclePage(b, bundle)
    p.page.locator('#host .st-cycle-point').nth(0).click()
    p.page.evaluate('ST.settle()')
    st = p.state()
    p.page.locator('#host .st-cycle-point').nth(0).focus()
    p.page.keyboard.press('Escape')
    p.page.keyboard.press('Escape')
    p.page.evaluate('ST.settle()')
    cleared = p.state()
    p.close()
    home = [i for i, pn in enumerate(st) if any(pt['pressed'] == 'true' for pt in pn['points'])]
    check(len(home) == 1, f'{len(home)} panels hold the selected point')
    hp = st[home[0]]
    check(hp['op'] == '1' and sum(pt['ring'] for pt in hp['points']) == 1, f'weekday: home panel {hp["op"]}, rings {sum(pt["ring"] for pt in hp["points"])}')
    others = [pn for i, pn in enumerate(st) if i != home[0]]
    check(all(pn['op'] == '0.45' for pn in others), f'weekday: other panels {[pn["op"] for pn in others][:6]}')
    check(all(pn['op'] == '1' and not any(pt['ring'] for pt in pn['points']) for pn in cleared), f'weekday after Escape {[pn["op"] for pn in cleared][:6]}')
    # Share of month: bars are drawn marks, so a bar outside the selection dims inside the selected bar's panel too
    p = CyclePage(b, bundle, style='shareOfMonthBars')
    p.page.locator('#host .st-cycle-point').nth(0).click()
    p.page.evaluate('ST.settle()')
    sh = p.state()
    p.close()
    home = [i for i, pn in enumerate(sh) if any(pt['pressed'] == 'true' for pt in pn['points'])]
    check(len(home) == 1, f'share: {len(home)} panels hold the selected bar')
    hp = sh[home[0]]
    full = [bar for bar in hp['bars'] if bar['op'] == '1']
    dim = [bar for bar in hp['bars'] if bar['op'] == '0.45']
    check(hp['op'] == '1' and len(full) == 1 and len(dim) == len(hp['bars']) - 1 and dim, f'share: home panel {hp["op"]}, bars at 1 {len(full)}, at 0.45 {len(dim)} of {len(hp["bars"])}')
    check(all(pn['op'] == '0.45' for i, pn in enumerate(sh) if i != home[0]), f'share: other panels {[pn["op"] for pn in sh][:6]}')
    p = CyclePage(b, bundle)
    p.page.locator('#host .st-cycle-panel').nth(1).click(position={'x': 4, 'y': 4})
    p.page.evaluate('ST.settle()')
    st = p.state()
    p.close()
    check(st[1]['op'] == '1' and all(pn['op'] == '0.45' for i, pn in enumerate(st) if i != 1), f'panel selection: {[pn["op"] for pn in st]}')
    return (f'weekday point: its panel 1 and ringed, {len(others)} other panels 0.45; share bar: it 1, {len(dim)} other bars in its panel 0.45, '
            f'other panels 0.45; panel selection: it 1, the others 0.45; Escape: all 1')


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
