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
    /** last ordered bucket's value (B's Latest), null when that bucket is a gap */
    latest: number | null;
    /** latest minus mean, null when either is null */
    latestMinusMean: number | null;
}

export type ShareReason = "ok" | "incomplete" | "zero" | "overflow" | "capped" | "partial" | "negative" | "mean" | "nonAdditive" | "nonFinite";

export interface CycleShares {
    /** "ok" when shares can be drawn at all; otherwise the reason every share is suppressed */
    state: "ok" | "nonAdditive" | "needsSum" | "nonFinite" | "negative" | "capped" | "partial" | "overflow" | "noValidPeriods";
    /** per bucket: delivered-category total, or null */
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

export interface CycleModel {
    roles: CycleRoles;
    settings: CycleSettings;
    panels: CyclePanel[];
    buckets: CycleBucket[];
    chronological: boolean;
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

export function buildCycleModel(input: CycleInput, settings: CycleSettings, labelOf: (raw: unknown) => string): ModelResult {
    const rv = validateRoles(input);
    if (rv.ok === false) return { ok: false, diagnostic: rv.diagnostic, count: rv.count };
    const roles = rv.roles;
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
            const label = labelOf(raw);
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
        let latestMinusMean: number | null = latest !== null && mean !== null ? latest - mean : null;
        // beyond the float range ([-MAX, -MAX, MAX]: 4/3 MAX) the difference has no number to show
        if (latestMinusMean !== null && !Number.isFinite(latestMinusMean)) latestMinusMean = null;
        panels.push({
            key: acc.key, label: acc.tk.kind === "blank" ? "" : labelOf(acc.raw), raw: acc.raw, blank: acc.tk.kind === "blank",
            firstSeen: acc.firstSeen, rows: acc.rows, cells, mean, observed: observed.length, latest, latestMinusMean,
        });
    }
    // Panel order: model = first occurrence; ascending/descending by typed key, blank always last.
    if (settings.panelOrder !== "model") {
        const dir = settings.panelOrder === "descending" ? -1 : 1;
        const tkOf = new Map(accs.map(a => [a.key, a.tk]));
        panels.sort((a, b) => {
            const ta = tkOf.get(a.key) as TypedKey, tb = tkOf.get(b.key) as TypedKey;
            if (ta.kind === "blank" || tb.kind === "blank") return (ta.kind === "blank" ? 1 : 0) - (tb.kind === "blank" ? 1 : 0);
            return dir * compareKeys(ta, tb) || (a.firstSeen - b.firstSeen);
        });
    }

    const completeness: Completeness = input.segment ? "partial" : rawRows >= CYCLE_LIMITS.maxRawRows ? "unverified" : "complete";
    const model: CycleModel = {
        roles, settings, panels, buckets: orderedBuckets, chronological,
        domain: quantityDomain(domainValues), extent: quantityExtent(domainValues) ?? [0, 0], rawRows, excluded,
        rawNegative, rawNonFinite, observedPoints: points, completeness,
        lastBucketLabel: orderedBuckets.length ? orderedBuckets[last].label : null,
        shares: computeShares(panels, orderedBuckets.length, settings, completeness,
            { percent: isPercentFormat(roles.value.format), rawNegative, rawNonFinite }),
    };
    return { ok: true, model };
}

/** C's denominator contract: D_j = sum over every delivered panel of resolved value (i, j). A period's
 *  shares exist only when every delivered panel has an observation there and D_j is representable and above
 *  zero. Refusals, in order: a percentage measure, Mean aggregation, a non-finite raw reading, a negative
 *  raw reading (before aggregation), partial input, capped input. */
export function computeShares(panels: readonly CyclePanel[], bucketCount: number, settings: CycleSettings, completeness: Completeness,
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
