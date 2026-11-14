#!/usr/bin/env python3
"""Writes tests/fixtures.json: the LEGACY Table fixtures the control renders (light/dark x narrow/wide + HC).

  python3 tests/make_fixtures.py

Deterministic (no randomness). Each fixture: {columns, rows, objects?, categoryObjects?, noDataView?}.
Column specs are read by tests/host.js buildDataView. Values tagged '@@...' are decoded there.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def col(key, roles, place, typ, name, fmt=None):
    c = {'key': key, 'roles': roles, 'place': place, 'type': typ, 'name': name}
    if fmt is not None:
        c['format'] = fmt
    return c


R = col('region', ['rowCategory'], 'category', 'text', 'Region')
R2 = col('segment', ['rowCategory'], 'category', 'text', 'Segment')
B = col('month', ['sparklineCategory'], 'category', 'date', 'Month')
BT = col('mon', ['sparklineCategory'], 'category', 'text', 'Month')
M1 = col('sales', ['measures'], 'value', 'numeric', 'Sales', '$#,0')
M2 = col('units', ['measures'], 'value', 'numeric', 'Units', '#,0')
P = col('margin', ['measures'], 'value', 'numeric', 'Margin', '0.0%')
S = col('trend', ['sparklineValue'], 'value', 'numeric', 'Trend Value', '#,0')
S2 = col('trend2', ['sparklineValue'], 'value', 'numeric', 'Trend Value 2', '#,0')
TC = col('owner', ['textColumns'], 'category', 'text', 'Owner')
TV = col('status', ['textColumns'], 'value', 'text', 'Status')
DUAL = col('rate', ['measures', 'sparklineValue'], 'value', 'numeric', 'Rate', '0.0%')

REGIONS = ['North', 'South', 'East', 'West', 'Central']
MONTHS = ['2026-01-01', '2026-02-01', '2026-03-01', '2026-04-01', '2026-05-01', '2026-06-01']
MON_TEXT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun']
OWNERS = ['Ana', 'Ben', 'Cy', 'Dee', 'Eli']
STATUS = ['On track', 'Watch', 'At risk', 'On track', 'Watch']


def grid(regions=REGIONS, months=MONTHS, date=True, extra=None):
    rows = []
    for r, region in enumerate(regions):
        for m, month in enumerate(months):
            base = 1000 + 370 * r + 125 * m * (1 if r % 2 == 0 else -1) + (m * m * 17) % 90
            row = {'region': region, ('month' if date else 'mon'): ('@@date:' + month) if date else MON_TEXT[m % 6],
                   'sales': base, 'units': 40 + 7 * r + 3 * m, 'margin': round(0.08 + 0.01 * r + 0.004 * m, 4),
                   'trend': base // 10 + 13 * m, 'owner': OWNERS[r % 5], 'status': STATUS[(r + m) % 5]}
            if extra:
                row.update(extra(r, m))
            rows.append(row)
    return rows


def keep(rows, keys):
    return [{k: v for k, v in row.items() if k in keys} for row in rows]


def fixtures():
    g = grid()
    fx = {}
    fx['single'] = {'columns': [R, B, M1], 'rows': keep(g, {'region', 'month', 'sales'})}
    fx['multi'] = {'columns': [R, B, M1, M2, P], 'rows': keep(g, {'region', 'month', 'sales', 'units', 'margin'})}
    fx['text-group'] = {'columns': [R, B, TC, M1], 'rows': keep(g, {'region', 'month', 'owner', 'sales'})}
    fx['text-value'] = {'columns': [R, B, M1, TV], 'rows': keep(g, {'region', 'month', 'sales', 'status'})}
    fx['explicit-spark'] = {'columns': [R, B, M1, S], 'rows': keep(g, {'region', 'month', 'sales', 'trend'})}
    fx['text-and-spark'] = {'columns': [R, B, TV, S], 'rows': keep(g, {'region', 'month', 'status', 'trend'})}
    fx['percent'] = {'columns': [R, B, P], 'rows': keep(g, {'region', 'month', 'margin'})}
    gt = grid(date=False)
    fx['text-buckets'] = {'columns': [R, BT, M1], 'rows': keep(gt, {'region', 'mon', 'sales'})}
    # duplicate buckets: Jan twice (split by an extra text grouping), Feb once, plus a percentage measure
    dup = []
    for r, region in enumerate(REGIONS[:3]):
        for (mon, owner, v, pct) in (('Jan', 'Ana', 100 + r, 0.1), ('Jan', 'Ben', 300 + r, 0.3), ('Feb', 'Ana', 900 + r, 0.9)):
            dup.append({'region': region, 'mon': mon, 'owner': owner, 'sales': v, 'margin': pct, 'trend': v})
    fx['dup-buckets'] = {'columns': [R, BT, TC, M1, P, S], 'rows': dup}
    fx['widths-sort'] = {'columns': [R, B, M1, M2], 'rows': keep(g, {'region', 'month', 'sales', 'units'}),
                         'objects': {'columnResize': {'widths': json.dumps([22, 38, 14, 14, 12]), 'insetLeft': 6, 'insetRight': 24},
                                     'sortSettings': {'sortColumn': 1, 'sortDirection': 'desc'}}}
    fx['fx-colours'] = {'columns': [R, B, M1], 'rows': keep(g, {'region', 'month', 'sales'}),
                        'categoryObjects': {'region': {0: {'sparklineSettings': {'sparklineColor': {'solid': {'color': '#d9480f'}}}},
                                                       12: {'tableSettings': {'measureTextColor': {'solid': {'color': '#2f9e44'}}}}}}}
    battery = ['@@null', '@@undef', '', 'bad', '123', '@@NaN', '@@Inf', '@@-Inf', 0, -5, 1e12, '@@true']
    brows = []
    for r, region in enumerate(REGIONS):
        for m, month in enumerate(MONTHS):
            v = battery[(r * 6 + m) % len(battery)]
            v = None if v == '@@null' else v
            brows.append({'region': region, 'month': '@@date:' + month, 'sales': v, 'trend': battery[(r + m * 5) % len(battery)] if battery[(r + m * 5) % len(battery)] != '@@null' else None})
    fx['battery'] = {'columns': [R, B, M1, S], 'rows': brows}
    ext = [1e308, '@@MAX', -1e308, 1e-300, '@@-MAX', 0]
    fx['extreme'] = {'columns': [R, B, M1, S], 'rows': [{'region': REGIONS[r], 'month': '@@date:' + MONTHS[m], 'sales': ext[(r + m) % 6], 'trend': ext[(r * 2 + m) % 6]}
                                                       for r in range(4) for m in range(6)]}
    fx['explicit-settings'] = {'columns': [R, B, M1, M2], 'rows': keep(g, {'region', 'month', 'sales', 'units'}),
                               'objects': {'tableSettings': {'fontSize': 14, 'rowHeight': 40, 'headerAlign': 'center', 'displayUnits': 'thousands', 'decimalPlaces': '1',
                                                             'rowColor': {'solid': {'color': '#f1f3ff'}}, 'sidePadding': 8},
                                           'sparklineSettings': {'sparklineType': 'line', 'showDot': False, 'lineWidth': 2.5},
                                           'titleSettings': {'showTitle': True, 'titleText': 'Regional sales by month'},
                                           'visualBorder': {'show': True, 'width': 2, 'radius': 8}}}
    fx['codex-dark'] = {'columns': [R, B, M1, S], 'rows': keep(g, {'region', 'month', 'sales', 'trend'}),
                        'objects': {'codexTheme': {'mode': 'dark'}}}
    # the Cycle-mode input shape: Category + Bucket + Sparkline Value only (main shows the NeedMeasure state)
    fx['cycle-shape'] = {'columns': [R, B, S], 'rows': keep(g, {'region', 'month', 'trend'})}
    fx['no-bucket'] = {'columns': [R, M1], 'rows': keep(g, {'region', 'sales'})}
    fx['no-data-view'] = {'columns': [], 'rows': [], 'noDataView': True}
    fx['empty-rows'] = {'columns': [R, B, M1], 'rows': []}
    fx['dup-rowcat'] = {'columns': [R, R2, B, M1, S], 'rows': [dict(row, segment=('Retail' if i % 2 else 'Trade')) for i, row in enumerate(keep(g, {'region', 'month', 'sales', 'trend'}))]}
    fx['dup-spark'] = {'columns': [R, B, M1, S, S2], 'rows': [dict(row, trend2=row['trend'] * 2) for row in keep(g, {'region', 'month', 'sales', 'trend'})]}
    many_regions = [f'Store {i:02d}' for i in range(40)]
    many_months = [f'2025-{m:02d}-01' for m in range(1, 13)]
    fx['many'] = {'columns': [R, B, M1, S], 'rows': keep(grid(many_regions, many_months), {'region', 'month', 'sales', 'trend'})}
    typed = []
    for m, month in enumerate(MONTHS[:4]):
        for label, val in ((1, 10), ('1', 20), (None, 30), ('', 40), ('Alpha', 50)):
            typed.append({'region': label, 'month': '@@date:' + month, 'sales': val + m, 'trend': val * 2 + m})
    fx['typed-keys'] = {'columns': [R, B, M1, S], 'rows': typed}
    fx['dual-role'] = {'columns': [R, BT, DUAL], 'rows': [{'region': 'Mon', 'mon': mo, 'rate': v} for mo, v in (('Jan', 0.1), ('Jan', 0.3), ('Feb', 0.9))]}
    return fx


if __name__ == '__main__':
    fx = fixtures()
    (HERE / 'fixtures.json').write_text(json.dumps(fx, indent=1) + '\n')
    print(len(fx), 'fixtures:', ', '.join(fx))
