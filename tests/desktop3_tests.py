#!/usr/bin/env python3
"""Desktop fix round 3 gates (2026-11-20, test-report-a7aca51). Standards page, real scrollbars, the owner's
Desktop shape (Team x Month, Total Revenue).

Power BI Desktop on Windows draws classic scrollbars about 17 px thick, with arrow buttons. Headless Chrome on
Linux draws thinner ones (the run prints the measured value), so every case here reserves 17 px through the
page's ::-webkit-scrollbar rule (--native keeps Chrome's own thickness, a diagnostic run, never the verdict).

  python3 tests/desktop3_tests.py [--bundle PATH] [--only ID,ID] [--native] [--json PATH]

Cases:
  Z01-Z03  the small-card sweep (findings 1-3): widths 60..200 x heights 40..140 in 10 px steps x title on/off x
           border 0/8 x Content padding 0/16 x 4/40 rows x light/dark. Counted per render:
             dead area      the rows box does not use the room the card has left: it is narrower than the card's
                            content box, or room of at least one row (or the hidden header) is left unused below
                            it while rows or the header are hidden, or a horizontal scrollbar floats above
                            unused room while rows are hidden;
             bar-dominated  the body's scrollbars cover more than half of the body box;
             no whole text  nothing readable shows (a text is whole when it is not cut, or ends in an ellipsis
                            after at least three characters), split into "something would have fitted" (a
                            defect) and "nothing whole fits" (allowed);
           plus the column rule: a horizontal scrollbar only with the header, one whole row and the label column
           beside both scrollbars; otherwise columns are shed (Δ and text columns, then the sparkline, then the
           values; the label stays) until nothing scrolls sideways.
  A01-A02  header and body share one horizontal offset whatever moved it (focus on every resize handle and every
           row at 300x200 and 552x233; wheel; programmatic scroll on the header box).
  C01-C06  ink on a row's own fx or explicit fill reaches 4.5:1 in Automatic, Light, Dark and Neon: default inks
           (C01, C02), explicit Row and Alternate Row colours (C06); a pane Text / Measure Text colour the author
           set is painted as set in every mode (C05, fix round 3 R3e); an fx text colour the author set is kept
           (C03); rows without an fx or explicit fill are unchanged (C04).
  H01      desk9: the Trend header is never a single letter plus the ellipsis ("Trend" or "Trend…", never "T…").
  R01-R02  fix round 3 (R3e, Keep report colours removed): a low-contrast text and header colour is painted as set
           in Dark and in Light, and a legacy saved keepReportColours (false or true) changes nothing, also with
           default colours.

Prints "PASS <id> ..." / "FAIL <id> ..." per case and "DESKTOP3 N/M passed"; exit 1 on a failure, 3 on a harness
error.
"""
import argparse
import json
import os
import sys
import time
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


def fixture_for(teams):
    rows = [{'team': t, 'month': m, 'rev': v} for t, vals in teams.items() for m, v in zip(MONTHS, vals)]
    return {'columns': COLUMNS, 'rows': rows}


FIX = fixture_for(TEAMS)
NAMES40 = ['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet']
TEAMS40 = {f'{n} {k + 1}': [v + 1000 * k for v in TEAMS[list(TEAMS)[(k + i) % 4]]]
           for k in range(4) for i, n in enumerate(NAMES40)}
FIX40 = fixture_for(TEAMS40)
RAW = {t: [i for i, r in enumerate(FIX['rows']) if r['team'] == t] for t in TEAMS}
TITLE = {'titleSettings': {'showTitle': True, 'titleText': 'Codex Sparkline Table'}}

# Windows classic scrollbars: 17 px, arrow buttons (Power BI Desktop 2.159 on Windows)
SB17 = ('::-webkit-scrollbar{width:17px;height:17px;background:#f0f0f0}'
        '::-webkit-scrollbar-thumb{background:#cdcdcd;border:4px solid #f0f0f0}'
        '::-webkit-scrollbar-button:single-button{display:block;width:17px;height:17px;background:#e6e6e6}'
        '::-webkit-scrollbar-corner{background:#f0f0f0}')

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
            out[k] = {**out.get(k, {}), **v}
    return out


class Env:
    native = False


def new_page(browser, bundle, w, h):
    os.environ['ST_DOCTYPE'] = '1'
    ctx, page, errors = render.make_page(browser, w, h, bundle)
    if not Env.native:
        page.add_style_tag(content=SB17)
    return ctx, page, errors


def mount(page, fixture, objects, w, h, theme='light', settle=True, resize=True):
    config = render.config_for(fixture, theme, (w, h), objects)
    page.evaluate("() => { const h = document.getElementById('host'); if (h) h.remove(); }")
    if resize:
        page.set_viewport_size({'width': w, 'height': h})
    page.evaluate('c => ST.mountVisual(c)', config)
    if settle:
        page.evaluate('ST.settle()')
    else:
        page.evaluate("async () => { await ST.instances.host.receipts.licence; await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); }")


class Page:
    def __init__(self, browser, bundle, fixture, objects, w=552, h=320, theme='light'):
        self.ctx, self.page, self.errors = new_page(browser, bundle, w, h)
        mount(self.page, fixture, objects, w, h, theme)

    def close(self):
        self.ctx.close()


