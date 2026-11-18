"use strict";

/**
 * Cycle plot model (#1139). PURE: no DOM, no host, no Power BI runtime import.
 *
 * One panel per distinct Row Category value (the recurring seasonal position: weekday, month-of-year),
 * one observation bucket per distinct Sparkline Category value (the successive periods inside every
 * panel). Every derived number the three renderers draw comes from here, so A, B and C read the same
 * panel membership, bucket values, means and source rows.
 *
 * Contracts (scope doc 2026-11-14 sections 1, 3, 9):
 *  - a missing observation is a GAP, never zero; blank / text / non-finite readings are excluded;
 *  - typed category keys keep number 1, text "1", "" and blank apart; blank gets an explicit label;
 *  - duplicate (panel, bucket) observations resolve by Sum (default) or Mean of observations;
 *  - the panel mean is the equal-weight mean of the panel's resolved non-blank buckets;
 *  - A and B share one quantity domain; C shares are value / delivered period total, suppressed for
 *    incomplete periods, zero totals and capped or partial input;
 *  - bounds: at most 30,000 raw rows, 52 panels, 20,000 observed points, else a stated diagnostic; above
 *    2,000 observed points the renderers draw every point in the lines and bars but build no per-point
 *    interactive node (measured: about 2.4 s per update at 20,000 point nodes);
 *  - arithmetic: sums are exact-then-rounded (Shewchuk partials, pre-scaled by a power of two when the
 *    magnitudes could overflow), so cancellation is exact and only a true overflow is diagnosed; every
 *    number in a model is finite.
 */

export type CycleMode = "table" | "cycle";
export type CycleStyle = "weekdayPanels" | "tableRows" | "shareOfMonthBars";
export type PanelOrder = "model" | "ascending" | "descending";
export type BucketAggregation = "sum" | "mean";

export const CYCLE_MODES: readonly CycleMode[] = ["table", "cycle"];
export const CYCLE_STYLES: readonly CycleStyle[] = ["weekdayPanels", "tableRows", "shareOfMonthBars"];
export const PANEL_ORDERS: readonly PanelOrder[] = ["model", "ascending", "descending"];
export const BUCKET_AGGREGATIONS: readonly BucketAggregation[] = ["sum", "mean"];

export const CYCLE_LIMITS = { maxRawRows: 30000, maxPanels: 52, maxPoints: 20000, maxPointNodes: 2000 } as const;

export interface CycleSettings {
    mode: CycleMode;
    style: CycleStyle;
    panelOrder: PanelOrder;
    bucketAggregation: BucketAggregation;
    showMean: boolean;
}

export const CYCLE_DEFAULTS: CycleSettings = {
    mode: "table", style: "weekdayPanels", panelOrder: "model", bucketAggregation: "sum", showMean: true,
};

function pick<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
    return typeof value === "string" && (allowed as readonly string[]).indexOf(value) >= 0 ? value as T : fallback;
}

/** Saved values to settings. Missing or unknown enum values read as the default; nothing is rewritten. */
export function resolveCycleSettings(raw: { mode?: unknown; style?: unknown; panelOrder?: unknown; bucketAggregation?: unknown; showMean?: unknown }): CycleSettings {
    return {
        mode: pick(raw.mode, CYCLE_MODES, CYCLE_DEFAULTS.mode),
        style: pick(raw.style, CYCLE_STYLES, CYCLE_DEFAULTS.style),
        panelOrder: pick(raw.panelOrder, PANEL_ORDERS, CYCLE_DEFAULTS.panelOrder),
        bucketAggregation: pick(raw.bucketAggregation, BUCKET_AGGREGATIONS, CYCLE_DEFAULTS.bucketAggregation),
        showMean: typeof raw.showMean === "boolean" ? raw.showMean : CYCLE_DEFAULTS.showMean,
    };
}

/** A column as the model needs it; visual.ts adapts DataViewCategoryColumn / DataViewValueColumn. */
export interface CycleColumn {
    roles: Record<string, boolean> | undefined;
    values: readonly unknown[];
    displayName: string;
    format?: string;
    /** the host typed the column dateTime (source.type.dateTime): its values are dates however delivered */
    isDate?: boolean;
}

export interface CycleInput {
    categories: readonly CycleColumn[];
    values: readonly CycleColumn[];
    /** host metadata.segment present: the host reduced the result (more data exists) */
    segment: boolean;
}

export type CycleDiagnostic =
    | "missingRow" | "multipleRow" | "missingBucket" | "multipleBucket" | "missingValue" | "multipleValue"
    | "noRows" | "overRows" | "overPanels" | "overPoints" | "overflow" | "noObservations";

export type Completeness = "complete" | "unverified" | "partial";

export interface CycleRoles {
    row: CycleColumn;
    bucket: CycleColumn;
    value: CycleColumn;
    rowIndex: number;      // index into input.categories
    bucketIndex: number;   // index into input.categories
    valueIndex: number;    // index into input.values
    seriesSource: "explicit" | "lastMeasure";
}

export type RoleResult = { ok: true; roles: CycleRoles } | { ok: false; diagnostic: CycleDiagnostic; count?: number };

/** Role validation for Cycle only. Singular roles with more than one field are a diagnostic, never
 *  last-field-wins. Order of checks: row, bucket, value. */
