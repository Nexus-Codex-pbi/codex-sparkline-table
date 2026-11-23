#!/usr/bin/env python3
"""Real-scrollbar gate (Desktop fix round 1, 2026-11-19; permanent).

The owner's rule: the Cycle plot never shows a scrollbar. Headless Chrome hides scrollbars by default
(--hide-scrollbars), which is how a 4 px strut and a scrolling panel grid reached Desktop unseen; this gate
launches Chrome WITHOUT that flag, so a scrollbar takes real width, and asserts on every render:

  * scrollWidth <= clientWidth and scrollHeight <= clientHeight on the visual's element (#host) and every
    ancestor up to <html>;
  * no element inside the visual shows a scrollbar (offsetWidth/Height - clientWidth/Height - borders > 0).

Matrix: 24 sizes 120x80 .. 1280x720 x quirks and standards page x Content padding 0/16/32 x title on/off x the
three Cycle styles (the owner's 90-day Weekday table, and the 30-panel fixture), plus Table mode ('many', a long
list, and 'single', a short one).

Table mode (Desktop fix round 2, owner rule 2026-11-19: the root and its ancestors never scroll; the title and
the header stay put; only the table body scrolls) is ASSERTED by these rules. Every element that scrolls (overflow
auto/scroll with content past its box, or a visible scrollbar) is NAMED, from <html> down:
  T0 the scroller is named: the only element allowed to scroll is the table body (.st-table-body); any other
     scroller (the root .sparkline-table-container, .st-content-viewport, #host or an ancestor) is a ROOT SCROLLER;
  T1 no overflow on #host or any ancestor;
  T2 the only scrollbars are on .st-table-body;
  T6 the body shows a horizontal scrollbar exactly when the table's columns are wider than it;
  T3 when the body scrolls, nothing (no strut) lies past the last row;
  T4 scrolled to the end, it ends on a whole row;
  T5 the body (and so its scrollbars) paints inside the card's padding and border box;
  T7 a shown title is one line, and any cut is an ellipsis;
  T8 (desk5 ruling, owner rule U1) at rest a body that scrolls shows the scroll cue: the last row in view is partly
     cut at the body's visible bottom (a cut under 1.5 px counts, i.e. no strip of 2 px or more under the last row) and the body reaches the card's inner bottom (no blank strip, < 2 px); no other
     row is cut. A body that does not scroll cuts no row.
  T9 the header stays put: a vertical body scroll does not move it, and it tracks a horizontal one.
  T10 (fix round 3, R3d) a body that scrolls draws its scrollbar: no scrollbar-width: none on a body with rows past
     its box (the layout budgets the bar's thickness instead; a lone label that cannot read beside it is not drawn).

  python3 tests/scrollbar_gate.py [--bundle PATH] [--plant] [--quick]

--plant proves the gate: it plants a scrolling box inside a Cycle render and a 4 px inline-svg strut under the
visual, and requires the gate to flag both. Exit 0 only when every asserted render is clean (and, with --plant,
both plants are caught).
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
import cycle_tests as ct  # noqa: E402
from cycle_fixtures import fixtures as cycle_fixtures  # noqa: E402

# Desktop fix round 2: the owner's report sizes, Table only (with and without the visual's 8 px border)
TABLE_EXTRA = [(90, 60), (110, 420), (552, 233)]
SIZES = [(120, 80), (150, 100), (200, 150), (240, 160), (280, 180), (300, 200), (320, 240), (360, 300), (400, 300),
         (480, 270), (520, 360), (560, 233), (600, 400), (640, 360), (720, 480), (800, 450), (800, 600), (900, 520),
         (960, 540), (1024, 576), (1024, 768), (1120, 630), (1200, 675), (1280, 720)]
STYLES = ('weekdayPanels', 'shareOfMonthBars', 'tableRows')
PADS = (0, 16, 32)

SB17_RULE = '::-webkit-scrollbar{width:17px;height:17px}'
# the lone-label Table body that scrolls by wheel / keys / touch but draws no bar (scrollbar-width: none): T10
HIDDEN_BAR = """() => { const b = document.querySelector('.st-table-body'); return !!b && getComputedStyle(b).scrollbarWidth === 'none' && b.scrollHeight > b.clientHeight + 0.5; }"""
MEASURE = """() => { const out = { ancestors: [], bars: [] };
  let e = document.getElementById('host');
  while (e) { const sw = e.scrollWidth, sh = e.scrollHeight, cw = e.clientWidth, ch = e.clientHeight;
    if (sw > cw || sh > ch) out.ancestors.push(`${e.id ? '#' + e.id : e.tagName.toLowerCase()} ${sw}x${sh}>${cw}x${ch}`); e = e.parentElement; }
  for (const x of document.getElementById('host').querySelectorAll('*')) {
    if (!(x instanceof HTMLElement)) continue; const cs = getComputedStyle(x);
    const bx = parseFloat(cs.borderLeftWidth) + parseFloat(cs.borderRightWidth), by = parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth);
    const vbar = x.offsetWidth - x.clientWidth - bx, hbar = x.offsetHeight - x.clientHeight - by;
    if ((vbar > 0.5 && x.clientWidth > 0) || (hbar > 0.5 && x.clientHeight > 0)) out.bars.push(`${(x.className || x.tagName).toString().split(' ')[0]} v${Math.round(vbar)} h${Math.round(hbar)} ${x.scrollHeight}>${x.clientHeight}`); }
  const strut = document.getElementById('host').scrollHeight - document.getElementById('host').clientHeight;
  out.strut = strut;
  // every scroller, named, from <html> down to the deepest element of the visual
  const nameOf = el => el === document.documentElement ? 'html' : el === document.body ? 'body' : el.id ? '#' + el.id
      : '.' + ((el.className && el.className.baseVal === undefined ? el.className : el.getAttribute('class')) || el.tagName).toString().trim().split(/\s+/)[0];
  const host = document.getElementById('host');
  const chain = []; for (let a = host.parentElement; a; a = a.parentElement) chain.push(a);
  out.scrollers = [];
  for (const el of [...chain.reverse(), host, ...host.querySelectorAll('*')]) {
    if (!(el instanceof HTMLElement)) continue;
    const cs = getComputedStyle(el);
    // an inline box has no client box (clientWidth 0) and cannot scroll: offsetWidth - clientWidth is its width,
    // not a scrollbar (fix round 1: the shortened message's aria-hidden span read as a 'scroller')
    if (cs.display === 'inline') continue;
    const bx = parseFloat(cs.borderLeftWidth) + parseFloat(cs.borderRightWidth), by = parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth);
    const isRoot = el === document.documentElement;
    const vbar = isRoot ? window.innerWidth - el.clientWidth : el.offsetWidth - el.clientWidth - bx;
    const hbar = isRoot ? window.innerHeight - el.clientHeight : el.offsetHeight - el.clientHeight - by;
    const scrollY = /(auto|scroll)/.test(cs.overflowY) || isRoot, scrollX = /(auto|scroll)/.test(cs.overflowX) || isRoot;
    const moves = (scrollY && el.scrollHeight > el.clientHeight + 0.5) || (scrollX && el.scrollWidth > el.clientWidth + 0.5);
    if (moves || vbar > 0.5 || hbar > 0.5) out.scrollers.push(nameOf(el));
  }
  const grid = document.querySelector('.st-grid');
  const sc = document.querySelector('.st-table-body') || document.querySelector('.sparkline-table-container > .st-content-viewport') || document.querySelector('.sparkline-table-container');
  if (sc && !document.querySelector('.st-cycle-root') && sc.querySelector('tbody tr') && sc.getClientRects().length) {
    const rows = sc.querySelectorAll('tbody tr'); const last = rows[rows.length - 1];
    const top = () => sc.getBoundingClientRect().top + sc.clientTop;
    const lastB = last.getBoundingClientRect().bottom - top() + sc.scrollTop;
    // T8 at rest: a row partly inside the body's visible box
    let cut = 0, cutBottom = 0;
    for (const tr of rows) { const r = tr.getBoundingClientRect(); const vt = Math.max(r.top, top()), vb = Math.min(r.bottom, top() + sc.clientHeight);
      // 1.5 px: the body table's -1 px margin tucks the first row's top border under the header's own bottom border
      if (vb - vt > 1.5 && vb - vt < r.height - 1.5) { cut++; if (r.bottom > top() + sc.clientHeight + 0.5) cutBottom++; } }
    // the strip under the last row that starts inside the visible box (0 when a row runs past the bottom edge)
    let strip = null;
    for (const tr of rows) { const r = tr.getBoundingClientRect(); const edge = top() + sc.clientHeight;
      if (r.top < edge) strip = Math.round((edge - Math.min(r.bottom, edge)) * 10) / 10; }
    const cueBox = sc.closest('.st-grid') ? sc.closest('.st-grid').parentElement : null;
    let cueGap = null;
    if (cueBox && sc.classList.contains('st-table-body')) { const bs = getComputedStyle(cueBox), br = cueBox.getBoundingClientRect();
      cueGap = Math.round((br.bottom - (parseFloat(bs.borderBottomWidth) || 0) - (parseFloat(bs.paddingBottom) || 0) - sc.getBoundingClientRect().bottom) * 10) / 10; }
    // T9 the header stays put on a vertical scroll and tracks a horizontal one
    const th = document.querySelector('thead th'); const thTop0 = th ? th.getBoundingClientRect().top : 0;
    const headBox = document.querySelector('.st-table-head');
    sc.scrollTop = sc.scrollHeight;
    const endGap = (top() + sc.clientHeight) - last.getBoundingClientRect().bottom;
    const headMoved = th && getComputedStyle(th).display !== 'none' && (!headBox || getComputedStyle(headBox).display !== 'none')
        ? Math.abs(th.getBoundingClientRect().top - thTop0) : 0;
    sc.scrollLeft = sc.scrollWidth;
    sc.dispatchEvent(new Event('scroll'));  // the browser fires scroll asynchronously; the listener is what is under test
    // a header stepped down (display none) has no scroll position to track
    const headShown = !!headBox && headBox.getClientRects().length > 0;
    const headLag = headShown ? Math.abs(headBox.scrollLeft - sc.scrollLeft) : 0;
    sc.scrollTop = 0; sc.scrollLeft = 0;
    if (headBox) headBox.scrollLeft = 0;
    // T5: inside the card's padding and border (the container's content box), not only inside #host
    const card = document.querySelector('.sparkline-table-container');
    const ccs = getComputedStyle(card), cr = card.getBoundingClientRect(), r = sc.getBoundingClientRect();
    const box = { l: cr.left + parseFloat(ccs.borderLeftWidth) + parseFloat(ccs.paddingLeft), t: cr.top + parseFloat(ccs.borderTopWidth),
                  r: cr.right - parseFloat(ccs.borderRightWidth) - parseFloat(ccs.paddingRight), b: cr.bottom - parseFloat(ccs.borderBottomWidth) };
    const cls = nameOf(sc);
    // T7 the title
    const title = document.querySelector('.sparkline-table-title');
    let titleProblem = null;
    if (title && getComputedStyle(title).display !== 'none') {
      const tcs = getComputedStyle(title), lh = parseFloat(tcs.fontSize) * 1.6;
      const textH = title.clientHeight - parseFloat(tcs.paddingTop) - parseFloat(tcs.paddingBottom);
      if (textH > lh) titleProblem = `wraps to ${Math.round(textH)}px`;
      else if (title.scrollWidth > title.clientWidth + 0.5 && tcs.textOverflow !== 'ellipsis') titleProblem = 'cut without an ellipsis';
      else if (title.getBoundingClientRect().bottom > cr.bottom + 0.5) titleProblem = 'below the card';
    }
    out.table = { scroller: cls, split: !!grid, sh: sc.scrollHeight, ch: sc.clientHeight, lastB: Math.round(lastB * 10) / 10, endGap: Math.round(endGap * 10) / 10,
      inside: r.left >= box.l - 0.5 && r.top >= box.t - 0.5 && r.right <= box.r + 0.5 && r.bottom <= box.b + 0.5,
      sw: sc.scrollWidth, cw: sc.clientWidth, cut, cutBottom, cueGap, strip, headShown, headMoved: Math.round(headMoved * 10) / 10, headLag, titleProblem,
      hbar: Math.round(sc.offsetHeight - sc.clientHeight - parseFloat(getComputedStyle(sc).borderTopWidth) - parseFloat(getComputedStyle(sc).borderBottomWidth)),
      tableW: Math.round((sc.querySelector('table') || last).getBoundingClientRect().width * 10) / 10,
      otherBars: out.bars.filter(b => !b.startsWith('st-table-body ')) };
  } else if (!document.querySelector('.st-cycle-root')) {
    out.table = { stepped: true, otherBars: out.bars, titleProblem: null };
  }
  return out; }"""


def objects(kind, style, pad, title, border=0):
    o = {} if kind == 'table' else ct.obj(style)
    if border:
        o['visualBorder'] = {'show': True, 'width': border}
    if pad:
        o['contentPadding'] = {'top': pad, 'right': pad, 'bottom': pad, 'left': pad}
    o['titleSettings'] = {'showTitle': True, 'titleText': 'Codex Sparkline Table'} if title else {'showTitle': False}
    return o


def root_scrollers(m):
    return [x for x in m.get('scrollers', []) if x != '.st-table-body']


def table_problems(m):
    t = m.get('table')
    if not t:
        return ['T0 no Table rows measured']
    p = []
    if root_scrollers(m):
        p.append(f"T0 root scroller {root_scrollers(m)[:2]}")
    if t.get('stepped'):
        # stepped down to nothing (no row fits): nothing may scroll and nothing may show a bar
        if m['ancestors']:
            p.append(f"T1 ancestor overflow {m['ancestors'][:1]}")
        if t['otherBars']:
            p.append(f"T2 scrollbar {t['otherBars'][:1]}")
        return p
    if m['ancestors']:
        p.append(f"T1 ancestor overflow {m['ancestors'][:1]}")
    if t['otherBars']:
        p.append(f"T2 scrollbar {t['otherBars'][:1]}")
    wide = t['tableW'] > t['cw'] + 0.5
    if t['hbar'] > 0 and not wide:
        p.append(f"T6 horizontal scrollbar with nothing to scroll (table {t['tableW']} <= {t['cw']})")
    if wide and t['hbar'] <= 0:
        p.append(f"T6 columns wider than the card ({t['tableW']} > {t['cw']}) but no horizontal scrollbar")
    if t['sh'] > t['ch'] and t['sh'] > t['lastB'] + 1:
        p.append(f"T3 strut {t['sh'] - t['lastB']:.1f}px past the last row")
    if t['sh'] > t['ch'] and not (-0.5 <= t['endGap'] <= 1):
        p.append(f"T4 scrolled end gap {t['endGap']}px")
    if not t['inside']:
        p.append('T5 scroller outside the card padding and border')
    if t['titleProblem']:
        p.append(f"T7 title {t['titleProblem']}")
    if t['sh'] > t['ch'] + 0.5:
        # the cue: a row runs past the visible bottom (a cut under 1.5 px reads as whole, so a strip < 2 px passes)
        if t['cutBottom'] > 1 or (t['cutBottom'] == 0 and (t['strip'] is None or t['strip'] >= 2)):
            p.append(f"T8 body scrolls but {t['cutBottom']} row(s) cut at its visible bottom, strip {t['strip']}px (the scroll cue wants the last row in view partly cut)")
        if t['cut'] > t['cutBottom']:
            p.append(f"T8 {t['cut'] - t['cutBottom']} row(s) cut away from the body's visible bottom at rest")
        if t['cueGap'] is not None and not (-0.5 <= t['cueGap'] < 2):
            p.append(f"T8 blank strip of {t['cueGap']}px between the body and the card's inner bottom")
    elif t['cut']:
        p.append(f"T8 {t['cut']} row(s) cut in a body that does not scroll")
    if t['headMoved'] > 0.5:
        p.append(f"T9 header moved {t['headMoved']}px on a vertical scroll")
    if t['headLag'] > 0.5:
        p.append(f"T9 header lags the horizontal scroll by {t['headLag']}px")
    return p


def matrix(quick):
    sizes = SIZES[::4] if quick else SIZES
    owner = ct.owner_fixture()
    many_panels = cycle_fixtures()['many-panels']
    legacy = render.load_fixtures()
    for doc in ('quirks', 'standards'):
        for vp in sizes:
            for pad in PADS:
                for title in (True, False):
                    for style in STYLES:
                        yield doc, vp, pad, title, 'cycle', style, 'owner', owner, 0
                    for tname in ('many', 'single'):
                        yield doc, vp, pad, title, 'table', '-', tname, legacy[tname], 0
            # the 30-panel fixture: every style at padding 0, title on
            for style in STYLES:
                yield doc, vp, 0, True, 'cycle', style, 'many-panels', many_panels, 0
        # Desktop fix round 2: the owner's report sizes, Table only, title on, padding 0 and 32, border 0 and 8
        for vp in TABLE_EXTRA + ([(120, 80), (300, 200)] if quick else []):
            for pad in (0, 32):
                for border in (0, 8):
                    for tname in ('many', 'single'):
                        yield doc, vp, pad, True, 'table', '-', tname, legacy[tname], border


def mount(browser, bundle, doc, vp, fixture, objs, tz='Australia/Adelaide'):
    os.environ['ST_DOCTYPE'] = '1' if doc == 'standards' else '0'
    config = render.config_for(fixture, 'light', vp, objs)
    ctx, page, errors = render.make_page(browser, vp[0], vp[1], bundle, tz)
    page.evaluate('c => ST.mountVisual(c)', config)
    page.evaluate('ST.settle()')
    return ctx, page, errors


def plant(browser, bundle):
    """The gate must catch (a) a scrolling box inside the visual and (b) a 4 px strut that scrolls #host."""
    owner = ct.owner_fixture()
    caught = {}
    ctx, page, _ = mount(browser, bundle, 'standards', (400, 300), owner, objects('cycle', 'weekdayPanels', 0, True))
    clean = page.evaluate(MEASURE)
    page.evaluate("() => { const p = document.querySelector('.st-cycle-plot'); p.style.overflowY = 'auto'; const x = document.createElement('div'); x.style.height = '2000px'; p.appendChild(x); }")
    a = page.evaluate(MEASURE)
    caught['scrolling plot'] = (not clean['ancestors'] and not clean['bars'], bool(a['bars']), a['bars'][:2])
    ctx.close()
    ctx, page, _ = mount(browser, bundle, 'standards', (400, 300), owner, objects('cycle', 'weekdayPanels', 0, True))
    page.evaluate("""() => { const h = document.getElementById('host'); h.style.overflow = 'auto'; const c = h.firstElementChild;
      c.style.height = h.clientHeight + 'px'; c.style.position = 'relative';
      const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('height', '1'); s.setAttribute('width', '1'); s.style.display = 'inline'; h.appendChild(s); }""")
    b = page.evaluate(MEASURE)
    caught['inline svg strut'] = (True, bool(b['ancestors']) or bool(b['bars']), (b['ancestors'] + b['bars'])[:2])
    ctx.close()
    # (c) Table mode: a 4 px strut after the last row inside the scroller (T3)
    ctx, page, _ = mount(browser, bundle, 'standards', (1024, 576), render.load_fixtures()['many'], objects('table', '-', 0, True))
    c0 = table_problems(page.evaluate(MEASURE))
    page.evaluate("() => { const sc = document.querySelector('.st-table-body'); const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('height', '4'); s.setAttribute('width', '1'); s.style.display = 'block'; sc.appendChild(s); }")
    c1 = table_problems(page.evaluate(MEASURE))
    caught['table strut'] = (not c0, any(p.startswith('T3') for p in c1), c1[:2])
    ctx.close()
    # (d) Table mode: a horizontal scrollbar on the scroller while the columns fit (T6)
    ctx, page, _ = mount(browser, bundle, 'standards', (1024, 576), render.load_fixtures()['many'], objects('table', '-', 0, True))
    d0 = table_problems(page.evaluate(MEASURE))
    page.evaluate("() => { const sc = document.querySelector('.st-table-body'); const x = document.createElement('div'); x.style.width = '3000px'; x.style.height = '1px'; sc.appendChild(x); }")
    d1 = table_problems(page.evaluate(MEASURE))
    caught['table horizontal bar'] = (not d0, any(p.startswith('T6') for p in d1), d1[:2])
    ctx.close()
    # (e) Desktop fix round 2 control: the ROOT made the scroller again (62d67bc's overflow:auto on the container,
    # with the body box no longer clipping), which the T0 rule must name
    ctx, page, _ = mount(browser, bundle, 'standards', (300, 200), render.load_fixtures()['many'], objects('table', '-', 0, True))
    e0 = table_problems(page.evaluate(MEASURE))
    page.evaluate("() => { const c = document.querySelector('.sparkline-table-container'); c.style.overflow = 'auto'; c.style.display = 'block'; const g = document.querySelector('.st-grid'); g.style.display = 'block'; const b = document.querySelector('.st-table-body'); b.style.overflow = 'visible'; b.style.height = 'auto'; }")
    e1 = table_problems(page.evaluate(MEASURE))
    caught['root overflow'] = (not e0, any(p.startswith('T0 root scroller') for p in e1), e1[:2])
    ctx.close()
    # (f) fix round 3 (R3d): the body that scrolls hides its bar (the pre-round-3 lone-label path); T10 must name it
    ctx, page, _ = mount(browser, bundle, 'standards', (300, 200), render.load_fixtures()['many'], objects('table', '-', 0, True))
    f0 = page.evaluate(HIDDEN_BAR)
    page.evaluate("() => { document.querySelector('.st-table-body').style.setProperty('scrollbar-width', 'none'); }")
    f1 = page.evaluate(HIDDEN_BAR)
    caught['hidden bar'] = (not f0, bool(f1), 'T10 the body scrolls but draws no scrollbar' if f1 else 'not seen')
    ctx.close()
    return caught