# ─── Findings 1-3: the small-card sweep ────────────────────────────────────────────────────────────────
SWEEP_MEASURE = r"""() => {
  const card = document.querySelector('.sparkline-table-container');
  const out = { errors: [] };
  if (!card) { out.noCard = true; return out; }
  const ccs = getComputedStyle(card), cr = card.getBoundingClientRect();
  const px = v => parseFloat(v) || 0;
  const content = { l: cr.left + px(ccs.borderLeftWidth) + px(ccs.paddingLeft), t: cr.top + px(ccs.borderTopWidth) + px(ccs.paddingTop),
                    r: cr.right - px(ccs.borderRightWidth) - px(ccs.paddingRight), b: cr.bottom - px(ccs.borderBottomWidth) - px(ccs.paddingBottom) };
  out.contentW = Math.round((content.r - content.l) * 10) / 10; out.contentH = Math.round((content.b - content.t) * 10) / 10;
  const shown = el => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const title = card.querySelector('.sparkline-table-title'), head = card.querySelector('.st-table-head'),
        body = card.querySelector('.st-table-body'), grid = card.querySelector('.st-grid');
  out.title = shown(title); out.head = shown(head); out.grid = shown(grid); out.body = shown(body);
  const ctx = document.createElement('canvas').getContext('2d');
  const fontOf = el => { const s = getComputedStyle(el); return `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`; };
  const widthOf = (el, text) => { ctx.font = fontOf(el); return ctx.measureText(text).width; };
  // a text element is whole when it is fully inside its clip boxes and either uncut or ellipsised after >= 3 chars
  const clipBoxes = el => { const boxes = [content]; for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p); if (s.overflowX !== 'visible' || s.overflowY !== 'visible') { const r = p.getBoundingClientRect();
        boxes.push({ l: r.left + p.clientLeft, t: r.top + p.clientTop, r: r.left + p.clientLeft + p.clientWidth, b: r.top + p.clientTop + p.clientHeight }); } }
    return boxes; };
  const whole = el => {
    if (!shown(el)) return false;
    const text = (el.textContent || '').trim(); if (!text) return false;
    const r = el.getBoundingClientRect();
    // 1.5 px at the top: the body table's -1 px margin tucks the first row's top border under the header's own border
    // (only while the header shows: without it nothing covers that pixel, so a row pulled up is a cut row)
    const topTol = out.head ? 1.5 : 0.5;
    for (const b of clipBoxes(el)) if (r.left < b.l - 0.5 || r.right > b.r + 0.5 || r.top < b.t - topTol || r.bottom > b.b + 0.5) return false;
    const s = getComputedStyle(el);
    const inner = el.clientWidth - px(s.paddingLeft) - px(s.paddingRight);
    if (el.scrollWidth <= el.clientWidth + 0.5) return inner > 0;
    if (s.textOverflow !== 'ellipsis') return false;
    const shownText = s.textTransform === 'uppercase' ? text.toUpperCase() : text;
    return inner + 0.5 >= widthOf(el, shownText.slice(0, 3) + '…');
  };
  const texts = [];
  if (title) texts.push(title);
  if (head) texts.push(...head.querySelectorAll('th'));
  texts.push(...card.querySelectorAll('tbody td.category-cell, tbody td.measure-cell, .st-body-message, .empty-state'));
  out.wholeTexts = texts.filter(whole).map(el => (el.textContent || '').trim().slice(0, 12));
  // could "Alp..." have fitted at all? (4 px either side + three characters + the ellipsis, one row high)
  const firstLabel = card.querySelector('tbody td.category-cell');
  const rows = Array.from(card.querySelectorAll('tbody tr'));
  // a hidden grid has no row box: fall back to the row's own set height
  out.rowH = rows[0] ? Math.round(Math.max(rows[0].getBoundingClientRect().height, px(rows[0].style.height)) * 10) / 10 : 32;
  out.minLabelW = Math.round((firstLabel ? 8 + widthOf(firstLabel, firstLabel.textContent.trim().slice(0, 3) + '…') : 8 + 30) * 10) / 10;
  // fix round 3 (R3d): the layout budgets the vertical scrollbar it draws. When the rows cannot all fit one under
  // another in the content box (no header, no title) they scroll, so the label must read beside the bar; the bar's
  // thickness is measured on this page (the injected 17 px bar)
  const probe = document.createElement('div');
  probe.style.cssText = 'position:absolute;visibility:hidden;width:60px;height:30px;overflow-y:scroll';
  card.appendChild(probe);
  out.barW = probe.offsetWidth - probe.clientWidth;
  probe.remove();
  out.mustScroll = rows.length * out.rowH > out.contentH + 0.5;
  out.fitPossible = out.contentW - (out.mustScroll ? out.barW : 0) >= out.minLabelW && out.contentH >= out.rowH;
  out.nRows = rows.length;
  const allCols = card.querySelectorAll('.st-table-head th').length;
  out.colsShown = rows[0] ? Array.from(rows[0].cells).filter(c => getComputedStyle(c).display !== 'none').length : 0;
  out.colsAll = allCols;
  if (out.body && body) {
    const bs = getComputedStyle(body), br = body.getBoundingClientRect();
    const vbar = body.offsetWidth - body.clientWidth - px(bs.borderLeftWidth) - px(bs.borderRightWidth);
    const hbar = body.offsetHeight - body.clientHeight - px(bs.borderTopWidth) - px(bs.borderBottomWidth);
    out.vbar = vbar; out.hbar = hbar;
    out.bodyW = Math.round(br.width * 10) / 10; out.bodyH = Math.round(br.height * 10) / 10;
    const area = br.width * br.height;
    out.barShare = area > 0 ? Math.round(((vbar * br.height) + (hbar * (br.width - vbar))) / area * 1000) / 1000 : 0;
    const top = br.top + body.clientTop;
    out.wholeRows = rows.filter(tr => { const r = tr.getBoundingClientRect(); return r.top >= top - 1.5 && r.bottom <= top + body.clientHeight + 0.5 && r.height > 0; }).length;
    out.rowsHidden = body.scrollHeight > body.clientHeight + 0.5;
    out.colsHiddenSideways = body.scrollWidth > body.clientWidth + 0.5;
    const table = body.querySelector('table');
    out.tableW = table ? Math.round(table.getBoundingClientRect().width * 10) / 10 : 0;
    // the label column beside both scrollbars
    const label = rows[0] && rows[0].cells[0];
    out.labelWhole = label ? whole(label) : false;
    // room left below the last shown block
    let used = content.t;
    for (const el of [title, head, body]) if (shown(el)) used = Math.max(used, el.getBoundingClientRect().bottom);
    out.slack = Math.round((content.b - used) * 10) / 10;
    out.widthShort = Math.round(((content.r - content.l) - br.width) * 10) / 10;
    // a hidden header has no box: it is one row high plus its 2 px rule, less the 1 px the body tucks under it
    out.headH = out.head ? head.offsetHeight : out.rowH + 1;
    out.dead = [];
    if (out.widthShort > 0.5) out.dead.push(`rows box ${out.bodyW}px of ${out.contentW}px`);
  } else {
    out.dead = [];
    // nothing drawn while a row would have fitted is dead area too
    if (out.fitPossible && !out.wholeTexts.length) out.dead.push('grid stepped down to nothing');
  }
  return out;
}"""