export function validateRoles(input: CycleInput): RoleResult {
    const rows: number[] = [], buckets: number[] = [], explicit: number[] = [], measures: number[] = [];
    input.categories.forEach((c, i) => {
        if (c.roles?.rowCategory) rows.push(i);
        if (c.roles?.sparklineCategory) buckets.push(i);
    });
    input.values.forEach((c, i) => {
        if (c.roles?.sparklineValue) explicit.push(i);
        if (c.roles?.measures) measures.push(i);
    });
    if (rows.length === 0) return { ok: false, diagnostic: "missingRow" };
    if (rows.length > 1) return { ok: false, diagnostic: "multipleRow", count: rows.length };
    if (buckets.length === 0) return { ok: false, diagnostic: "missingBucket" };
    if (buckets.length > 1) return { ok: false, diagnostic: "multipleBucket", count: buckets.length };
    if (explicit.length > 1) return { ok: false, diagnostic: "multipleValue", count: explicit.length };
    let valueIndex: number;
    let seriesSource: "explicit" | "lastMeasure";
    if (explicit.length === 1) { valueIndex = explicit[0]; seriesSource = "explicit"; }
    else if (measures.length > 0) { valueIndex = measures[measures.length - 1]; seriesSource = "lastMeasure"; }
    else return { ok: false, diagnostic: "missingValue" };
    return {
        ok: true,
        roles: {
            row: input.categories[rows[0]], bucket: input.categories[buckets[0]], value: input.values[valueIndex],
            rowIndex: rows[0], bucketIndex: buckets[0], valueIndex, seriesSource,
        },
    };
}

// ─── typed category keys ─────────────────────────────────────────────

export type KeyKind = "blank" | "number" | "date" | "string" | "boolean" | "other";

export interface TypedKey {
    key: string;
    kind: KeyKind;
    /** numeric sort value for number/date/boolean, else null */
    num: number | null;
    /** string sort value for string kinds */
    text: string | null;
}

/** null and undefined are one blank key; "" is its own text key; 1 and "1" differ; a Date is keyed by
 *  its epoch milliseconds (an invalid Date keys as date:NaN). */
export function typedKey(value: unknown): TypedKey {
    if (value === null || value === undefined) return { key: "blank:", kind: "blank", num: null, text: null };
    if (value instanceof Date) {
        const t = value.getTime();
        return { key: "date:" + String(t), kind: "date", num: t, text: null };
    }
    if (typeof value === "number") return { key: "number:" + String(value), kind: "number", num: value, text: null };
    if (typeof value === "string") return { key: "string:" + value, kind: "string", num: null, text: value };
    if (typeof value === "boolean") return { key: "boolean:" + String(value), kind: "boolean", num: value ? 1 : 0, text: null };
    return { key: "other:" + String(value), kind: "other", num: null, text: String(value) };
}

const KIND_RANK: Record<KeyKind, number> = { number: 0, date: 1, string: 2, boolean: 3, other: 4, blank: 5 };

/** Ascending order of two typed keys: kinds in a fixed rank (number, date, text, boolean, other), then
 *  numerically, or by UTF-16 code units for text (JavaScript string order). Non-finite numbers sort by
 *  their key text. Blank sorts after every value. */
export function compareKeys(a: TypedKey, b: TypedKey): number {
    if (a.kind !== b.kind) return KIND_RANK[a.kind] - KIND_RANK[b.kind];
    if (a.num !== null && b.num !== null && a.num !== b.num && Number.isFinite(a.num) && Number.isFinite(b.num)) return a.num - b.num;
    const ka = a.text !== null ? a.text : a.key, kb = b.text !== null ? b.text : b.key;
    return ka < kb ? -1 : ka > kb ? 1 : 0;
}

// ─── dates as the host delivers them ───────────────────────────────

/** A dateTime column value as Power BI may hand it to a visual: a Date at local midnight, an ISO 8601 string
 *  (Desktop delivered "2025-03-29T13:30:00.000Z", which is local midnight of 30 Mar in UTC+10:30), or epoch
 *  milliseconds. A date-only "2025-03-30" is that LOCAL calendar day (`new Date("2025-03-30")` would be UTC
 *  midnight, the previous day west of Greenwich). Anything that is not a date stays as it is. */
export function toDateValue(raw: unknown): unknown {
    if (raw instanceof Date) return raw;
    if (typeof raw === "number") return Number.isFinite(raw) ? new Date(raw) : raw;
    if (typeof raw === "string") {
        const t = raw.trim();
        const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t);
        if (day) {
            const d = new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
            return Number.isFinite(d.getTime()) ? d : raw;
        }
        if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(t)) {
            const d = new Date(t);
            return Number.isFinite(d.getTime()) ? d : raw;
        }
    }
    return raw;
}

/** The column with its values as Dates when the host typed it dateTime; any other column unchanged. */
export function normaliseColumn(c: CycleColumn): CycleColumn {
    return c.isDate ? { ...c, values: c.values.map(toDateValue) } : c;
}

const NAMED_DATE_FORMATS: Record<string, string> = { "general date": "G", "long date": "D", "short date": "d", "long time": "T", "short time": "t" };

function dtf(locale: string | undefined, o: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
    try { return new Intl.DateTimeFormat(locale, o); } catch { return new Intl.DateTimeFormat(undefined, o); }
}

/** A date in the column's .NET-style format string (d dd ddd dddd, M MM MMM MMMM, y yy yyyy, h hh H HH, m mm,
 *  s ss, f, t tt, quoted literals, backslash escapes, the one-letter standard formats and Power BI's named
 *  formats), read on its LOCAL calendar day and clock, names from Intl in the host locale. No format: the
 *  host locale's short date (the label this visual always printed for a Date). */
