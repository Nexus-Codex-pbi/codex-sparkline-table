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


def raw_flags(triples):
    """C's raw-input contract, counted BEFORE aggregation: a negative finite reading (even one a bucket Sum would
    cancel) and a non-finite numeric reading (NaN / +-Infinity: excluded from A and B, refused by C)."""
    negative = nonfinite = 0
    for _, _, v in triples:
        if v in NONFINITE or (isinstance(v, float) and not math.isfinite(v)):
            nonfinite += 1
            continue
        x = reading(v)
        if x is not None and x < 0:
            negative += 1
    return negative, nonfinite


def model(triples, aggregation='sum', order='model', segment=False, percent=False):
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
        latest_at = nb - 1 if latest is not None else -1
        panels.append({
            'key': pk, 'label': label(raw_of[pk]), 'blank': pk[0] == 'blank', 'rows': rows_of[pk], 'cells': cells,
            'mean': m, 'observed': len(observed), 'latest': latest, 'latestAt': latest_at,
            'diff': (latest - m) if latest is not None and m is not None else None,
        })
    # partitioned (Desktop fix round 1): no bucket is observed in two panels -> Latest is a panel's own last reading
    per_bucket = [sum(1 for p in panels if p['cells'][j]['value'] is not None) for j in range(nb)]
    partitioned = len(panels) > 1 and max(per_bucket, default=0) <= 1 and any(p['observed'] > 1 for p in panels)
    if partitioned:
        for p in panels:
            at = max([j for j, c in enumerate(p['cells']) if c['value'] is not None], default=-1)
            p['latestAt'] = at
            p['latest'] = p['cells'][at]['value'] if at >= 0 else None
            p['diff'] = (p['latest'] - p['mean']) if p['latest'] is not None and p['mean'] is not None else None
    order_source = 'delivered'
    if order == 'model':
        panels, order_source = model_order(panels, triples)
    if order != 'model':
        blank = [p for p in panels if p['blank']]
        rest = sorted([p for p in panels if not p['blank']], key=lambda p: order_key(p['key']), reverse=(order == 'descending'))
        panels = rest + blank
    values = [c['value'] for p in panels for c in p['cells'] if c['value'] is not None] + [p['mean'] for p in panels if p['mean'] is not None]
    lo, hi = min(values), max(values)
    if lo == hi:
        # a constant extent pads by the float nearest 10% of its magnitude (1 for zero), only as far as the
        # float range allows on BOTH sides; a pad that rounds to zero (subnormal) leaves a one-value domain
        pad = Fraction(1) if lo == 0 else Fraction(float(abs(lo) / 10))
        pad = min(pad, MAX_FLOAT - abs(lo))
        domain = (lo - pad, hi + pad)
    else:
        pad = (hi - lo) * Fraction(8, 100)
        # padding past the float range stops at +-MAX_VALUE; the other side keeps its padding
        domain = (max(lo - pad, -MAX_FLOAT), min(hi + pad, MAX_FLOAT))
    negative, nonfinite = raw_flags(triples)
    completeness = 'partial' if segment else ('unverified' if n >= LIMITS['rows'] else 'complete')
    return {
        'diag': None, 'panels': panels, 'buckets': [label(bucket_raw[k]) for k in bucket_keys], 'chronological': chronological,
        'extent': (lo, hi), 'domain': domain, 'excluded': excluded, 'points': len(readings),
        'completeness': completeness, 'rawNegative': negative, 'rawNonFinite': nonfinite,
        'partitioned': partitioned, 'orderSource': order_source,
        'periods': periods_of(bucket_keys, chronological),
        'shares': shares(fold(panels, periods_of(bucket_keys, chronological)), len(periods_of(bucket_keys, chronological)), aggregation, completeness, percent, negative, nonfinite),
    }


WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']


def model_order(panels, triples):
    """Panel order 'model' (Desktop fix round 1), written from the rule, not the code: a Row Category whose rows
    arrive in one block each keeps first-seen order; otherwise the order Power BI used inside each bucket (rows
    that share a bucket and follow each other) decides, when it decides every place; otherwise weekday or month
    names go in calendar order (Monday first); otherwise first-seen order wins every tie."""
    seq = [key(r) for r, _, _ in triples]
    runs = [k for i, k in enumerate(seq) if i == 0 or seq[i - 1] != k]
    if len(runs) == len(set(runs)) or len(panels) < 2:
        return panels, 'delivered'
    pk = [p['key'] for p in panels]
    edges = set()
    for i in range(1, len(triples)):
        if key(triples[i][1]) == key(triples[i - 1][1]) and seq[i] != seq[i - 1]:
            edges.add((seq[i - 1], seq[i]))
    left, out, unique = list(pk), [], True
    while left:
        free = [k for k in left if not any(b == k and a in left for a, b in edges)]
        if not free:
            return panels, 'delivered'
        unique = unique and len(free) == 1
        out.append(free[0])
        left.remove(free[0])
    by = {p['key']: p for p in panels}
    if unique:
        return [by[k] for k in out], 'recovered'
    for names in (WEEKDAYS, MONTHS):
        def rank(p):
            t = p['label'].strip().lower()
            hits = [i for i, n in enumerate(names) if len(t) >= 3 and (t == n or t == n[:3])]
            return hits[0] if hits else None
        ranks = [rank(p) for p in panels]
        if all(r is not None for r in ranks) and len(set(ranks)) == len(ranks):
            return sorted(panels, key=rank), 'calendar'
    return [by[k] for k in out], 'delivered'