def sweep_matrix():
    for w in range(60, 201, 10):
        for h in range(40, 141, 10):
            for title in (False, True):
                for border in (0, 8):
                    for pad in (0, 16):
                        for nrows in (4, 40):
                            for theme in ('light', 'dark'):
                                yield w, h, title, border, pad, nrows, theme


def sweep_objects(title, border, pad, theme):
    o = merge(TITLE) if title else {'titleSettings': {'showTitle': False}}
    if border:
        o['visualBorder'] = {'show': True, 'width': border}
    o['contentPadding'] = {'top': pad, 'right': pad, 'bottom': pad, 'left': pad}
    if theme == 'dark':
        o['codexTheme'] = {'mode': 'dark'}
    return o


def bar_rule(m):
    """A horizontal scrollbar only with the header, one whole row and the label column beside both scrollbars."""
    if not m.get('body') or (m.get('hbar') or 0) <= 0.5:
        return None
    if not m['head'] or m['wholeRows'] < 1 or not m['labelWhole']:
        return f"horizontal scrollbar with header {m['head']}, {m['wholeRows']} whole rows, label whole {m['labelWhole']}"
    return None


def dead_room(m):
    """Room left below the rows box (or spent on a horizontal scrollbar the column rule does not allow) that would
    hold a hidden row or the hidden header."""
    if not m.get('body'):
        return []
    hidden = []
    if m['rowsHidden']:
        hidden.append(('rows', m['rowH']))
    if not m['head']:
        hidden.append(('the header', m['headH']))
    if not hidden:
        return []
    room = m['slack'] + ((m.get('hbar') or 0) if m.get('barRule') else 0)
    what, least = min(hidden, key=lambda x: x[1])
    if room + 0.5 >= least:
        return [f"{room}px unused{' (with a disallowed scrollbar)' if m.get('barRule') else ''} while {what} hidden"]
    return []


SWEEP = {}


def run_sweep(browser, bundle):
    if SWEEP:
        return SWEEP['rows']
    # one page, a viewport larger than every card (the host is sized from the config, so no per-render resize)
    ctx, page, errors = new_page(browser, bundle, 400, 300)
    page.set_default_timeout(20000)
    rows = []
    t0 = time.time()
    matrix = list(sweep_matrix())
    widths = os.environ.get('ST_SWEEP_WIDTHS')
    if widths:  # a mutation run's narrower sweep; the verdict run never sets it
        matrix = [c for c in matrix if str(c[0]) in widths.split(',')]
    limit = int(os.environ.get('ST_SWEEP_LIMIT', '0')) or len(matrix)
    for k, (w, h, title, border, pad, nrows, theme) in enumerate(matrix[:limit]):
        if k and k % 500 == 0:
            print(f'  sweep {k}/{limit} {time.time() - t0:.0f}s', file=sys.stderr, flush=True)
        mount(page, FIX if nrows == 4 else FIX40, sweep_objects(title, border, pad, theme), w, h, theme, settle=False, resize=False)
        m = page.evaluate(SWEEP_MEASURE)
        m.update({'w': w, 'h': h, 'title': title, 'border': border, 'pad': pad, 'nrows': nrows, 'theme': theme})
        m['barRule'] = bar_rule(m)
        m['dead'] = (m.get('dead') or []) + dead_room(m)
        rows.append(m)
    ctx.close()
    SWEEP['rows'] = rows
    SWEEP['errors'] = list(errors)
    SWEEP['secs'] = time.time() - t0
    return rows