# Fix round 1 (review Medium 5): every non-chart state, both modes, 90 x 48 up to 1280 x 720. The root and its
# ancestors carry no scroll range and no gutter, nothing inside scrolls, and the message is whole (a shortened
# message carries the full text as its tooltip and accessible name).
STATE_SIZES = [(90, 48), (110, 60), (120, 80), (150, 100), (210, 136), (110, 420), (300, 200), (552, 320), (1280, 720)]
STATE_MEASURE = """() => { const out = [];
  for (const m of document.querySelectorAll('#host .empty-state, #host .st-body-message')) {
    if (m.scrollHeight > m.clientHeight + 0.5 || m.scrollWidth > m.clientWidth + 0.5) out.push(`message cut ${m.scrollWidth}x${m.scrollHeight}>${m.clientWidth}x${m.clientHeight}`);
    // whole inside the card: a message pushed past the root, which clips it, is cut as well
    const host = document.querySelector('#host').getBoundingClientRect(), r = m.getBoundingClientRect();
    if (r.width > 0 && (r.top < host.top - 0.5 || r.bottom > host.bottom + 0.5 || r.left < host.left - 0.5 || r.right > host.right + 0.5))
      out.push(`message past the card ${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)} vs ${Math.round(host.right)}x${Math.round(host.bottom)}`);
    const shown = m.textContent.trim(), name = m.getAttribute('aria-label');
    if (name !== null && (m.getAttribute('title') !== name || !m.firstElementChild || m.firstElementChild.getAttribute('aria-hidden') !== 'true')) out.push('shortened without tooltip / single accessible name');
    if (name !== null && shown && name.indexOf(shown) !== 0 && shown !== 'Add fields' && shown !== 'Not drawn' && shown !== 'No data') out.push(`ladder word not a whole shorter message: ${shown}`);
  }
  if (!document.querySelector('#host .empty-state, #host .st-body-message')) out.push('no message drawn');
  return out; }"""