def periods_of(bucket_keys, chronological):
    """C's periods: date buckets finer than a month fold into calendar months; else one per bucket."""
    if chronological:
        months = [(date(1970, 1, 1) + __import__('datetime').timedelta(days=k[1])).strftime('%Y-%m') for k in bucket_keys]
        if len(set(months)) < len(months):
            out = {}
            for j, m in enumerate(months):
                out.setdefault(m, []).append(j)
            return list(out.values())
    return [[j] for j in range(len(bucket_keys))]


def fold(panels, periods):
    out = []
    for p in panels:
        cells = []
        for per in periods:
            vals = [p['cells'][j]['value'] for j in per if p['cells'][j]['value'] is not None]
            cells.append({'value': sum(vals, Fraction(0)) if vals else None})
        out.append({'cells': cells})
    return out


def shares(panels, nb, aggregation, completeness, percent=False, negative=0, nonfinite=0):
    """C: D_j = sum of every delivered panel's resolved value in period j. A period shares only when every
    panel has a value there and D_j > 0 and representable. Refusals, in order: a percentage measure (not
    additive), Mean aggregation, a non-finite raw reading, a negative raw reading, partial, capped input."""
    def empty(state, reason):
        return {'state': state, 'totals': [None] * nb, 'reason': [reason] * nb,
                'shares': [[None] * nb for _ in panels], 'meanShare': [None] * len(panels), 'hi': Fraction(1), 'valid': 0}
    if percent:
        return empty('nonAdditive', 'nonAdditive')
    if aggregation != 'sum':
        return empty('needsSum', 'mean')
    if nonfinite:
        return empty('nonFinite', 'nonFinite')
    if negative or any(c['value'] is not None and c['value'] < 0 for p in panels for c in p['cells']):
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
    state = 'ok' if valid else ('overflow' if 'overflow' in reason else 'noValidPeriods')
    return {'state': state, 'totals': totals, 'reason': reason, 'shares': sh,
            'meanShare': ms, 'hi': hi if hi > 0 else Fraction(1), 'valid': valid}


# ─── display ────────────────────────────────────────────────────────

MINUS = '\u2212'


def fmt_int(x):
    """'#,0' for a value the fixtures keep away from .5 ties: nearest integer with thousands separators; a
    negative number takes the typographic minus U+2212."""
    q = Fraction(x)
    n = math.floor(q + Fraction(1, 2)) if q >= 0 else -math.floor(-q + Fraction(1, 2))
    return (MINUS if n < 0 else '') + f'{abs(n):,}'


def nice_step(raw):
    """The round step at or above raw: 1, 2, 2.5, 5 or 10 times a power of ten (exact, by comparison)."""
    raw = Fraction(raw)
    e = 0
    while Fraction(10) ** e > raw:
        e -= 1
    while Fraction(10) ** (e + 1) <= raw:
        e += 1
    mag = Fraction(10) ** e
    for m in (Fraction(1), Fraction(2), Fraction(5, 2), Fraction(5), Fraction(10)):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def axis_ticks(lo, hi):
    """A/B axis labels: round values INSIDE the data extent [lo, hi] on a step of about a third of the span;
    the top and bottom ticks, plus zero when the extent crosses it. A constant extent labels its value; an
    extent too narrow to hold a round value labels its two ends."""
    lo, hi = Fraction(lo), Fraction(hi)
    if lo == hi:
        return [lo]
    step = nice_step(hi / 3 - lo / 3)
    k0, k1 = math.ceil(lo / step), math.floor(hi / step)
    if k0 > k1:
        return [hi, lo]
    out = [k1 * step]
    if k0 != k1:
        out.append(k0 * step)
    if lo < 0 < hi and 0 not in out:
        out.append(Fraction(0))
    return out


def share_top(hi):
    """C's percent scale top: the share maximum rounded UP to a round step of about a quarter of it."""
    hi = Fraction(hi)
    step = nice_step(hi / 4)
    return math.ceil(hi / step) * step


def fmt_pct1(x):
    """'0.0%' (one decimal), fixtures away from ties."""
    q = Fraction(x) * 1000
    n = math.floor(q + Fraction(1, 2))
    return f'{n // 10}.{n % 10}%'