def label(m):
    return f"{m['w']}x{m['h']} title {int(m['title'])} border {m['border']} pad {m['pad']} rows {m['nrows']} {m['theme']}"


def sweep_counts(rows):
    dead = [m for m in rows if m.get('dead')]
    bars = [m for m in rows if (m.get('barShare') or 0) > 0.5]
    none = [m for m in rows if not m.get('wholeTexts')]
    none_fit = [m for m in none if m.get('fitPossible')]
    rule = [m for m in rows if m.get('barRule')]
    return dead, bars, none, none_fit, rule


@case('Z01', 'small-card sweep: no render with dead area')
def z01(b, bundle):
    rows = run_sweep(b, bundle)
    dead, bars, none, none_fit, rule = sweep_counts(rows)
    print(f"  sweep: {len(rows)} renders in {SWEEP['secs']:.0f}s, page errors {len(SWEEP['errors'])}; dead area {len(dead)}; "
          f"scrollbars over half the rows box {len(bars)}; no whole text {len(none)} (something would have fitted {len(none_fit)}, "
          f"nothing whole fits {len(none) - len(none_fit)}); horizontal scrollbar against the column rule {len(rule)}")
    for m in dead[:4]:
        print(f"    dead: {label(m)}: {m['dead']}")
    check(not SWEEP['errors'], f"page errors {SWEEP['errors'][:2]}")
    check(not dead, f'{len(dead)} renders with dead area, first {label(dead[0])}: {dead[0]["dead"]}' if dead else '')
    return f'{len(rows)} renders, 0 with dead area'


@case('Z02', 'small-card sweep: scrollbars never cover more than half the rows box; the horizontal-scrollbar rule holds')
def z02(b, bundle):
    rows = run_sweep(b, bundle)
    _, bars, _, _, rule = sweep_counts(rows)
    for m in bars[:3]:
        print(f"    bars: {label(m)}: share {m['barShare']} body {m.get('bodyW')}x{m.get('bodyH')} v{m.get('vbar')} h{m.get('hbar')}")
    for m in rule[:3]:
        print(f"    rule: {label(m)}: {m['barRule']}")
    check(not bars, f'{len(bars)} renders with scrollbars over half the rows box, first {label(bars[0])} share {bars[0]["barShare"]}' if bars else '')
    check(not rule, f'{len(rule)} renders against the column rule, first {label(rule[0])}: {rule[0]["barRule"]}' if rule else '')
    hb = sum(1 for m in rows if (m.get('hbar') or 0) > 0.5)
    shed = sum(1 for m in rows if m.get('colsShown') and m['colsShown'] < m['colsAll'])
    # columns are shed only until nothing scrolls sideways: a shed layout never keeps a horizontal scrollbar
    shed_bar = [m for m in rows if m.get('colsShown') and m['colsShown'] < m['colsAll'] and (m.get('hbar') or 0) > 0.5]
    check(not shed_bar, f'{len(shed_bar)} renders shed columns and still scroll sideways, first {label(shed_bar[0])}' if shed_bar else '')
    return f'0 bar-dominated, 0 against the column rule; {hb} renders keep a horizontal scrollbar, {shed} shed columns, 0 of them with a horizontal scrollbar'


@case('Z03', 'small-card sweep: a card ends with no whole text only when nothing whole fits (finding 3 included)')
def z03(b, bundle):
    rows = run_sweep(b, bundle)
    _, _, none, none_fit, _ = sweep_counts(rows)
    for m in none_fit[:4]:
        print(f"    no text: {label(m)}: content {m['contentW']}x{m['contentH']} min label {m['minLabelW']:.1f} row {m['rowH']}")
    check(not none_fit, f'{len(none_fit)} renders with no whole text where a label would have fitted, first {label(none_fit[0])}' if none_fit else '')
    f3 = [m for m in rows if m['w'] == 90 and m['h'] == 60 and m['border'] == 8]
    f3_text = sorted({t for m in f3 for t in m['wholeTexts']})
    return f"{len(none)} renders with no whole text, all where nothing whole fits; 90x60 border 8: {len(f3)} renders, texts {f3_text[:6]}"


# ─── Finding 6: header and body share one horizontal offset ────────────────────────────────────────────
ALIGN = r"""() => {
  const head = document.querySelector('.st-table-head'), body = document.querySelector('.st-table-body');
  if (!head || !body || !head.getClientRects().length) return { skipped: true };
  const ths = Array.from(head.querySelectorAll('th')), row = document.querySelector('tbody tr');
  const worst = { d: 0, col: null };
  ths.forEach((th, i) => { if (getComputedStyle(th).display === 'none') return;
    const d = Math.abs(th.getBoundingClientRect().left - row.cells[i].getBoundingClientRect().left);
    if (d > worst.d) { worst.d = Math.round(d * 10) / 10; worst.col = th.textContent.trim(); } });
  const a = document.activeElement;
  return { worst, headLeft: head.scrollLeft, bodyLeft: body.scrollLeft, focus: a ? (a.getAttribute('aria-label') || a.tagName + ' ' + (a.textContent || '').trim().slice(0, 8)) : null };
}"""
FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"