export function formatDateText(d: Date, format: string | undefined | null, locale: string | undefined): string {
    if (!Number.isFinite(d.getTime())) return "";
    let f = (format || "").trim();
    if (NAMED_DATE_FORMATS[f.toLowerCase()]) f = NAMED_DATE_FORMATS[f.toLowerCase()];
    if (!f) {
        try { return d.toLocaleDateString(locale); } catch { return d.toLocaleDateString(); }
    }
    if (f.length === 1) {
        const std: Record<string, Intl.DateTimeFormatOptions> = {
            d: { dateStyle: "short" }, D: { dateStyle: "full" }, f: { dateStyle: "full", timeStyle: "short" },
            F: { dateStyle: "full", timeStyle: "medium" }, g: { dateStyle: "short", timeStyle: "short" },
            G: { dateStyle: "short", timeStyle: "medium" }, t: { timeStyle: "short" }, T: { timeStyle: "medium" },
            M: { month: "long", day: "numeric" }, m: { month: "long", day: "numeric" },
            Y: { month: "long", year: "numeric" }, y: { month: "long", year: "numeric" },
        };
        if (std[f]) return dtf(locale, std[f]).format(d);
    }
    const pad = (n: number, w: number) => String(n).padStart(w, "0");
    let out = "";
    let i = 0;
    while (i < f.length) {
        const ch = f[i];
        if (ch === "'" || ch === "\"") {
            const end = f.indexOf(ch, i + 1);
            out += end < 0 ? f.slice(i + 1) : f.slice(i + 1, end);
            i = end < 0 ? f.length : end + 1;
            continue;
        }
        if (ch === "\\") { out += f[i + 1] ?? ""; i += 2; continue; }
        let n = 1;
        while (f[i + n] === ch) n++;
        const h = d.getHours();
        switch (ch) {
            case "d": out += n === 1 ? String(d.getDate()) : n === 2 ? pad(d.getDate(), 2) : dtf(locale, { weekday: n === 3 ? "short" : "long" }).format(d); break;
            case "M": out += n === 1 ? String(d.getMonth() + 1) : n === 2 ? pad(d.getMonth() + 1, 2) : dtf(locale, { month: n === 3 ? "short" : "long" }).format(d); break;
            case "y": { const y = d.getFullYear(); out += n === 1 ? String(y % 100) : n === 2 ? pad(y % 100, 2) : pad(y, n); break; }
            case "h": out += n === 1 ? String(h % 12 || 12) : pad(h % 12 || 12, 2); break;
            case "H": out += n === 1 ? String(h) : pad(h, 2); break;
            case "m": out += n === 1 ? String(d.getMinutes()) : pad(d.getMinutes(), 2); break;
            case "s": out += n === 1 ? String(d.getSeconds()) : pad(d.getSeconds(), 2); break;
            case "f": out += pad(d.getMilliseconds(), 3).slice(0, Math.min(3, n)).padEnd(n, "0"); break;
            case "t": {
                const part = dtf(locale, { hour: "numeric", hour12: true }).formatToParts(d).find(x => x.type === "dayPeriod");
                const p = part ? part.value : (h < 12 ? "AM" : "PM");
                out += n === 1 ? p.charAt(0) : p;
                break;
            }
            default: out += ch.repeat(n);
        }
        i += n;
    }
    return out;
}

// ─── panel order "model" ───────────────────────────────────────────

const WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];

/** Calendar rank of an English weekday (Monday first) or month name, full or three letters; else null. */
export function calendarRank(label: string, names: readonly string[]): number | null {
    const t = label.trim().toLowerCase();
    if (t.length < 3) return null;
    const i = names.findIndex(n => n === t || n.slice(0, 3) === t);
    return i >= 0 ? i : null;
}

/** The order of the Row Category values as the model sorts them, from the delivered rows.
 *  - Rows grouped by the Row Category (each value's rows contiguous): the host sorted by it first, so the
 *    first-seen order IS the model's sort ("delivered").
 *  - Rows sorted by another column first (a re-bound field puts the date ahead of the weekday): inside each
 *    run of equal other-column values the Row Category still comes in the model's sort, so consecutive pairs
 *    there give the order ("recovered") when they fix it completely.
 *  - Not fixed (daily dates: one weekday per date, no pair to read): every value a weekday name, or every
 *    value a month name, orders by the calendar, Monday first ("calendar"); else the pairs that exist, ties by
 *    first occurrence ("delivered").
 *  `rowKey[i]` / `groupKey[i]` are the typed keys of raw row i; `keys` the distinct row keys first-seen. */
export function hostRowOrder(keys: readonly string[], labels: readonly string[], rowKey: readonly string[], groupKey: readonly string[]):
    { order: number[]; source: "delivered" | "recovered" | "calendar" } {
    const n = keys.length;
    const firstSeen = keys.map((_, i) => i);
    const index = new Map(keys.map((k, i) => [k, i]));
    let contiguous = true;
    const closed = new Set<string>();
    for (let i = 0; i < rowKey.length; i++) {
        if (i > 0 && rowKey[i] !== rowKey[i - 1]) closed.add(rowKey[i - 1]);
        if (closed.has(rowKey[i])) { contiguous = false; break; }
    }
    if (contiguous || n < 2) return { order: firstSeen, source: "delivered" };
    // pairs inside runs of equal group keys
    const after: Set<number>[] = keys.map(() => new Set<number>());
    for (let i = 1; i < rowKey.length; i++) {
        if (groupKey[i] !== groupKey[i - 1] || rowKey[i] === rowKey[i - 1]) continue;
        after[index.get(rowKey[i - 1]) as number].add(index.get(rowKey[i]) as number);
    }
    const indeg = keys.map(() => 0);
    after.forEach(set => set.forEach(b => { indeg[b]++; }));
    const order: number[] = [];
    let unique = true;
    const done = new Set<number>();
    while (order.length < n) {
        const ready = firstSeen.filter(i => !done.has(i) && indeg[i] === 0);
        if (ready.length === 0) return { order: firstSeen, source: "delivered" };   // contradictory pairs
        if (ready.length > 1) unique = false;
        const pick = ready[0];
        done.add(pick);
        order.push(pick);
        after[pick].forEach(b => { indeg[b]--; });
    }
    if (unique) return { order, source: "recovered" };
    for (const names of [WEEKDAY_NAMES, MONTH_NAMES]) {
        const ranks = labels.map(l => calendarRank(l, names));
        if (ranks.every(r => r !== null) && new Set(ranks).size === ranks.length) {
            return { order: firstSeen.slice().sort((a, b) => (ranks[a] as number) - (ranks[b] as number)), source: "calendar" };
        }
    }
    return { order, source: "delivered" };
}

