"""Independent reference for the Cycle model (#1139). Written from the plan's decisions and the scope doc's
contract, NOT from src/cycle.ts: exact rational arithmetic (fractions.Fraction), its own typed keys and its own
ordering rules (text compares by UTF-16 code units, the order JavaScript's < uses, via utf-16-be bytes).

Input rows are (row, bucket, value) triples of decoded Python values. Dates are the harness tag
'@@date:YYYY-MM-DD'; '@@undef' is undefined; '@@NaN' / '@@Inf' / '@@-Inf' are non-finite numbers and
'@@MAX' / '@@-MAX' are +/-Number.MAX_VALUE.
"""
import math
from datetime import date
from fractions import Fraction

MAX_FLOAT = Fraction(1.7976931348623157e308)
LIMITS = {'rows': 30000, 'panels': 52, 'points': 20000}
NONFINITE = {'@@NaN', '@@Inf', '@@-Inf'}


# ─── values ─────────────────────────────────────────────────────────

def reading(v):
    """A finite numeric reading as an exact Fraction, or None (excluded: blank, text, numeric text, bool,
    non-finite). Never coerced to zero."""
    if v == '@@MAX':
        return MAX_FLOAT
    if v == '@@-MAX':
        return -MAX_FLOAT
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return Fraction(v)


def key(v):
    """(kind, sort value) for a category value. null and undefined are one blank key; '' is text; the
    number 1 and the text '1' differ; a date keys by its epoch day."""
    if v is None or v == '@@undef':
        return ('blank', None)
    if isinstance(v, str) and v.startswith('@@date:'):
        d = date.fromisoformat(v[7:])
        return ('date', (d - date(1970, 1, 1)).days)
    if isinstance(v, bool):
        return ('boolean', int(v))
    if isinstance(v, (int, float)):
        if isinstance(v, float) and math.isnan(v):
            return ('number', 'NaN')
        return ('number', float(v))
    if isinstance(v, str) and v in NONFINITE:
        return ('number', v)
    return ('string', v)


RANK = {'number': 0, 'date': 1, 'string': 2, 'boolean': 3}


def utf16(s):
    return s.encode('utf-16-be', 'surrogatepass')


def order_key(k):
    kind, val = k
    if kind == 'string':
        return (RANK[kind], utf16(val))
    if isinstance(val, str):          # NaN / non-finite number keys: after the finite numbers
        return (RANK[kind], 1, val)
    return (RANK[kind], 0, val)


def label(v):
    if isinstance(v, str) and v.startswith('@@date:'):
        return v[7:]
    return '' if v is None else str(v)


# ─── roles ──────────────────────────────────────────────────────────

def validate_roles(columns):
    """columns: [{'roles': [...], 'place': 'category'|'value'}]. Returns ('ok', row, bucket, value, source)
    with indexes into the category / value lists, or ('diag', name, count)."""
    cats = [c for c in columns if c['place'] == 'category']
    vals = [c for c in columns if c['place'] == 'value']
    rows = [i for i, c in enumerate(cats) if 'rowCategory' in c['roles']]
    buckets = [i for i, c in enumerate(cats) if 'sparklineCategory' in c['roles']]
    explicit = [i for i, c in enumerate(vals) if 'sparklineValue' in c['roles']]
    measures = [i for i, c in enumerate(vals) if 'measures' in c['roles']]
    if not rows:
        return ('diag', 'missingRow', None)
    if len(rows) > 1:
        return ('diag', 'multipleRow', len(rows))
    if not buckets:
        return ('diag', 'missingBucket', None)
    if len(buckets) > 1:
        return ('diag', 'multipleBucket', len(buckets))
    if len(explicit) > 1:
        return ('diag', 'multipleValue', len(explicit))
    if explicit:
        return ('ok', rows[0], buckets[0], explicit[0], 'explicit')
    if measures:
        return ('ok', rows[0], buckets[0], measures[-1], 'lastMeasure')
    return ('diag', 'missingValue', None)


# ─── the model ──────────────────────────────────────────────────────

def mean(xs):
    return sum(xs, Fraction(0)) / len(xs) if xs else None