def align_walk(page, n_focusables):
    """Tab through every focusable (handles, then rows) and also focus() each directly; worst header-column gap."""
    bad, seen = [], 0
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    for _ in range(n_focusables):
        page.keyboard.press('Tab')
        page.evaluate(FRAMES)
        a = page.evaluate(ALIGN)
        if a.get('skipped'):
            continue
        seen += 1
        if a['worst']['d'] > 0.5 or abs(a['headLeft'] - a['bodyLeft']) > 0.5:
            bad.append(a)
    for sel in ('.col-resize-handle', 'tbody tr'):
        for i in range(page.locator(sel).count()):
            page.locator(sel).nth(i).focus()
            page.evaluate(FRAMES)
            a = page.evaluate(ALIGN)
            seen += 1
            if a['worst']['d'] > 0.5 or abs(a['headLeft'] - a['bodyLeft']) > 0.5:
                bad.append(a)
    return seen, bad


@case('A01', 'focus on every resize handle and every row keeps each header cell over its column (300x200, 552x233)')
def a01(b, bundle):
    out = []
    for w, h in ((300, 200), (552, 233)):
        p = Page(b, bundle, FIX, TITLE, w, h)
        n = p.page.locator('.col-resize-handle').count() + p.page.locator('tbody tr').count()
        seen, bad = align_walk(p.page, n)
        sideways = p.page.evaluate("() => { const b = document.querySelector('.st-table-body'); return b.scrollWidth > b.clientWidth; }")
        p.close()
        check(not bad, f'{w}x{h}: {len(bad)} of {seen} focus steps misaligned, first {bad[0]}' if bad else '')
        out.append(f'{w}x{h}: {seen} focus steps ({n} focusables, scrolls sideways {sideways}), worst gap 0')
    return '; '.join(out)


@case('A02', 'wheel, programmatic header scroll and programmatic body scroll keep one offset; a planted listener block is caught')
def a02(b, bundle):
    p = Page(b, bundle, FIX, TITLE, 300, 200)
    pg = p.page
    box = pg.locator('.st-table-body').bounding_box()
    pg.mouse.move(box['x'] + 20, box['y'] + 10)
    pg.mouse.wheel(80, 0)
    pg.evaluate(FRAMES)
    wheel = pg.evaluate(ALIGN)
    pg.evaluate("() => { document.querySelector('.st-table-head').scrollLeft = 40; }")
    pg.evaluate(FRAMES)
    from_head = pg.evaluate(ALIGN)
    pg.evaluate("() => { document.querySelector('.st-table-body').scrollLeft = 7; }")
    pg.evaluate(FRAMES)
    from_body = pg.evaluate(ALIGN)
    # planted control: block the visual's own header listener, then a focus on the far handle must misalign
    pg.evaluate("() => { const h = document.querySelector('.st-table-body'); h.scrollLeft = 0; }")
    pg.evaluate(FRAMES)
    pg.evaluate("() => document.querySelector('.st-table-head').addEventListener('scroll', e => e.stopImmediatePropagation(), true)")
    handles = pg.locator('.col-resize-handle')
    handles.nth(handles.count() - 1).focus()
    pg.evaluate(FRAMES)
    planted = pg.evaluate(ALIGN)
    p.close()
    for name, a in (('wheel', wheel), ('header scrollLeft=40', from_head), ('body scrollLeft=7', from_body)):
        check(a['worst']['d'] <= 0.5 and abs(a['headLeft'] - a['bodyLeft']) <= 0.5 and a['bodyLeft'] > 0, f'{name}: {a}')
    check(planted['worst']['d'] > 0.5, f'planted listener block not caught: {planted}')
    return (f"wheel {wheel['bodyLeft']}px, header->body {from_head['bodyLeft']}px, body->header {from_body['headLeft']}px all aligned; "
            f"planted block: gap {planted['worst']['d']}px at {planted['worst']['col']} (caught)")


# ─── Finding 7: ink on a row's own fx or explicit fill ────────────────────────────────────────────────
def rgb(s):
    s = s.strip()
    if s.startswith('#'):
        return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    nums = [float(x) for x in s[s.index('(') + 1:s.index(')')].split(',')]
    return (nums[0], nums[1], nums[2], nums[3] if len(nums) > 3 else 1.0)


