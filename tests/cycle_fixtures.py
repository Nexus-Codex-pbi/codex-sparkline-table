"""Cycle plot fixtures (#1139), in the harness fixture shape (see host.js buildDataView).

Kept apart from tests/fixtures.json on purpose: those are the legacy baselines and must not change.
Values are plain integer arithmetic so every expected number can be written down by hand.
"""

WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
MONTHS = [f'2026-{m:02d}-01' for m in range(1, 11)]          # Jan..Oct 2026, real month-start dates
WEEKDAY_BASE = [820, 910, 940, 960, 1010, 620, 540]


def columns(value_format='#,0', value_role='sparklineValue', extra=()):
    cols = [
        {'key': 'day', 'roles': ['rowCategory'], 'place': 'category', 'type': 'text', 'name': 'Weekday'},
        {'key': 'month', 'roles': ['sparklineCategory'], 'place': 'category', 'type': 'date', 'name': 'Month'},
        {'key': 'v', 'roles': [value_role], 'place': 'value', 'type': 'numeric', 'name': 'Sessions', 'format': value_format},
    ]
    return cols + list(extra)


def weekday_value(w, m):
    return WEEKDAY_BASE[w] + 24 * m + ((w * 7 + m * 13) % 11 - 5) * 9


def weekday_rows(days=WEEKDAYS, months=MONTHS, value=weekday_value, skip=()):
    rows = []
    for m, month in enumerate(months):
        for w, day in enumerate(days):
            if (w, m) in skip:
                continue
            rows.append({'day': day, 'month': '@@date:' + month, 'v': value(w, m)})
    return rows


def cycle_objects(style, **extra):
    o = {'mode': 'cycle', 'style': style}
    o.update(extra)
    return {'cycleSettings': o}


def fixtures():
    """name -> fixture (without objects; the style overlay is applied per render)."""
    long_days = ['Monday: inbound support and returns desk', 'Tuesday', 'Wednesday', 'Thursday: partner channel',
                 'Friday', 'Saturday weekend roster', 'Sunday']
    many = [f'Store {i:02d}' for i in range(1, 31)]
    return {
        'weekday': {'columns': columns(), 'rows': weekday_rows()},
        'gaps': {'columns': columns(), 'rows': weekday_rows(skip={(0, 9), (3, 4), (3, 5), (6, 0)})},
        'long-labels': {'columns': columns(), 'rows': weekday_rows(days=long_days)},
        'many-panels': {'columns': columns(), 'rows': weekday_rows(days=many, value=lambda w, m: 200 + (w * 37) % 300 + 9 * m)},
        'mixed-sign': {'columns': columns(), 'rows': weekday_rows(value=lambda w, m: (w - 3) * 40 + ((m * 17 + w) % 9 - 4) * 25)},
        'percent': {'columns': columns(value_format='0.0%'), 'rows': weekday_rows(value=lambda w, m: round(0.2 + 0.05 * w + 0.01 * m, 4))},
        'last-measure': {'columns': columns(value_role='measures'), 'rows': weekday_rows()},
    }


def headline_scope_fixture():
    """Scope doc fixture: Mon/Mon/Mon x Jan/Jan/Feb, values 0.1/0.3/0.9."""
    return {
        'columns': columns(value_format=''),
        'rows': [
            {'day': 'Mon', 'month': '@@date:2026-01-01', 'v': 0.1},
            {'day': 'Mon', 'month': '@@date:2026-01-01', 'v': 0.3},
            {'day': 'Mon', 'month': '@@date:2026-02-01', 'v': 0.9},
        ],
    }