def model(triples, aggregation='sum', order='model', segment=False):
    n = len(triples)
    if n == 0:
        return {'diag': 'noRows'}
    if n > LIMITS['rows']:
        return {'diag': 'overRows', 'count': n}
    panel_keys = []
    seen = set()
    for r, _, _ in triples:
        k = key(r)
        if k not in seen:
            seen.add(k)
            panel_keys.append(k)
    if len(panel_keys) > LIMITS['panels']:
        return {'diag': 'overPanels', 'count': len(panel_keys)}
    # buckets: first-seen; chronological when every bucket is a date
    bucket_keys, bucket_raw = [], {}
    for _, b, _ in triples:
        k = key(b)
        if k not in bucket_raw:
            bucket_raw[k] = b
            bucket_keys.append(k)
    chronological = all(k[0] == 'date' for k in bucket_keys)
    if chronological:
        bucket_keys = sorted(bucket_keys, key=lambda k: k[1])
    pos = {k: j for j, k in enumerate(bucket_keys)}
    readings = {}
    rows_of = {k: [] for k in panel_keys}
    raw_of = {}
    excluded = 0
    for i, (r, b, v) in enumerate(triples):
        pk = key(r)
        rows_of[pk].append(i)
        raw_of.setdefault(pk, r)
        x = reading(v)
        if x is None:
            excluded += 1
            continue
        readings.setdefault((pk, pos[key(b)]), []).append((i, x))
    if len(readings) > LIMITS['points']:
        return {'diag': 'overPoints', 'count': len(readings)}
    if not readings:
        return {'diag': 'noObservations'}
    nb = len(bucket_keys)
    panels = []
    for pk in panel_keys:
        cells = []
        for j in range(nb):
            rs = readings.get((pk, j))
            if not rs:
                cells.append({'value': None, 'count': 0, 'sources': []})
                continue
            xs = [x for _, x in rs]
            value = sum(xs, Fraction(0)) if aggregation == 'sum' else mean(xs)
            if abs(value) > MAX_FLOAT:
                return {'diag': 'overflow'}
            cells.append({'value': value, 'count': len(xs), 'sources': [i for i, _ in rs]})
        observed = [c['value'] for c in cells if c['value'] is not None]
        m = mean(observed)
        latest = cells[-1]['value']
        panels.append({
            'key': pk, 'label': label(raw_of[pk]), 'blank': pk[0] == 'blank', 'rows': rows_of[pk], 'cells': cells,
            'mean': m, 'observed': len(observed), 'latest': latest,
            'diff': (latest - m) if latest is not None and m is not None else None,
        })
    if order != 'model':
        blank = [p for p in panels if p['blank']]
        rest = sorted([p for p in panels if not p['blank']], key=lambda p: order_key(p['key']), reverse=(order == 'descending'))
        panels = rest + blank
    values = [c['value'] for p in panels for c in p['cells'] if c['value'] is not None] + [p['mean'] for p in panels if p['mean'] is not None]
    lo, hi = min(values), max(values)
    if lo == hi:
        pad = Fraction(1) if lo == 0 else abs(lo) / 10
    else:
        pad = (hi - lo) * Fraction(8, 100)
    completeness = 'partial' if segment else ('unverified' if n >= LIMITS['rows'] else 'complete')
    return {
        'diag': None, 'panels': panels, 'buckets': [label(bucket_raw[k]) for k in bucket_keys], 'chronological': chronological,
        'extent': (lo, hi), 'domain': (lo - pad, hi + pad), 'excluded': excluded, 'points': len(readings),
        'completeness': completeness, 'shares': shares(panels, nb, aggregation, completeness),
    }


def shares(panels, nb, aggregation, completeness):
    """C: D_j = sum of every delivered panel's resolved value in period j. A period shares only when every
    panel has a value there and D_j > 0; Sum aggregation, no negative value and complete input are required."""
    def empty(state, reason):
        return {'state': state, 'totals': [None] * nb, 'reason': [reason] * nb,
                'shares': [[None] * nb for _ in panels], 'meanShare': [None] * len(panels), 'hi': Fraction(1), 'valid': 0}
    if aggregation != 'sum':
        return empty('needsSum', 'mean')
    if any(c['value'] is not None and c['value'] < 0 for p in panels for c in p['cells']):
        return empty('negative', 'negative')
    if completeness == 'partial':
        return empty('partial', 'partial')
    if completeness == 'unverified':
        return empty('capped', 'capped')
    totals, reason = [], []
    for j in range(nb):
        col = [p['cells'][j]['value'] for p in panels]
        if any(v is None for v in col):
            totals.append(None)
            reason.append('incomplete')
            continue
        t = sum(col, Fraction(0))
        if t > MAX_FLOAT:
            totals.append(None)
            reason.append('overflow')
            continue
        totals.append(t)
        reason.append('ok' if t > 0 else 'zero')
    sh = [[(p['cells'][j]['value'] / totals[j]) if reason[j] == 'ok' else None for j in range(nb)] for p in panels]
    ms = [mean([s for s in row if s is not None]) for row in sh]
    hi = max([s for row in sh for s in row if s is not None] + [m for m in ms if m is not None] + [Fraction(0)])
    valid = sum(1 for r in reason if r == 'ok')
    return {'state': 'ok' if valid else 'noValidPeriods', 'totals': totals, 'reason': reason, 'shares': sh,
            'meanShare': ms, 'hi': hi if hi > 0 else Fraction(1), 'valid': valid}


# ─── display ────────────────────────────────────────────────────────

def fmt_int(x):
    """'#,0' for a value the fixtures keep away from .5 ties: nearest integer with thousands separators."""
    q = Fraction(x)
    n = math.floor(q + Fraction(1, 2)) if q >= 0 else -math.floor(-q + Fraction(1, 2))
    return f'{n:,}'


def fmt_pct1(x):
    """'0.0%' (one decimal), fixtures away from ties."""
    q = Fraction(x) * 1000
    n = math.floor(q + Fraction(1, 2))
    return f'{n // 10}.{n % 10}%'