// ─── the model ──────────────────────────────────────────────────────

export interface CycleBucket {
    key: string;
    label: string;
    /** a shorter label for tight places (the panel figure's period); visual.ts sets it for month starts */
    shortLabel: string;
    raw: unknown;
    firstSeen: number;
}

export interface CycleCell {
    /** resolved value (Sum or Mean of the bucket's finite readings), or null for a gap */
    value: number | null;
    /** finite readings that contributed */
    count: number;
    /** raw row indexes of the contributing readings, in raw order */
    sources: number[];
}

export interface CyclePanel {
    key: string;
    label: string;
    raw: unknown;
    blank: boolean;
    firstSeen: number;
    /** every raw row index carrying this panel's category, in raw order (selection members) */
    rows: number[];
    cells: CycleCell[];
    /** equal-weight mean of resolved non-blank buckets; null when the panel has none */
    mean: number | null;
    observed: number;
    /** B's Latest: the last ordered bucket's value, null when that bucket is a gap; on partitioned input
     *  (every bucket belongs to one panel) the panel's own last observation */
    latest: number | null;
    /** the bucket `latest` comes from, or -1 */
    latestBucket: number;
    /** latest minus mean, null when either is null */
    latestMinusMean: number | null;
}

export type ShareReason = "ok" | "incomplete" | "zero" | "overflow" | "capped" | "partial" | "negative" | "mean" | "nonAdditive" | "nonFinite";

export interface CycleShares {
    /** "ok" when shares can be drawn at all; otherwise the reason every share is suppressed */
    state: "ok" | "nonAdditive" | "needsSum" | "nonFinite" | "negative" | "capped" | "partial" | "overflow" | "noValidPeriods";
    /** per share period (model.periods): delivered-category total, or null */
    totals: (number | null)[];
    /** per bucket: why that period's shares are or are not available */
    periodReason: ShareReason[];
    /** per panel, per bucket: value / total as a fraction, or null */
    shares: (number | null)[][];
    /** per panel: equal-weight mean of that panel's valid shares, or null */
    meanShare: (number | null)[];
    /** shared percent domain [0, hi] as fractions */
    domain: [number, number];
    validPeriods: number;
    /** the latest period whose shares exist (the panel figure's period), or -1 */
    figureBucket: number;
}

/** What C needs to know about the RAW input, before aggregation can hide it. */
export interface ShareInputFlags {
    /** the series is formatted as a percentage: shares of a percentage are not defined */
    percent: boolean;
    /** finite readings below zero (counted even when a bucket Sum cancels them) */
    rawNegative: number;
    /** numeric readings that are NaN or +-Infinity (excluded from A and B) */
    rawNonFinite: number;
}

/** A share period (C): one bucket, or a LOCAL calendar month of date buckets when the buckets are finer than
 *  a month (daily dates under weekday panels). */
export interface CyclePeriod {
    key: string;
    label: string;
    shortLabel: string;
    raw: unknown;
    /** ordered bucket positions folded into this period */
    buckets: number[];
    /** true when the period is a calendar month of several date buckets */
    month: boolean;
}

export interface CycleModel {
    roles: CycleRoles;
    settings: CycleSettings;
    panels: CyclePanel[];
    buckets: CycleBucket[];
    chronological: boolean;
    /** every bucket is observed in at most one panel (daily dates under weekday panels): a panel's empty
     *  buckets belong to other panels, so its line joins its own observations rather than breaking */
    partitioned: boolean;
    /** how panel order "model" was decided: the host's row order, recovered from groups, or calendar names */
    orderSource: "delivered" | "recovered" | "calendar";
    /** C's periods and, per panel, its resolved cell per period (Sum of the period's bucket values) */
    periods: CyclePeriod[];
    periodCells: CycleCell[][];
    /** shared quantity domain over every resolved value and every panel mean (padded) */
    domain: [number, number];
    /** unpadded [min, max] of those same values: what the axis labels print */
    extent: [number, number];
    rawRows: number;
    excluded: number;
    /** finite readings below zero, before aggregation */
    rawNegative: number;
    /** numeric readings that are NaN or +-Infinity, before exclusion */
    rawNonFinite: number;
    observedPoints: number;
    completeness: Completeness;
    lastBucketLabel: string | null;
    shares: CycleShares;
}

export type ModelResult = { ok: true; model: CycleModel } | { ok: false; diagnostic: CycleDiagnostic; count?: number; roles?: CycleRoles };

/** Shewchuk / Python fsum: the correctly rounded sum of finite inputs whose partial sums stay finite. */
function fsum(values: readonly number[]): number {
    const partials: number[] = [];
    for (let x of values) {
        let i = 0;
        for (let y of partials) {
            if (Math.abs(x) < Math.abs(y)) { const t = x; x = y; y = t; }
            const hi = x + y;
            const lo = y - (hi - x);
            if (lo !== 0) partials[i++] = lo;
            x = hi;
        }
        partials.length = i;
        partials.push(x);
    }
    let n = partials.length;
    if (n === 0) return 0;
    let hi = partials[--n];
    let lo = 0;
    while (n > 0) {
        const x = hi;
        const y = partials[--n];
        hi = x + y;
        lo = y - (hi - x);
        if (lo !== 0) break;
    }
    // round-half-even correction across the remaining partials (as CPython's math.fsum)
    if (n > 0 && ((lo < 0 && partials[n - 1] < 0) || (lo > 0 && partials[n - 1] > 0))) {
        const y = lo * 2;
        const x = hi + y;
        if (y === x - hi) hi = x;
    }
    return hi;
}