def state_fixtures():
    legacy = render.load_fixtures()
    many = legacy['many']
    out = {'landing': legacy['no-data-view'], 'no rows': legacy['empty-rows']}
    roles = {'row': 'rowCategory', 'bucket': 'sparklineCategory', 'value': None}
    def keep(*names):
        cols = [c for c in many['columns'] if any((r in c['roles']) if r else ('measures' in c['roles'] or 'sparklineValue' in c['roles'])
                                                   for r in (roles[n] for n in names))]
        keys = {c['key'] for c in cols}
        return {'columns': cols, 'rows': [{k: v for k, v in r.items() if k in keys} for r in many['rows']]}
    for combo in (('row',), ('bucket',), ('value',), ('row', 'bucket'), ('row', 'value'), ('bucket', 'value')):
        out['only ' + '+'.join(combo)] = keep(*combo)
    return out


def states(browser, bundle, quick=False):
    """Returns (renders, failures)."""
    fx = state_fixtures()
    cyc = cycle_fixtures()
    jobs = []
    for doc in ('quirks', 'standards'):
        for vp in (STATE_SIZES[::3] if quick else STATE_SIZES):
            for name, f in fx.items():
                jobs.append((doc, vp, 'table', name, f, {}))
                jobs.append((doc, vp, 'cycle', name, f, ct.obj('weekdayPanels')))
            jobs.append((doc, vp, 'cycle', 'share: negative series', cyc['mixed-sign'], ct.obj('shareOfMonthBars')))
            jobs.append((doc, vp, 'cycle', 'share: percentage measure', cyc['percent'], ct.obj('shareOfMonthBars')))
    fails = []
    for doc, vp, mode, name, f, objs in jobs:
        ctx, page, errors = mount(browser, bundle, doc, vp, f, objs)
        m = page.evaluate(MEASURE)
        st = page.evaluate(STATE_MEASURE)
        ctx.close()
        probs = ([f'root/ancestor {a}' for a in m['ancestors']] + [f'scroller {x}' for x in m.get('scrollers', [])]
                 + [f'bar {b}' for b in m['bars']] + st + ([f'errors {errors[:1]}'] if errors else []))
        if probs:
            fails.append((doc, vp, mode, name, probs))
    return len(jobs), fails