def over(top, under):
    a = top[3]
    return tuple(top[i] * a + under[i] * (1 - a) for i in range(3)) + (1.0,)


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def contrast(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


INKS = r"""() => Array.from(document.querySelectorAll('tbody tr')).map(tr => {
  const card = getComputedStyle(document.querySelector('.sparkline-table-container')).backgroundColor;
  const pill = tr.cells[tr.cells.length - 1].querySelector('span');
  return { name: tr.cells[0].textContent.trim(), fill: getComputedStyle(tr).backgroundColor, card, page: getComputedStyle(document.body).backgroundColor,
    label: getComputedStyle(tr.cells[0]).color, value: getComputedStyle(tr.cells[2]).color,
    delta: pill ? getComputedStyle(pill).color : getComputedStyle(tr.cells[tr.cells.length - 1]).color,
    pillBg: pill ? getComputedStyle(pill).backgroundColor : null };
})"""

FILLS = {'Alpha': '#ff0000', 'Bravo': '#118dff', 'Charlie': '#ffd400', 'Delta': '#000000'}
MODES = {'Automatic': {}, 'Light': {'codexTheme': {'mode': 'light'}}, 'Dark': {'codexTheme': {'mode': 'dark'}},
         'Neon': {'codexTheme': {'mode': 'neon'}}}


def fx_rows(fills, text=None):
    per = {}
    for team, hexv in fills.items():
        for i in RAW[team]:
            props = {'rowColor': {'solid': {'color': hexv}}}
            if text and team in text:
                props['textColor'] = {'solid': {'color': text[team]}}
            per[str(i)] = {'tableSettings': props}
    return dict(FIX, categoryObjects={'team': per})


def measured_inks(b, bundle, fixture, objects, theme='light'):
    p = Page(b, bundle, fixture, objects, 552, 320, theme)
    got = p.page.evaluate(INKS)
    p.close()
    out = {}
    for r in got:
        page = rgb(r['page'])
        card = over(rgb(r['card']), page)
        fill = over(rgb(r['fill']), card)
        pill_under = over(rgb(r['pillBg']), fill) if r['pillBg'] else fill
        out[r['name']] = {'fill': r['fill'], 'label': (r['label'], contrast(rgb(r['label']), fill)),
                          'value': (r['value'], contrast(rgb(r['value']), fill)),
                          'delta': (r['delta'], contrast(rgb(r['delta']), pill_under)),
                          'pill': bool(r['pillBg']) and rgb(r['pillBg'])[3] > 0}
    return out


def ink_matrix(b, bundle, fills):
    worst, fails = None, []
    for mode, objs in MODES.items():
        for theme in ('light', 'dark'):
            inks = measured_inks(b, bundle, fx_rows(fills), objs, theme)
            for team in fills:
                for part in ('label', 'value', 'delta'):
                    colour, ratio = inks[team][part]
                    if worst is None or ratio < worst[0]:
                        worst = (round(ratio, 2), mode, theme, team, part, colour, inks[team]['fill'])
                    if ratio < 4.5:
                        fails.append((mode, theme, team, part, colour, inks[team]['fill'], round(ratio, 2)))
    return worst, fails


@case('C01', 'row fills red, blue, yellow, black by fx: label, value and Δ ink reach 4.5:1 on the row fill in every mode')
def c01(b, bundle):
    worst, fails = ink_matrix(b, bundle, FILLS)
    check(not fails, f'{len(fails)} inks under 4.5:1, first {fails[:3]}')
    return f'4 fills x 4 modes x light/dark page x 3 inks = 96 inks >= 4.5:1; lowest {worst}'


@case('C02', 'a white row fill by fx: every ink reaches 4.5:1 in every mode')
def c02(b, bundle):
    worst, fails = ink_matrix(b, bundle, {'Alpha': '#ffffff', 'Charlie': '#ffffff'})
    check(not fails, f'{len(fails)} inks under 4.5:1, first {fails[:3]}')
    return f'2 rows x 4 modes x light/dark page x 3 inks = 48 inks >= 4.5:1; lowest {worst}'


@case('C03', 'an fx text colour the author set is painted as set, even when it is low contrast on the row fill')
def c03(b, bundle):
    out = []
    for mode, objs in MODES.items():
        inks = measured_inks(b, bundle, fx_rows(FILLS, text={'Alpha': '#c92a2a', 'Bravo': '#1864ab'}), objs)
        check(inks['Alpha']['label'][0] == 'rgb(201, 42, 42)', f"{mode}: Alpha label {inks['Alpha']['label']}")
        check(inks['Bravo']['label'][0] == 'rgb(24, 100, 171)', f"{mode}: Bravo label {inks['Bravo']['label']}")
        out.append(f"{mode} Alpha {inks['Alpha']['label'][1]:.2f}:1 Bravo {inks['Bravo']['label'][1]:.2f}:1")
    return 'kept as set: ' + '; '.join(out)


@case('C04', 'rows without an fx or explicit fill keep their inks exactly (no fx anywhere = unchanged; fx on two rows leaves the other two)')
def c04(b, bundle):
    out = []
    for mode, objs in MODES.items():
        base = measured_inks(b, bundle, FIX, objs)
        mixed = measured_inks(b, bundle, fx_rows({'Alpha': '#ff0000', 'Bravo': '#118dff'}), objs)
        for team in ('Charlie', 'Delta'):
            for part in ('label', 'value', 'delta'):
                check(mixed[team][part][0] == base[team][part][0], f'{mode} {team} {part}: {mixed[team][part]} vs {base[team][part]}')
        out.append(mode)
    return f"Charlie and Delta inks identical with and without fx on Alpha and Bravo in {', '.join(out)}"


STATICS = ('#ffffff', '#605e5c', '#252423')


def hex_rgb(h):
    return 'rgb({}, {}, {})'.format(*(int(h[i:i + 2], 16) for i in (1, 3, 5)))


def author_ink_verdict(inks, static, keep, mode, tint, fails, kept, guarded, worst):
    """Fix round 3 (R3e, owner 2026-11-21): an ink the author SET is painted exactly as set in every mode outside
    high contrast (Keep report colours is removed; `keep` is the legacy saved value, which must change nothing).
    A DEFAULT ink reads >= 4.5:1 on its row: the Δ ink on a band pill, and the value ink with band tint on."""
    for team, v in inks.items():
        for part in ('label', 'value', 'delta'):
            colour, ratio = v[part]
            default_ink = (part == 'value' and tint) or (part == 'delta' and v.get('pill'))
            if default_ink:
                guarded[0] += 1
                if worst[0] is None or ratio < worst[0][0]:
                    worst[0] = (round(ratio, 2), static, keep, mode, f'tint {tint}', team, part, colour)
                if ratio < 4.5:
                    fails.append((static, keep, mode, f'tint {tint}', team, part, colour, round(ratio, 2), 'under 4.5:1'))
            else:
                kept[0] += 1
                if colour != hex_rgb(static):
                    fails.append((static, keep, mode, f'tint {tint}', team, part, colour, round(ratio, 2), f'not as set {static}'))


@case('C05', 'a pane Text / Measure Text colour (white, grey, near-black) on fx-filled rows is painted as set in Automatic, Light, Dark and Neon, with a legacy saved keepReportColours absent, false or true (fix round 3, R3e)')
def c05(b, bundle):
    fills = {'Alpha': '#e0405a', 'Bravo': '#2d8cf0', 'Charlie': '#ffd400', 'Delta': '#000000'}
    fails, kept, guarded, worst = [], [0], [0], [None]
    # band tint off as well, so the value cell shows the Measure Text Color rather than the band colour
    for static in STATICS:
        for keep in (None, False, True):
            for mode, tint in [(m, t) for m in ('auto', 'light', 'dark', 'neon') for t in (True, False)]:
                objs = {'codexTheme': {'mode': mode} if keep is None else {'mode': mode, 'keepReportColours': keep},
                        'tableSettings': {'textColor': {'solid': {'color': static}}, 'measureTextColor': {'solid': {'color': static}},
                                          'bandTintValue': tint}}
                inks = measured_inks(b, bundle, fx_rows(fills), objs)
                author_ink_verdict(inks, static, keep, mode, tint, fails, kept, guarded, worst)
    check(not fails, f'{len(fails)} of {kept[0] + guarded[0]} inks wrong, first {fails[:3]}')
    return f'{kept[0]} author inks painted as set (every mode, legacy Keep absent/false/true); {guarded[0]} default inks >= 4.5:1; lowest {worst[0]}'


@case('C06', 'explicit Row and Alternate Row colours (no fx) with a set white Text Color: default inks reach 4.5:1 on their row; the author ink is painted as set in every mode (fix round 3, R3e)')
def c06(b, bundle):
    fails, kept, guarded, worst = [], [0], [0], [None]
    for row, alt in (('#e0405a', '#2d8cf0'), ('#ffd400', '#000000')):
        for keep in (None, False, True):
            for mode in ('auto', 'light', 'dark', 'neon'):
                objs = {'codexTheme': {'mode': mode} if keep is None else {'mode': mode, 'keepReportColours': keep},
                        'tableSettings': {'rowColor': {'solid': {'color': row}}, 'alternateRowColor': {'solid': {'color': alt}},
                                          'textColor': {'solid': {'color': '#ffffff'}}}}
                inks = measured_inks(b, bundle, FIX, objs)
                # the Measure Text colour is not set here, so the value ink is a default ink (tint=True grades it so)
                author_ink_verdict(inks, '#ffffff', keep, mode, True, fails, kept, guarded, worst)
    check(not fails, f'{len(fails)} of {kept[0] + guarded[0]} inks wrong, first {fails[:3]}')
    return f'{kept[0]} author inks as set; {guarded[0]} guarded or default inks >= 4.5:1; lowest {worst[0]}'


# ─── Finding 4: Keep report colours (removed in fix round 3, R3e: an author colour is always painted as set) ──
KEEP = r"""() => { const th = document.querySelector('thead th'), tr = document.querySelector('tbody tr');
  return { header: getComputedStyle(th).color, label: getComputedStyle(tr.cells[0]).color, value: getComputedStyle(tr.cells[2]).color,
           headerBg: getComputedStyle(th).backgroundColor, rowBg: getComputedStyle(tr).backgroundColor,
           dom: ST.instances.host.root.innerHTML.length }; }"""


def keep_pair(b, bundle, mode, colours):
    res = {}
    for keep in (None, False, True):
        objs = {'codexTheme': {'mode': mode} if keep is None else {'mode': mode, 'keepReportColours': keep}, 'tableSettings': colours}
        p = Page(b, bundle, FIX, objs)
        res[keep] = p.page.evaluate(KEEP)
        p.close()
    return res


@case('R01', 'a low-contrast text and header colour the author set is painted as set in Dark and Light; a legacy saved keepReportColours (false or true) changes nothing (fix round 3, R3e)')
def r01(b, bundle):
    out = []
    for mode, text in (('dark', '#333333'), ('light', '#f1f3f5')):
        # Dark: a dark grey chosen for a light report; Light: a near-white chosen for a dark report
        colours = {'textColor': {'solid': {'color': '#3b3b3b' if mode == 'dark' else '#eeeeee'}},
                   'headerTextColor': {'solid': {'color': '#3a3a3a' if mode == 'dark' else '#efefef'}}}
        res = keep_pair(b, bundle, mode, colours)
        want_label = 'rgb(59, 59, 59)' if mode == 'dark' else 'rgb(238, 238, 238)'
        want_head = 'rgb(58, 58, 58)' if mode == 'dark' else 'rgb(239, 239, 239)'
        check(res[None]['label'] == want_label and res[None]['header'] == want_head, f'{mode} absent: {res[None]}')
        check(res[False] == res[None] and res[True] == res[None], f'{mode} legacy saved Keep changed the render: {res}')
        out.append(f"{mode}: label {res[None]['label']} header {res[None]['header']} (absent = saved false = saved true)")
    return '; '.join(out)


@case('R02', 'a legacy saved keepReportColours with default colours changes nothing (Dark and Light)')
def r02(b, bundle):
    out = []
    for mode in ('dark', 'light'):
        res = keep_pair(b, bundle, mode, {})
        check(res[False] == res[None] and res[True] == res[None], f'{mode}: {res}')
        out.append(f"{mode} identical ({res[True]['label']})")
    return '; '.join(out)


# ─── desk9: the Trend header floor (coordinator ruling 2026-11-24) ─────────────────────────────────────────
# The sideways bar stays (ruled 2026-11-20: every column reachable); the Trend column never narrows below its header
# word plus the ellipsis, measured from the header's own rendered font: the header reads "Trend" or "Trend…", never
# "T…". What the header shows is read off the page: the whole text when it is not cut, else the longest prefix whose
# text plus "…" fits the th's content box (Chrome's text-overflow: ellipsis).
TREND_HEAD_JS = r"""() => {
  const th = document.querySelector('.st-table-head th.sparkline-cell');
  if (!th || !th.getClientRects().length || getComputedStyle(th).display === 'none') return { shown: false };
  const s = getComputedStyle(th), px = v => parseFloat(v) || 0;
  const ctx = document.createElement('canvas').getContext('2d');
  ctx.font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  const raw = (th.textContent || '').trim(), text = s.textTransform === 'uppercase' ? raw.toUpperCase() : raw;
  const inner = th.clientWidth - px(s.paddingLeft) - px(s.paddingRight);
  const word = text.split(/\s+/)[0];
  let visible = text;
  if (th.scrollWidth > th.clientWidth + 0.5) {
    let n = 0; while (n < text.length && ctx.measureText(text.slice(0, n + 1) + '…').width <= inner + 0.5) n++;
    visible = text.slice(0, n) + '…';
  }
  return { shown: true, text, word, visible, inner: Math.round(inner * 10) / 10, overflow: s.textOverflow };
}"""


@case('H01', 'the Trend header is never a single letter plus the ellipsis: owner shape, Table, 400x250 and 320x200, light and dark, title on and off: the header shows its word whole ("Trend" or "Trend…")')
def h01(b, bundle):
    seen = []
    for w, h in ((400, 250), (320, 200)):
        for theme in ('light', 'dark'):
            for title in (True, False):
                p = Page(b, bundle, FIX, TITLE if title else {}, w, h, theme)
                try:
                    g = p.page.evaluate(TREND_HEAD_JS)
                finally:
                    p.close()
                what = f'{w}x{h} {theme} title={int(title)}'
                check(g['shown'], f'{what}: the Trend column shows ({g})')
                check(g['visible'] == g['text'] or g['visible'].startswith(g['word']),
                      f'{what}: header shows {g["visible"]!r}, want {g["word"]!r} whole ({g})')
                seen.append(f'{w}x{h} {theme} t{int(title)} {g["visible"]!r}')
    return '; '.join(seen)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    ap.add_argument('--only', default='')
    ap.add_argument('--native', action='store_true', help="Chrome's own scrollbar thickness (diagnostic, never the verdict)")
    ap.add_argument('--json', default=None, help='write the sweep rows here')
    args = ap.parse_args()
    Env.native = args.native
    only = set(x for x in args.only.split(',') if x)
    passed, failed = 0, []
    with sync_playwright() as runner:
        b = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'],
                                   ignore_default_args=['--hide-scrollbars'])
        try:
            ctx, page, _ = new_page(b, Path(args.bundle), 200, 100)
            page.set_content('<!doctype html><div id=d style="width:100px;height:50px;overflow:scroll"></div>')
            native = page.evaluate("() => { const d = document.getElementById('d'); return d.offsetWidth - d.clientWidth; }")
            if not Env.native:
                page.add_style_tag(content=SB17)
            drawn = page.evaluate("() => { const d = document.getElementById('d'); return d.offsetWidth - d.clientWidth; }")
            ctx.close()
            print(f"scrollbar thickness: Chrome draws {native}px natively; this run reserves {drawn}px"
                  + (' (Windows classic, 17 px)' if not Env.native else ' (native, diagnostic)'))
            if drawn <= 0 or (not Env.native and drawn != 17):
                print('HARNESS ERROR: the scrollbar thickness is not what this run needs')
                sys.exit(3)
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
    if args.json and SWEEP:
        Path(args.json).write_text(json.dumps(SWEEP['rows']))
    total = passed + len(failed)
    print(f'DESKTOP3 {passed}/{total} passed' + (f'; failed {failed}' if failed else ''))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