/** A finite double as sign x mantissa x 2^exponent, exactly (subnormals included). */
function bitsOf(v: number): { m: bigint; e: number } {
    const view = new DataView(new ArrayBuffer(8));
    view.setFloat64(0, v);
    const hi = view.getUint32(0), lo = view.getUint32(4);
    const expBits = (hi >>> 20) & 0x7ff;
    let m = (BigInt(hi & 0xfffff) << BigInt(32)) | BigInt(lo);
    let e = -1074;
    if (expBits !== 0) { m |= BigInt(1) << BigInt(52); e = expBits - 1075; }
    return { m: hi >>> 31 ? -m : m, e };
}

function bitLength(x: bigint): number {
    return x === BigInt(0) ? 0 : x.toString(2).length;
}

/** The double nearest to num / den x 2^exp2 (round half to even), for integers num and den > 0. */
function ratioToDouble(num: bigint, den: bigint, exp2: number): number {
    if (num === BigInt(0)) return 0;
    const negative = num < BigInt(0);
    const a = negative ? -num : num;
    const one = BigInt(1), two = BigInt(2);
    // E is the exponent of the result's last mantissa bit: 53 significant bits, never below the subnormal floor
    let estimate = bitLength(a) - bitLength(den) + exp2;
    for (;;) {
        const E = Math.max(estimate - 53, -1074);
        const shift = exp2 - E;
        const N = shift >= 0 ? a << BigInt(shift) : a;
        const D = shift >= 0 ? den : den << BigInt(-shift);
        let q = N / D;
        const r = N - q * D;
        if (q >= (one << BigInt(53)) && E > -1074) { estimate++; continue; }
        if (q < (one << BigInt(52)) && E > -1074) { estimate--; continue; }
        if (two * r > D || (two * r === D && (q & one) === one)) q += one;
        // q <= 2^53 is exact as a number; the product is the representable result (or Infinity past the range)
        const half = Math.floor(E / 2);
        const out = (Number(q) * Math.pow(2, half)) * Math.pow(2, E - half);
        return negative ? -out : out;
    }
}

/** The exact rational sum of finite values as num x 2^exp. */
function exactParts(values: readonly number[]): { num: bigint; exp: number } {
    const parts = values.map(bitsOf);
    let exp = Infinity;
    for (const p of parts) if (p.m !== BigInt(0) && p.e < exp) exp = p.e;
    if (exp === Infinity) return { num: BigInt(0), exp: 0 };
    let num = BigInt(0);
    for (const p of parts) if (p.m !== BigInt(0)) num += p.m << BigInt(p.e - exp);
    return { num, exp };
}

/** fsum is exact while no partial can overflow; past that the sum is taken in exact integer arithmetic. */
function fitsFsum(values: readonly number[]): boolean {
    let big = 0;
    for (const v of values) { const a = Math.abs(v); if (a > big) big = a; }
    return big * values.length < Number.MAX_VALUE / 4;
}

/** The correctly rounded sum of finite values; Infinity only when the true sum is beyond the float range. */
export function exactSum(values: readonly number[]): number {
    if (fitsFsum(values)) return fsum(values);
    const { num, exp } = exactParts(values);
    return ratioToDouble(num, BigInt(1), exp);
}

/** Equal-weight mean of finite values: the exact sum divided by n, rounded once ([MAX, -MAX, 0] -> 0;
 *  [1e308, 1e-100, -1e308] -> 1e-100 / 3). Finite whenever the inputs are. */
export function stableMean(values: readonly number[]): number | null {
    if (values.length === 0) return null;
    if (fitsFsum(values)) return fsum(values) / values.length;
    const { num, exp } = exactParts(values);
    return ratioToDouble(num, BigInt(values.length), exp);
}