def plant_states(browser, bundle):
    """A message pushed past its box (padding 400 px) must be caught."""
    ctx, page, _ = mount(browser, bundle, 'standards', (300, 200), render.load_fixtures()['no-data-view'], {})
    clean = page.evaluate(MEASURE)['ancestors'] + page.evaluate(STATE_MEASURE)
    page.evaluate("() => { const e = document.querySelector('.empty-state'); e.style.paddingTop = '400px'; }")
    hit = page.evaluate(MEASURE)['ancestors'] + page.evaluate(STATE_MEASURE)
    ctx.close()
    return (not clean, bool(hit), hit[:2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default=str(render.OUT_ROOT / 'bundle' / 'visual.js'))
    ap.add_argument('--plant', action='store_true')
    ap.add_argument('--quick', action='store_true')
    ap.add_argument('--json', default=None)
    ap.add_argument('--sb17', action='store_true', help='fix round 2 item C: the harness injects ::-webkit-scrollbar{width:17px;height:17px} into every page (Desktop classic bars); the visual is unchanged')
    ap.add_argument('--states-only', action='store_true', help='only the non-chart states (a diagnostic run, never the gate verdict)')
    ap.add_argument('--table-only', action='store_true', help='skip the Cycle renders (a diagnostic run, never the gate verdict)')
    args = ap.parse_args()
    bundle = Path(args.bundle)
    if args.sb17:
        plain = render.make_page

        def make_page_17(*a, **k):
            ctx, page, errors = plain(*a, **k)
            page.add_style_tag(content=SB17_RULE)
            return ctx, page, errors
        render.make_page = make_page_17
    t0 = time.time()
    rows, failures, table = [], [], []
    with sync_playwright() as runner:
        # NO --hide-scrollbars: Playwright adds it by default; scrollbars must take real width here
        browser = runner.chromium.launch(executable_path=render.CHROME, headless=True, args=['--no-sandbox'],
                                         ignore_default_args=['--hide-scrollbars'])
        probe_ctx = browser.new_context(viewport={'width': 200, 'height': 100})
        pp = probe_ctx.new_page()
        pp.set_content('<!doctype html><div id=d style="width:100px;height:50px;overflow:scroll"></div>' + (f'<style>{SB17_RULE}</style>' if args.sb17 else ''))
        bar = pp.evaluate("() => { const d = document.getElementById('d'); return d.offsetWidth - d.clientWidth; }")
        probe_ctx.close()
        print(f'scrollbar width in this Chrome: {bar}px (0 would mean scrollbars are hidden and the gate is blind)')
        if bar <= 0:
            print('GATE ERROR: scrollbars are hidden')
            sys.exit(3)
        for doc, vp, pad, title, kind, style, fname, fixture, border in matrix(args.quick):
            if (args.table_only and kind != 'table') or args.states_only:
                continue
            ctx, page, errors = mount(browser, bundle, doc, vp, fixture, objects(kind, style, pad, title, border))
            m = page.evaluate(MEASURE)
            hidden_bar = page.evaluate(HIDDEN_BAR) if kind == 'table' else False
            ctx.close()
            bad = bool(m['ancestors'] or m['bars'] or errors)
            row = {'doc': doc, 'vp': vp, 'pad': pad, 'title': title, 'kind': kind, 'style': style, 'fixture': fname, 'border': border,
                   'scrollers': m.get('scrollers', []),
                   'ancestors': m['ancestors'], 'bars': m['bars'], 'strut': m['strut'], 'errors': errors}
            rows.append(row)
            if kind == 'table':
                row['table'] = m.get('table')
                row['hiddenBar'] = hidden_bar
                row['problems'] = (table_problems(m) + ([f'errors {errors[:1]}'] if errors else [])
                                   + (['T10 the body scrolls but draws no scrollbar (scrollbar-width: none)'] if hidden_bar else []))
                table.append(row)
            elif bad:
                failures.append(row)
        caught = plant(browser, bundle) if args.plant else None
        n_states, state_fails = states(browser, bundle, args.quick)
        if caught is not None:
            caught['state message past its box'] = plant_states(browser, bundle)
        browser.close()
    print(f'STATES renders (setup, missing fields, no rows, diagnostics; Table and Cycle): {n_states}; clean {n_states - len(state_fails)}; failing {len(state_fails)}')
    for r in state_fails[:15]:
        print(f'  SFAIL {r[0]} {r[1][0]}x{r[1][1]} {r[2]} {r[3]}: {r[4][:3]}')
    cyc = [r for r in rows if r['kind'] == 'cycle']
    print(f'CYCLE renders: {len(cyc)}; clean {len(cyc) - len(failures)}; with a scrollbar or overflow {len(failures)}')
    for r in failures[:25]:
        print(f"  FAIL {r['doc']} {r['vp'][0]}x{r['vp'][1]} pad {r['pad']} title {r['title']} {r['style']} {r['fixture']}: {r['ancestors'][:2]} {r['bars'][:2]} {r['errors'][:1]}")
    by_style = {}
    for r in failures:
        by_style[r['style']] = by_style.get(r['style'], 0) + 1
    if failures:
        print(f'  failures by style: {by_style}')
    tbad = [r for r in table if r['problems']]
    roots = [r for r in table if root_scrollers(r)]
    print(f'TABLE renders (asserted, T0-T9): {len(table)}; clean {len(table) - len(tbad)}; failing {len(tbad)}')
    hid = [r for r in table if r.get('hiddenBar')]
    big = max(hid, key=lambda r: r['vp'][0] * r['vp'][1]) if hid else None
    print(f'HIDDEN-BAR sweep sizes (body scrolls, no bar drawn){" with 17 px bars" if args.sb17 else ""}: {len(hid)} of {len(table)}; largest card '
          + (f"{big['vp'][0]}x{big['vp'][1]} pad {big['pad']} title {big['title']} {big['fixture']}" if big else 'none'))
    print(f'TABLE root scrollers (a scroller other than .st-table-body): {len(roots)} renders; named: '
          f'{sorted({x for r in roots for x in root_scrollers(r)})}')
    print(f"  TABLE with a vertical bar {sum(1 for r in table if r['table'] and r['table'].get('sh', 0) > r['table'].get('ch', 0))}; with a horizontal bar {sum(1 for r in table if r['table'] and r['table'].get('hbar', 0) > 0)}")
    rules = {}
    for r in tbad:
        for p in r['problems']:
            rules[p.split()[0]] = rules.get(p.split()[0], 0) + 1
    if tbad:
        print(f'  failing renders by rule: {rules}')
        widths = sorted({r['vp'][0] for r in tbad})
        print(f"  failing widths: {widths}; fixtures {sorted({r['fixture'] for r in tbad})}")
    for r in tbad[:12]:
        print(f"  TFAIL {r['doc']} {r['vp'][0]}x{r['vp'][1]} pad {r['pad']} border {r['border']} title {r['title']} {r['fixture']}: {r['problems']}")
    for want in ((400, 300), (300, 200), (200, 150)):
        for doc in ('quirks', 'standards'):
            for r in table:
                if tuple(r['vp']) == want and r['doc'] == doc and r['pad'] == 0 and r['title'] and r['fixture'] == 'many':
                    t = r['table'] or {}
                    print(f"  TABLE {doc} {want[0]}x{want[1]} many: scroller {t.get('scroller')} {t.get('sh')}>{t.get('ch')}, last row ends {t.get('lastB')}, end gap {t.get('endGap')}; bars {r['bars']}; problems {r['problems'] or 'none'}")
    ok = not failures and not tbad and not state_fails
    if caught is not None:
        for k, (control, hit, detail) in caught.items():
            print(f'PLANT {k}: control clean {control}; caught {hit} {detail}')
            ok = ok and control and hit
    if args.json:
        Path(args.json).write_text(json.dumps(rows))
    print(f'GATE {"PASS" if ok else "FAIL"} in {time.time() - t0:.0f}s')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