/** A number format is a percentage when it carries a % outside quoted text and backslash escapes. */
export function isPercentFormat(format: string | undefined): boolean {
    if (!format) return false;
    return /%/.test(format.replace(/"[^"]*"|\\./g, ""));
}

/** The round step at or above raw: 1, 2, 2.5, 5 or 10 times a power of ten. */
export function niceStep(raw: number): number {
    if (!(raw > 0) || !Number.isFinite(raw)) return 1;
    let e = Math.floor(Math.log10(raw));
    if (Math.pow(10, e) > raw) e--;
    if (Math.pow(10, e + 1) <= raw) e++;
    const mag = Math.pow(10, e);
    for (const m of [1, 2, 2.5, 5]) if (raw <= m * mag) return m * mag;
    return 10 * mag;
}

/** A/B axis labels: round values INSIDE the data extent on a step of about a third of the span (top, bottom,
 *  and zero when the extent crosses it); a constant extent labels its value; an extent too narrow to hold a
 *  round value labels its two ends. */
export function axisTicks(lo: number, hi: number): number[] {
    if (lo === hi) return [lo];
    const step = niceStep(hi / 3 - lo / 3);
    const k0 = Math.ceil(lo / step), k1 = Math.floor(hi / step);
    if (!(k0 <= k1) || !Number.isFinite(k0 * step) || !Number.isFinite(k1 * step)) return [hi, lo];
    const out = [k1 * step];
    if (k0 !== k1) out.push(k0 * step);
    if (lo < 0 && hi > 0 && out.indexOf(0) < 0) out.push(0);
    return out;
}

/** C's percent scale top: the share maximum rounded UP to a round step of about a quarter of it. */
export function shareTop(hi: number): number {
    if (!(hi > 0)) return 1;
    const step = niceStep(hi / 4);
    return Math.ceil(hi / step) * step;
}

/** The extent of every finite value given: [min, max], or null when there is none. */
export function quantityExtent(values: readonly number[]): [number, number] | null {
    let lo = Infinity, hi = -Infinity;
    for (const v of values) {
        if (!Number.isFinite(v)) continue;
        if (v < lo) lo = v;
        if (v > hi) hi = v;
    }
    return lo <= hi ? [lo, hi] : null;
}

/** The shared quantity domain for lines (A, B): the extent padded 8% each side, so no observation sits on
 *  a panel edge. Not forced to include zero: a cycle plot compares shapes and levels on one scale. A
 *  constant extent is padded by 10% of its magnitude (1 for zero). Padding that would overflow is halved
 *  until finite. */
export function quantityDomain(values: readonly number[]): [number, number] {
    const ext = quantityExtent(values);
    if (!ext) return [0, 1];
    const [lo, hi] = ext;
    if (lo === hi) {
        // symmetric, and only as far as the float range allows on both sides: a constant at +-MAX_VALUE (or a
        // subnormal whose 10% rounds to zero) keeps a one-value domain, which scaleTo draws mid-panel
        const pad = Math.min(lo === 0 ? 1 : Math.abs(lo) * 0.1, Number.MAX_VALUE - Math.abs(lo));
        return [lo - pad, hi + pad];
    }
    const pad = (hi / 2 - lo / 2) * 0.16;
    // padding past the float range stops at +-MAX_VALUE; the other side keeps its padding
    const a = lo - pad, b = hi + pad;
    return [Number.isFinite(a) ? a : -Number.MAX_VALUE, Number.isFinite(b) ? b : Number.MAX_VALUE];
}

/** Map v in [lo, hi] onto [bottom, top] pixels without overflowing when hi - lo exceeds MAX_VALUE. */
export function scaleTo(v: number, domain: readonly [number, number], bottom: number, top: number): number {
    const [lo, hi] = domain;
    const span = hi - lo, off = v - lo;
    let t: number;
    if (span > 0 && Number.isFinite(span) && Number.isFinite(off)) t = off / span;
    else {
        // the span (or the offset) is beyond the float range: halve both before subtracting
        const hs = hi / 2 - lo / 2;
        t = hs > 0 && Number.isFinite(hs) ? (v / 2 - lo / 2) / hs : NaN;
    }
    // a one-value domain (or anything not computable) draws mid-panel, never on an edge
    if (!Number.isFinite(t)) t = 0.5;
    return bottom + (top - bottom) * t;
}

export function buildCycleModel(input: CycleInput, settings: CycleSettings, labelOf: (raw: unknown, column: CycleColumn) => string): ModelResult {
    const rv = validateRoles(input);
    if (rv.ok === false) return { ok: false, diagnostic: rv.diagnostic, count: rv.count };
    // a dateTime column is read as Dates however the host delivered them (Date, ISO string, epoch number)
    const roles: CycleRoles = { ...rv.roles, row: normaliseColumn(rv.roles.row), bucket: normaliseColumn(rv.roles.bucket) };
    const rawRows = roles.row.values.length;
    if (rawRows === 0) return { ok: false, diagnostic: "noRows", roles };
    if (rawRows > CYCLE_LIMITS.maxRawRows) return { ok: false, diagnostic: "overRows", count: rawRows, roles };

    // Buckets: one per distinct typed key, first-seen order; chronological when every bucket is a valid Date.
    const bucketIndexByKey = new Map<string, number>();
    const buckets: CycleBucket[] = [];
    const rawBucket: number[] = new Array(rawRows);
    let allDates = true;
    for (let i = 0; i < rawRows; i++) {
        const raw = roles.bucket.values[i];
        const tk = typedKey(raw);
        let b = bucketIndexByKey.get(tk.key);
        if (b === undefined) {
            b = buckets.length;
            bucketIndexByKey.set(tk.key, b);
            const label = labelOf(raw, roles.bucket);
            buckets.push({ key: tk.key, label, shortLabel: label, raw, firstSeen: i });
            if (!(tk.kind === "date" && tk.num !== null && Number.isFinite(tk.num))) allDates = false;
        }
        rawBucket[i] = b;
    }
    const chronological = buckets.length > 0 && allDates;
    const order = buckets.map((_, i) => i);
    if (chronological) {
        order.sort((a, b) => ((buckets[a].raw as Date).getTime() - (buckets[b].raw as Date).getTime()) || (buckets[a].firstSeen - buckets[b].firstSeen));
    }
    const position: number[] = new Array(buckets.length);
    order.forEach((b, pos) => { position[b] = pos; });
    const orderedBuckets = order.map(b => buckets[b]);

    // Panels: one per distinct typed row key, first-seen (model) order. Sparse cells: only observed ones.
    interface Acc { key: string; tk: TypedKey; raw: unknown; firstSeen: number; rows: number[]; cells: Map<number, { values: number[]; sources: number[] }> }
    const panelByKey = new Map<string, Acc>();
    const accs: Acc[] = [];
    let excluded = 0;
    let points = 0;
    let rawNegative = 0;
    let rawNonFinite = 0;
    for (let i = 0; i < rawRows; i++) {
        const raw = roles.row.values[i];
        const tk = typedKey(raw);
        let acc = panelByKey.get(tk.key);
        if (!acc) {
            if (accs.length >= CYCLE_LIMITS.maxPanels) {
                // count the full panel set before failing, so the diagnostic states the real number
                const all = new Set<string>();
                for (let j = 0; j < rawRows; j++) all.add(typedKey(roles.row.values[j]).key);
                return { ok: false, diagnostic: "overPanels", count: all.size, roles };
            }
            acc = { key: tk.key, tk, raw, firstSeen: i, rows: [], cells: new Map() };
            panelByKey.set(tk.key, acc);
            accs.push(acc);
        }
        acc.rows.push(i);
        const v = roles.value.values[i];
        if (typeof v !== "number" || !Number.isFinite(v)) {
            excluded++;
            if (typeof v === "number") rawNonFinite++;
            continue;
        }
        if (v < 0) rawNegative++;
        const pos = position[rawBucket[i]];
        let cell = acc.cells.get(pos);
        if (!cell) {
            cell = { values: [], sources: [] };
            acc.cells.set(pos, cell);
            points++;
            if (points > CYCLE_LIMITS.maxPoints) {
                let total = 0;
                const seen = new Set<string>();
                for (let j = 0; j < rawRows; j++) {
                    const vj = roles.value.values[j];
                    if (typeof vj !== "number" || !Number.isFinite(vj)) continue;
                    const k = typedKey(roles.row.values[j]).key + "\u0000" + rawBucket[j];
                    if (!seen.has(k)) { seen.add(k); total++; }
                }
                return { ok: false, diagnostic: "overPoints", count: total, roles };
            }
        }
        cell.values.push(v);
        cell.sources.push(i);
    }
    if (points === 0) return { ok: false, diagnostic: "noObservations", roles };

    // Resolve cells, means, latest; detect overflow (a Sum of finite readings that is not finite).
    const last = orderedBuckets.length - 1;
    const panels: CyclePanel[] = [];
    const domainValues: number[] = [];
    for (const acc of accs) {
        const cells: CycleCell[] = [];
        const observed: number[] = [];
        for (let pos = 0; pos < orderedBuckets.length; pos++) {
            const cell = acc.cells.get(pos);
            const c = cell ? { sum: exactSum(cell.values), mean: stableMean(cell.values) as number, cell } : undefined;
            if (!c) { cells.push({ value: null, count: 0, sources: [] }); continue; }
            const value = settings.bucketAggregation === "mean" ? c.mean : c.sum;
            // only a true overflow: the exact Sum of finite readings is beyond the float range (a Mean never is)
            if (!Number.isFinite(value)) return { ok: false, diagnostic: "overflow", roles };
            cells.push({ value, count: c.cell.values.length, sources: c.cell.sources });
            observed.push(value);
            domainValues.push(value);
        }
        const mean = stableMean(observed);
        if (mean !== null) domainValues.push(mean);
        const latest = cells[last] ? cells[last].value : null;
        const latestBucket = latest !== null ? last : -1;
        let latestMinusMean: number | null = latest !== null && mean !== null ? latest - mean : null;
        // beyond the float range ([-MAX, -MAX, MAX]: 4/3 MAX) the difference has no number to show
        if (latestMinusMean !== null && !Number.isFinite(latestMinusMean)) latestMinusMean = null;
        panels.push({
            key: acc.key, label: acc.tk.kind === "blank" ? "" : labelOf(acc.raw, roles.row), raw: acc.raw, blank: acc.tk.kind === "blank",
            firstSeen: acc.firstSeen, rows: acc.rows, cells, mean, observed: observed.length, latest, latestBucket, latestMinusMean,
        });
    }
    // Partitioned input: every bucket observed in at most one panel (daily dates under weekday panels). A panel's
    // empty buckets are other panels' days, not gaps, so its Latest is its own last observation.
    const perBucket = new Array(orderedBuckets.length).fill(0);
    for (const p of panels) p.cells.forEach((c, j) => { if (c.value !== null) perBucket[j]++; });
    const partitioned = panels.length > 1 && perBucket.every(k => k <= 1) && panels.some(p => p.observed > 1);
    if (partitioned) {
        for (const p of panels) {
            let j = p.cells.length - 1;
            while (j >= 0 && p.cells[j].value === null) j--;
            p.latestBucket = j;
            p.latest = j >= 0 ? p.cells[j].value : null;
            p.latestMinusMean = p.latest !== null && p.mean !== null ? p.latest - p.mean : null;
            if (p.latestMinusMean !== null && !Number.isFinite(p.latestMinusMean)) p.latestMinusMean = null;
        }
    }
    // Panel order: model = the model's sort as the host delivered it (hostRowOrder); ascending/descending by
    // typed key, blank always last.
    let orderSource: CycleModel["orderSource"] = "delivered";
    if (settings.panelOrder === "model") {
        // the host's order shows between rows that share a bucket and follow each other (Text Columns ignored)
        const rowKey: string[] = new Array(rawRows);
        const groupKey: string[] = new Array(rawRows);
        for (let i = 0; i < rawRows; i++) {
            rowKey[i] = typedKey(roles.row.values[i]).key;
            groupKey[i] = typedKey(roles.bucket.values[i]).key;
        }
        const ho = hostRowOrder(panels.map(p => p.key), panels.map(p => p.label), rowKey, groupKey);
        orderSource = ho.source;
        const reordered = ho.order.map(i => panels[i]);
        panels.splice(0, panels.length, ...reordered);
    } else {
        const dir = settings.panelOrder === "descending" ? -1 : 1;
        const tkOf = new Map(accs.map(a => [a.key, a.tk]));
        panels.sort((a, b) => {
            const ta = tkOf.get(a.key) as TypedKey, tb = tkOf.get(b.key) as TypedKey;
            if (ta.kind === "blank" || tb.kind === "blank") return (ta.kind === "blank" ? 1 : 0) - (tb.kind === "blank" ? 1 : 0);
            return dir * compareKeys(ta, tb) || (a.firstSeen - b.firstSeen);
        });
    }

    // C's periods: one per bucket, or the LOCAL calendar month when date buckets are finer than a month (two or
    // more buckets in one month). A period's cell per panel is the Sum of its buckets' values (C needs Sum).
    const monthOf = (b: CycleBucket) => { const d = b.raw as Date; return d.getFullYear() * 12 + d.getMonth(); };
    const months = chronological ? orderedBuckets.map(monthOf) : [];
    const byMonth = chronological && new Set(months).size < orderedBuckets.length;
    const periods: CyclePeriod[] = [];
    if (byMonth) {
        months.forEach((m, j) => {
            const lastP = periods[periods.length - 1];
            if (lastP && lastP.key === "month:" + m) { lastP.buckets.push(j); return; }
            const raw = new Date(Math.floor(m / 12), m % 12, 1);
            const label = labelOf(raw, roles.bucket);
            periods.push({ key: "month:" + m, label, shortLabel: label, raw, buckets: [j], month: true });
        });
    } else {
        orderedBuckets.forEach((b, j) => periods.push({ key: b.key, label: b.label, shortLabel: b.shortLabel, raw: b.raw, buckets: [j], month: false }));
    }
    const periodCells: CycleCell[][] = panels.map(p => periods.map(per => {
        const parts: number[] = [], sources: number[] = [];
        let count = 0;
        for (const j of per.buckets) {
            const c = p.cells[j];
            if (c.value === null) continue;
            parts.push(c.value);
            count += c.count;
            sources.push(...c.sources);
        }
        return { value: parts.length ? exactSum(parts) : null, count, sources: sources.sort((a, b) => a - b) };
    }));

    const completeness: Completeness = input.segment ? "partial" : rawRows >= CYCLE_LIMITS.maxRawRows ? "unverified" : "complete";
    const model: CycleModel = {
        roles, settings, panels, buckets: orderedBuckets, chronological, partitioned, orderSource, periods, periodCells,
        domain: quantityDomain(domainValues), extent: quantityExtent(domainValues) ?? [0, 0], rawRows, excluded,
        rawNegative, rawNonFinite, observedPoints: points, completeness,
        lastBucketLabel: orderedBuckets.length ? orderedBuckets[last].label : null,
        shares: computeShares(periodCells.map(cells => ({ cells })), periods.length, settings, completeness,
            { percent: isPercentFormat(roles.value.format), rawNegative, rawNonFinite }),
    };
    return { ok: true, model };
}

/** C's denominator contract: D_j = sum over every delivered panel of resolved value (i, j). A period's
 *  shares exist only when every delivered panel has an observation there and D_j is representable and above
 *  zero. Refusals, in order: a percentage measure, Mean aggregation, a non-finite raw reading, a negative
 *  raw reading (before aggregation), partial input, capped input. */
export function computeShares(panels: readonly { cells: readonly { value: number | null }[] }[], bucketCount: number, settings: CycleSettings, completeness: Completeness,
    flags: ShareInputFlags = { percent: false, rawNegative: 0, rawNonFinite: 0 }): CycleShares {
    const empty = (state: CycleShares["state"], reason: ShareReason): CycleShares => ({
        state, totals: new Array(bucketCount).fill(null), periodReason: new Array(bucketCount).fill(reason),
        shares: panels.map(() => new Array(bucketCount).fill(null)), meanShare: panels.map(() => null), domain: [0, 1], validPeriods: 0,
        figureBucket: -1,
    });
    if (flags.percent) return empty("nonAdditive", "nonAdditive");
    if (settings.bucketAggregation !== "sum") return empty("needsSum", "mean");
    if (flags.rawNonFinite > 0) return empty("nonFinite", "nonFinite");
    if (flags.rawNegative > 0 || panels.some(p => p.cells.some(c => c.value !== null && c.value < 0))) return empty("negative", "negative");
    if (completeness === "partial") return empty("partial", "partial");
    if (completeness === "unverified") return empty("capped", "capped");
    const totals: (number | null)[] = [];
    const periodReason: ShareReason[] = [];
    for (let j = 0; j < bucketCount; j++) {
        const parts: number[] = [];
        let complete = true;
        for (const p of panels) {
            const v = p.cells[j].value;
            if (v === null) { complete = false; break; }
            parts.push(v);
        }
        if (!complete) { totals.push(null); periodReason.push("incomplete"); continue; }
        const total = exactSum(parts);
        if (!Number.isFinite(total)) { totals.push(null); periodReason.push("overflow"); continue; }
        totals.push(total);
        periodReason.push(total > 0 ? "ok" : "zero");
    }
    const shares = panels.map(p => p.cells.map((c, j) => periodReason[j] === "ok" ? (c.value as number) / (totals[j] as number) : null));
    const meanShare = shares.map(row => stableMean(row.filter((s): s is number => s !== null)));
    let hi = 0;
    for (const row of shares) for (const s of row) if (s !== null && s > hi) hi = s;
    for (const m of meanShare) if (m !== null && m > hi) hi = m;
    const validPeriods = periodReason.filter(r => r === "ok").length;
    return {
        state: validPeriods > 0 ? "ok" : periodReason.indexOf("overflow") >= 0 ? "overflow" : "noValidPeriods",
        totals, periodReason, shares, meanShare, domain: [0, hi > 0 ? hi : 1], validPeriods,
        figureBucket: periodReason.lastIndexOf("ok"),
    };
}
