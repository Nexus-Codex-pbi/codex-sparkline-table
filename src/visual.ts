"use strict";

import powerbi from "powerbi-visuals-api";
import { limitRows, rowLimitFor } from "./rowLimit";
import { formattingSettings } from "powerbi-visuals-utils-formattingmodel";
import { PaneFormattingService } from "./paneLayout";
import { scaleLinear } from "d3-scale";
import { line, area, curveMonotoneX } from "d3-shape";
import "./../style/visual.less";

import VisualConstructorOptions = powerbi.extensibility.visual.VisualConstructorOptions;
import VisualUpdateOptions = powerbi.extensibility.visual.VisualUpdateOptions;
import IVisual = powerbi.extensibility.visual.IVisual;
import IVisualEventService = powerbi.extensibility.IVisualEventService;
import ILocalizationManager = powerbi.extensibility.ILocalizationManager;
import ISelectionManager = powerbi.extensibility.ISelectionManager;
import ISelectionId = powerbi.visuals.ISelectionId;
import ITooltipService = powerbi.extensibility.ITooltipService;
import VisualTooltipDataItem = powerbi.extensibility.VisualTooltipDataItem;
import DataView = powerbi.DataView;

import { dataViewWildcard } from "powerbi-visuals-utils-dataviewutils";
import { ColorHelper } from "powerbi-visuals-utils-colorutils";

import { VisualFormattingSettingsModel, textAlignFor } from "./settings";
import { toRgba, compositeOver, contrastInk, contrastRatio, surfaceTone } from "./shared/colorHelpers";
import { formatModelNumber, formatModelNumberInUnits } from "./shared/numberFormat";
import { applyHighContrast, HighContrastPalette } from "./shared/highContrast";


// v3 engine (01-18 Task 3) — shared spark grammar (mirrors 01-16
// pbiKpiSparklineCard) + self-referential band tint (no genuine
// target/goal data role, mirrors the 01-16 Callback Card precedent) +
// corner-bracket card signature + row-hover elevation lift.
import { Theme, band, bandColor, accentToken } from "./shared/bandEngine";
import { surfaceTokens, mix } from "./shared/designTokens";
import { applyBorder, resolveBorder } from "./shared/borderSettings";
import { makeCornerBrackets, CardSignatureHandle } from "./shared/cardSignature";
import { applyCardSignature, resolveCardSignature } from "./shared/cardSignatureSettings";
import { resolveCodexTheme, neonColorFor, neonShadow, neonFilter, flareHexFor, forcedInk, forcedChrome, isFxResolved, backgroundColorIsUnset, ResolvedCodexTheme, CodexThemeInput } from "./shared/codexThemeSettings";
import { LicenseGate } from "./shared/licensing";
import { directionColor } from "./shared/bandEngine";
import { buildCycleModel, exactSum, stableMean, formatDateText, isPercentFormat, resolveCycleSettings, CycleColumn, CycleDiagnostic, CycleModel, CycleSettings, CYCLE_LIMITS } from "./cycle";
import { interactivePoints, renderShareBars, renderTableRows, renderWeekdayPanels, panelLabel, CycleMark, CyclePalette, CycleStripe, CycleView, cycleMinimumPlot } from "./cycleRenderers";
import { resolvePad, holdPad, yieldPad, yieldAxis, anyExplicit, cleanSide, CONTENT_PADDING_MAX, Pad } from "./contentPadding";

/** Cycle mode's built-in spacing (the .st-cycle-root stylesheet padding: 8px 12px 6px), the AUTO value of
 *  each Content padding side in Cycle mode. */
const CYCLE_AUTO_PAD: Pad = { top: 8, right: 12, bottom: 6, left: 12 };
/** The least box an empty/setup message keeps when saved Content padding yields: one 14 px italic line of a
 *  few words (the message wraps anywhere, so narrower boxes still show it, just on more lines). */
const EMPTY_MIN = { width: 64, height: 20 };
/** The Trend (sparkline) column's readable minimum width: the column that gives way first in a narrow Table. */
const SPARK_MIN_COLUMN_PX = 48;

/** Live state of the Cycle render (#1139): its marks, their lazily built identities and the inks used to
 *  show selection. Empty whenever the Table path drew last. */
interface CycleState {
    marks: CycleMark[];
    identities: Map<CycleMark, ISelectionId[]>;
    identitiesOf: (mark: CycleMark) => ISelectionId[];
    ring: string;
    pointRing: string;
    hc: boolean;
}

/** Index of the last OBSERVED (non-gap) reading, or -1 when the series is
 *  all gaps (NEXUS cycle-12 §1 — a gap is not a zero). */
function lastObservedIndex(values: (number | null)[]): number {
    for (let i = values.length - 1; i >= 0; i--) {
        if (values[i] != null) return i;
    }
    return -1;
}

/** The last OBSERVED reading, or null when the series is all gaps. */
function lastObserved(values: (number | null)[]): number | null {
    const index = lastObservedIndex(values);
    return index < 0 ? null : (values[index] as number);
}

/** The Δ column's reading (§1/§5): the latest observed point against the mean of the observed points before it,
 *  relative to the baseline's MAGNITUDE. No baseline, a zero or non-finite one yields ratio null (the em dash). */
function trendDelta(values: (number | null)[]): { lastIndex: number; last: number | null; baseline: number | null; ratio: number | null } {
    const lastIndex = lastObservedIndex(values);
    const last = lastIndex < 0 ? null : (values[lastIndex] as number);
    const prior = (lastIndex < 0 ? [] : values.slice(0, lastIndex)).filter((v): v is number => v != null && Number.isFinite(v));
    // Fix round 1 (review High 1): the equal-weight mean of the exact sum (Cycle's stableMean) never overflows on
    // finite readings ([1e308, 1e308] -> 1e308) and never loses a small baseline to cancellation.
    const baseline = stableMean(prior);
    // (last - b) / |b| as always; only when the difference itself overflows ([-1e308 .. 1e308]) it is taken as
    // last / |b| - sign(b). A ratio truly beyond the double range comes out +/-Infinity and is presented by
    // deltaText, never printed raw.
    let ratio: number | null = null;
    if (last != null && baseline != null && baseline !== 0 && Number.isFinite(baseline) && Number.isFinite(last)) {
        const diff = last - baseline;
        ratio = Number.isFinite(diff) ? diff / Math.abs(baseline) : last / Math.abs(baseline) - Math.sign(baseline);
    }
    return { lastIndex, last, baseline, ratio };
}

/** Fix round 1 (review High 1): a finite total beyond the double range (the exact sum of finite readings can be)
 *  has one explicit presentation, never "Infinity" and never a blank. */
const OUT_OF_RANGE_TEXT = (v: number, locale?: string): string => {
    // Sweep 2 (2026-11-23, registered): the digits print through the shared formatter in the report locale
    // (host.locale), so a comma-decimal report reads "> 1,8E+308" (it printed "> 1.8E+308" in every locale).
    const digits = formatModelNumber(Number.MAX_VALUE, "0.0E+0", locale || undefined);
    return v > 0 ? `> ${digits}` : `< \u2212${digits}`;
};

/** Fix round 1 (R4, one divisor): the number-scaling commas of a format (each unquoted comma immediately left of the
 *  decimal point, or closing the section, after a digit placeholder: `#,0,` and `0,,.0`), dropped from every
 *  section, with how many there were in the first. Mirrors the rule src/shared/numberFormat.ts applies (its
 *  scalePowerOf is not exported, and src/shared is not edited in this round). */
function dropScalingCommas(format: string): { format: string; power: number } {
    let power = -1;
    const out = format.split(";").map(section => {
        const raw: boolean[] = [];
        let dot = -1;
        for (let i = 0; i < section.length; i++) {
            const c = section[i];
            if (c === "\\" && i + 1 < section.length) i++;
            else if (c === '"' || c === "'") { const end = section.indexOf(c, i + 1); if (end < 0) return section; i = end; }
            else { raw[i] = true; if (c === "." && dot < 0) dot = i; }
        }
        const anchor = dot < 0 ? section.length : dot;
        let start = anchor;
        while (start > 0 && raw[start - 1] && section[start - 1] === ",") start--;
        const ok = start !== anchor && start > 0 && raw[start - 1] && "0#".indexOf(section[start - 1]) >= 0;
        if (power < 0) power = ok ? anchor - start : 0;
        return ok ? section.slice(0, start) + section.slice(anchor) : section;
    });
    return { format: out.join(";"), power: Math.max(0, power) };
}

/** The Δ pill's text from the change ratio, computed without an overflowing ratio x 100. Ordinary changes print as
 *  they always have (toFixed(1) of the percentage); a percentage of 1E+21 and up prints in E notation from the
 *  ratio's own digits; a ratio beyond the double range prints "more than 1.8E+310%" with its arrow.
 *  Class sweep (2026-11-23, registered): every digit prints through the shared formatter in the report locale
 *  (host.locale), one decimal ("0.0", "0.0E+0" from 1E+21, as the other Codex visuals), so a comma-decimal report
 *  reads "\u25b2 +12,3%". The formatter gets the magnitude only: the arrow and sign are this function's, never doubled. */
function deltaText(ratio: number, locale?: string): string {
    const digits = (v: number, pattern: string) => formatModelNumber(v, pattern, locale || undefined);
    if (ratio === 0) return `${digits(0, "0.0")}%`;
    const up = ratio >= 0;
    const head = `${up ? "\u25b2" : "\u25bc"} ${up ? "+" : "\u2212"}`;
    const mag = Math.abs(ratio);
    // Sweep 2 (2026-11-23, registered): the comparator comes before the sign, "▲ >+1.8E+310%" and
    // "▼ <−1.8E+310%" (it read "▲ +>1.8E+310%" and "▼ −>1.8E+310%").
    if (!Number.isFinite(mag)) return `${up ? "▲ >+" : "▼ <−"}${digits(1.8, "0.0")}E+310%`;
    const pct = mag * 100;
    // Sweep 2 (owner ruling 2026-11-23, registered; as Now vs Then): a change that prints as zero reads exactly as a
    // true zero, "0.0%", with no arrow and no sign, whatever the raw ratio's sign.
    if (deltaPrintsZero(ratio)) return `${digits(0, "0.0")}%`;
    if (Number.isFinite(pct) && pct < 1e21) return `${head}${digits(pct, "0.0")}%`;
    // the ratio's own digits in 0.0E+0, its exponent raised by 2 (x 100 would overflow from 1.8E+306)
    return `${head}${digits(mag, "0.0E+0").replace(/E\+(\d+)$/, (_, e: string) => `E+${Number(e) + 2}`)}%`;
}

/** Whether the Δ pill prints this ratio as zero ("0.0%"): a true zero, or a change under 0.05% that one decimal
 *  rounds away. Decided on Latin digits (en-US), never on a localized glyph; the rounding is the same in every locale. */
function deltaPrintsZero(ratio: number): boolean {
    if (ratio === 0) return true;
    const pct = Math.abs(ratio) * 100;
    return Number.isFinite(pct) && pct < 1e21 && !/[1-9]/.test(formatModelNumber(pct, "0.0", "en-US"));
}

let colourProbe: CanvasRenderingContext2D | null | undefined;
/** A rule may return a colour NAME ("Blue") or short hex; the row painters composite in #rrggbb, so a CSS colour is
 *  normalised through the canvas parser. Anything that does not resolve to an opaque colour returns null. */
function cssColourHex(value: string): string | null {
    const v = value.trim();
    if (/^#[0-9a-f]{6}$/i.test(v)) return v.toLowerCase();
    if (colourProbe === undefined) colourProbe = document.createElement("canvas").getContext("2d");
    if (!colourProbe) return null;
    colourProbe.fillStyle = "#000000";
    colourProbe.fillStyle = v;
    let out = String(colourProbe.fillStyle);
    // Fix round 1 (review High 2): a 4/8-digit hex, rgba() or hsla() with alpha under 1 serialises as rgba(): its
    // colour is kept (transparency is the pane's own slider); a fully transparent value resolves to nothing.
    const rgba = /^rgba\((\d+), (\d+), (\d+), ([\d.]+)\)$/.exec(out);
    if (rgba) {
        if (Number(rgba[4]) <= 0) return null;
        out = "#" + [rgba[1], rgba[2], rgba[3]].map(c => Number(c).toString(16).padStart(2, "0")).join("");
    }
    if (!/^#[0-9a-f]{6}$/i.test(out)) return null;
    // an unparseable value leaves the probe at black: accept black only when it was asked for
    if (out === "#000000") { colourProbe.fillStyle = "#ffffff"; colourProbe.fillStyle = v; if (String(colourProbe.fillStyle) !== "#000000") return null; }
    return out;
}

/** Fix round 1 (review High 2): a colour as read (a static saved value or an fx result) in the #rrggbb every painter,
 *  compositor and contrast test here (and shared toRgba / hexToRGBString) expects. A #rrggbb value is returned
 *  as is (byte-identical renders for hex); any other valid CSS colour (names, rgb(), hsl(), 3/4/8-digit hex) is
 *  converted; a value that is not a colour falls back. */
function colourHex(raw: unknown, fallback: string): string {
    if (typeof raw !== "string") return fallback;
    if (/^#[0-9a-f]{6}$/i.test(raw)) return raw;
    return cssColourHex(raw) ?? fallback;
}

/** Fix round 1 (review High 2): normalise every ColorPicker of the populated model ONCE, at the point the colours
 *  are read, before any comparison, compositing, contrast test or conversion. #rrggbb values are untouched; a
 *  value that is not a colour takes the slice's default (read from a fresh model). */
function normaliseModelColours(model: object, defaults: object): void {
    const seen = new Set<object>();
    const walk = (node: any, dflt: any, depth: number) => {
        if (!node || typeof node !== "object" || seen.has(node) || depth > 4) return;
        seen.add(node);
        for (const key of Object.keys(node)) {
            const v = node[key];
            if (v instanceof formattingSettings.ColorPicker) {
                const raw = (v.value as any)?.value;
                if (typeof raw === "string" && !/^#[0-9a-f]{6}$/i.test(raw)) {
                    const fallback = dflt?.[key]?.value?.value;
                    v.value = { value: colourHex(raw, typeof fallback === "string" ? fallback : raw) };
                }
            } else if (v && typeof v === "object" && !Array.isArray(v)) {
                walk(v, dflt?.[key], depth + 1);
            }
        }
    };
    walk(model, defaults, 0);
}

/** Fix round 1 (review High 2): a copy of a DataViewObjects with every fill ({ solid: { color } }) that is not
 *  #rrggbb converted, for the shared resolvers that re-read objects themselves (src/shared/borderSettings.ts
 *  resolveBorder reads metadata.objects through ColorHelper and hands the raw value to toRgba / hexToRGBString,
 *  which cannot parse a name). Unchanged objects are returned as given. */
function colourSafeObjects<T>(objects: T): T {
    if (!objects || typeof objects !== "object") return objects;
    let changed = false;
    const out: any = {};
    for (const [name, obj] of Object.entries(objects as any)) {
        if (!obj || typeof obj !== "object") { out[name] = obj; continue; }
        const copy: any = { ...(obj as any) };
        for (const [prop, val] of Object.entries(obj as any)) {
            const color = (val as any)?.solid?.color;
            if (typeof color === "string" && !/^#[0-9a-f]{6}$/i.test(color)) {
                const hex = cssColourHex(color);
                if (hex) { copy[prop] = { ...(val as any), solid: { ...(val as any).solid, color: hex } }; changed = true; }
            }
        }
        out[name] = copy;
    }
    return changed ? out : objects;
}

function categoryKey(value: powerbi.PrimitiveValue): string {
    return value instanceof Date ? "date:" + value.getTime() : typeof value + ":" + String(value);
}

function bounded(value: number, fallback: number, min: number, max: number): number {
    return Number.isFinite(value) ? Math.max(min, Math.min(max, value)) : fallback;
}

function normalizedWidths(weights: number[]): number[] {
    const largest = Math.max(...weights);
    const total = weights.reduce((sum, weight) => sum + weight / largest, 0);
    const shares = weights.map(weight => (weight / largest) / total * 100);
    const floor = Math.min(6, 50 / weights.length);
    const flexible = shares.map(share => Math.max(0, share - floor));
    const flexibleTotal = flexible.reduce((sum, share) => sum + share, 0);
    return flexible.map(share => floor + share / flexibleTotal * (100 - floor * weights.length));
}

function readableInk(preferred: string, surface: string): string {
    if (contrastRatio(preferred, surface) >= 4.6) return preferred;
    const best = contrastInk(surface, "#000000", "#ffffff");
    for (let amount = 0.05; amount < 1; amount += 0.05) {
        const candidate = mix(preferred, best, amount);
        if (contrastRatio(candidate, surface) >= 4.6) return candidate;
    }
    return best;
}

/** Fix round 1 (R3): a default MARK (line, dot, min / max tick) painted at `opacity` over `surface` reaches 3:1
 *  against it (aimed at 3.1, so compositor rounding cannot drop it under); otherwise it is mixed toward the
 *  surface's contrast ink in 5% steps. A mark that already reads is returned unchanged. */
function readableMark(preferred: string, surface: string, opacity = 1): string {
    const reads = (c: string) => contrastRatio(compositeOver(c, Math.round((1 - opacity) * 100), surface), surface) >= 3.1;
    if (reads(preferred)) return preferred;
    const best = contrastInk(surface, "#000000", "#ffffff");
    for (let amount = 0.05; amount < 1; amount += 0.05) {
        const candidate = mix(preferred, best, amount);
        if (reads(candidate)) return candidate;
    }
    return best;
}

/** Show Background off (amended 2026-11-16): chrome on the bare page must still separate from what is behind it.
 *  Returns `preferred` when, painted at `opacity` over `surface`, it reaches 1.3:1 (aimed at 1.35, so rounding in
 *  the compositor cannot drop it under); otherwise mixes it toward the surface's contrast ink in 5% steps. */
function visibleChrome(preferred: string, surface: string, opacity = 1): string {
    const reads = (c: string) => contrastRatio(compositeOver(c, Math.round((1 - opacity) * 100), surface), surface) >= 1.35;
    if (reads(preferred)) return preferred;
    const best = contrastInk(surface, "#000000", "#ffffff");
    for (let amount = 0.05; amount < 1; amount += 0.05) {
        const candidate = mix(preferred, best, amount);
        if (reads(candidate)) return candidate;
    }
    return best;
}

/** Rule 3 of the forced-mode contract (#819) — an explicit user ink is GUARDED,
 *  not replaced. Routed through the shared `forcedInk` so the whole suite has
 *  ONE rule: Auto keeps the pane colour verbatim; a forced mode keeps it only
 *  while it still reads >= 4.5:1 on the Codex surface, else falls back to this
 *  surface's own adaptive default — which is what an untouched default (the
 *  `value === defaultValue` sentinel) resolves to in every mode. */
function adaptiveInk(value: string, defaultValue: string, surface: string, codex: ResolvedCodexTheme, keep = false, hostInk?: string,
    set: boolean = value !== defaultValue): string {
    // Owner rule 2026-11-23 (registered SW-forced-text-ink; replaces fix round 3 R3e's verbatim branch): under a
    // forced Light / Dark / Neon an explicitly set TEXT ink (title, header, row label, value; a static swatch or a
    // colour name) is kept while it reads >= 4.5:1 on the surface it is painted on and flipped to that surface's
    // mode ink otherwise, through the shared forcedInk. R3e returned it verbatim, so #101018 on forced Dark stayed
    // dark on dark. A name is judged by its #rrggbb and, when kept, painted exactly as set. Sparkline, band and fx
    // data colours never come through here; callers keep high contrast ahead of this, and `keep` is no longer read
    // (the toggle it carried is withdrawn).
    // Fix round 1 (R2): `set` is the evidence that the author set the colour (presence in the data view objects),
    // kept apart from its value, so a saved colour equal to the pane default counts as set.
    void keep;
    // Show Background off in Automatic: an untouched ink starts from the host palette's foreground (see hostInk).
    const modeDefault = readableInk(hostInk ?? contrastInk(surface, defaultValue, surfaceTokens("dark").text), surface);
    if (codex.mode !== "auto" && set) {
        const judged = cssColourHex(value) ?? value;
        return forcedInk(judged, modeDefault, codex, false, surface) === judged ? value : modeDefault;
    }
    return forcedInk(value, modeDefault, codex, !set, surface);
}

/** One distinct Sparkline Category value — the series is built from these,
 *  not from raw row order (NEXUS cycle-12 §2). */
interface SparkBucket {
    /** identity key: the date's epoch ms, or the trimmed text */
    key: string;
    /** what the Trend header prints for this point */
    label: string;
    /** epoch ms when the host delivered a genuine Date, else null */
    time: number | null;
    /** raw row index of first encounter — the fallback order */
    firstSeen: number;
}

/** Represents a single table row with its measure values and sparkline data */
interface RowData {
    category: string;
    categorySort: string;           // fix round 2 (item D): the sort text stays String(raw), as before
    measureValues: number[];        // aggregated numeric values
    measureCounts: number[];        // count of non-null values (0 = NO observed value)
    textValues: (string | null)[];  // text column values (value at the latest bucket)
    textBucketPos: number[];        // bucket position each textValue came from
    sparkSums: number[];            // per-bucket sum of the sparkline measure
    sparkCounts: number[];          // per-bucket count of non-null readings
    measureObs: number[][];         // fix round 1: observed readings per measure, summed exactly once
    sparkObs: Map<number, number[]>; // fix round 1: observed readings per bucket, summed exactly once (1180.2.4: sparse)
    sparkSparse: Array<[number, number]>; // 1180.2.4: [bucket, exact sum] of observed buckets only, in bucket order
    sparklineValues: (number | null)[]; // one entry per bucket; null = a genuine GAP
    selectionId: ISelectionId | null;
    // Desktop fix round 2 (finding 12): the view carries one data row per Row Category x Sparkline Category, and
    // each data row's identity names BOTH fields, so a table row selects every data row of its Row Category (one
    // identity per raw index), never only the first period's.
    selectionIds: ISelectionId[];
    // Raw dataView row index at first encounter of this row's category —
    // used to resolve the Sparkline Colour fx rule against this row's own
    // per-instance object overrides (rowCatColumn.objects[firstRawIndex]).
    firstRawIndex: number;
}

/** VisualUpdateOptions.viewMode values (powerbi-visuals-api 5.11 ViewMode); a plain object, not an enum. */
const VIEW_MODE = { View: 0, Edit: 1, InFocusEdit: 2 } as const;

export class Visual implements IVisual {
    private target: HTMLElement;
    private container: HTMLElement;
    private eventService: IVisualEventService;
    private selectionManager: ISelectionManager;
    private tooltipService: ITooltipService;
    private localizationManager: ILocalizationManager;
    private formattingSettings: VisualFormattingSettingsModel = new VisualFormattingSettingsModel();
    private formattingSettingsService: PaneFormattingService;
    private host: powerbi.extensibility.visual.IVisualHost;
    private isHighContrast: boolean = false;
    /** The no-room message's font size and muted ink for the current draw (set by the Table and Cycle renders). */
    private noRoomLook: { font: number; ink: string } | null = null;
    private hcForeground: string = "#000000";
    private hcBackground: string = "#ffffff";
    private contextMenuHandler: (e: MouseEvent) => void;
    private backgroundClickHandler: (e: MouseEvent) => void;
    private selectionRows: Array<{ element: HTMLTableRowElement; identity: ISelectionId; identities: ISelectionId[] }> = [];

    // State for the Sparkline Colour fx wiring (TRANS-04) — per-row object
    // overrides live on the raw DataViewCategoryColumn.objects, indexed by
    // each row's firstRawIndex (RowData).
    private rowCatColumnForFx: powerbi.DataViewCategoryColumn | undefined;
    private sparklineColorHelper: ColorHelper | null = null;

    // State for the Measure Text Colour fx wiring (TEXT-02) — same per-row
    // firstRawIndex resolution as sparklineColorHelper above (one rendered
    // row aggregates many raw categorical rows — the Plan 07 aggregated-row
    // gotcha), applied to the numeric value-column TEXT colour.
    private measureTextColorHelper: ColorHelper | null = null;
    // Desktop 2026-11-28 wildcard constant: the row-uniform text inks found for one dataView (see wildcardConstantInk).
    private wildcardInkCache: { dataView: powerbi.DataView | null; inks: Map<string, string> } = { dataView: null, inks: new Map() };

    // Corner-bracket card signature (01-18 Task 3) — attached to
    // `this.target` (never cleared) rather than `this.container` (which
    // this visual fully rebuilds every update via the firstChild-removal
    // loop below), so the bracket elements survive every render.
    private cornerSignature: CardSignatureHandle | null = null;

    private licenseGate: LicenseGate;

    private lastUpdateOptions: VisualUpdateOptions | null = null;

    /** Teardown for an in-flight column drag (NEXUS cycle-12 §12).
     *  A drag's mousemove/mouseup listeners live on `document`, so they outlive
     *  both the table they were created against and the visual itself: a
     *  destroy mid-drag still let mouseup call persistProperties, and a
     *  re-render mid-drag persisted the OLD width vector against the NEW column
     *  shape. Non-null exactly while a drag is outstanding. */
    private cancelDrag: (() => void) | null = null;
    private disposed = false;
    private renderEvents = new AbortController();
    private cycleState: CycleState | null = null;
    /** the mode the last update drew ("cycle" / "table"), so a transient update with no DataView keeps a
     *  Cycle report's empty state Cycle-styled; undefined until the first draw (first load stays main) */
    private lastDrawnMode: "cycle" | "table" | undefined = undefined;


    constructor(options: VisualConstructorOptions) {

        // NO FREE TIER — an unlicensed user gets the whole visual blocked.

        // The check is async, so re-run the last update once it resolves.

        this.licenseGate = new LicenseGate(options.host, () => {

            if (this.lastUpdateOptions) this.update(this.lastUpdateOptions);

        }, "sparkline-table");
        this.formattingSettingsService = new PaneFormattingService();
        this.target = options.element;
        this.host = options.host;
        this.eventService = options.host.eventService;
        this.selectionManager = options.host.createSelectionManager();
        this.selectionManager.registerOnSelectCallback(ids => { this.applySelection(ids); this.applyCycleSelection(ids); });
        this.tooltipService = options.host.tooltipService;
        this.localizationManager = options.host.createLocalizationManager();

        // High contrast detection — resolved through the shared HC rule (§8)
        // so every painted surface in this visual reads from ONE palette
        // resolution instead of each site re-deriving it.
        this.readHighContrast((options.host as any).colorPalette);

        this.container = document.createElement("div");
        this.container.className = "sparkline-table-container";
        if (this.isHighContrast) this.container.style.backgroundColor = this.hcBackground;
        this.target.appendChild(this.container);

        this.target.style.position = "relative";
        this.cornerSignature = makeCornerBrackets(this.target, this.isHighContrast ? this.hcForeground : "#8f8ab8", {
            variant: "cornerBracket",
            mirror: true,
            muted: !this.isHighContrast,
            glowMix: this.isHighContrast ? 0 : undefined
        });

        // Context menu
        this.contextMenuHandler = (e: MouseEvent) => {
            e.preventDefault();
            if (this.disposed || !this.interactionsAllowed()) return;
            const element = (e.target as Element)?.closest("tbody tr");
            // showContextMenu takes ONE identity (powerbi-visuals-api 5.11); the row's first data row is passed.
            const identity = this.selectionRows.find(row => row.element === element)?.identity;
            this.selectionManager.showContextMenu(identity ?? {} as powerbi.extensibility.ISelectionId, { x: e.clientX, y: e.clientY });
        };
        this.target.addEventListener("contextmenu", this.contextMenuHandler);
        this.backgroundClickHandler = (e: MouseEvent) => {
            if (this.disposed || !this.interactionsAllowed() || (e.target as Element)?.closest("table")) return;
            this.selectionManager.clear().then(() => { this.applySelection([]); this.applyCycleSelection([]); });
        };
        this.target.addEventListener("click", this.backgroundClickHandler);
    }

    public update(options: VisualUpdateOptions): void {
        if (this.disposed) return;
        this.renderEvents.abort();
        this.renderEvents = new AbortController();
        this.selectionRows = [];
        // §12 — this render replaces the colgroup and the resize handles an
        // in-flight drag closed over, so that drag cannot be allowed to finish:
        // its mouseup was persisting the OLD width vector against the NEW
        // column shape (five widths for six columns).
        this.cancelDrag?.();
        this.eventService.renderingStarted(options);
        this.lastUpdateOptions = options;

        if (this.licenseGate.blockedThisFrame(options.dataViews)) {
            this.target.style.display = "none";
            this.eventService.renderingFinished(options);
            return;
        }
        this.target.style.display = "";

        try {
            // Refresh high contrast state each update
            this.readHighContrast((this.host as any).colorPalette);

            const dataView: DataView = options.dataViews && options.dataViews[0];
            this.formattingSettings = this.formattingSettingsService.populateFormattingSettingsModel(
                VisualFormattingSettingsModel, dataView
            );
            normaliseModelColours(this.formattingSettings, new VisualFormattingSettingsModel());

            // ─── Dedicated background layer (D-05) ─────────────────────
            // Suite-wide shared Background card (Colour + Transparency,
            // sourced from _shared/formatting/), painted on `this.container`
            // — the outer render root appended directly to options.element
            // — never on the existing row-band colours
            // (tableCardSettings.rowColor/alternateRowColor) or the
            // sparkline colour (sparklineCardSettings.sparklineColor,
            // rendered on each <tr>/<svg>). Applied unconditionally
            // (before the empty-state early return) so an empty-state
            // render also honours it. Its transparency default is
            // overridden to 100 in settings.ts specifically so an OLD
            // saved report (this property never previously existed)
            // renders alpha 0 — pixel-identical to "nothing painted" (D-06).
            const background = this.formattingSettings.background;
            const outerBgHex = background.backgroundColor.value?.value ?? "#ffffff";
            // Show Background off (2026-11-16): the fill is fully transparent and the ladder below reads the
            // surface as unpainted (the report background), so nothing judges ink against a colour never shown.
            const backgroundOff = this.backgroundOff();
            const outerBgTransparencyPct = backgroundOff ? 100 : (background.transparency.value ?? 100);
            this.container.style.backgroundColor = this.isHighContrast
                ? this.hcBackground
                : toRgba(outerBgHex, outerBgTransparencyPct);

            // Clear previous content
            while (this.container.firstChild) {
                this.container.removeChild(this.container.firstChild);
            }
            this.markNoRoom(false);
            this.noRoomLook = null;

            // Cycle plot (#1139): dispatched ahead of every Table prerequisite, so the three-role Cycle input
            // (no Measure / Text Column) is not refused by the Table guard below. Absent or unknown mode is
            // Table; nothing from here down changes for Table.
            this.cycleState = null;
            const cycleCard = this.formattingSettings.cycleSettings;
            const cycleSettings = resolveCycleSettings({
                mode: cycleCard.mode.value?.value, style: cycleCard.style.value?.value,
                panelOrder: cycleCard.panelOrder.value?.value, bucketAggregation: cycleCard.bucketAggregation.value?.value,
                showMean: cycleCard.showMean.value
            });
            if (cycleSettings.mode === "cycle") {
                this.lastDrawnMode = "cycle";
                this.renderCycle(dataView, cycleSettings, options);
                this.eventService.renderingFinished(options);
                return;
            }
            // A transient update with no DataView carries no saved objects, so it reads as Table: after a
            // Cycle draw it keeps a Cycle-worded empty state instead of the Table's field prompt.
            if (!dataView && this.lastDrawnMode === "cycle") {
                this.renderEmpty(this.cycleText("Cycle_Empty_NoData", "No data in this update. The Cycle plot redraws when the report sends data again."), "No data");
                this.eventService.renderingFinished(options);
                return;
            }
            this.lastDrawnMode = "table";

            if (!dataView || !dataView.categorical || !dataView.categorical.categories || !dataView.categorical.values) {
                this.renderEmpty(this.missingFieldsText(dataView) ?? (this.localizationManager.getDisplayName("Visual_Empty_DropFields") || "Drop a Row Category, Sparkline Category, and Measures"), "Add fields");
                this.eventService.renderingFinished(options);
                return;
            }

            const categorical = dataView.categorical;
            const categories = categorical.categories;
            const valueColumns = categorical.values;

            // Find the row category and sparkline category columns
            let rowCatIndex = -1;
            let sparklineCatIndex = -1;

            for (let i = 0; i < categories.length; i++) {
                const roles = categories[i].source.roles;
                if (roles && roles["rowCategory"]) rowCatIndex = i;
                if (roles && roles["sparklineCategory"]) sparklineCatIndex = i;
            }

            if (rowCatIndex < 0 || sparklineCatIndex < 0 || valueColumns.length === 0) {
                this.renderEmpty(this.missingFieldsText(dataView) ?? (this.localizationManager.getDisplayName("Visual_Empty_RequiresFields") || "Requires Row Category, Sparkline Category, and at least one Measure"), "Add fields");
                this.eventService.renderingFinished(options);
                return;
            }

            const rowCatColumn = categories[rowCatIndex];
            const sparklineCatColumn = categories[sparklineCatIndex];
            const numRows = rowCatColumn.values.length;

            // Identify numeric measures, text columns, and sparkline value
            // Text columns can appear in either categories (GroupingOrMeasure as grouping)
            // or values (GroupingOrMeasure as measure), so check both arrays.
            const tableMeasures: powerbi.DataViewValueColumn[] = [];
            const textColsFromValues: powerbi.DataViewValueColumn[] = [];
            const textColsFromCategories: powerbi.DataViewCategoryColumn[] = [];
            let sparklineMeasure: powerbi.DataViewValueColumn | null = null;

            for (let i = 0; i < valueColumns.length; i++) {
                const roles = valueColumns[i].source.roles;
                if (roles && roles["sparklineValue"]) {
                    sparklineMeasure = valueColumns[i];
                }
                if (roles && roles["measures"]) {
                    tableMeasures.push(valueColumns[i]);
                }
                if (roles && roles["textColumns"]) {
                    textColsFromValues.push(valueColumns[i]);
                }
            }

            // Check categories array for text columns placed as groupings
            for (let i = 0; i < categories.length; i++) {
                const roles = categories[i].source.roles;
                if (roles && roles["textColumns"]) {
                    textColsFromCategories.push(categories[i]);
                }
            }

            // Unified text column info for header names and value extraction
            const textColNames: string[] = [
                ...textColsFromCategories.map(c => c.source.displayName),
                ...textColsFromValues.map(c => c.source.displayName)
            ];
            const textColCount = textColNames.length;

            if (tableMeasures.length === 0 && textColCount === 0) {
                this.renderEmpty(this.localizationManager.getDisplayName("Visual_Empty_NeedMeasure") || "Drop at least one Measure or Text Column", "Add fields");
                this.eventService.renderingFinished(options);
                return;
            }

            // Fall back: if no dedicated sparkline role, use last numeric measure
            if (!sparklineMeasure && tableMeasures.length > 0) {
                sparklineMeasure = tableMeasures[tableMeasures.length - 1];
            }
            if (!sparklineMeasure) {
                this.renderEmpty("Add a numeric Measure or Sparkline Value to draw the trend.", "Add fields");
                this.eventService.renderingFinished(options);
                return;
            }

            // Display names never determine aggregation or status semantics.
            const measureFormat: string[] = tableMeasures.map(m => {
                const fmt = m.source.format || "";
                if (fmt.indexOf("%") >= 0) return "percent";
                if (fmt.indexOf(".") >= 0) return "decimal";
                return "integer";
            });
            // The measure's OWN model format string, kept alongside the coarse
            // kind above (NEXUS cycle-12 §3): the kind alone threw away the
            // currency symbol and the required/optional decimal counts, so a
            // `$#,0.00` measure rendered as `6234.6` and a `0.00%` measure —
            // which Power BI stores as a FRACTION — rendered 100x too small.
            const measureFormatString: string[] = tableMeasures.map(m => m.source.format || "");

            // Column display names
            const measureNames = tableMeasures.map(m => m.source.displayName);
            const rowCategoryName = rowCatColumn.source.displayName;

            // ─── Sparkline time buckets (NEXUS cycle-12 §2) ──────────────
            // ORDER AND IDENTITY CONTRACT. The series is built from the
            // Sparkline Category's own distinct values — one bucket per
            // value — instead of pushing one point per raw categorical row:
            //   · two raw rows carrying the SAME date (an extra grouping
            //     differentiating them) aggregate into ONE point, where
            //     before they became two points and skewed the baseline;
            //   · a row missing a date entirely leaves that bucket a GAP
            //     for that row rather than shortening its series, so every
            //     row's points line up on the same time axis.
            // Buckets are ordered CHRONOLOGICALLY when the host delivers
            // genuine Date values. A text Sparkline Category carries no
            // chronology this renderer can read — inferring one from month
            // names would be a heuristic, not a contract — so its delivered
            // order is preserved verbatim, which is also what Power BI's own
            // query sort provides.
            // Same-date aggregation is SUM, matching this visual's existing
            // (and only) aggregation for ordinary numeric measures.
            const bucketByKey = new Map<string, SparkBucket>();
            const bucketOrder: SparkBucket[] = [];
            const rawBucketKey: string[] = new Array(numRows);
            for (let i = 0; i < numRows; i++) {
                const raw = sparklineCatColumn.values[i];
                const time = raw instanceof Date ? raw.getTime() : null;
                const key = categoryKey(raw);
                rawBucketKey[i] = key;
                if (!bucketByKey.has(key)) {
                    const bucket: SparkBucket = {
                        key,
                        label: this.categoryLabel(raw, sparklineCatColumn.source.format),
                        time,
                        firstSeen: i
                    };
                    bucketByKey.set(key, bucket);
                    bucketOrder.push(bucket);
                }
            }
            const chronological = bucketOrder.length > 0
                && bucketOrder.every(b => b.time !== null && Number.isFinite(b.time));
            if (chronological) {
                bucketOrder.sort((a, b) => ((a.time as number) - (b.time as number)) || (a.firstSeen - b.firstSeen));
            }
            const bucketPos = new Map<string, number>();
            bucketOrder.forEach((bucket, index) => bucketPos.set(bucket.key, index));
            const bucketCount = bucketOrder.length;

            // Group data by row category
            // Each row in the categorical is a combination of (rowCategory, sparklineCategory)
            // We group by rowCategory and place each reading in its date bucket
            const rowMap = new Map<string, RowData>();
            const rowOrder: string[] = [];

            for (let i = 0; i < numRows; i++) {
                // fix round 2 (item D): a number prints in its column's format string (String() ignored it)
                const rowRaw = rowCatColumn.values[i];
                // class sweep (registered SW2): with no format string a number prints as Power BI's General
                const rowCat = typeof rowRaw === "number"
                    ? this.categoryLabel(rowRaw, rowCatColumn.source.format) : String(rowRaw ?? "");
                const rowKey = categoryKey(rowCatColumn.values[i]);

                if (!rowMap.has(rowKey)) {
                    const selectionId = this.host.createSelectionIdBuilder()
                        .withCategory(rowCatColumn, i)
                        .createSelectionId();
                    rowMap.set(rowKey, {
                        category: rowCat,
                        categorySort: String(rowCatColumn.values[i] ?? ""),
                        measureValues: new Array(tableMeasures.length).fill(0),
                        measureCounts: new Array(tableMeasures.length).fill(0),
                        textValues: new Array(textColCount).fill(null),
                        textBucketPos: new Array(textColCount).fill(-1),
                        // 1180.2.4 Many Rows: no per-bucket arrays per row while grouping (rows x buckets reached
                        // 30,000 x 30,000); readings are kept sparse and only drawn rows get full-length series.
                        sparkSums: [],
                        sparkCounts: [],
                        measureObs: tableMeasures.map(() => []),
                        sparkObs: new Map<number, number[]>(),
                        sparkSparse: [],
                        sparklineValues: [],
                        selectionId,
                        selectionIds: [],
                        firstRawIndex: i
                    });
                    rowOrder.push(rowKey);
                }

                const row = rowMap.get(rowKey)!;
                row.selectionIds.push(i === row.firstRawIndex ? row.selectionId : this.host.createSelectionIdBuilder()
                    .withCategory(rowCatColumn, i)
                    .createSelectionId());
                const pos = bucketPos.get(rawBucketKey[i]) ?? -1;

                // Accumulate numeric measures. measureCounts is the row's
                // MISSINGNESS record (§1): a count of 0 means no value was
                // ever observed, which is not the same fact as a sum of 0.
                for (let m = 0; m < tableMeasures.length; m++) {
                    const v = tableMeasures[m].values[i] as number;
                    if (typeof v === "number" && Number.isFinite(v)) {
                        row.measureObs[m].push(v);
                        row.measureCounts[m]++;
                    }
                }

                // Capture text column values. "Most recent" means the value at
                // the LATEST bucket in the order contract above (§2) — raw row
                // order is not chronology. Ties within one bucket keep the last
                // raw row, exactly as before.
                let tIdx = 0;
                const takeText = (raw: powerbi.PrimitiveValue, format?: string) => {
                    if (pos >= row.textBucketPos[tIdx]) {
                        row.textValues[tIdx] = raw == null ? null
                            : typeof raw === "number" ? this.categoryLabel(raw, format) : String(raw);
                        row.textBucketPos[tIdx] = pos;
                    }
                };
                for (let t = 0; t < textColsFromCategories.length; t++, tIdx++) {
                    takeText(textColsFromCategories[t].values[i], textColsFromCategories[t].source.format);
                }
                for (let t = 0; t < textColsFromValues.length; t++, tIdx++) {
                    takeText(textColsFromValues[t].values[i], textColsFromValues[t].source.format);
                }

                // Collect the sparkline reading into its date bucket. A null or
                // NaN reading contributes NOTHING (§1): it is not coerced to
                // zero, so "no reading" and "an observed zero" stay distinct.
                const sv = sparklineMeasure.values[i] as number;
                if (pos >= 0 && typeof sv === "number" && Number.isFinite(sv)) {
                    let obs = row.sparkObs.get(pos);
                    if (!obs) row.sparkObs.set(pos, obs = []);
                    obs.push(sv);
                }
            }

            for (const [, row] of rowMap) {
                // Average percentage measures instead of leaving as sum. Fix round 1 (review High 1): the total is
                // the correctly rounded exact sum (Cycle's exactSum: [1e16, 1, -1e16] -> 1, not 0) and the average
                // Cycle's stableMean, so no finite input overflows or cancels to a wrong total.
                for (let m = 0; m < tableMeasures.length; m++) {
                    const obs = row.measureObs[m];
                    row.measureValues[m] = obs.length === 0 ? 0
                        : measureFormat[m] === "percent" ? stableMean(obs) as number : exactSum(obs);
                }
                row.sparkSparse = Array.from(row.sparkObs.entries())
                    .sort((a, b) => a[0] - b[0])
                    .map(([pos, obs]): [number, number] => [pos, exactSum(obs)]);
                row.measureObs = [];
                row.sparkObs = new Map<number, number[]>();
                // Resolve each bucket: an observed reading, or a genuine gap.
                // The leading/trailing ZERO TRIM that used to run here is gone
                // (§1) — it deleted real readings, so [10,20,0] plotted as the
                // identical rising line as [0,10,20] and reported ▲ +100.0%
                // when the series had in fact collapsed to zero.
                // 1180.2.4: until the row limit below, sparklineValues holds the OBSERVED points only, in bucket
                // order. lastObserved and trendDelta(...).ratio (the sort keys) read the same values from it as from
                // the full series with its gaps; the full series is built for the drawn rows only.
                row.sparklineValues = row.sparkSparse.map(entry => entry[1]);
            }

            // Build rows array preserving insertion order
            let rows: RowData[] = rowOrder.map(key => rowMap.get(key)!);

            // Apply sorting
            const tblSettings = this.formattingSettings.tableCardSettings;
            const spkSettings = this.formattingSettings.sparklineCardSettings;
            const sortSettings = this.formattingSettings.sortCardSettings;

            const sortCol = Math.max(0, Math.trunc(sortSettings.sortColumn.value || 0));
            const sortDir = (sortSettings.sortDirection.value.value as string) === "desc" ? -1 : 1;

            // Index law (unchanged for 0 .. N+1+T; finding 7 adds the last): 0 Row Category; 1..N the measures;
            // N+1 the trend's latest reading; N+2 .. N+1+T the text columns; N+2+T the Δ column. Any other
            // index names no column and keeps the data order (every row ties).
            const deltaSortIndex = tableMeasures.length + textColCount + 2;
            const sortValue = (row: RowData): string | number | null => {
                if (sortCol === 0) return row.categorySort.toLowerCase();
                if (sortCol <= tableMeasures.length) {
                    const index = sortCol - 1;
                    return row.measureCounts[index] > 0 ? row.measureValues[index] : null;
                }
                if (sortCol === tableMeasures.length + 1) return lastObserved(row.sparklineValues);
                if (sortCol === deltaSortIndex) return trendDelta(row.sparklineValues).ratio;
                return row.textValues[sortCol - tableMeasures.length - 2]?.toLowerCase() ?? null;
            };
            rows.sort((a, b) => {
                const aVal = sortValue(a), bVal = sortValue(b);
                if (aVal == null || bVal == null) {
                    return aVal == null && bVal == null ? a.firstRawIndex - b.firstRawIndex : aVal == null ? 1 : -1;
                }
                return sortDir * (aVal < bVal ? -1 : aVal > bVal ? 1 : 0) || a.firstRawIndex - b.firstRawIndex;
            });

            // 1180.2.4 Many Rows (src/rowLimit.ts): only the first rows in display order are drawn, then each drawn row
            // gets its full series (one entry per bucket; null = a genuine gap).
            const limited = limitRows(rows, rowLimitFor(bucketCount));
            rows = limited.rows;
            const rowLimitNotice = limited.limited ? { shown: rows.length, total: limited.total } : null;
            for (const row of rows) {
                const series: (number | null)[] = new Array(bucketCount).fill(null);
                for (const [pos, sum] of row.sparkSparse) series[pos] = sum;
                row.sparklineValues = series;
                row.sparkSums = series.map(v => v ?? 0);
            }

            // ─── Conditional formatting (fx) wiring — Sparkline Colour (TRANS-04) ──
            // sparklineCardSettings.sparklineColor already carried a bare
            // `instanceKind: ConstantOrRule` declaration, but with no
            // `selector`/`altConstantSelector` wired it was inert (Pitfall
            // 5). Wired here: a dataViewWildcard selector (so a rule can
            // match this property's instances/totals) + an
            // altConstantSelector bound to the first row's selectionId
            // (the "set for all" swatch edit path), resolved per-row at
            // render via ColorHelper.getColorForMeasure against
            // rowCatColumn.objects[row.firstRawIndex] — same per-instance
            // pattern already proven on pbiProgressBarCard's Fixed Colour /
            // pbiHeatmapMatrix's Zero/Null Colour.
            this.rowCatColumnForFx = rowCatColumn;
            spkSettings.sparklineColor.selector = dataViewWildcard.createDataViewWildcardSelector(
                dataViewWildcard.DataViewWildcardMatchingOption.InstancesAndTotals
            );
            spkSettings.sparklineColor.altConstantSelector = undefined; // card-level constant persistence: swatch edits apply to ALL instances + round-trip into the pane (first-instance binding persisted a row-0-only override); fx rules stay per-instance via the wildcard selector;
            this.sparklineColorHelper = new ColorHelper(
                this.host.colorPalette,
                { objectName: "sparklineSettings", propertyName: "sparklineColor" },
                spkSettings.sparklineColor.value.value
            );

            // ─── fx wiring — Measure Text Colour (TEXT-02) ──────────────
            // Same per-row pattern as Sparkline Colour above: dataViewWildcard
            // selector + altConstantSelector on the first row's selectionId,
            // resolved per-row at render via ColorHelper.getColorForMeasure
            // against rowCatColumn.objects[row.firstRawIndex] — the existing
            // firstRawIndex field (aggregated-row resolution proven in Plan
            // 07), NOT a loop counter. Applies to the numeric value-column
            // TEXT only; sparkline line/dot colour logic is untouched.
            tblSettings.measureTextColor.selector = dataViewWildcard.createDataViewWildcardSelector(
                dataViewWildcard.DataViewWildcardMatchingOption.InstancesAndTotals
            );
            tblSettings.measureTextColor.altConstantSelector = undefined; // card-level constant persistence: swatch edits apply to ALL instances + round-trip into the pane (first-instance binding persisted a row-0-only override); fx rules stay per-instance via the wildcard selector;
            this.measureTextColorHelper = new ColorHelper(
                this.host.colorPalette,
                { objectName: "tableSettings", propertyName: "measureTextColor" },
                tblSettings.measureTextColor.value.value
            );

            // ─── fx wiring — Row Background and Text Color (Desktop fix round 2, findings 5 and 6) ──
            // Both offered fx but were read once, so a rule never reached a row. Same per-row shape as Sparkline
            // Color above: the wildcard selector lets a rule match each data row (its result arrives in
            // rowCatColumn.objects[raw index]), altConstantSelector stays undefined so a swatch pick persists
            // card-level. A per-row object is NOT proof a rule ran: Power BI Desktop (2026-11-28) saves a constant
            // swatch for a wildcard slice as per-instance objects only, the same colour on every row. A per-row colour
            // is painted as the report set it under every Codex mode, except Text Color when every row carries the
            // same one in a forced mode: that is the author's constant and takes the swatch guard (wildcardConstantInk).
            // Fix round 1 (review Medium 3b): Alternate Row Color and Dot Color advertised fx (ConstantOrRule) without a
            // selector, so a rule could not reach a row; they get the same wildcard selector and per-row resolution.
            for (const slice of [tblSettings.rowColor, tblSettings.textColor, tblSettings.alternateRowColor, spkSettings.dotColor]) {
                slice.selector = dataViewWildcard.createDataViewWildcardSelector(
                    dataViewWildcard.DataViewWildcardMatchingOption.InstancesAndTotals
                );
                slice.altConstantSelector = undefined;
            }
            const rowFxColour = (objects: powerbi.DataViewObjects | undefined, property: "rowColor" | "textColor" | "alternateRowColor" | "dotColor"): string | null => {
                const objectName = property === "dotColor" ? "sparklineSettings" : "tableSettings";
                const value = (objects as any)?.[objectName]?.[property];
                if (value === undefined) return null;
                const pane = property === "dotColor" ? spkSettings.dotColor.value.value : tblSettings[property].value.value;
                const hex = new ColorHelper(this.host.colorPalette, { objectName, propertyName: property },
                    pane).getColorForMeasure(objects, property);
                return typeof hex === "string" && hex ? cssColourHex(hex) : null;
            };

            // Theme-source ladder (Neil 2026-07-14 "the colour switch doesn't
            // work"): the VISIBLE surface governs light/dark so changing the
            // Background flips the whole table — not just the Row Color. Order:
            //   1. a painted visual Background (transparency < 100) → its hex
            //   2. else a user-set Row Color (≠ white sentinel) → that
            //   3. else the report-theme palette background
            //   4. else the white sentinel
            const rowColorRaw = tblSettings.rowColor.value.value;
            // Fix round 1 (R2): a colour counts as set when the report saved it (presence in the data view's objects),
            // even when it equals the pane default; the resolved value is kept apart from that evidence.
            const tableSet = (property: string): boolean =>
                (dataView.metadata?.objects?.tableSettings as Record<string, unknown> | undefined)?.[property] !== undefined;
            const rowUserSet = tableSet("rowColor") || rowColorRaw !== "#ffffff";
            const bgPainted = (outerBgTransparencyPct ?? 100) < 100;
            const reportThemeBg = (this.host.colorPalette as any)?.background?.value as string | undefined;
            let visibleBackground = compositeOver(outerBgHex, outerBgTransparencyPct, reportThemeBg ?? "#ffffff");
            const governingBg = !bgPainted && rowUserSet
                ? compositeOver(rowColorRaw, tblSettings.rowTransparency.value ?? 0, visibleBackground)
                : visibleBackground;
            const autoTheme: Theme = surfaceTone(this.isHighContrast ? this.hcBackground : governingBg);

            // ─── Nexus Codex Theme (#819) ───────────────────────────────
            // ONE mode switch ABOVE the ladder resolved immediately above —
            // this is the visual's only theme derivation, so it is the only
            // place the resolver is called and the single object below is
            // routed through every renderer (rows, sparks, signature).
            //   Auto  — returns exactly the ladder's own answer: same theme,
            //           same fill, same transparency. Zero pixel change.
            //   Dark/Light/Neon — the Codex card token is painted at the
            //           card's own Surface Transparency INSTEAD of the user's
            //           Background colour, and the forced token set governs
            //           the table's surfaces (container, header, rows) and
            //           the text inks. Accent, band, spark and fx colours
            //           stay the user's.
            // High contrast already collapsed to Auto inside the resolver —
            // no HC branch is added here.
            const codexIn: CodexThemeInput = {
                hcActive: this.isHighContrast,
                autoTheme,
                autoBgHex: outerBgHex,
                autoTransparencyPct: outerBgTransparencyPct,
                behindHex: reportThemeBg ?? "#ffffff",
                autoBgIsUnset: this.autoBgIsUnset(dataView.metadata?.objects, outerBgTransparencyPct),
            };
            const codex = this.onPage(resolveCodexTheme(this.formattingSettings.codexTheme, codexIn), codexIn);
            const theme: Theme = codex.theme;
            const inkOverride = codex.mode !== "auto";
            // fix round 3 (R3e): a colour the author set is drawn verbatim in every forced mode (it was replaced when
            // low contrast unless Keep report colours was on; the toggle is removed)
            const keepInks = this.formattingSettings.codexTheme.currentMode() !== "auto";
            if (Visual.followsReportTheme(codex, codexIn)) {
                // Rule 1 fired: Automatic paints the Dark card at the author's transparency, and that card is the
                // surface every ink, row and chrome colour below is judged against (theme is "dark", so the D-16
                // ladder takes the dark tokens exactly as it does on any dark Background).
                visibleBackground = codex.surfaceHex;
                this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);
            }
            if (inkOverride) {
                // The Codex surface replaces the user's Background as BOTH the
                // painted container fill and the surface every ink below is
                // judged against (rows composite over it at Row Transparency).
                visibleBackground = codex.surfaceHex;
                // (Show Background off never reaches here: onPage resolves every mode as Automatic on the page.)
                this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);
            }
            const hostInk = this.hostInk(codex);

            // D-16 adaptive sweep: untouched LIGHT-theme defaults swap to dark
            // tokens on a dark surface so nothing is invisible. HC wins; a
            // user-set colour is honoured verbatim — EXCEPT under a forced
            // Codex mode, where the surface belongs to the mode and a pane
            // colour chosen for another surface is treated as the default.
            // Rule 2 of the forced-mode contract (#819): these are CHROME
            // fills — the header band and the row/alternate-row surfaces — not
            // data. Under a forced mode they take the MODE's own surface token
            // rather than a fill authored for the other tone (the warm
            // #f8f6f0 / #faf9f5 light defaults). Auto is untouched.
            //
            // GUARDED (pass 2, Neil's second decision): every one of these three
            // fills has a PICKER behind it, so the forced mode no longer seizes
            // it outright — shared forcedChrome() keeps an explicitly chosen
            // fill that still SEPARATES from the mode's surface (>= 1.3:1) and
            // falls to the mode token only when it would vanish into it. The
            // call is made inside the inkOverride branch, never around it:
            // forcedChrome's own Auto path returns the user's hex verbatim,
            // which would destroy the D-16 ladder below (an UNTOUCHED light
            // default must still swap to the dark token on a dark surface).
            const dk = surfaceTokens("dark");
            const tok = surfaceTokens(theme);
            const adapt = (userHex: string, defHex: string, tokenKey: "card" | "canvas", set: boolean = userHex !== defHex): string => {
                // fix round 3 (R3e): a set fill passes the chrome guard verbatim too, not only the ink guard
                if (inkOverride) return keepInks && set ? userHex : forcedChrome(userHex, tok[tokenKey], codex, !set);
                return (!set && theme === "dark") ? dk[tokenKey] : userHex;
            };

            // Retrieve settings values, applying high contrast overrides
            const headerBg = this.isHighContrast ? this.hcBackground
                : adapt(tblSettings.headerBackground.value.value, "#f8f6f0", "card", tableSet("headerBackground"));
            const headerTextColor = this.isHighContrast ? this.hcForeground
                : adaptiveInk(tblSettings.headerTextColor.value.value, "#333333", headerBg, codex, keepInks, hostInk, tableSet("headerTextColor"));
            // Rows follow the surface: an explicit Row Color is honoured; else
            // the rows go dark on a dark background (so the whole table adapts,
            // not just the text) and stay white on light (D-06 parity).
            // A forced Codex mode owns this surface too — the rows ARE the
            // card face on a table, so an opaque white Row Color would hide
            // the Codex surface the mode just painted on the container.
            // Guarded like the other two (pass 2): rowUserSet IS this picker's
            // "not at its default" sentinel (:594), so a deliberately chosen row
            // fill survives a forced mode when it separates from the surface.
            const rowColor = this.isHighContrast ? this.hcBackground
                : (inkOverride ? (keepInks && rowUserSet ? rowColorRaw : forcedChrome(rowColorRaw, tok.card, codex, !rowUserSet))
                    : (rowUserSet ? rowColorRaw : (theme === "dark" ? dk.card : "#ffffff")));
            const altRowSet = tableSet("alternateRowColor") || tblSettings.alternateRowColor.value.value !== "#faf9f5";
            const altRowColor = this.isHighContrast ? this.hcBackground
                : adapt(tblSettings.alternateRowColor.value.value, "#faf9f5", "canvas", altRowSet);

            const bandTintValueEnabled = tblSettings.bandTintValue?.value ?? true;
            const bandTintDotEnabled = spkSettings.bandTintDot?.value ?? true;
            const rowTransparencyPct = tblSettings.rowTransparency.value ?? 0;
            const fontSize = bounded(tblSettings.fontSize.value, 12, 8, 72);
            this.noRoomLook = { font: fontSize, ink: this.isHighContrast ? this.hcForeground : readableInk(tok.muted, visibleBackground) };
            const rowHeight = bounded(tblSettings.rowHeight.value, 32, 12, 300);
            const showGrid = tblSettings.showGridLines.value;

            const spkHeight = bounded(spkSettings.sparklineHeight.value, 24, 8, 300);
            const spkType = spkSettings.sparklineType.value.value as string;
            const spkTransparencyPct = spkSettings.sparklineTransparency.value ?? 0;
            const showDot = spkSettings.showDot.value;
            const dotColor = this.isHighContrast ? this.hcForeground : spkSettings.dotColor.value.value;
            const dotSet = dataView.metadata?.objects?.sparklineSettings?.dotColor !== undefined;
            const lineWidth = bounded(spkSettings.lineWidth.value, 1.5, 0.5, Math.min(12, spkHeight / 2));

            // Per-surface text treatment (TEXT-01) — each composite's Font
            // Size 0 = "follow the shared Font Size" (D-06: an old report's
            // customised shared size still governs every cell at defaults);
            // bold-off falls back to each surface's own pre-existing
            // hardcoded weight (header 600, category-cell 500, measure 400).
            const defaultFamily = "Segoe UI, Tahoma, Geneva, Verdana, sans-serif";
            const rowLabelFamily = tblSettings.rowLabelFontFamily?.value || defaultFamily;
            const rowLabelSize = (tblSettings.rowLabelFontSize?.value || 0) > 0 ? bounded(tblSettings.rowLabelFontSize.value, fontSize, 8, 72) : fontSize;
            const rowLabelWeight = this.weightFor(tblSettings.rowLabelBold?.value, "500");
            const rowLabelStyle = tblSettings.rowLabelItalic?.value ? "italic" : "normal";
            const rowLabelDecoration = tblSettings.rowLabelUnderline?.value ? "underline" : "none";

            const valueFamily = tblSettings.valueFontFamily?.value || defaultFamily;
            const valueSize = (tblSettings.valueFontSize?.value || 0) > 0 ? bounded(tblSettings.valueFontSize.value, fontSize, 8, 72) : fontSize;
            const valueWeight = this.weightFor(tblSettings.valueBold?.value, "400");
            const valueStyle = tblSettings.valueItalic?.value ? "italic" : "normal";
            const valueDecoration = tblSettings.valueUnderline?.value ? "underline" : "none";

            const headerFamily = tblSettings.headerFontFamily?.value || defaultFamily;
            const headerSize = (tblSettings.headerFontSize?.value || 0) > 0 ? bounded(tblSettings.headerFontSize.value, fontSize, 8, 72) : fontSize;
            const headerWeight = this.weightFor(tblSettings.headerBold?.value, "400");
            const headerAlign = String(tblSettings.headerAlign?.value?.value ?? "auto");
            const headerStyle = tblSettings.headerItalic?.value ? "italic" : "normal";
            const headerDecoration = tblSettings.headerUnderline?.value ? "underline" : "none";

            // ─── Custom in-iframe Title (TITLE-01, shared v2 standard) ──
            // Render gate: showTitle && titleText (render-nothing default —
            // showTitle defaults false, D-06). textContent only — no
            // HTML-string injection (cert + XSS). Appended to the container
            // ahead of the table, so contextmenu bubbles to the existing
            // target listener (no new dead zone).
            const titleFmt = this.formattingSettings.titleSettings;
            if (titleFmt?.showTitle?.value && titleFmt?.titleText?.value) {
                const titleEl = document.createElement("div");
                titleEl.className = "sparkline-table-title";
                titleEl.textContent = String(titleFmt.titleText.value);
                titleEl.style.fontFamily = titleFmt.titleFontFamily?.value || "Segoe UI, sans-serif";
                titleEl.style.fontSize = `${titleFmt.titleFontSize?.value ?? 14}px`;
                titleEl.style.fontWeight = this.weightFor(titleFmt.titleBold?.value, "400");
                titleEl.style.fontStyle = titleFmt.titleItalic?.value ? "italic" : "normal";
                titleEl.style.textDecoration = titleFmt.titleUnderline?.value ? "underline" : "none";
                titleEl.style.textAlign = textAlignFor(titleFmt.titleAlign?.value as string);
                // Adaptive default (D-16 sentinel): untouched shared-Title navy
                // swaps to the dark text token on dark surfaces.
                const setTitle = titleFmt.titleColor?.value?.value || "#1a1a2e";
                const adaptiveTitle = adaptiveInk(setTitle, "#1a1a2e", visibleBackground, codex, keepInks, hostInk);
                titleEl.style.color = this.isHighContrast
                    ? this.hcForeground
                    : adaptiveTitle;
                titleEl.style.padding = "8px 12px 4px";
                this.container.appendChild(titleEl);
            }

            // Apply grid class
            this.container.className = "sparkline-table-container " + (showGrid ? "grid-lines" : "no-grid-lines");

            // Side Padding (Neil 2026-09-14): the left/right inset was a hardcoded
            // 16px in visual.less, so the outer edges could not be tightened even
            // though interior columns are resizable. Inline style overrides the
            // stylesheet; 16 is the shipped default so saved reports do not move.
            const sidePad = Math.max(0, Math.min(40, Number(tblSettings.sidePadding.value ?? 16)));
            // The outer grab handles move the TABLE'S OWN EDGE rather than
            // trading width with a neighbour (Neil 2026-09-14: "I shift an outer
            // handle and it moves the next column"). With table-layout:fixed and
            // width:100% the column percentages always total 100, so shrinking
            // the outermost column HAS to grow another one — the edge can only
            // come in by insetting the table. These persist per side; unset
            // falls back to the symmetric Side Padding control.
            const resizeObj = dataView.metadata?.objects?.columnResize as
                { insetLeft?: number; insetRight?: number } | undefined;
            let insetLeft = Math.max(0, Math.min(400, Number(resizeObj?.insetLeft ?? sidePad)));
            let insetRight = Math.max(0, Math.min(400, Number(resizeObj?.insetRight ?? sidePad)));
            // Content padding (2026-11-16): a saved side REPLACES the automatic value above (left/right) or
            // the Table's 0 (top/bottom); an unset side keeps it, so a report without the object is unchanged.
            // Top/bottom move the table's scroll viewport in from the card edges: the container keeps painting
            // edge to edge (background, border) and an inner viewport scrolls, so rows never scroll through
            // the top/bottom padding strip. That viewport exists only when top or bottom is saved.
            const tablePad = holdPad(resolvePad(dataView.metadata?.objects?.contentPadding as Record<string, unknown> | undefined,
                { top: 0, right: insetRight, bottom: 0, left: insetLeft }), this.strokeClearance(this.settingsBorderWidth(dataView)));
            insetLeft = tablePad.pad.left;
            insetRight = tablePad.pad.right;
            let padTop = tablePad.pad.top;
            let padBottom = tablePad.pad.bottom;
            const padVertical = tablePad.explicit.top || tablePad.explicit.bottom;
            const applyInsets = () => {
                this.container.style.paddingLeft = `${insetLeft}px`;
                this.container.style.paddingRight = `${insetRight}px`;
                if (padVertical) {
                    this.container.style.paddingTop = `${padTop}px`;
                    this.container.style.paddingBottom = `${padBottom}px`;
                }
            };
            let contentHost: HTMLElement = this.container;
            if (padVertical) {
                this.container.style.overflow = "hidden";
                const viewport = document.createElement("div");
                viewport.className = "st-content-viewport";
                while (this.container.firstChild) viewport.appendChild(this.container.firstChild);
                this.container.appendChild(viewport);
                contentHost = viewport;
            } else {
                // a previous render with a saved top/bottom left these inline; without one they are not set
                this.container.style.removeProperty("padding-top");
                this.container.style.removeProperty("padding-bottom");
                this.container.style.removeProperty("overflow");
            }
            applyInsets();

            // §8 — the resize handle's hover tint is the last painted surface
            // that lives in the stylesheet; hand it the palette's foreground so
            // no literal colour reaches the DOM in high contrast.
            if (this.isHighContrast) {
                this.container.style.setProperty("--codex-resize-hover", this.hcForeground);
            } else {
                this.container.style.removeProperty("--codex-resize-hover");
            }

            // Build the table. Desktop fix round 2 (findings 1-4, 9, 10; owner rule): the root and its ancestors
            // never scroll. The title and the header stay put and only the table body scrolls, vertically for rows
            // and horizontally for columns, so the header is its own table in a clip box that tracks the body's
            // horizontal position. Both tables share the colgroup widths and the min-width floor, so the columns
            // line up; the grid role sits on the wrapper that owns both.
            const grid = document.createElement("div");
            grid.className = "st-grid";
            grid.setAttribute("role", "grid");
            grid.setAttribute("aria-label", rowCategoryName);
            grid.setAttribute("aria-multiselectable", "true");
            const headWrap = document.createElement("div");
            headWrap.className = "st-table-head";
            const bodyWrap = document.createElement("div");
            bodyWrap.className = "st-table-body";
            const headTable = document.createElement("table");
            headTable.setAttribute("role", "presentation");
            headTable.style.tableLayout = "fixed";
            headTable.style.width = "100%";
            const table = document.createElement("table");
            table.setAttribute("role", "presentation");
            table.style.tableLayout = "fixed";
            table.style.width = "100%";

            // Column widths (Neil 2026-07-15). DEFAULT = computed auto layout:
            // Trend wide, values legible, Δ slim, sums to 100. These can be
            // click-and-drag resized (handles added on the header below); a drag
            // persists the new widths via persistProperties, and they override
            // the defaults on the next render. DOM/column order:
            //   cat · spark · [measures] · [text] · Δ
            const valueColCount = tableMeasures.length + textColCount;
            const catW = 16;
            const deltaW = 10;
            const perValue = valueColCount > 0 ? Math.min(20, Math.max(13, 44 / valueColCount)) : 0;
            const spkW = Math.max(20, 100 - catW - deltaW - perValue * valueColCount);
            const defaultWidths: number[] = [catW, spkW];
            for (let m = 0; m < tableMeasures.length; m++) defaultWidths.push(perValue);
            for (let t = 0; t < textColCount; t++) defaultWidths.push(perValue);
            defaultWidths.push(deltaW);

            let widths = normalizedWidths(defaultWidths);
            try {
                const rawWidths = (dataView.metadata?.objects?.columnResize as { widths?: string } | undefined)?.widths;
                if (typeof rawWidths === "string" && rawWidths) {
                    const parsed = JSON.parse(rawWidths);
                    if (Array.isArray(parsed) && parsed.length === defaultWidths.length
                        && parsed.every((n) => typeof n === "number" && Number.isFinite(n) && n > 0)) {
                        widths = normalizedWidths(parsed as number[]);
                    }
                }
            } catch { /* bad persisted value — fall back to defaults */ }

            const colgroup = document.createElement("colgroup");
            const headColgroup = document.createElement("colgroup");
            const cols: HTMLElement[] = [];
            const headCols: HTMLElement[] = [];
            for (let i = 0; i < widths.length; i++) {
                const col = document.createElement("col");
                col.style.width = widths[i] + "%";
                colgroup.appendChild(col);
                cols.push(col);
                const headCol = document.createElement("col");
                headCol.style.width = widths[i] + "%";
                headColgroup.appendChild(headCol);
                headCols.push(headCol);
            }
            const setColWidth = (index: number, width: number) => {
                cols[index].style.width = width + "%";
                headCols[index].style.width = width + "%";
            };
            headTable.appendChild(headColgroup);
            table.appendChild(colgroup);

            // Header
            const thead = document.createElement("thead");
            const headerRow = document.createElement("tr");
            headerRow.setAttribute("role", "row");

            // Build headers with matching alignment classes
            const addTh = (text: string, className: string) => {
                const th = document.createElement("th");
                th.setAttribute("role", "columnheader");
                th.textContent = text;
                th.title = text;
                th.className = className;
                th.style.backgroundColor = headerBg;
                th.style.color = headerTextColor;
                // Header text treatment (TEXT-01) — size 0 follows the
                // shared Font Size; bold-off rests on pre-existing 600.
                th.style.fontSize = headerSize + "px";
                th.style.fontFamily = headerFamily;
                th.style.fontWeight = headerWeight;
                th.style.fontStyle = headerStyle;
                th.style.textDecoration = headerDecoration;
                th.style.height = rowHeight + "px";
                // Header Alignment override (Neil 2026-09-14). "auto" leaves the
                // stylesheet's per-column rule alone — labels left, measures
                // right, trend centred — which is what every saved report has.
                if (headerAlign !== "auto") th.style.textAlign = headerAlign;
                // Scorecard-board header treatment (Neil 2026-07-15): muted
                // uppercase micro-tracking — the "METRIC · NOW · Δ" eyebrow look.
                th.style.textTransform = "uppercase";
                th.style.letterSpacing = "0";
                // §8 — the header rule's fixed #e0ddd4 / #d0cdc4 separator is a
                // painted surface and must resolve from the palette in HC.
                // Rule 2 (#819) — it is also CHROME, so a forced mode re-tones
                // it to that mode's border token instead of the stylesheet's
                // warm grey, which is authored for the light tone.
                if (this.isHighContrast) {
                    th.style.borderBottomColor = this.hcForeground;
                } else if (inkOverride) {
                    th.style.borderBottomColor = tok.border;
                } else if (backgroundOff) {
                    // fill off: the header rule must still read on the header band (stylesheet #d0cdc4)
                    th.style.borderBottomColor = visibleChrome("#d0cdc4", headerBg);
                }
                headerRow.appendChild(th);
            };

            addTh(rowCategoryName, "category-cell");
            // Trend header states the timeframe (Neil 2026-07-15) — the first→
            // last distinct Sparkline Category label, e.g. "Trend · Jan–Jun".
            const trendBase = this.localizationManager.getDisplayName("Visual_Header_Trend") || "Trend";
            // Labels come from the ORDERED buckets (§2), so the header states
            // the period's true first→last endpoints rather than the first and
            // last text the raw rows happened to mention. Date buckets carry a
            // locale-formatted label: a native Date stringified raw produced a
            // 1155px header string inside a 329px column.
            const spkCatLabels: string[] = bucketOrder.map(b => b.label).filter(label => label !== "");
            const trendHeader = spkCatLabels.length > 1
                ? `${trendBase} · ${spkCatLabels[0]}–${spkCatLabels[spkCatLabels.length - 1]}`
                : trendBase;
            addTh(trendHeader, "sparkline-cell");
            for (let m = 0; m < tableMeasures.length; m++) {
                addTh(measureNames[m], "measure-cell");
            }
            for (let t = 0; t < textColCount; t++) {
                addTh(textColNames[t], "category-cell");
            }
            addTh("Δ", "measure-cell");
            thead.appendChild(headerRow);
            headTable.appendChild(thead);

            // ─── Click-and-drag column resize (Neil 2026-07-15) ─────────────
            // A thin handle on each header cell's right border; dragging trades
            // width between that column and its right neighbour (min 6% each,
            // pair sum preserved so the table always totals 100). On release
            // the new widths persist via persistProperties and override the
            // computed defaults next render. stopPropagation keeps the drag off
            // the header's sort/click + the row context menu.
            const liveWidths = widths.slice();
            let minimumColumnWidths: number[] = [];
            // Desktop fix round 3 (findings 1-3): on a card too small for a horizontal scrollbar, columns are shed
            // (fitTableBody); a shed column leaves the floor, and a lone label column has none (it ellipsises).
            let shownColumns: boolean[] | null = null;
            const fitTable = () => {
                // The table's true floor is the SUM of the per-column minimums —
                // the width at which every column can still show its content.
                // It used to be max(minimum[i] * 100 / liveWidths[i]), which
                // divides by a percentage: shrink one column to 6% and a 100px
                // column demanded a 1667px table, so narrowing the card pushed
                // every other column off to the right and they read as vanished
                // (Neil 2026-09-14). Proportions still hold above the floor;
                // below it the card scrolls, which is what 1180.2.2 wants.
                const shown = shownColumns;
                table.style.minWidth = shown && shown.filter(Boolean).length === 1 ? "0px" : Math.ceil(
                    minimumColumnWidths.reduce((sum, minimum, index) => sum + (shown && !shown[index] ? 0 : minimum), 0)
                ) + "px";
                headTable.style.minWidth = table.style.minWidth;
                syncHead();
            };
            // The header clip box is exactly as wide as the body's visible width (a vertical scrollbar sits beside
            // the rows only), so both tables resolve to the same width, and it follows the body's horizontal scroll.
            // Δ pill clip fix (certified bug, registered change): a column's width is max(its percent share, its
            // measured minimum) of the table's real width; the width left after the columns held at their minimum
            // is shared by the others in proportion to their shares. Percentages alone left the 10% Δ column
            // narrower than its pill between 552 and 800 px. No column below its minimum = the shares exactly as
            // before (no new width is written). A change after the sparks are drawn redraws them at the new width.
            let redrawSparks: (() => void) | null = null;
            const distributeWidths = () => {
                const shown = shownColumns;
                const idx = liveWidths.map((_w, i) => i).filter(i => !shown || shown[i]);
                if (idx.length <= 1 || minimumColumnWidths.length !== liveWidths.length) return;
                const tableW = Math.max(parseFloat(table.style.minWidth) || 0, bodyWrap.clientWidth);
                if (!(tableW > 0)) return;
                const share = idx.map(i => Math.max(0, liveWidths[i]));
                const mins = idx.map(i => minimumColumnWidths[i] ?? 0);
                const pinned = idx.map(() => false);
                let w: number[] = share;
                for (let pass = 0; pass <= idx.length; pass++) {
                    const free = tableW - mins.reduce((sum, m, k) => sum + (pinned[k] ? m : 0), 0);
                    const denom = share.reduce((sum, v, k) => sum + (pinned[k] ? 0 : v), 0);
                    w = idx.map((_i, k) => pinned[k] ? mins[k] : (denom > 0 ? share[k] / denom * free : 0));
                    let grew = false;
                    w.forEach((v, k) => { if (!pinned[k] && v < mins[k] - 0.01) { pinned[k] = true; grew = true; } });
                    if (!grew) break;
                }
                const pct = pinned.some(Boolean) ? w.map(v => v / tableW * 100) : idx.map(i => liveWidths[i]);
                if (idx.every((i, k) => cols[i].style.width === pct[k] + "%" && headCols[i].style.width === pct[k] + "%")) return;
                idx.forEach((i, k) => setColWidth(i, pct[k]));
                if (redrawSparks) redrawSparks();
            };
            const syncHead = () => {
                distributeWidths();
                headWrap.style.width = bodyWrap.clientWidth + "px";
                headWrap.scrollLeft = bodyWrap.scrollLeft;
            };
            const persistWidths = () => {
                const rounded = liveWidths.map(width => Math.round(width * 1000) / 1000);
                rounded[rounded.length - 1] = Math.round((100 - rounded.slice(0, -1).reduce((sum, width) => sum + width, 0)) * 1000) / 1000;
                this.host.persistProperties({
                    merge: [{ objectName: "columnResize", selector: null as never,
                        properties: { widths: JSON.stringify(rounded) } }]
                });
            };
            const headerThs = Array.from(headerRow.children) as HTMLElement[];
            const lastPair = Math.min(headerThs.length, cols.length) - 2;
            // Each entry is one INTERNAL boundary: the column pair whose widths
            // it trades, and the header its handle is painted on. The table's own
            // two outer edges are not boundaries between columns — they are
            // handled by addEdgeHandle below, which moves the edge instead of
            // redistributing width.
            const grabs: Array<{ pair: number; thIndex: number; edge: "left" | "right" }> = [];
            for (let i = 0; i <= lastPair; i++) {
                grabs.push({ pair: i, thIndex: i, edge: "right" });
            }
            // Outer handles are EDGE handles, handled separately below.
            const persistInsets = () => {
                if (!tablePad.explicit.left && !tablePad.explicit.right) {
                    this.host.persistProperties({
                        merge: [{ objectName: "columnResize", selector: null as never,
                            properties: { insetLeft: Math.round(insetLeft), insetRight: Math.round(insetRight) } }]
                    });
                    return;
                }
                // A side with a saved Content padding value owns that edge, so dragging it writes the Content
                // padding side (0..64); the other side keeps writing its edge inset as before.
                const inset: Record<string, number> = {};
                const content: Record<string, number> = {};
                if (tablePad.explicit.left) content.left = cleanSide(insetLeft); else inset.insetLeft = Math.round(insetLeft);
                if (tablePad.explicit.right) content.right = cleanSide(insetRight); else inset.insetRight = Math.round(insetRight);
                const merge: powerbi.VisualObjectInstance[] = [];
                if (Object.keys(inset).length) merge.push({ objectName: "columnResize", selector: null as never, properties: inset });
                merge.push({ objectName: "contentPadding", selector: null as never, properties: content });
                this.host.persistProperties({ merge });
            };
            const addEdgeHandle = (thIndex: number, side: "left" | "right") => {
                const th = headerThs[thIndex];
                if (!th) return;
                th.style.position = "relative";
                const handle = document.createElement("div");
                handle.className = "col-resize-handle"
                    + (side === "left" ? " col-resize-handle-left" : "");
                handle.tabIndex = this.interactionsAllowed() ? 0 : -1;
                handle.setAttribute("role", "separator");
                handle.setAttribute("aria-orientation", "vertical");
                handle.setAttribute("aria-label", `Move the table's ${side} edge`);
                th.appendChild(handle);
                const nudge = (deltaPx: number) => {
                    // Dragging INWARD grows the inset on that side. Capped at
                    // half the card so the table can never be squeezed to nothing.
                    const cap = Math.max(0, Math.floor((this.container.clientWidth || 200) / 2) - 20);
                    // a saved Content padding side also stays inside its own 0..64 range
                    const sideCap = tablePad.explicit[side] ? Math.min(cap, CONTENT_PADDING_MAX) : cap;
                    if (side === "left") insetLeft = Math.max(0, Math.min(sideCap, insetLeft + deltaPx));
                    else insetRight = Math.max(0, Math.min(sideCap, insetRight - deltaPx));
                    applyInsets();
                };
                this.listen(handle, "keydown", (e: KeyboardEvent) => {
                    if (!this.interactionsAllowed() || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
                    e.preventDefault(); e.stopPropagation();
                    nudge((e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 10 : 2));
                    persistInsets();
                });
                this.listen(handle, "mousedown", (e: MouseEvent) => {
                    if (!this.interactionsAllowed()) return;
                    e.preventDefault(); e.stopPropagation();
                    let lastX = e.clientX;
                    const onMove = (me: MouseEvent) => { nudge(me.clientX - lastX); lastX = me.clientX; };
                    const abandon = () => {
                        document.removeEventListener("mousemove", onMove);
                        document.removeEventListener("mouseup", onUp);
                        if (this.cancelDrag === abandon) this.cancelDrag = null;
                    };
                    const onUp = () => { abandon(); persistInsets(); };
                    this.cancelDrag?.();
                    this.cancelDrag = abandon;
                    document.addEventListener("mousemove", onMove);
                    document.addEventListener("mouseup", onUp);
                });
            };
            for (const grab of grabs) {
                const i = grab.pair;
                const th = headerThs[grab.thIndex];
                th.style.position = "relative";
                const handle = document.createElement("div");
                handle.className = "col-resize-handle"
                    + (grab.edge === "left" ? " col-resize-handle-left" : "");
                handle.tabIndex = this.interactionsAllowed() ? 0 : -1;
                handle.setAttribute("role", "separator");
                handle.setAttribute("aria-orientation", "vertical");
                handle.setAttribute("aria-label", `Resize ${th.textContent}`);
                handle.setAttribute("aria-valuenow", String(Math.round(liveWidths[i])));
                th.appendChild(handle);
                const setPair = (wA: number, wB: number, deltaPct: number, tableW: number) => {
                    const minA = Math.min((wA + wB) / 2, (minimumColumnWidths[i] ?? 1) / tableW * 100);
                    const minB = Math.min((wA + wB) / 2, (minimumColumnWidths[i + 1] ?? 1) / tableW * 100);
                    const newA = Math.max(minA, Math.min(wA + wB - minB, wA + deltaPct));
                    const newB = wA + wB - newA;
                    liveWidths[i] = newA;
                    liveWidths[i + 1] = newB;
                    setColWidth(i, newA);
                    setColWidth(i + 1, newB);
                    handle.setAttribute("aria-valuenow", String(Math.round(newA)));
                    fitTable();
                };
                this.listen(handle, "keydown", (e: KeyboardEvent) => {
                    if (!this.interactionsAllowed() || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
                    e.preventDefault();
                    e.stopPropagation();
                    setPair(liveWidths[i], liveWidths[i + 1],
                        (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 5 : 1),
                        table.getBoundingClientRect().width || 1);
                    persistWidths();
                });
                this.listen(handle, "mousedown", (e: MouseEvent) => {
                    if (!this.interactionsAllowed()) return;
                    e.preventDefault();
                    e.stopPropagation();
                    const startX = e.clientX;
                    const tableW = table.getBoundingClientRect().width || 1;
                    const wA = liveWidths[i];
                    const wB = liveWidths[i + 1];
                    const onMove = (me: MouseEvent) => {
                        setPair(wA, wB, ((me.clientX - startX) / tableW) * 100, tableW);
                    };
                    // §12 — detaching the document listeners is now a named
                    // operation the visual OWNS, so destroy() and the next
                    // update() can both abandon the drag. Abandoning only
                    // detaches; it never persists, because the width vector in
                    // flight belongs to a table that no longer exists.
                    const abandon = () => {
                        document.removeEventListener("mousemove", onMove);
                        document.removeEventListener("mouseup", onUp);
                        if (this.cancelDrag === abandon) this.cancelDrag = null;
                    };
                    const onUp = () => {
                        abandon();
                        persistWidths();
                    };
                    this.cancelDrag?.();   // one drag at a time
                    this.cancelDrag = abandon;
                    document.addEventListener("mousemove", onMove);
                    document.addEventListener("mouseup", onUp);
                });
            }
            if (lastPair >= 0) {
                addEdgeHandle(0, "left");
                addEdgeHandle(lastPair + 1, "right");
            }

            // Body
            const tbody = document.createElement("tbody");
            // Sparks are rendered in a 2nd pass (after the table lays out) so
            // each fills its cell's ACTUAL width — the flex Trend column.
            const sparkQueue: Array<{ td: HTMLElement; values: (number | null)[]; color: string; band: string | null; glowHex: string; dot: string | null; surface: string }> = [];

            // Desktop 2026-11-28 wildcard constant: Desktop saved a constant Text Color / Measure Text Color swatch as the
            // same per-instance colour on every row and nothing in metadata.objects. Under a forced mode that colour is the
            // author's constant, so it is guarded like a saved swatch (adaptiveInk, set) instead of painted verbatim as an
            // fx result; rows that differ, or a row without the property, stay a real rule. Automatic and high contrast
            // never take this path ("" leaves every expression below as it was).
            const wcText = this.isHighContrast ? "" : this.wildcardConstantInk(dataView, rows, "textColor", codex,
                row => rowFxColour(rowCatColumn.objects?.[row.firstRawIndex], "textColor"));
            const wcMeasure = this.isHighContrast ? "" : this.wildcardConstantInk(dataView, rows, "measureTextColor", codex, row => {
                const objects = rowCatColumn.objects?.[row.firstRawIndex];
                if ((objects as any)?.tableSettings?.measureTextColor === undefined) return null;
                return colourHex(this.measureTextColorHelper?.getColorForMeasure(objects, "measureTextColor"),
                    tblSettings.measureTextColor.value.value);
            });

            for (let r = 0; r < rows.length; r++) {
                const row = rows[r];
                const tr = document.createElement("tr");
                tr.tabIndex = this.interactionsAllowed() ? 0 : -1;
                tr.setAttribute("role", "row");
                tr.setAttribute("aria-selected", "false");
                if (row.selectionId) this.selectionRows.push({ element: tr, identity: row.selectionId, identities: row.selectionIds });
                tr.style.height = rowHeight + "px";

                // Row background color — per-region transparency (D-05)
                // applied via toRgba(); high-contrast values are already
                // resolved above (hcBackground) and left untouched (never
                // re-wrapped) to preserve the existing HC short-circuit.
                // fx (findings 5, 6): a rule result for this row wins over the parity fill and the ink ladder
                const rowObjects = rowCatColumn.objects?.[row.firstRawIndex];
                const fxRowFill = this.isHighContrast ? null : rowFxColour(rowObjects, "rowColor");
                const fxText = this.isHighContrast || wcText ? null : rowFxColour(rowObjects, "textColor");
                // fix round 1 (3b): an Alternate Row Color rule colours its own row when that row is an alternate row
                const fxAltFill = this.isHighContrast || r % 2 !== 1 ? null : rowFxColour(rowObjects, "alternateRowColor");
                const rowBaseColor = fxRowFill ?? fxAltFill ?? (r % 2 === 1 ? altRowColor : rowColor);
                const rowSurface = this.isHighContrast ? this.hcBackground
                    : compositeOver(rowBaseColor, rowTransparencyPct, visibleBackground);
                // Desktop fix round 3 (finding 7): on a row whose fill the report chose (a Row Background fx rule, or an
                // explicit Row / Alternate Row colour) the label, value and Δ inks reach 4.5:1 on that row's own fill
                // in every mode, for a DEFAULT ink (it read on the card, not on this row). Fix round 3 (R3e): an ink the
                // author set, static or by an fx rule, is drawn as set.
                // An ink that already reads is returned unchanged, and every other row is untouched (registered delta
                // B4-row-ink-reads-on-a-chosen-row-fill).
                const chosenFill = !this.isHighContrast && (fxRowFill !== null || fxAltFill !== null
                    || (r % 2 === 1 ? altRowSet : rowUserSet));
                // Fix round 1 (review Medium 3a): the chosen-fill adjustment applies to DEFAULT inks only (B4); an ink
                // the author set is drawn as set in every mode outside high contrast (adaptiveInk; fix round 3, R3e).
                const textSet = !!wcText || tableSet("textColor");
                const measureSet = !!wcMeasure || tableSet("measureTextColor");
                const onChosenFill = (ink: string, set: boolean) => chosenFill && !set ? readableInk(ink, rowSurface) : ink;
                const textColor = this.isHighContrast ? this.hcForeground
                    : (fxText ?? onChosenFill(adaptiveInk(wcText || tblSettings.textColor.value.value, "#333333", rowSurface, codex, keepInks, hostInk, textSet), textSet));
                const measureTextColor = this.isHighContrast ? this.hcForeground
                    : onChosenFill(adaptiveInk(wcMeasure || tblSettings.measureTextColor.value.value, "#333333", rowSurface, codex, keepInks, hostInk, measureSet), measureSet);
                tr.style.color = textColor;
                const rowRestingBg = this.isHighContrast
                    ? rowBaseColor
                    : toRgba(rowBaseColor, rowTransparencyPct);
                tr.style.backgroundColor = rowRestingBg;

                // Row hover lift (01-18 Task 3) — one elevation step via the
                // shared v3 surface tokens (a faint muted-token tint, same
                // mechanism suite-wide, never a per-visual hand-rolled hex).
                // CSS's own `:hover` rule is removed in visual.less so this
                // JS-driven, theme-aware lift is the single source of truth;
                // the existing 0.15s CSS transition (within the 120-200ms
                // glow-transition band) still governs the fade.
                if (!this.isHighContrast) {
                    const hoverInk = readableInk(surfaceTokens(theme).muted, rowSurface);
                    this.listen(tr, "mouseenter", () => { tr.style.boxShadow = `inset 0 0 0 1px ${hoverInk}`; });
                    this.listen(tr, "mouseleave", () => { tr.style.boxShadow = ""; });
                }

                // v3 band engine (01-18 Task 3) — self-referential trend
                // band: this row's latest sparkline point vs. the mean of
                // its own prior points (a bounded, documented baseline
                // derivation since this visual has no genuine target/goal
                // data role, mirroring the 01-16 Callback Card precedent).
                // Drives BOTH the value-column tint and the endpoint dot so
                // they always agree (§2 "one colour token per visual").
                const spkVals = row.sparklineValues;
                const observedCount = spkVals.reduce<number>((n, v) => n + (v != null ? 1 : 0), 0);
                const { lastIndex: lastSpkIdx, last: lastSpkVal, baseline: spkBaseline, ratio: deltaRatio } = trendDelta(spkVals);
                // Relative change against the baseline's MAGNITUDE (§5). The
                // old signed denominator reversed the reading on negative
                // series: [-30,-20,-10] rises but scored ▼ −60.0%, and
                // [-10,-20,-30] falls but scored a green ▲ +100.0%.
                // No baseline, a zero baseline or a non-finite one yields NO
                // percentage at all — the em dash the cell already uses for
                // "no value" — never 0%, Infinity, NaN or −100% (§1/§5).
                // (deltaRatio comes from trendDelta, shared with the Δ sort.)
                // band(1 + r, 1) is band(value, target)'s OWN law re-expressed
                // on the relative change: for a positive baseline
                // 1 + (v−t)/t === v/t, so every existing threshold and colour
                // is reproduced EXACTLY (no default is changed); for a negative
                // baseline it reads the true direction instead of taking the
                // shared engine's "non-positive target ⇒ success" shortcut,
                // which is why every falling negative series came out green.
                // No computable change ⇒ no band at all: the row falls back to
                // its flat, neutral colours rather than being tinted green.
                const rowBandColor: string | null = deltaRatio == null || deltaRatio === 0
                    ? null
                    : bandColor(band(1 + deltaRatio, 1), theme);

                // Category cell — row-label text treatment (TEXT-01):
                // size 0 follows the shared Font Size; bold-off rests on
                // the pre-existing category-cell weight 500.
                const catTd = document.createElement("td");
                catTd.className = "category-cell";
                catTd.textContent = row.category;
                catTd.style.fontSize = rowLabelSize + "px";
                catTd.style.fontFamily = rowLabelFamily;
                catTd.style.fontWeight = rowLabelWeight;
                catTd.style.fontStyle = rowLabelStyle;
                catTd.style.textDecoration = rowLabelDecoration;
                catTd.style.color = textColor;
                catTd.style.overflow = "hidden";
                catTd.style.textOverflow = "ellipsis";
                catTd.style.whiteSpace = "nowrap";
                tr.appendChild(catTd);

                // Per-row Measure Text Colour fx resolution (TEXT-02) —
                // resolved once per rendered row against this row's own
                // per-instance object overrides via firstRawIndex (the
                // aggregated-row gotcha from Plan 07 — never a loop counter).
                const rowInstanceObjects = this.rowCatColumnForFx?.objects?.[row.firstRawIndex];
                const hasMeasureTextColorOverride = !!(
                    rowInstanceObjects && (rowInstanceObjects as Record<string, unknown>).tableSettings &&
                    ((rowInstanceObjects as any).tableSettings.measureTextColor !== undefined)
                );
                // Rule 3's fx exemption, on the suite-wide test (pass 2, Neil's
                // third decision). This is the visual's ONE guarded ink that a
                // host rule can also resolve: `measureTextColor` above went
                // through adaptiveInk → forcedInk, so without an exemption a
                // forced mode could overwrite a colour the REPORT computed.
                // isFxResolved() replaces the local object-presence idiom for
                // the ink decision — the resolved hex differing from the pane's
                // static swatch is the only signal a rule ran, and when it is
                // data it is painted verbatim under every mode.
                const measureTextPaneHex = tblSettings.measureTextColor.value.value;
                const rawMeasureTextColor = hasMeasureTextColorOverride
                    ? colourHex(this.measureTextColorHelper?.getColorForMeasure(rowInstanceObjects, "measureTextColor"), measureTextPaneHex)
                    : measureTextPaneHex;
                // Desktop 2026-11-28 wildcard constant: a row-uniform colour is the author's swatch, not a rule, so it is
                // not painted raw: measureTextColor above already guarded it. It still counts as a per-row override for
                // Band-Tint Value Column below (band tint stays off, as it does in Automatic, which must not move), so
                // the band decision never depends on the Codex mode.
                const measureTextIsFx = !wcMeasure && isFxResolved(rawMeasureTextColor, measureTextPaneHex);
                const resolvedMeasureTextColor = this.isHighContrast
                    ? this.hcForeground
                    : (measureTextIsFx ? rawMeasureTextColor : measureTextColor);

                // v2 board look (01-18 Task 3) — "band-tinted value column":
                // an active fx RULE on Measure Text Color (a more deliberate
                // override than the flat default) always wins; otherwise the
                // Band-Tint Value Column toggle governs whether the FIRST
                // measure column (the row's headline "value") resolves via
                // rowBandColor instead of the flat Measure Text Color.
                const useValueBandTint = bandTintValueEnabled && !hasMeasureTextColorOverride
                    && !this.isHighContrast && rowBandColor !== null;

                // Numeric measure cells — value-column text treatment
                // (TEXT-01): size 0 follows the shared Font Size; bold-off
                // rests on the pre-existing default weight 400. Applied
                // BEFORE the badge branch so badge chrome (its own colour/
                // background/weight 600) still wins for badge cells.
                for (let m = 0; m < tableMeasures.length; m++) {
                    const td = document.createElement("td");
                    td.className = "measure-cell";
                    td.style.fontFamily = valueFamily;
                    td.style.fontWeight = valueWeight;
                    td.style.fontStyle = valueStyle;
                    td.style.textDecoration = valueDecoration;
                    const num = row.measureValues[m];
                    const count = row.measureCounts[m];
                    const fmt = measureFormat[m];
                    if (count <= 0) {
                        // No reading was ever observed for this measure on this
                        // row (\u00A71). A total over missing values is not zero \u2014
                        // render the same em dash the cell already uses for "no
                        // value" rather than asserting an observed 0.
                        td.textContent = "\u2014";
                    } else {
                        td.textContent = this.formatMeasure(num, count, fmt, measureFormatString[m]);
                    }
                    td.style.fontSize = valueSize + "px";
                    // Apply measure text color only for non-badge cells:
                    // per-row fx-resolved (TEXT-02); badge chrome untouched.
                    // The FIRST measure column additionally honours the
                    // band-tint toggle above (D-16: fx rule / toggle-off
                    // still resolve to the flat colour untouched).
                    td.style.color = (m === 0 && useValueBandTint)
                        ? readableInk(rowBandColor as string, rowSurface)
                        : resolvedMeasureTextColor;
                    tr.appendChild(td);
                }

                // Text column cells: same row-label text treatment as the
                // category cell (both render via the shared Text Color).
                for (let t = 0; t < textColCount; t++) {
                    const td = document.createElement("td");
                    td.className = "category-cell";
                    td.textContent = row.textValues[t] ?? "\u2014";
                    td.style.fontSize = rowLabelSize + "px";
                    td.style.fontFamily = rowLabelFamily;
                    td.style.fontWeight = rowLabelWeight;
                    td.style.fontStyle = rowLabelStyle;
                    td.style.textDecoration = rowLabelDecoration;
                    td.style.color = textColor;
                    tr.appendChild(td);
                }

                // Δ pill cell (design render) — the row's % change (last vs
                // prior-average baseline, the same signal that drives the band)
                // as a signal-tinted rounded pill. Appended last; the sparkline
                // is then moved ahead of the measures below.
                const deltaTd = document.createElement("td");
                deltaTd.className = "measure-cell";
                deltaTd.style.color = textColor;
                if (deltaRatio != null) {
                    // Sweep 2 (owner ruling 2026-11-23): a change that prints as zero takes the neutral pill an exact
                    // zero row has (no band tint, no band halo), whatever the raw ratio's sign.
                    const pillBand = deltaPrintsZero(deltaRatio) ? null : rowBandColor;
                    const pill = document.createElement("span");
                    pill.textContent = deltaText(deltaRatio, this.host?.locale);
                    pill.style.display = "inline-flex";
                    pill.style.alignItems = "center";
                    pill.style.fontSize = "11px";
                    pill.style.fontWeight = "700";
                    pill.style.padding = "2px 8px";
                    pill.style.borderRadius = "999px";
                    pill.style.whiteSpace = "nowrap";
                    if (this.isHighContrast) {
                        pill.style.color = this.hcForeground;
                        pill.style.border = `1px solid ${this.hcForeground}`;
                    } else {
                        pill.style.color = pillBand
                            ? readableInk(pillBand, compositeOver(pillBand, 85, rowSurface))
                            : textColor;
                        if (pillBand) pill.style.backgroundColor = toRgba(pillBand, 85);
                        // Neon (#819) — the Δ pill is a CHIP, one of this
                        // visual's primary marks, so it flares. Rule 1: the
                        // band colour is SEMANTIC (rising green / flat amber /
                        // falling red), so neither the chip nor its halo is
                        // flare-tinted under scope "flare" — the halo glows in
                        // the verdict's own hue in every scope.
                        // Its 11px text is body text and never glows.
                        if (codex.neon) {
                            pill.style.boxShadow = neonShadow(pillBand ?? textColor, codex.glow);
                        }
                    }
                    deltaTd.appendChild(pill);
                } else {
                    deltaTd.textContent = "—";
                    deltaTd.style.color = textColor;
                }
                tr.appendChild(deltaTd);

                // Sparkline cell
                const spkTd = document.createElement("td");
                spkTd.className = "sparkline-cell";
                spkTd.style.overflow = "hidden";
                spkTd.style.padding = "2px 4px";
                // §8 — the "no trend" em dash this cell can render is painted
                // text and was taking the stylesheet's literal #333 ink in high
                // contrast. Found by the literal-colour audit.
                spkTd.style.color = this.isHighContrast ? this.hcForeground : textColor;

                // Two OBSERVED readings make a trend; one point (or none) does
                // not (§1). An all-gap series shows the "no value" em dash,
                // while a genuine all-zero series is a real flat line and is
                // now drawn as one instead of being trimmed out of existence.
                if (observedCount > 1) {
                    // Per-row fx resolution (rule-evaluated if set, else
                    // static swatch) + per-region transparency (D-05),
                    // applied uniformly to line/area/bar (never Dot Color).
                    const instanceObjects = this.rowCatColumnForFx?.objects?.[row.firstRawIndex];
                    // Band-tinted spark (design render, Neil 2026-07-15): when
                    // the sparkline colour is left at its default, the line +
                    // fill follow the ROW's signal colour (green rising / amber
                    // flat / red falling), matching the scorecard board instead
                    // of a flat cyan. A user-set colour / fx rule is honoured.
                    // Band-tint on BOTH themes (the earlier adapt() only swapped
                    // on dark, so light-theme sparks stayed navy — Neil 2026-07-15):
                    // an untouched default spark colour follows the row signal;
                    // a user-set colour / fx rule is honoured verbatim.
                    const rawSpk = colourHex(this.sparklineColorHelper?.getColorForMeasure(instanceObjects, "sparklineColor"),
                        spkSettings.sparklineColor.value.value);
                    const hasSparkColorOverride = instanceObjects?.sparklineSettings?.sparklineColor !== undefined
                        || dataView.metadata?.objects?.sparklineSettings?.sparklineColor !== undefined;
                    const resolvedSpkColorHex = this.isHighContrast
                        ? this.hcForeground
                        : (rawSpk === "#130064" && !hasSparkColorOverride
                            // fix round 1 (R3): the default band line reaches 3:1 on this row's own surface
                            ? (rowBandColor ? readableMark(rowBandColor, rowSurface) : readableInk(rawSpk, rowSurface)) : rawSpk);
                    const spkColorForRow = this.isHighContrast
                        ? resolvedSpkColorHex
                        : toRgba(resolvedSpkColorHex, spkTransparencyPct);
                    // Deferred to the 2nd pass (after table layout) so the spark
                    // fills its cell's ACTUAL width — the flex Trend column.
                    // glowHex — the row spark's OWN resolved hue (opaque form,
                    // never the rgba string): the flare halo's colour under
                    // Neon scope "all". The line/area/bar fill itself is left
                    // exactly as resolved above; a spark is DATA, and the
                    // contract keeps the user's (and the band's) data colours.
                    sparkQueue.push({ td: spkTd, values: row.sparklineValues, color: spkColorForRow, band: rowBandColor, glowHex: resolvedSpkColorHex,
                        // fix round 1 (3b): a Dot Color rule colours this row's endpoint dot, as the rule gave it
                        dot: this.isHighContrast ? null : rowFxColour(rowObjects, "dotColor"), surface: rowSurface });
                } else {
                    spkTd.textContent = "\u2014";
                }

                // Move the sparkline to the 2nd column (right after category).
                tr.insertBefore(spkTd, catTd.nextSibling);
                for (const cell of Array.from(tr.cells)) cell.setAttribute("role", "gridcell");

                // §8 — the row's grid separator came from the stylesheet's
                // fixed warm-grey (#e8e5dc) and never saw the palette, so the
                // table kept light-theme rules in a high-contrast report.
                // Rule 2 (#819) — the same separator under a forced mode: grid
                // lines are chrome, so they take the mode's border token.
                if (this.isHighContrast) {
                    for (const cell of Array.from(tr.cells)) {
                        (cell as HTMLElement).style.borderBottomColor = this.hcForeground;
                    }
                } else if (inkOverride) {
                    for (const cell of Array.from(tr.cells)) {
                        (cell as HTMLElement).style.borderBottomColor = tok.border;
                    }
                } else if (backgroundOff && showGrid) {
                    // fill off: the grid rule (stylesheet #e8e5dc) must still read on this row
                    const rule = visibleChrome("#e8e5dc", rowSurface);
                    for (const cell of Array.from(tr.cells)) {
                        (cell as HTMLElement).style.borderBottomColor = rule;
                    }
                }

                // Tooltip on row hover
                tr.style.cursor = this.interactionsAllowed() ? "pointer" : "default";
                const rowRef = row;
                const rowMeasureNames = measureNames;
                const rowMeasureFormats = measureFormat;
                const rowMeasureFormatStrings = measureFormatString;
                this.listen(tr, "mousemove", (e: MouseEvent) => {
                    const tooltipItems: VisualTooltipDataItem[] = [
                        { displayName: rowCategoryName, value: rowRef.category }
                    ];
                    for (let mi = 0; mi < rowMeasureNames.length; mi++) {
                        // Same number-rendering law as the cell (§1/§3) — the
                        // tooltip previously carried its own copy and so
                        // repeated every formatting defect verbatim.
                        tooltipItems.push({
                            displayName: rowMeasureNames[mi],
                            value: this.formatMeasure(
                                rowRef.measureValues[mi], rowRef.measureCounts[mi],
                                rowMeasureFormats[mi], rowMeasureFormatStrings[mi])
                        });
                    }
                    for (let index = 0; index < textColNames.length; index++) {
                        tooltipItems.push({ displayName: textColNames[index], value: rowRef.textValues[index] ?? "\u2014" });
                    }
                    tooltipItems.push(
                        { displayName: "Period", value: spkCatLabels.length
                            ? `${spkCatLabels[0]} – ${spkCatLabels[spkCatLabels.length - 1]}` : "\u2014" },
                        { displayName: "Latest", value: lastSpkVal == null ? "\u2014"
                            : !Number.isFinite(lastSpkVal) ? OUT_OF_RANGE_TEXT(lastSpkVal, this.host?.locale) : formatModelNumber(lastSpkVal, sparklineMeasure.source.format, this.host.locale) },
                        { displayName: "Latest category", value: bucketOrder[lastSpkIdx]?.label ?? "\u2014" },
                        { displayName: "Prior mean", value: spkBaseline == null ? "\u2014"
                            : formatModelNumber(spkBaseline, sparklineMeasure.source.format, this.host.locale) },
                        { displayName: "Δ", value: deltaTd.textContent }
                    );
                    this.tooltipService.show({
                        coordinates: [e.clientX, e.clientY],
                        isTouchEvent: false,
                        dataItems: tooltipItems,
                        identities: rowRef.selectionIds
                    });
                });
                this.listen(tr, "mouseleave", () => {
                    this.tooltipService.hide({ isTouchEvent: false, immediately: false });
                });

                // Cross-filtering on click; Ctrl, Cmd or Shift adds to the selection, as Power BI's own visuals do
                // (fix round 3, R3f: Shift was not read)
                this.listen(tr, "click", (e: MouseEvent) => {
                    if (this.interactionsAllowed() && rowRef.selectionId) {
                        this.selectionManager.select(rowRef.selectionIds, e.ctrlKey || e.metaKey || e.shiftKey)
                            .then(ids => this.applySelection(ids));
                    }
                    e.stopPropagation();
                });
                this.listen(tr, "keydown", (e: KeyboardEvent) => {
                    if (!this.interactionsAllowed()) return;
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        if (rowRef.selectionId) this.selectionManager.select(rowRef.selectionIds, e.ctrlKey || e.metaKey)
                            .then(ids => this.applySelection(ids));
                    } else if (e.key === "Escape") {
                        e.preventDefault();
                        this.selectionManager.clear().then(() => this.applySelection([]));
                    } else if (["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) {
                        e.preventDefault();
                        const index = this.selectionRows.findIndex(entry => entry.element === tr);
                        const next = e.key === "Home" ? 0 : e.key === "End" ? this.selectionRows.length - 1
                            : Math.max(0, Math.min(this.selectionRows.length - 1, index + (e.key === "ArrowDown" ? 1 : -1)));
                        this.selectionRows[next]?.element.focus();
                    } else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
                        e.preventDefault();
                        const box = tr.getBoundingClientRect();
                        if (rowRef.selectionId) this.selectionManager.showContextMenu(rowRef.selectionId, { x: box.x, y: box.y });
                    }
                });

                tbody.appendChild(tr);
            }

            table.appendChild(tbody);
            headWrap.appendChild(headTable);
            bodyWrap.appendChild(table);
            grid.appendChild(headWrap);
            grid.appendChild(bodyWrap);
            contentHost.appendChild(grid);
            this.listen(bodyWrap, "scroll", () => { headWrap.scrollLeft = bodyWrap.scrollLeft; });
            // Desktop fix round 3 (finding 6): the header box scrolls too when focus lands on a resize handle the
            // clip hides (Tab), and a scroll may come from anywhere, so the body follows the header as well: one
            // horizontal offset whatever moved it. Equal values fire no further scroll event, so this cannot loop.
            this.listen(headWrap, "scroll", () => {
                if (bodyWrap.scrollLeft !== headWrap.scrollLeft) bodyWrap.scrollLeft = headWrap.scrollLeft;
            });
            // 1180.2.4 Many Rows: more rows were received than are drawn; say so under the rows.
            if (rowLimitNotice) {
                const count = (v: number): string => v.toLocaleString(this.host?.locale || undefined);
                const message = document.createElement("div");
                message.className = "st-body-message st-row-limit-notice";
                message.textContent = this.cycleText("Visual_RowLimit", "Showing the first {0} of {1} rows.",
                    count(rowLimitNotice.shown), count(rowLimitNotice.total));
                message.style.color = this.isHighContrast ? this.hcForeground
                    : adaptiveInk(tblSettings.textColor.value.value, "#333333", visibleBackground, codex, keepInks, hostInk);
                bodyWrap.appendChild(message);
            }
            // Finding 14: a filter that leaves no rows says so in the body, under the header it keeps.
            if (rows.length === 0) {
                const message = document.createElement("div");
                message.className = "st-body-message";
                message.textContent = this.cycleText("Visual_Empty_NoRows", "No data for the current filters");
                message.style.color = this.isHighContrast ? this.hcForeground
                    : adaptiveInk(tblSettings.textColor.value.value, "#333333", visibleBackground, codex, keepInks, hostInk);
                bodyWrap.appendChild(message);
            }
            this.applySelection();

            // Measure rendered typography, including pill padding, before
            // laying out sparks. Narrow reports scroll instead of hiding values.
            const measureContext = document.createElement("canvas").getContext("2d");
            minimumColumnWidths = headerThs.map((_header, index) => {
                return Math.ceil(Math.max(...[...Array.from(headTable.rows), ...Array.from(table.rows)].map(tableRow => {
                    const cell = tableRow.cells[index];
                    // The Trend column is the flexible one (coordinator ruling, T1): the text columns hold their
                    // measured minimum and the sparkline takes what is left, down to a readable 48 px; its header
                    // ellipsises like any other. Only below that floor does the table scroll sideways.
                    // desk9 (coordinator ruling): the Trend column never narrows below its header word plus the
                    // ellipsis, measured in the header's own rendered font: the header reads "Trend" or "Trend…",
                    // never "T…".
                    const spark = cell.classList.contains("sparkline-cell");
                    if (spark && cell.tagName !== "TH") return SPARK_MIN_COLUMN_PX;
                    const textElement = cell.querySelector("span") ?? cell;
                    const style = getComputedStyle(textElement);
                    if (measureContext) measureContext.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
                    const shown = spark ? `${(textElement.textContent ?? "").trim().split(/\s+/)[0] ?? ""}…` : textElement.textContent;
                    const text = style.textTransform === "uppercase" ? shown.toUpperCase() : shown;
                    const textWidth = measureContext?.measureText(text).width ?? text.length * fontSize;
                    const cellStyle = getComputedStyle(cell);
                    const padding = parseFloat(cellStyle.paddingLeft) + parseFloat(cellStyle.paddingRight)
                        + (textElement !== cell ? parseFloat(style.paddingLeft) + parseFloat(style.paddingRight) : 0);
                    return textWidth + padding + 4;
                })));
            });
            fitTable();

            // Content padding starvation rule: the Table's minimum content box is its own floor across (the sum
            // of the per-column minimum widths: below it the table scrolls sideways) and the header plus one row
            // down. When saved sides would leave less, those sides shrink in proportion toward 0 first; the
            // automatic sides never move. Across runs before the sparks are drawn, so they take the final cell
            // widths; down runs after them, once the rows have their final height.
            if (anyExplicit(tablePad)) {
                const floorW = parseFloat(table.style.minWidth) || 0;
                // the body's vertical scrollbar sits inside the padded box, beside the rows
                const scrollbar = bodyWrap.offsetWidth - bodyWrap.clientWidth;
                [insetLeft, insetRight] = yieldAxis(tablePad.pad.left, tablePad.pad.right, tablePad.explicit.left,
                    tablePad.explicit.right, this.paddingFrame(dataView).width - Math.max(0, scrollbar), floorW,
                    tablePad.floor.left, tablePad.floor.right);
                applyInsets();
            }

            // 2nd pass — the table is now laid out, so each spark renders at its
            // cell's REAL width (the flex Trend column, as wide as the card
            // allows). This is what makes the trend fill the card without any
            // manual width control (Neil 2026-07-15).
            const drawSparks = () => { for (const q of sparkQueue) {
                while (q.td.firstChild) q.td.removeChild(q.td.firstChild);
                const savedWidth = dataView.metadata?.objects?.sparklineSettings?.sparklineWidth;
                const availableWidth = Math.max(4, q.td.clientWidth - 8);
                const w = typeof savedWidth === "number" && savedWidth > 0
                    ? Math.max(4, Math.min(availableWidth, savedWidth)) : availableWidth;
                const svg = this.renderSparkline(
                    q.values, w, spkHeight, q.color, spkType,
                    lineWidth, showDot, q.dot ?? dotColor,
                    {
                        // fix round 1 (R3): default marks (band or untouched Dot Color, min / max ticks) read on the row
                        markSurface: this.isHighContrast ? undefined : q.surface, dotSet: q.dot !== null || dotSet,
                        theme, hc: this.isHighContrast, bandTint: q.dot ? false : bandTintDotEnabled, bandColorHex: q.band,
                        // Neon (#819) — ONE flare per row, on the row's whole
                        // <svg> group (line + area + bars + endpoint dot), so
                        // the table's primary data marks glow without a
                        // per-element filter stack. null outside Neon and,
                        // via the resolver, under high contrast.
                        // Rule 1 — a spark is DATA and its hue is the band
                        // verdict (or the user's / fx colour), so the flare
                        // never re-tints it: the group glows in its own hue.
                        neon: codex.neon ? { color: q.glowHex, glow: codex.glow } : null
                    }
                );
                if (typeof savedWidth === "number" && savedWidth > 0) {
                    svg.style.width = w + "px";
                    svg.style.margin = "0 auto";
                }
                q.td.appendChild(svg);
            } };
            drawSparks();
            redrawSparks = drawSparks;
            if (padVertical) {
                const firstRow = tbody.rows[0] as HTMLElement | undefined;
                const floorH = headWrap.offsetHeight + (firstRow?.offsetHeight ?? 0);
                [padTop, padBottom] = yieldAxis(tablePad.pad.top, tablePad.pad.bottom, tablePad.explicit.top,
                    tablePad.explicit.bottom, this.paddingFrame(dataView).height, floorH, tablePad.floor.top, tablePad.floor.bottom);
                applyInsets();
            }

            // Corner-bracket card signature (01-18 Task 3) — a table has no
            // single governing value/target, so it carries the suite's
            // constant brand accent (never a per-row band colour) rather
            // than the KPI-family visuals' signal-tinted bracket.
            applyCardSignature(this.cornerSignature, this.formattingSettings.cardSignature, {
                // Neon (#819) — the bracket is CHROME, not data: under scope
                // "flare" it takes the flare colour outright (the pilot's
                // rule), and its existing dark-only glow budget becomes the
                // card's Glow Strength.
                autoHex: neonColorFor(accentToken(theme), codex),
                flareHex: flareHexFor(codex),
                hcActive: this.isHighContrast,
                hcColor: this.hcForeground,
                mirror: true,
                glowMix: this.isHighContrast ? 0 : (codex.neon ? codex.glow : (theme === "dark" ? 55 : 0)),
                muted: false
            });

            // Visual's own Border card — CSS border on the render container so
            // it wraps the whole table; Corner Radius rounds it (overflow left
            // as-is — a large table may scroll). fx colour via metadata objects.
            this.container.style.boxSizing = "border-box";
            applyBorder(this.container, this.formattingSettings.visualBorder, {
                hcActive: this.isHighContrast,
                hcColor: this.hcForeground,
                palette: this.host.colorPalette,
                metadataObjects: colourSafeObjects(dataView?.metadata?.objects),
            });
            // Shed order (finding 1, owner rule): the label stays, then the value, then the sparkline, so Δ and any
            // Text Columns go first (right to left), then the sparkline, then the measures right to left.
            const lastColumn = headerThs.length - 1;
            const shedOrder: number[] = [lastColumn];
            for (let t = textColCount - 1; t >= 0; t--) shedOrder.push(2 + tableMeasures.length + t);
            shedOrder.push(1);
            for (let m = tableMeasures.length - 1; m >= 1; m--) shedOrder.push(2 + m);
            if (tableMeasures.length > 0) shedOrder.push(2);
            const shedTo = (keep: boolean[]) => {
                shownColumns = keep;
                keep.forEach((on, index) => {
                    if (on) return;
                    cols[index].remove();
                    headCols[index].remove();
                    headerThs[index].style.display = "none";
                    for (const tr of Array.from(tbody.rows)) (tr.cells[index] as HTMLElement).style.display = "none";
                });
                fitTable();
                drawSparks();
            };
            this.fitTableBody(contentHost, grid, headWrap, bodyWrap, table, syncHead,
                { mins: minimumColumnWidths, shedOrder: shedOrder.filter(i => i > 0 && i <= lastColumn), shedTo });

            this.eventService.renderingFinished(options);
        } catch (e) {
            this.eventService.renderingFailed(options, String(e));
        }
    }

    /** Desktop fix round 2 (findings 1-4, 9, 10), run once the border, padding and sparks are final.
     *  Text is whole, absent or ellipsised:
     *  - the title is one line and ends in an ellipsis (full text in its title attribute when cut);
     *  - when the box cannot hold the header plus one whole row (plus the body's horizontal scrollbar when the
     *    columns are wider than the card), the table steps down in this order: the title goes, then the header,
     *    then the whole grid (nothing is drawn rather than a part row);
     *  - when the rows overflow, the body fills the room to the card's inner bottom edge and the last row in view
     *    is partly cut, the cue that there is more (owner rule 2026-11-24, registered U1). */
    private fitTableBody(host: HTMLElement, grid: HTMLElement, headWrap: HTMLElement, bodyWrap: HTMLElement,
                         table: HTMLTableElement, syncHead: () => void,
                         columns: { mins: number[]; shedOrder: number[]; shedTo: (keep: boolean[]) => void }): void {
        const title = Array.from(host.children).find(el => el.classList.contains("sparkline-table-title")) as HTMLElement | undefined;
        const rows = Array.from(table.tBodies[0]?.rows ?? []) as HTMLElement[];
        const hostStyle = getComputedStyle(host);
        const inner = host.clientHeight - (parseFloat(hostStyle.paddingTop) || 0) - (parseFloat(hostStyle.paddingBottom) || 0);
        const innerW = host.clientWidth - (parseFloat(hostStyle.paddingLeft) || 0) - (parseFloat(hostStyle.paddingRight) || 0);
        syncHead();
        const message = bodyWrap.querySelector(".st-body-message") as HTMLElement | null;
        // fix round 1 (review Medium 5, see fitEmptyState): with no rows there is nothing to scroll to sideways, so
        // columns wider than the card draw no horizontal bar under the message
        if (message && rows.length === 0) {
            bodyWrap.style.overflowX = "";
            if (bodyWrap.scrollWidth > bodyWrap.clientWidth + 0.5) bodyWrap.style.overflowX = "hidden";
        }
        // Desktop fix round 3 (findings 1-3, owner rules 2026-11-20). The choice is made from measured sizes before
        // anything is hidden: the scrollbar thickness this host draws (Power BI Desktop on Windows: 17 px classic
        // bars), the title, the header and every row's bottom edge.
        //  - Keep every column when a layout exists where the rows fit at least one whole row and, if the columns
        //    are wider than the card, the horizontal scrollbar has the header, one whole row and the whole label
        //    column beside both scrollbars. The title goes first, then the header, as before.
        //  - Otherwise shed columns (Δ and Text Columns, then the sparkline, then the measures; the label stays)
        //    until nothing scrolls sideways, keeping the title and the header while one whole row still fits.
        //  - The vertical scroller stays only while rows exceed the room, and only while the label beside it is
        //    still whole or ellipsised after three characters; nothing at all is drawn only when no row fits.
        const probe = document.createElement("div");
        probe.style.cssText = "position:absolute;visibility:hidden;left:0;top:0;width:60px;height:60px;overflow:scroll";
        host.appendChild(probe);
        const bar = Math.max(0, probe.offsetWidth - probe.clientWidth);
        host.removeChild(probe);
        const titleH = title ? title.offsetHeight : 0;
        const headH = headWrap.offsetHeight;
        // with the header shown the body table is pulled up 1 px under it (see .st-table-body > table)
        const bottoms = rows.length > 0 ? rows.map(row => row.offsetTop + row.offsetHeight)
            : [message?.offsetHeight ?? 0];
        const need = (head: boolean) => bottoms[bottoms.length - 1] - (head && rows.length > 0 ? 1 : 0);
        const wholeRows = (avail: number, head: boolean) =>
            bottoms.filter(bottom => bottom - (head && rows.length > 0 ? 1 : 0) <= avail + 0.5).length;
        // fix round 3 (ruling R3b): the body scrolls exactly when a row is not whole in view. need() left out the
        // half collapsed grid line (0.5 px) the table's box ends below its last row, which scrollHeight counts:
        // a body holding every row still scrolled, its vertical bar narrowed the columns into a horizontal bar,
        // and that left no whole row (n 1, height 71 -> 72 px: the row went as the header came). The overhang
        // alone never scrolls now (it is clipped below, after the layout), so the layout and the browser agree.
        const overflows = (avail: number, head: boolean) => rows.length > 0 ? wholeRows(avail, head) < rows.length
            : need(head) > avail + 0.5;
        const tableMin = (keep: boolean[]) => keep.filter(Boolean).length === 1 ? 0
            : columns.mins.reduce((sum, min, index) => sum + (keep[index] ? min : 0), 0);
        // the label column as laid out with every column (a table wider than the card sits at its minimum width,
        // so this is the width a horizontal scrollbar would leave beside the vertical one); the minimum alone
        // under-reads it, because the percentage layout gives the label more than its minimum
        const labelW = Math.max(columns.mins[0] ?? 0, ((rows[0] as HTMLTableRowElement | undefined)?.cells[0] as HTMLElement | undefined)?.offsetWidth ?? 0);
        // a lone label column must still read: three characters and the ellipsis (fix round 3, R3d: measured before
        // the choice, so a layout that would hide a drawn scrollbar to make room for it is never chosen)
        const label = (rows[0] as HTMLTableRowElement | undefined)?.cells[0] as HTMLElement | undefined;
        let textW = 0;
        if (label) {
            const style = getComputedStyle(label);
            const context = document.createElement("canvas").getContext("2d");
            if (context) context.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
            const text = (label.textContent ?? "").trim();
            textW = context ? context.measureText(text.length > 3 ? text.slice(0, 3) + "…" : text).width : 0;
        }
        // the label cells' 10 px side padding tightens to 4 px before the label stops reading (finding 3)
        const TIGHT = 8;
        type Chrome = { title: boolean; head: boolean };
        const chromes: Chrome[] = [...(title ? [{ title: true, head: true }] : []), { title: false, head: true }, { title: false, head: false }];
        const evaluate = (chrome: Chrome, keep: boolean[]) => {
            const avail = inner - (chrome.title ? titleH : 0) - (chrome.head ? headH : 0);
            const minW = rows.length > 0 ? tableMin(keep) : 0;
            let vb = overflows(avail, chrome.head) ? bar : 0;
            let hb = 0;
            for (let pass = 0; pass < 2; pass++) {
                if (minW > innerW - vb + 0.5) hb = bar;
                if (overflows(avail - hb, chrome.head)) vb = bar;
            }
            if (wholeRows(avail - hb, chrome.head) < 1) return null;
            if (hb > 0 && (!chrome.head || labelW > innerW - vb + 0.5)) return null;
            // fix round 3 (R3d): the layout budgets the bar it draws. A lone label that cannot show three characters
            // and the ellipsis beside the vertical scrollbar is not admissible (it used to hide the bar instead,
            // scrollbar-width: none, which left rows out of view with nothing to show that they were there)
            if (label && keep.filter(Boolean).length === 1 && textW + TIGHT > innerW - vb + 0.5) return null;
            return { hb, vb };
        };
        // fix round 2 (item B, ruling R1): every candidate layout (chrome x the columns kept) is ranked in ONE total
        // order, highest first: (1) at least one whole row; (2) the header shown with every column reachable (drawn,
        // or by the horizontal scrollbar); (3) the number of whole rows; (4) furniture: the title, the header, the
        // columns kept. The best candidate is drawn. Each candidate's rank only rises as the card grows, so a lower
        // item falls only at a step where a higher one rises (tests/growth_check.py). It was the first chrome where
        // every column fitted, then the first shed level, which let the title or header take a whole row as the
        // card grew (review Medium 6).
        const all = columns.mins.map(() => true);
        let chosen: { chrome: Chrome; keep: boolean[]; vb: number; hb: number } | null = null;
        let best: number[] | null = null;
        const better = (a: number[], b: number[] | null) => {
            if (!b) return true;
            for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] > b[i];
            return false;
        };
        const consider = (chrome: Chrome, keep: boolean[], sideways: boolean) => {
            const fit = evaluate(chrome, keep);
            if (!fit || (!sideways && fit.hb > 0)) return;
            const avail = inner - (chrome.title ? titleH : 0) - (chrome.head ? headH : 0);
            const kept = keep.filter(Boolean).length;
            const rank = [1, chrome.head && kept === keep.length ? 1 : 0, wholeRows(avail - fit.hb, chrome.head),
                chrome.title ? 1 : 0, chrome.head ? 1 : 0, kept];
            if (better(rank, best)) { best = rank; chosen = { chrome, keep: keep.slice(), vb: fit.vb, hb: fit.hb }; }
        };
        for (const chrome of chromes) {
            consider(chrome, all, true);
            if (rows.length === 0) continue;
            const keep = all.slice();
            for (const index of columns.shedOrder) {
                keep[index] = false;
                consider(chrome, keep, false);
            }
        }
        if (!chosen) {
            grid.style.display = "none";
            this.markNoRoom(true);
            return;
        }
        if (title && !chosen.chrome.title) title.style.display = "none";
        if (!chosen.chrome.head) {
            headWrap.style.display = "none";
            table.style.marginTop = "0"; // the 1 px pull-up shares the header's border; without a header it would cut row 1
            bodyWrap.style.setProperty("--st-pull", "0px");
        }
        if (chosen.keep.some(on => !on)) columns.shedTo(chosen.keep);
        if (label && chosen.keep.filter(Boolean).length === 1) {
            const pad = (parseFloat(getComputedStyle(label).paddingLeft) || 0) + (parseFloat(getComputedStyle(label).paddingRight) || 0);
            // fix round 1 (review Medium 7): the vertical scroller is kept whenever rows overflow (it was given up
            // here, leaving rows past the first screen out of reach of the wheel); the label's width comes from its
            // side padding instead (4 px, then 0 beside the scroller), and its ellipsis. Fix round 3 (R3d): the
            // candidate was admitted only if three characters and the ellipsis read beside the bar it draws
            const room = innerW - chosen.vb;
            if (textW + pad > room + 0.5) {
                const side = textW + TIGHT <= room + 0.5 ? TIGHT / 2 : 0;
                for (const cell of [headWrap.querySelector("th"), ...rows.map(row => (row as HTMLTableRowElement).cells[0])]) {
                    if (!cell) continue;
                    (cell as HTMLElement).style.paddingLeft = `${side}px`;
                    (cell as HTMLElement).style.paddingRight = `${side}px`;
                }
            }
        }
        syncHead();
        if (title && title.style.display !== "none" && title.scrollWidth > title.clientWidth) {
            title.setAttribute("title", title.textContent ?? "");
        }
        // fix round 3 (R3b): every row whole in view and only the table's half-line overhang past the box: that is
        // not a row to scroll to, so the body does not scroll vertically (no bar; the line's lower half is clipped)
        // (measured against the box less the horizontal bar the layout chose: a vertical bar the overhang alone
        // raised can have added a horizontal one that is not part of the layout)
        if (rows.length > 0 && chosen.vb === 0 && bodyWrap.scrollHeight > bodyWrap.clientHeight + 0.5) {
            const box = bodyWrap.getBoundingClientRect();
            const lastBottom = rows[rows.length - 1].getBoundingClientRect().bottom - box.top;
            if (lastBottom <= box.height - chosen.hb + 0.5) bodyWrap.style.overflowY = "hidden";
        }
        // Owner rule 2026-11-24 (registered U1): when the rows overflow, the body keeps the whole room down to the
        // card's inner bottom edge and the last row in view is partly cut, as in Power BI's own table: that cut row
        // is the cue there is more. The body is no longer sized to a whole number of rows (fix round 1's F7, from
        // 7818336), which stopped at the last whole row and left a blank strip under it; there is no row snap.
        // fix round 1 (review Medium 5): the no-rows message is whole or shortened (full text in its tooltip)
        if (message && rows.length === 0) this.fitEmptyState(message, message.textContent ?? "", "No data", bodyWrap);
        syncHead();
    }

    /** weightFor(bold, restWeight) idiom (TEXT-01, D-06) — bold on renders
     *  "700"; bold off falls back to the surface's own pre-existing
     *  hardcoded weight so old saved reports render pixel-identical at the
     *  new property defaults. */
    private weightFor(bold: boolean | undefined, restWeight: string): string {
        return bold ? "700" : restWeight;
    }

    /** Resolve the host's high-contrast state through the shared HC rule (§8).
     *  Identical outcome to the previous hand-rolled read — active only when
     *  the palette says so, foreground/background taken from the palette — but
     *  routed through the one helper the suite shares, so the badge, grid and
     *  empty-state surfaces added below resolve from the same values. */
    private readHighContrast(colorPalette: unknown): void {
        const hc = applyHighContrast(colorPalette as HighContrastPalette, {
            fallbackColor: "#000000",
            fallbackBackground: "#ffffff"
        });
        this.isHighContrast = hc.active;
        if (hc.active) {
            this.hcForeground = hc.color;
            this.hcBackground = hc.background;
        }
    }

    /** The label a Sparkline Category value prints in the Trend header (§2).
     *  A native Date was previously stringified raw — "Sat Aug 01 2026
     *  00:00:00 GMT+1000 (…)" — generating a 1155px header string inside a
     *  329px column. Rendered in the HOST's locale instead. */
    /** fix round 2 (item D): a number with a format string on its column prints through formatModelNumber, as
     *  Power BI prints it; text and booleans print as before (String).
     *  Class sweep (2026-11-23, registered SW2): a number on an unformatted column prints through formatModelNumber
     *  with no format string (Power BI's General: 1234.56789 -> "1234.568", "1234,568" in a comma-decimal report),
     *  in the report locale, never String(). Identity keys stay raw (categoryKey). */
    private categoryLabel(raw: powerbi.PrimitiveValue, format?: string): string {
        if (typeof raw === "number") return formatModelNumber(raw, format || undefined, this.host?.locale || undefined);
        if (raw instanceof Date) {
            const locale = this.host?.locale;
            try {
                return raw.toLocaleDateString(locale || undefined);
            } catch {
                return raw.toLocaleDateString();
            }
        }
        return String(raw ?? "");
    }

    /** ONE number-rendering law for measure cells and their tooltips.
     *
     *  §1 — `count` is the row's missingness record. A count of 0 means no
     *  reading was ever observed, which is NOT an observed zero, so it renders
     *  the em dash the visual already uses for "no value".
     *
     *  §3 — when the customer has left BOTH Display Units and Decimal Places
     *  at "auto" (i.e. has expressed no preference), the measure's own model
     *  format and the host locale govern: a `0.00%` measure is a FRACTION and
     *  must be multiplied by 100, and a `$#,0.00` measure keeps its symbol and
     *  its two decimals. Explicit units/precision alter only scale and digits;
     *  model symbols and the host locale still govern. */
    private formatMeasure(value: number, count: number, kind: string, modelFormat: string): string {
        if (count <= 0) return "—";
        if (!Number.isFinite(value)) return OUT_OF_RANGE_TEXT(value, this.host?.locale);
        const ts = this.formattingSettings.tableCardSettings as any;
        const rawUnits = String(ts.displayUnits?.value?.value ?? "auto");
        const rawDecimals = String(ts.decimalPlaces?.value?.value ?? "auto");
        const explicit = (rawUnits && rawUnits !== "auto") || (rawDecimals && rawDecimals !== "auto");

        if (!explicit) {
            return formatModelNumber(value, modelFormat, this.host?.locale || undefined);
        }

        let format = modelFormat || (kind === "integer" ? "#,0" : "#,0.0");
        const explicitDp = rawDecimals !== "auto" ? Number(rawDecimals) : NaN;
        if (Number.isFinite(explicitDp)) {
            const dp = Math.max(0, Math.min(20, Math.trunc(explicitDp)));
            format = format.replace(/([#0][,#0]*)(?:\.[0#]+)?/g,
                (_match, integer: string) => integer + (dp ? "." + "0".repeat(dp) : ""));
        }
        let divisor = 1;
        let suffix = "";
        // fix round 1 (R4): ONE divisor. An explicit Thousands / Millions / Billions wins and the format's scaling
        // commas are not applied a second time; on Auto a format that scales keeps its own scaling and no auto
        // unit is added on top; None keeps the format's scaling as before.
        const scaled = dropScalingCommas(format);
        const explicitUnit = rawUnits === "thousands" || rawUnits === "millions" || rawUnits === "billions";
        if (explicitUnit && kind !== "percent") format = scaled.format;
        if (kind !== "percent" && !(rawUnits === "auto" && scaled.power > 0)) {
            const units = rawUnits === "auto"
                ? (Math.abs(value) >= 1e9 ? "billions" : Math.abs(value) >= 1e6 ? "millions" : "none")
                : rawUnits;
            const scaling: Record<string, [number, string]> = {
                thousands: [1e3, "K"], millions: [1e6, "M"], billions: [1e9, "B"]
            };
            [divisor, suffix] = scaling[units] ?? [1, ""];
        }
        // Owner rule 2026-11-22: a currency value under display units prints 2 decimals ("$1.23M"), and the unit sits
        // right after the digits ("($1.23M)"). An explicit Decimal Places in the pane is the author's count and is kept.
        if (Number.isFinite(explicitDp)) return formatModelNumber(value / divisor, format, this.host?.locale || undefined) + suffix;
        return formatModelNumberInUnits(value, format, divisor, suffix, this.host?.locale || undefined);
    }

    /** Desktop fix round 2 (finding 13): the setup prompt names only the fields still missing, read from the roles
     *  the bound columns carry. Nothing bound (or no DataView) keeps the full prompt (null here); every role bound
     *  also returns null, so the later, more specific prompts are unchanged. */
    private missingFieldsText(dataView: DataView | undefined): string | null {
        const columns = dataView?.metadata?.columns ?? [];
        if (columns.length === 0) return null;
        const bound = (...roles: string[]) => columns.some(c => roles.some(r => c.roles?.[r]));
        const missing: string[] = [];
        if (!bound("rowCategory")) missing.push(this.cycleText("Visual_Field_RowCategory", "a Row Category"));
        if (!bound("sparklineCategory")) missing.push(this.cycleText("Visual_Field_SparklineCategory", "a Sparkline Category"));
        if (!bound("measures", "textColumns", "sparklineValue")) missing.push(this.cycleText("Visual_Field_Measures", "Measures"));
        if (missing.length === 0) return null;
        const list = missing.length === 1 ? missing[0]
            : missing.slice(0, -1).join(", ") + (missing.length > 2 ? "," : "") + " " + this.cycleText("Visual_Field_And", "and") + " " + missing[missing.length - 1];
        return this.cycleText("Visual_Empty_Missing", "Drop {0}", list);
    }

    private renderEmpty(message: string, short = "Not drawn"): void {
        while (this.container.firstChild) {
            this.container.removeChild(this.container.firstChild);
        }
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = message;
        // §8 — the stylesheet pinned this to #999999, so the empty state stayed
        // mid-grey on black in a high-contrast report instead of taking the
        // palette's foreground.
        if (this.isHighContrast) {
            empty.style.color = this.hcForeground;
        } else {
            const background = this.formattingSettings.background;
            const behind = (this.host.colorPalette as any)?.background?.value ?? "#ffffff";
            const emptyTransparency = this.backgroundOff() ? 100 : background.transparency.value;
            let surface = compositeOver(background.backgroundColor.value.value, emptyTransparency, behind);
            // The empty state resolved the Codex card only in update() — a forced
            // Dark/Light stayed on the user's Background here (#819, left open by
            // the Sparkline Table executor). Same resolver, same rule: the mode
            // owns the surface and the ink is judged against it.
            const emptyIn: CodexThemeInput = {
                hcActive: false, autoTheme: surfaceTone(surface),
                autoBgHex: background.backgroundColor.value.value,
                autoTransparencyPct: emptyTransparency, behindHex: behind,
                autoBgIsUnset: this.autoBgIsUnset(this.lastUpdateOptions?.dataViews?.[0]?.metadata?.objects, emptyTransparency),
            };
            const codex = this.onPage(resolveCodexTheme(this.formattingSettings.codexTheme, emptyIn), emptyIn);
            if (codex.mode !== "auto" || Visual.followsReportTheme(codex, emptyIn)) {
                surface = codex.surfaceHex;
                this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);
            }
            empty.style.color = adaptiveInk("#333333", "#333333", surface, codex, false, this.hostInk(codex));
        }
        this.container.appendChild(empty);
        this.padEmptyState(empty);
        // fix round 2: the card signature is applied BEFORE the message is fitted. Fix round 1 (891d04c) left this
        // call at the end of fitEmptyState, after its early returns, so a message that fits never applied the
        // saved style (Glass Tube drew corner brackets) or the high-contrast colour (shared2 S06, legacy view).
        // §8 — the empty state's corner brackets were the one applyCardSignature
        // call site that passed no high-contrast parameters, so they kept
        // painting the brand violet on a high-contrast canvas. Found by the
        // literal-colour audit; no NEXUS check covers this surface, so it is
        // measured by probe-MINE-2.py instead.
        //
        // `muted` must be dropped under HC, not just paired with hcColor:
        // shared/cardSignature.ts's styleBracket does
        //     const color = opts.muted ? opts.mutedColor : bandHex;
        // so a muted bracket DISCARDS the resolved colour and paints its own
        // default #8f8ab8 — passing hcColor alone changed nothing (measured).
        // Un-muting lets the palette colour through and drops the 0.4 opacity,
        // which is the right reading for high contrast anyway; glow is pinned
        // off there per the shared HC rule. Outside HC every argument is
        // unchanged, so the ordinary empty state renders exactly as before.
        applyCardSignature(this.cornerSignature, this.formattingSettings?.cardSignature, {
            autoHex: "#8f8ab8",
            hcActive: this.isHighContrast,
            hcColor: this.hcForeground,
            mirror: true,
            muted: !this.isHighContrast,
            glowMix: this.isHighContrast ? 0 : undefined
        });
        this.fitEmptyState(empty, message, short);
    }

    /** Fix round 1 (review Medium 5): a setup or diagnostic message never gives the root a scroll range. When the
     *  whole message does not fit, a fixed ladder of whole shorter wordings is tried: the first clause, the short
     *  label, nothing. The inset is never changed (it is the automatic value Content padding resolves against).
     *  A shortened message carries the full text as its tooltip and accessible name, read once (the visible
     *  words are hidden from assistive technology). A message that fits is left exactly as it was. */
    private fitEmptyState(empty: HTMLElement, message: string, short: string, body?: HTMLElement): void {
        // `body`: a message inside the Table body, which may be wider than the card (its columns); only the
        // body's vertical range counts there, its sideways overflow is hidden and never scrolls
        const c = this.container;
        const fits = () => (body ? body.scrollHeight <= body.clientHeight
            : c.scrollHeight <= c.clientHeight && c.scrollWidth <= c.clientWidth)
            && empty.scrollHeight <= empty.clientHeight && empty.scrollWidth <= empty.clientWidth;
        if (fits()) return;
        const clause = message.split(/[:;.](?:\s|$)/)[0].trim();
        const ladder = [clause, short, ""].filter((t, i, all) => t !== message && all.indexOf(t) === i);
        empty.title = message;
        empty.setAttribute("role", "note");
        empty.setAttribute("aria-label", message);
        const words = document.createElement("span");
        words.setAttribute("aria-hidden", "true");
        empty.textContent = "";
        empty.appendChild(words);
        for (const text of ladder) {
            words.textContent = text;
            if (fits()) return;
        }
    }

    private renderSparkline(
        data: (number | null)[],
        width: number,
        height: number,
        color: string,
        type: string,
        strokeWidth: number,
        showDot: boolean,
        dotColor: string,
        v3: {
            theme: Theme; hc: boolean; bandTint: boolean; bandColorHex: string | null;
            /** fix round 1 (R3): the row surface default marks must read on (absent: drawn as before), and whether
             *  the Dot Color was set (static or by rule) */
            markSurface?: string; dotSet?: boolean;
            /** Neon flare for this row's whole mark group, or null (#819). */
            neon: { color: string; glow: number } | null;
        }
    ): SVGSVGElement {
        const padding = Math.min(Math.max(2, strokeWidth), width / 2, height / 2);
        const svgNs = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(svgNs, "svg") as SVGSVGElement;
        svg.setAttribute("width", "100%");
        svg.setAttribute("height", String(height));
        svg.setAttribute("viewBox", "0 0 " + width + " " + height);
        svg.setAttribute("preserveAspectRatio", "none");
        svg.classList.add("sparkline-svg");
        // Neon (#819) — ONE filter on the group covers the line, the area
        // wash, the bars and the endpoint dot. It REPLACES the dark-theme
        // per-line drop-shadow below rather than stacking on it, so the glow
        // a viewer sees is always the card's Glow Strength, never 60% plus it.
        if (v3.neon) svg.style.filter = neonFilter(v3.neon.color, v3.neon.glow);

        // §1 — the domain is taken over OBSERVED readings only; a gap must not
        // drag the scale to zero the way the old null-becomes-zero coercion did.
        const observed = data.filter((v): v is number => v != null);
        const minVal = observed.length > 0 ? Math.min(...observed) : 0;
        const maxVal = observed.length > 0 ? Math.max(...observed) : 0;

        const barSlot = (width - padding * 2) / Math.max(1, data.length);
        const xScale = scaleLinear()
            .domain([0, data.length - 1])
            .range(type === "bar"
                ? [padding + barSlot / 2, width - padding - barSlot / 2]
                : [padding, width - padding]);

        const domainMin = type === "bar" ? Math.min(0, minVal) : minVal;
        const domainMax = type === "bar" ? Math.max(0, maxVal) : maxVal;
        const yScale = scaleLinear()
            .domain([domainMin, domainMax === domainMin ? domainMin + 1 : domainMax])
            .range([height - padding, padding]);

        if (type === "bar") {
            // Bar chart sparkline
            const barWidth = Math.max(0, barSlot - Math.min(1, barSlot / 4));
            const zeroY = yScale(0);
            for (let i = 0; i < data.length; i++) {
                // A gap draws NO bar — not a zero-height bar sitting on the
                // axis, which would read as an observed zero (§1).
                if (data[i] == null) continue;
                const rect = document.createElementNS(svgNs, "rect");
                const x = xScale(i) - barWidth / 2;
                const y = yScale(data[i] as number);
                const barHeight = Math.max(1, Math.abs(zeroY - y));
                rect.setAttribute("x", String(x));
                rect.setAttribute("y", String(Math.min(height - padding - barHeight, Math.min(zeroY, y))));
                rect.setAttribute("width", String(barWidth));
                rect.setAttribute("height", String(Math.max(0, barHeight)));
                rect.setAttribute("fill", color);
                rect.setAttribute("fill-opacity", v3.hc ? "1" : "0.7");
                svg.appendChild(rect);
            }
        } else {
            // Line or area
            // Soft area fill under the line — ALWAYS drawn now (the board's
            // spark grammar; the type control is retired). Bolder on dark so
            // the signal-coloured wash reads; softer on light. HC drops it.
            const isDark = v3.theme === "dark" && !v3.hc;
            // .defined() — a missing reading BREAKS the line and the fill (§1).
            // It is not interpolated across and it is not plotted at zero.
            if (type === "area") {
                const areaGen = area<number | null>()
                    .defined(d => d != null)
                    .x((_d, i) => xScale(i))
                    .y0(height - padding)
                    .y1(d => yScale(d as number))
                    .curve(curveMonotoneX);
                const areaPath = document.createElementNS(svgNs, "path");
                areaPath.setAttribute("d", areaGen(data) || "");
                areaPath.setAttribute("fill", v3.hc ? "none" : color);
                if (!v3.hc) areaPath.setAttribute("fill-opacity", isDark ? "0.30" : "0.15");
                svg.appendChild(areaPath);
            }

            const lineGen = line<number | null>()
                .defined(d => d != null)
                .x((_d, i) => xScale(i))
                .y(d => yScale(d as number))
                .curve(curveMonotoneX);

            const linePath = document.createElementNS(svgNs, "path");
            linePath.setAttribute("d", lineGen(data) || "");
            linePath.setAttribute("fill", "none");
            linePath.setAttribute("stroke", color);
            linePath.setAttribute("stroke-width", String(strokeWidth));
            linePath.setAttribute("stroke-linecap", "round");
            linePath.setAttribute("stroke-linejoin", "round");
            // Neon glow on dark (per-line inline filter, no shared-id collision
            // across the table's many sparks). Skipped when the Codex Neon
            // group flare above already owns this row's glow (#819).
            if (isDark && !v3.neon) {
                linePath.style.filter = `drop-shadow(0 0 2px color-mix(in srgb, ${color} 60%, transparent))`;
            }
            svg.appendChild(linePath);

            // v2 board look (01-18 Task 3) — min/max whisper ticks, the
            // SAME shared spark grammar element as pbiKpiSparklineCard
            // (Task 3, 01-16): short muted vertical dashes at the series'
            // two extreme points, skipped when flat (min===max, neither
            // point meaningfully "extreme") and under high-contrast (a
            // plain muted-hex tick is colour-only). Bar type has no line
            // to annotate, so whisker ticks are line/area-only, matching
            // the KPI Sparkline Card original.
            if (!v3.hc && observed.length > 0 && minVal !== maxVal) {
                const whiskerColor = v3.markSurface
                    ? readableMark(surfaceTokens(v3.theme).muted, v3.markSurface, 0.6) : surfaceTokens(v3.theme).muted;
                const minIdx = data.indexOf(minVal);
                const maxIdx = data.indexOf(maxVal);
                [minIdx, maxIdx].forEach((idx) => {
                    const cx = xScale(idx);
                    const cy = yScale(data[idx] as number);
                    const tick = document.createElementNS(svgNs, "line");
                    tick.setAttribute("x1", String(cx));
                    tick.setAttribute("x2", String(cx));
                    tick.setAttribute("y1", String(Math.max(0, cy - 3)));
                    tick.setAttribute("y2", String(Math.min(height, cy + 3)));
                    tick.setAttribute("stroke", whiskerColor);
                    tick.setAttribute("stroke-width", "1");
                    tick.setAttribute("opacity", "0.6");
                    svg.appendChild(tick);
                });
            }
        }

        // Last-point dot — band-tinted (01-18 Task 3, mirrors the
        // pbiKpiSparklineCard endpoint dot) when Band-Tint Endpoint Dot is
        // on and not high-contrast; otherwise the flat, per-row-fx-
        // resolved Dot Color exactly as it rendered before this plan
        // (D-16 — the toggle-off / HC paths are untouched).
        // The endpoint dot marks the last OBSERVED reading (§1) — a trailing
        // gap must not plant a dot on the axis at zero. With no band (a zero or
        // absent baseline, §5) the dot falls back to the flat Dot Color rather
        // than inheriting a colour the data does not support.
        const dotIdx = lastObservedIndex(data);
        if (showDot && dotIdx >= 0) {
            const lastIdx = dotIdx;
            const flatDot = v3.hc
                ? dotColor
                : (v3.bandTint ? (v3.bandColorHex ?? dotColor) : dotColor);
            // fix round 1 (R3): a DEFAULT dot (band tint, or the untouched Dot Color) reaches 3:1 on its row; a set
            // Dot Color or a Dot rule is drawn as given
            const defaultDot = !v3.dotSet || (v3.bandTint && !!v3.bandColorHex);
            const resolvedDotColor = !v3.hc && v3.markSurface && defaultDot ? readableMark(flatDot, v3.markSurface) : flatDot;
            const circle = document.createElementNS(svgNs, "circle");
            circle.setAttribute("cx", String(xScale(lastIdx)));
            circle.setAttribute("cy", String(yScale(data[lastIdx] as number)));
            circle.setAttribute("r", String(Math.max(2, strokeWidth)));
            circle.setAttribute("fill", resolvedDotColor);
            svg.appendChild(circle);
        }

        return svg;
    }

    // ─── Cycle plot (#1139) ─────────────────────────────────────────

    /** Localised string with {n} arguments; a missing key (the host echoes it back) uses the fallback. */
    private cycleText(key: string, fallback: string, ...args: string[]): string {
        const s = this.localizationManager.getDisplayName(key);
        const base = s && s !== key ? s : fallback;
        return base.replace(/\{(\d+)\}/g, (m, n: string) => args[Number(n)] ?? m);
    }

    private cycleDiagnosticText(d: CycleDiagnostic, count: number | undefined, num: (n: number) => string): string {
        const c = num(count ?? 0);
        switch (d) {
            case "missingRow": return this.cycleText("Cycle_Diag_MissingRow", "Cycle plot needs a Row Category: the recurring position, such as weekday or month of year");
            case "multipleRow": return this.cycleText("Cycle_Diag_MultipleRow", "Cycle plot takes one Row Category field; {0} are bound", c);
            case "missingBucket": return this.cycleText("Cycle_Diag_MissingBucket", "Cycle plot needs a Sparkline Category: the successive periods inside each panel, such as month start dates");
            case "multipleBucket": return this.cycleText("Cycle_Diag_MultipleBucket", "Cycle plot takes one Sparkline Category field; {0} are bound", c);
            case "missingValue": return this.cycleText("Cycle_Diag_MissingValue", "Cycle plot needs a Sparkline Value or a Measure");
            case "multipleValue": return this.cycleText("Cycle_Diag_MultipleValue", "Cycle plot takes one Sparkline Value field; {0} are bound", c);
            case "noRows": return this.cycleText("Cycle_Diag_NoRows", "No rows to plot");
            case "overRows": return this.cycleText("Cycle_Diag_OverRows", "Cycle plot handles up to {0} rows; this result has {1}. Filter the report to fewer rows", num(CYCLE_LIMITS.maxRawRows), c);
            case "overPanels": return this.cycleText("Cycle_Diag_OverPanels", "Cycle plot draws up to {0} panels; Row Category has {1} values. Filter it or bind a coarser field", num(CYCLE_LIMITS.maxPanels), c);
            case "overPoints": return this.cycleText("Cycle_Diag_OverPoints", "Cycle plot draws up to {0} points; this result has {1}. Filter the report or bind coarser periods", num(CYCLE_LIMITS.maxPoints), c);
            case "overflow": return this.cycleText("Cycle_Diag_Overflow", "A bucket total is too large to represent. Use Mean of observations or a smaller unit");
            default: return this.cycleText("Cycle_Diag_NoObservations", "No numeric readings to plot: every value is blank or not a number");
        }
    }

    private cycleShareText(model: CycleModel): string {
        switch (model.shares.state) {
            case "needsSum": return this.cycleText("Cycle_Share_NeedsSum", "Share-of-month bars need Sum aggregation: shares of a mean do not add up. Set Duplicate bucket aggregation to Sum");
            case "nonAdditive": return this.cycleText("Cycle_Share_Percent", "Share-of-month bars need an additive measure; this measure is a percentage. Switch Style to Weekday panels or Table rows.");
            case "nonFinite": return this.cycleText("Cycle_Share_NonFinite", "Share-of-month bars need finite readings: {0} readings are infinite or not a number. Filter them out, or switch Style to Weekday panels or Table rows.", (model.rawNonFinite).toLocaleString(this.host?.locale || undefined, { useGrouping: false }));
            case "overflow": return this.cycleText("Cycle_Share_Overflow", "Period totals are too large to represent, so shares cannot be computed. Use a smaller unit, or switch Style to Weekday panels or Table rows.");
            case "negative": return this.cycleText("Cycle_Share_Negative", "Share-of-month bars need non-negative values: a share of a total with negative parts is not defined. Switch Style to Weekday panels or Table rows, or filter out negative values.");
            case "capped": return this.cycleText("Cycle_Share_Capped", "Data limit reached; completeness not verified, so shares of the period total are not shown");
            case "partial": return this.cycleText("Cycle_Share_Partial", "Partial data: the host reduced this result, so shares of the period total are not shown");
            default: return this.cycleText("Cycle_Share_NoPeriods", "No complete period to share: every period is missing a {0} value or totals zero", model.roles.row.displayName);
        }
    }

    /** Coordinator ruling 2026-11-23 (owner veto open): a card with no room for one readable row or panel draws only
     *  its corner brackets, so the card says why on hover (title) and to assistive technology (aria-label). Set only
     *  then and removed on the next draw, so a card with room keeps its DOM exactly.
     *  Owner Desktop finding 3 ("blank black card with no message"): the message is also drawn as visible, centred,
     *  muted text at the card's font size whenever one line of it fits whole; below that the tooltip alone says it. */
    private markNoRoom(on: boolean): void {
        if (on) {
            const message = this.cycleText("Visual_NoRoom", "Enlarge the visual to see data");
            this.container.setAttribute("data-st-no-room", "");
            this.container.setAttribute("role", "img");
            this.container.setAttribute("title", message);
            this.container.setAttribute("aria-label", message);
            const look = this.noRoomLook;
            if (!look) return;
            const box = document.createElement("div");
            box.className = "st-no-room";
            box.setAttribute("aria-hidden", "true");
            const line = document.createElement("span");
            line.textContent = message;
            line.style.fontSize = `${look.font}px`;
            line.style.color = look.ink;
            box.appendChild(line);
            this.container.appendChild(box);
            // one whole line or nothing: the line's box must sit inside the card's inner box with 4 px either side
            if (line.offsetWidth > box.clientWidth - 8 || line.offsetHeight > box.clientHeight) box.remove();
        } else if (this.container.hasAttribute("data-st-no-room")) {
            for (const a of ["data-st-no-room", "role", "title", "aria-label"]) this.container.removeAttribute(a);
        }
    }

    private renderCycle(dataView: DataView | undefined, settings: CycleSettings, options?: VisualUpdateOptions): void {
        const locale = this.host?.locale || undefined;
        // Step 0 (fix round 1, owner 2026-11-20 "no comma by default"): the visual's own counts carry no format, so
        // they print without thousands separators.
        const num = (n: number) => n.toLocaleString(locale, { useGrouping: false });
        const categorical = dataView?.categorical;
        const categories = categorical?.categories ?? [];
        const values = categorical?.values ?? [];
        const toColumn = (c: powerbi.DataViewCategoryColumn | powerbi.DataViewValueColumn): CycleColumn =>
            ({ roles: c.source.roles, values: c.values, displayName: c.source.displayName, format: c.source.format, isDate: !!c.source.type?.dateTime });
        // a date prints in its column's format string on its local calendar day (never String() of the delivered
        // value: Desktop hands a dateTime category over as an ISO string in UTC)
        const result = buildCycleModel(
            { categories: categories.map(toColumn), values: values.map(toColumn), segment: !!dataView?.metadata?.segment },
            settings, (raw, column) => raw instanceof Date ? formatDateText(raw, column.format, locale) : this.categoryLabel(raw as powerbi.PrimitiveValue, column.format));
        if (result.ok === false) {
            this.renderEmpty(this.cycleDiagnosticText(result.diagnostic, result.count, num), "Not drawn");
            return;
        }
        const model = result.model;
        // Period buckets that are all month starts (or all year starts) read as "Jan 2026" (or "2026") in
        // the host locale rather than as a full date.
        if (model.chronological) {
            const dates = model.buckets.map(b => b.raw as Date);
            const monthStarts = dates.every(d => d.getDate() === 1);
            if (monthStarts) {
                const years = dates.every(d => d.getMonth() === 0);
                const opts: Intl.DateTimeFormatOptions = years ? { year: "numeric" } : { month: "short", year: "numeric" };
                const shortOpts: Intl.DateTimeFormatOptions = years ? { year: "numeric" } : { month: "short" };
                const fmtDate = (d: Date, o: Intl.DateTimeFormatOptions) => {
                    try { return d.toLocaleDateString(locale, o); } catch { return d.toLocaleDateString(undefined, o); }
                };
                for (const b of model.buckets) {
                    b.label = fmtDate(b.raw as Date, opts);
                    b.shortLabel = fmtDate(b.raw as Date, shortOpts);
                }
                model.lastBucketLabel = model.buckets[model.buckets.length - 1].label;
            }
        }
        // C's periods: a calendar month of date buckets reads "Jan 2025" ("Jan" where tight); a one-bucket period
        // reads as its bucket
        for (const per of model.periods) {
            if (per.month) {
                const d = per.raw as Date;
                const fmt = (o: Intl.DateTimeFormatOptions) => { try { return d.toLocaleDateString(locale, o); } catch { return d.toLocaleDateString(undefined, o); } };
                per.label = fmt({ month: "short", year: "numeric" });
                per.shortLabel = fmt({ month: "short" });
            } else {
                per.label = model.buckets[per.buckets[0]].label;
                per.shortLabel = model.buckets[per.buckets[0]].shortLabel;
            }
        }
        if (settings.style === "shareOfMonthBars" && model.shares.state !== "ok") {
            this.renderEmpty(this.cycleShareText(model), "Not drawn");
            return;
        }
        const rowColumn = categories[model.roles.rowIndex];
        const bucketColumn = categories[model.roles.bucketIndex];

        // Surface and theme: the same ladder as the Table (Background over the report background, then the
        // Codex mode), so a Cycle card sits on the surface its Table would.
        const background = this.formattingSettings.background;
        const bgHex = background.backgroundColor.value?.value ?? "#ffffff";
        const bgTransparency = this.backgroundOff() ? 100 : (background.transparency.value ?? 100);
        const behind = (this.host.colorPalette as any)?.background?.value ?? "#ffffff";
        let surface = this.isHighContrast ? this.hcBackground : compositeOver(bgHex, bgTransparency, behind);
        const cycleIn: CodexThemeInput = {
            hcActive: this.isHighContrast, autoTheme: surfaceTone(surface),
            autoBgHex: bgHex, autoTransparencyPct: bgTransparency, behindHex: behind,
            autoBgIsUnset: this.autoBgIsUnset(this.lastUpdateOptions?.dataViews?.[0]?.metadata?.objects, bgTransparency),
        };
        const codex = this.onPage(resolveCodexTheme(this.formattingSettings.codexTheme, cycleIn), cycleIn);
        if (codex.mode !== "auto" || Visual.followsReportTheme(codex, cycleIn)) {
            surface = codex.surfaceHex;
            this.container.style.backgroundColor = toRgba(codex.bgHex, codex.transparencyPct);
        }
        const hostInk = this.hostInk(codex);
        const theme = codex.theme;
        const tok = surfaceTokens(theme);
        const hc = this.isHighContrast;
        const fg = this.hcForeground;
        // Fill off: the striped track sits on the bare page, so it must separate from it at its lighter stripe
        // (fill-opacity 0.45), and the text on a striped row (Rows style only: elsewhere the muted ink also fills
        // marks) must read on the lifted stripe too.
        // On: the token and today's inks exactly.
        const track = !hc && this.backgroundOff() ? visibleChrome(tok.track, surface, 0.45) : tok.track;
        const onTrack = (ink: string) => !hc && this.backgroundOff() && settings.style === "tableRows" ? readableInk(ink, track) : ink;
        // Fix round 1 (R3, review Medium 4): every default ink and mark is resolved against the surface actually behind
        // it. The chained "against the surface, then the track" resolution could undo its first pass on the second
        // (the direction ink at 1.01:1 on a grey page); each stripe now gets its own palette (CyclePalette.at), with
        // the panel tracks composited at their drawn opacity (0.8 even, 0.45 odd) over the card surface.
        const stripeSurface: Record<CycleStripe, string> = {
            panelEven: compositeOver(track, 20, surface), panelOdd: compositeOver(track, 55, surface),
            rowTrack: track, rowSurface: surface
        };
        const base: CyclePalette = hc
            ? { hc, surface, text: fg, muted: fg, mean: fg, track: surface, up: fg, down: fg }
            : {
                hc, surface, text: onTrack(readableInk(hostInk ?? tok.text, surface)), muted: onTrack(readableInk(tok.muted, surface)),
                mean: readableInk(tok.muted, surface), track,
                // judged against both row fills (the striped track and the surface) so it reads on either
                up: readableInk(readableInk(directionColor(1, theme), surface), track),
                down: readableInk(readableInk(directionColor(-1, theme), surface), track)
            };
        const stripePalettes = new Map<CycleStripe, CyclePalette>();
        const palette: CyclePalette = hc ? base : {
            ...base,
            at: (stripe: CycleStripe) => {
                let q = stripePalettes.get(stripe);
                if (!q) {
                    const on = stripeSurface[stripe];
                    // an ink that already reads on this stripe is kept exactly as the base palette has it
                    const ink = (baseInk: string, preferred: string) => contrastRatio(baseInk, on) >= 4.5 ? baseInk : readableInk(preferred, on);
                    const mark = (baseMark: string) => contrastRatio(baseMark, on) >= 3 ? baseMark : readableMark(baseMark, on);
                    // a context bar (Share bars) is a data mark drawn at 0.45: kept when it reads at 3:1 there, else
                    // the nearest colour that does at 0.45, else (a mid-grey stripe, where no colour can at 0.45) opaque
                    const barReads = (c: string, o: number) => contrastRatio(compositeOver(c, Math.round((1 - o) * 100), on), on) >= 3.1;
                    const barAt = readableMark(base.muted, on, 0.45);
                    const bar = barReads(barAt, 0.45) ? { bar: barAt, barOpacity: 0.45 } : { bar: readableMark(base.muted, on), barOpacity: 1 };
                    q = { ...base, text: ink(base.text, hostInk ?? tok.text), muted: ink(base.muted, tok.muted), mean: mark(base.mean),
                        up: ink(base.up, directionColor(1, theme)), down: ink(base.down, directionColor(-1, theme)),
                        ...(bar.bar === base.muted && bar.barOpacity === 0.45 ? {} : bar) };
                    stripePalettes.set(stripe, q);
                }
                return q;
            }
        };

        // Observation colour per panel: a per-category fx / instance colour, else a user-set Sparkline
        // Color, else the accent. Resolved once per panel; high contrast takes the host foreground.
        const spk = this.formattingSettings.sparklineCardSettings;
        const colorHelper = new ColorHelper(this.host.colorPalette,
            { objectName: "sparklineSettings", propertyName: "sparklineColor" }, spk.sparklineColor.value.value);
        const constantSet = dataView?.metadata?.objects?.sparklineSettings?.sparklineColor !== undefined;
        const accent = readableInk(accentToken(theme), surface);
        const lineSet = model.panels.map(panel => constantSet || rowColumn.objects?.[panel.firstSeen]?.sparklineSettings?.sparklineColor !== undefined);
        const lines = model.panels.map(panel => {
            if (hc) return fg;
            const objects = rowColumn.objects?.[panel.firstSeen];
            if (objects?.sparklineSettings?.sparklineColor !== undefined) {
                return colourHex(colorHelper.getColorForMeasure(objects, "sparklineColor"), accent);
            }
            return constantSet ? spk.sparklineColor.value.value : accent;
        });

        const valueFormat = model.roles.value.format;
        // the typographic minus (U+2212) for a negative sign: the first "-" before the first digit
        const minus = (text: string) => {
            const at = text.indexOf("-"), digit = text.search(/\d/);
            return at >= 0 && (digit < 0 || at < digit) ? text.slice(0, at) + "\u2212" + text.slice(at + 1) : text;
        };
        const percent = isPercentFormat(valueFormat);
        const ptsDecimals = Math.max(1, ((valueFormat ?? "").match(/\.(0+)/) || ["", ""])[1].length);
        const signal = this.renderEvents.signal;
        const view: CycleView = {
            font: bounded(this.formattingSettings.tableCardSettings.fontSize.value, 12, 8, 72),
            palette,
            lineFor: i => lines[i],
            // fix round 1 (R3): a default observation colour (the accent) reaches 3:1 on the stripe it is drawn on;
            // a per-category rule or a set Sparkline Color is drawn as given
            lineOn: (i, stripe) => hc || lineSet[i] ? lines[i]
                : (contrastRatio(lines[i], stripeSurface[stripe]) >= 3 ? lines[i] : readableMark(lines[i], stripeSurface[stripe])),
            fmt: v => minus(formatModelNumber(v, valueFormat, locale)),
            pct: v => minus(formatModelNumber(v, "0.0%", locale)),
            pts: v => this.cycleText("Cycle_Pts", "{0} pts", formatModelNumber(v * 100, "0." + "0".repeat(ptsDecimals), locale)),
            percent,
            t: (key, fallback, ...args) => this.cycleText(key, fallback, ...args),
            rowName: model.roles.row.displayName,
            shed: [],
            on: (el, type, fn) => el.addEventListener(type, fn, { signal }),
        };

        const root = document.createElement("div");
        root.className = "st-cycle-root";
        root.style.color = palette.text;
        this.container.appendChild(root);
        // Content padding (2026-11-16): the root covers the container's padding box edge to edge and its own
        // padding is the Cycle inset. Unset sides keep the stylesheet's 8/12/6/12 (no inline style at all when
        // nothing is saved); saved sides replace them and yield first when the content box would drop under
        // the per-panel plot minimum (the starvation rule).
        const cyclePad = holdPad(resolvePad(dataView?.metadata?.objects?.contentPadding as Record<string, unknown> | undefined, CYCLE_AUTO_PAD),
            this.strokeClearance(this.settingsBorderWidth(dataView)));
        if (anyExplicit(cyclePad)) {
            const min = cycleMinimumPlot(view.font, settings.style === "shareOfMonthBars" ? model.periods.length : model.buckets.length);
            const frame = this.paddingFrame(dataView);
            const p = yieldPad(cyclePad, frame.width, frame.height, min.width, min.height);
            root.style.padding = `${p.top}px ${p.right}px ${p.bottom}px ${p.left}px`;
        }
        const titleFmt = this.formattingSettings.titleSettings;
        if (titleFmt?.showTitle?.value && titleFmt?.titleText?.value) {
            const titleEl = document.createElement("div");
            titleEl.className = "st-cycle-title";
            titleEl.textContent = String(titleFmt.titleText.value);
            titleEl.title = String(titleFmt.titleText.value);
            titleEl.style.fontFamily = titleFmt.titleFontFamily?.value || "Segoe UI, sans-serif";
            // the effective Cycle title size is clamped to 8..40 px so a saved size cannot crowd out the plot
            titleEl.style.fontSize = `${bounded(titleFmt.titleFontSize?.value, 14, 8, 40)}px`;
            titleEl.style.fontWeight = this.weightFor(titleFmt.titleBold?.value, "400");
            titleEl.style.fontStyle = titleFmt.titleItalic?.value ? "italic" : "normal";
            titleEl.style.textDecoration = titleFmt.titleUnderline?.value ? "underline" : "none";
            titleEl.style.textAlign = textAlignFor(titleFmt.titleAlign?.value as string);
            titleEl.style.color = hc ? fg : adaptiveInk(titleFmt.titleColor?.value?.value || "#1a1a2e", "#1a1a2e", surface, codex, this.formattingSettings.codexTheme.currentMode() !== "auto", hostInk);
            root.appendChild(titleEl);
        }
        const body = document.createElement("div");
        body.className = "st-cycle-body st-cycle-" + settings.style;
        root.appendChild(body);

        const notices: string[] = [];
        // an authoring hint: only while the report is edited (Edit or InFocusEdit); absent or View means a reader,
        // who cannot rebind fields
        const editing = options?.viewMode === VIEW_MODE.Edit || options?.viewMode === VIEW_MODE.InFocusEdit;
        if (model.roles.seriesSource === "lastMeasure" && editing) {
            notices.push(this.cycleText("Cycle_Notice_LastMeasure", "Showing {0} (last measure). Add a field to Sparkline Value to choose.", model.roles.value.displayName));
        }
        if (model.completeness === "unverified") notices.push(this.cycleText("Cycle_Notice_Capped", "Data limit reached ({0} rows); completeness not verified", num(CYCLE_LIMITS.maxRawRows)));
        if (model.completeness === "partial") notices.push(this.cycleText("Cycle_Notice_Partial", "Partial data: the host returned a reduced result"));
        if (model.excluded > 0) notices.push(this.cycleText("Cycle_Notice_Excluded", "{0} blank or non-numeric readings left out", num(model.excluded)));
        if (settings.style === "shareOfMonthBars" && model.shares.validPeriods < model.periods.length) {
            // the affected periods by name, at most three, then "+n more"
            const named = (reasons: string[]) => {
                const labels = model.periods.filter((_, j) => reasons.indexOf(model.shares.periodReason[j]) >= 0).map(b => b.label);
                const shown = labels.slice(0, 3).join(", ");
                return labels.length > 3 ? shown + " " + this.cycleText("Cycle_ListMore", "+{0} more", num(labels.length - 3)) : shown;
            };
            const missing = named(["incomplete", "zero"]);
            if (missing) notices.push(this.cycleText("Cycle_Notice_NotShared", "Not shared: {0} (a category is missing there or the total is zero)", missing));
            const tooLarge = named(["overflow"]);
            if (tooLarge) notices.push(this.cycleText("Cycle_Notice_TooLarge", "Total too large to represent: {0}", tooLarge));
        }
        if (!interactivePoints(model)) {
            notices.push(this.cycleText("Cycle_Notice_PointCap", "{0} points drawn; individual points are selectable up to {1}. Select a panel or row instead.",
                num(model.observedPoints), num(CYCLE_LIMITS.maxPointNodes)));
        }
        if (notices.length) {
            // one block per notice, each wrapping to at most two lines (full text in its title)
            const notice = document.createElement("div");
            notice.className = "st-cycle-notice";
            notice.setAttribute("role", "status");
            notice.style.color = palette.text;
            notice.style.fontSize = `${Math.max(11, Math.round(view.font * 0.92 * 10) / 10)}px`;
            notice.style.borderTopColor = hc ? fg : tok.track;
            for (const text of notices) {
                const item = document.createElement("div");
                item.className = "st-cycle-notice-item";
                item.textContent = text;
                item.title = text;
                notice.appendChild(item);
            }
            root.appendChild(notice);
        }

        const rendered = settings.style === "tableRows" ? renderTableRows(body, model, view)
            : settings.style === "shareOfMonthBars" ? renderShareBars(body, model, view)
                : renderWeekdayPanels(body, model, view);
        const marks = rendered.marks;
        // A card too small for one readable panel or row draws none (fix round 3, R3a): say so on hover, and in muted
        // text at the card's font size when one line fits.
        this.noRoomLook = { font: view.font, ink: base.muted };
        if (!Array.from(body.querySelectorAll(".st-cycle-panel, .st-cycle-row")).some(el => el.getClientRects().length > 0)) {
            this.markNoRoom(true);
        }

        const identities = new Map<CycleMark, ISelectionId[]>();
        const identitiesOf = (mark: CycleMark): ISelectionId[] => {
            let ids = identities.get(mark);
            if (ids) return ids;
            const panel = model.panels[mark.panel];
            // C's points are periods (a calendar month folds several date buckets)
            const rows = mark.kind === "panel" ? panel.rows
                : settings.style === "shareOfMonthBars" ? model.periodCells[mark.panel][mark.bucket].sources : panel.cells[mark.bucket].sources;
            const seen = new Set<string>();
            ids = [];
            for (const r of rows) {
                const builder = this.host.createSelectionIdBuilder().withCategory(rowColumn, r);
                if (mark.kind === "point") builder.withCategory(bucketColumn, r);
                const id = builder.createSelectionId();
                const key = id.getKey();
                if (!seen.has(key)) { seen.add(key); ids.push(id); }
            }
            identities.set(mark, ids);
            return ids;
        };
        const selectedInk = (this.host.colorPalette as any)?.foregroundSelected?.value ?? fg;
        this.cycleState = {
            marks, identities, identitiesOf, hc,
            ring: hc ? selectedInk : accent,
            pointRing: hc ? selectedInk : palette.text,
        };
        this.wireCycle(model, view, settings, marks, identitiesOf, rendered.reveal);

        applyCardSignature(this.cornerSignature, this.formattingSettings.cardSignature, {
            autoHex: neonColorFor(accentToken(theme), codex),
            flareHex: flareHexFor(codex),
            hcActive: hc,
            hcColor: fg,
            mirror: true,
            glowMix: hc ? 0 : (codex.neon ? codex.glow : (theme === "dark" ? 55 : 0)),
            muted: false
        });
        this.container.style.boxSizing = "border-box";
        applyBorder(this.container, this.formattingSettings.visualBorder, {
            hcActive: hc,
            hcColor: fg,
            palette: this.host.colorPalette,
            metadataObjects: colourSafeObjects(dataView?.metadata?.objects),
        });
        this.applyCycleSelection();
    }

    /** Tooltips, selection (Ctrl/Meta adds), keyboard (roving focus) and context menu for every Cycle mark.
     *  Every listener rides this render's AbortController, so a re-render, a mode switch or destroy drops
     *  them all. */
    private wireCycle(model: CycleModel, view: CycleView, settings: CycleSettings, marks: CycleMark[], identitiesOf: (m: CycleMark) => ISelectionId[],
        reveal: (panel: number) => void): void {
        const signal = this.renderEvents.signal;
        const on = <K extends keyof HTMLElementEventMap>(el: Element, type: K, fn: (e: HTMLElementEventMap[K]) => void) =>
            el.addEventListener(type, fn as EventListener, { signal });
        const allowed = this.interactionsAllowed();
        const panels = marks.filter(m => m.kind === "panel");
        const pointsOf = (i: number) => marks.filter(m => m.kind === "point" && m.panel === i);
        const horizontal = settings.style !== "tableRows";
        const aggregation = settings.bucketAggregation === "mean"
            ? this.cycleText("Cycle_Tip_Mean", "Mean of observations") : this.cycleText("Cycle_Tip_Sum", "Sum");
        const bucketName = model.roles.bucket.displayName;
        const valueName = model.roles.value.displayName;
        const lastLabel = model.lastBucketLabel ?? "";
        const share = settings.style === "shareOfMonthBars";

        // what the card shed to fit (key line, notices) rides in every tooltip
        const shedItems = (): VisualTooltipDataItem[] => view.shed.map(t => ({ displayName: this.cycleText("Cycle_Tip_Key", "Key"), value: t }));
        const tooltipFor = (m: CycleMark): VisualTooltipDataItem[] => [...tipItems(m), ...shedItems()];
        const tipItems = (m: CycleMark): VisualTooltipDataItem[] => {
            const panel = model.panels[m.panel];
            const items: VisualTooltipDataItem[] = [{ displayName: view.rowName, value: panelLabel(panel, view) }];
            if (m.kind === "panel") {
                if (share) {
                    const ms = model.shares.meanShare[m.panel];
                    items.push({ displayName: this.cycleText("Cycle_Tip_MeanShare", "Mean share of period total"), value: ms === null ? "—" : view.pct(ms) });
                    const lp = model.periods.length - 1;
                    const ls = model.shares.shares[m.panel][lp];
                    items.push({ displayName: lp >= 0 ? model.periods[lp].label : lastLabel, value: ls === null ? "—" : view.pct(ls) });
                } else {
                    items.push({ displayName: this.cycleText("Cycle_Tip_PanelMean", "Panel mean"), value: panel.mean === null ? "—" : view.fmt(panel.mean) });
                    // partitioned input: the panel's own latest reading, under its own date
                    items.push({ displayName: model.partitioned && panel.latestBucket >= 0 ? model.buckets[panel.latestBucket].label : lastLabel,
                        value: panel.latest === null ? "—" : view.fmt(panel.latest) });
                }
                items.push({ displayName: this.cycleText("Cycle_Tip_Observed", "Periods observed"), value: this.cycleText("Cycle_Tip_OfN", "{0} of {1}", String(panel.observed), String(model.buckets.length)) });
                items.push({ displayName: this.cycleText("Cycle_Tip_Aggregation", "Duplicate bucket aggregation"), value: aggregation });
                return items;
            }
            const cell = share ? model.periodCells[m.panel][m.bucket] : panel.cells[m.bucket];
            const pointLabel = share ? model.periods[m.bucket].label : model.buckets[m.bucket].label;
            items.push({ displayName: bucketName, value: pointLabel });
            items.push({ displayName: valueName, value: cell.value === null ? "—" : view.fmt(cell.value) });
            items.push({ displayName: this.cycleText("Cycle_Tip_Aggregation", "Duplicate bucket aggregation"),
                value: this.cycleText("Cycle_Tip_AggOf", "{0} of {1} readings", aggregation, String(cell.count)) });
            if (share) {
                const sh = model.shares.shares[m.panel][m.bucket];
                const total = model.shares.totals[m.bucket];
                items.push({ displayName: this.cycleText("Cycle_Tip_Share", "Share of visible period total"), value: sh === null ? "—" : view.pct(sh) });
                items.push({ displayName: this.cycleText("Cycle_Tip_Numerator", "Numerator"), value: cell.value === null ? "—" : view.fmt(cell.value) });
                items.push({ displayName: this.cycleText("Cycle_Tip_Denominator", "Denominator: {0} total", pointLabel), value: total === null ? "—" : view.fmt(total) });
                const ms = model.shares.meanShare[m.panel];
                if (settings.showMean) items.push({ displayName: this.cycleText("Cycle_Tip_MeanShare", "Mean share of period total"), value: ms === null ? "—" : view.pct(ms) });
            } else if (settings.showMean) {
                items.push({ displayName: this.cycleText("Cycle_Tip_PanelMean", "Panel mean"), value: panel.mean === null ? "—" : view.fmt(panel.mean) });
            }
            return items;
        };

        const select = (m: CycleMark, multi: boolean) => {
            if (!allowed) return;
            const ids = identitiesOf(m);
            if (!ids.length) return;
            this.selectionManager.select(ids, multi).then(sel => this.applyCycleSelection(sel));
        };
        const menu = (m: CycleMark, x: number, y: number) => {
            const ids = identitiesOf(m);
            // one identity when the mark resolves to one; otherwise the empty identity (stated limit)
            this.selectionManager.showContextMenu(ids.length === 1 ? ids[0] : {} as ISelectionId, { x, y });
        };
        const focus = (m: CycleMark | undefined) => {
            if (!m) return;
            // a mark on another page: turn to its page first
            reveal(m.panel);
            for (const other of marks) other.el.setAttribute("tabindex", "-1");
            m.el.setAttribute("tabindex", "0");
            (m.el as HTMLElement).focus();
        };

        // Escape is consumed only when it dismisses something local: an open tooltip first (opened by focus or by
        // the pointer: one state, `tipFor`), then a selection. With nothing to dismiss it propagates to the host.
        let tipFor: CycleMark | null = null;
        const hideTip = () => {
            if (!tipFor) return;
            tipFor = null;
            this.tooltipService.hide({ isTouchEvent: false, immediately: true });
        };
        // A point's tooltip is anchored on the point itself (not the pointer), a panel's at the pointer; either
        // way the anchor is held inside the card, so the host draws the tooltip on its mark.
        const anchor = (m: CycleMark, e?: MouseEvent): [number, number] => {
            const card = this.container.getBoundingClientRect();
            let x: number, y: number;
            if (m.kind === "point" || !e) {
                const box = m.el.getBoundingClientRect();
                x = box.x + box.width / 2;
                y = box.y + box.height / 2;
            } else { x = e.clientX; y = e.clientY; }
            return [Math.min(card.right, Math.max(card.left, x)), Math.min(card.bottom, Math.max(card.top, y))];
        };
        const showTipAt = (m: CycleMark) => {
            this.tooltipService.show({ coordinates: anchor(m), isTouchEvent: false, dataItems: tooltipFor(m), identities: identitiesOf(m) });
            tipFor = m;
        };

        for (const m of marks) {
            const el = m.el;
            // pointer events act on the panel's whole group surface; keyboard and focus on its control
            const pointer: Element = m.surface ?? el;
            (pointer as HTMLElement).style.cursor = allowed ? "pointer" : "default";
            if (!allowed) el.setAttribute("tabindex", "-1");
            on(pointer, "mousemove", (e: MouseEvent) => {
                if (m.kind === "panel" && (e.target as Element).closest?.(".st-cycle-point")) return;
                this.tooltipService.show({ coordinates: anchor(m, e), isTouchEvent: false, dataItems: tooltipFor(m), identities: identitiesOf(m) });
                tipFor = m;
                if (m.kind === "point") e.stopPropagation();
            });
            on(pointer, "mouseleave", () => {
                tipFor = null;
                this.tooltipService.hide({ isTouchEvent: false, immediately: false });
            });
            on(pointer, "click", (e: MouseEvent) => {
                if (m.kind === "panel" && (e.target as Element).closest?.(".st-cycle-point")) return;
                e.stopPropagation();
                // Ctrl, Cmd or Shift adds to the selection (fix round 3, R3f)
                select(m, e.ctrlKey || e.metaKey || e.shiftKey);
            });
            on(pointer, "contextmenu", (e: MouseEvent) => {
                if (m.kind === "panel" && (e.target as Element).closest?.(".st-cycle-point")) return;
                e.preventDefault();
                e.stopPropagation();
                if (this.disposed || !allowed) return;
                menu(m, e.clientX, e.clientY);
            });
            if (m.kind === "point") {
                // a keyboard user reaches a point's numbers the way a pointer does: focus shows, blur hides
                on(el, "focus", () => { if (allowed) showTipAt(m); });
                on(el, "blur", () => { if (tipFor === m) hideTip(); });
            }
            on(el, "keydown", (e: KeyboardEvent) => {
                if (!allowed) return;
                const panelIndex = panels.findIndex(p => p.panel === m.panel);
                const nextPanel = horizontal ? "ArrowRight" : "ArrowDown";
                const prevPanel = horizontal ? "ArrowLeft" : "ArrowUp";
                const enter = horizontal ? "ArrowDown" : "ArrowRight";
                let handled = true;
                if (e.key === "Enter" || e.key === " ") select(m, e.ctrlKey || e.metaKey);
                else if (e.key === "Escape") {
                    if (tipFor) hideTip();
                    else if (this.selectionManager.getSelectionIds().length > 0) {
                        this.selectionManager.clear().then(() => this.applyCycleSelection([]));
                        if (m.kind === "point") focus(panels[panelIndex]);
                    } else handled = false;
                } else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
                    const box = el.getBoundingClientRect();
                    menu(m, box.x, box.y);
                } else if (m.kind === "panel") {
                    if (e.key === nextPanel) focus(panels[Math.min(panels.length - 1, panelIndex + 1)]);
                    else if (e.key === prevPanel) focus(panels[Math.max(0, panelIndex - 1)]);
                    else if (e.key === "Home") focus(panels[0]);
                    else if (e.key === "End") focus(panels[panels.length - 1]);
                    else if (e.key === enter) focus(pointsOf(m.panel)[0]);
                    else handled = false;
                } else {
                    const pts = pointsOf(m.panel);
                    const at = pts.indexOf(m);
                    if (e.key === "ArrowRight") focus(pts[Math.min(pts.length - 1, at + 1)]);
                    else if (e.key === "ArrowLeft") focus(pts[Math.max(0, at - 1)]);
                    else if (e.key === "Home") focus(pts[0]);
                    else if (e.key === "End") focus(pts[pts.length - 1]);
                    else if (e.key === "ArrowUp" || (!horizontal && e.key === "ArrowDown")) focus(panels[panelIndex]);
                    else handled = false;
                }
                if (handled) { e.preventDefault(); e.stopPropagation(); }
            });
        }
    }

    /** Selection state of the Cycle marks: a mark is selected when one of its identities is in the host's
     *  selection. Panels show a ring and, outside high contrast, panels with nothing selected dim. */
    private applyCycleSelection(ids: powerbi.extensibility.ISelectionId[] = this.selectionManager.getSelectionIds()): void {
        const state = this.cycleState;
        if (this.disposed || !state) return;
        const any = ids.length > 0;
        const picked = new Map<CycleMark, boolean>();
        const touched = new Set<number>();
        for (const m of state.marks) {
            const sel = any && state.identitiesOf(m).some(own =>
                ids.some(id => own.equals(id as ISelectionId) || (id as ISelectionId).includes?.(own)));
            picked.set(m, sel);
            if (sel) touched.add(m.panel);
        }
        for (const m of state.marks) {
            const sel = picked.get(m) === true;
            m.el.setAttribute("aria-pressed", String(sel));
            if (m.kind === "panel") {
                // the ring and the dimming sit on the panel's group; aria-pressed on its control
                const el = (m.surface ?? m.el) as HTMLElement;
                el.style.outline = sel ? `2px solid ${state.ring}` : "";
                el.style.outlineOffset = "-2px";
                el.style.opacity = !state.hc && any && !touched.has(m.panel) ? "0.45" : "";
            } else {
                if (sel) {
                    m.el.setAttribute("stroke", state.pointRing);
                    m.el.setAttribute("stroke-width", "2");
                } else {
                    m.el.removeAttribute("stroke");
                    m.el.removeAttribute("stroke-width");
                }
                // fix round 3 (R3f): as in Power BI's own column charts, a drawn bar outside the selection dims inside
                // the panel that holds the selected bar too (the other panels dim as a whole, above); a point's hit
                // target is transparent and a line has no per-point mark, so a Weekday point is ringed instead
                if (m.drawn) m.drawn.style.opacity = !state.hc && any && !sel && touched.has(m.panel) ? "0.45" : "";
            }
        }
    }

    private listen<K extends keyof HTMLElementEventMap>(
        element: HTMLElement, type: K, listener: (event: HTMLElementEventMap[K]) => void
    ): void {
        element.addEventListener(type, listener, { signal: this.renderEvents.signal });
    }

    private interactionsAllowed(): boolean {
        return (this.host as typeof this.host & { allowInteractions?: boolean }).allowInteractions !== false;
    }

    private applySelection(ids: powerbi.extensibility.ISelectionId[] = this.selectionManager.getSelectionIds()): void {
        if (this.disposed) return;
        // A row is selected when any data row of its Row Category is (finding 12: the row owns the whole set).
        const picked = this.selectionRows.map(row => row.identities.some(own =>
            ids.some(id => own.equals(id as ISelectionId) || (id as ISelectionId).includes?.(own))));
        const any = picked.some(Boolean);
        this.selectionRows.forEach((row, index) => {
            const selected = picked[index];
            row.element.setAttribute("aria-selected", String(selected));
            const ink = this.isHighContrast
                ? (this.host.colorPalette as any).foregroundSelected?.value ?? this.hcForeground
                : row.element.style.color;
            row.element.style.outline = selected ? `2px solid ${ink}` : "";
            row.element.style.outlineOffset = "-2px";
            // the suite's selection pattern (the Cycle panels above): outside high contrast, rows outside the
            // selection dim while anything is selected; nothing selected leaves every row as drawn
            row.element.style.opacity = !this.isHighContrast && any && !selected ? "0.45" : "";
        });
    }

    public destroy(): void {
        if (this.disposed) return;
        this.disposed = true;
        this.renderEvents.abort();
        // Drop the in-flight licence check FIRST: its redraw callback replays
        // update() against a torn-down target otherwise (NEXUS lifecycle finding).
        this.licenseGate.dispose();
        // §12 — cancel the document-level drag listeners this visual owns and
        // drop the cached update options, so nothing can persist a width vector
        // or replay a render against a torn-down target after teardown.
        this.cancelDrag?.();
        this.cancelDrag = null;
        this.lastUpdateOptions = null;
        if (this.contextMenuHandler) {
            this.target.removeEventListener("contextmenu", this.contextMenuHandler);
        }
        this.target.removeEventListener("click", this.backgroundClickHandler);
        this.selectionRows = [];
        this.cycleState = null;
        this.tooltipService.hide({ isTouchEvent: false, immediately: true });
        this.cornerSignature?.destroy();
        this.cornerSignature = null;
        while (this.container && this.container.firstChild) {
            this.container.removeChild(this.container.firstChild);
        }
        this.container?.remove();
        this.container = null;
        this.target = null;
    }

    /** Show Background (2026-11-16): true only when the report saved it off; absent = on = today. */
    private backgroundOff(): boolean {
        return this.formattingSettings?.background?.show?.value === false;
    }

    /** Show Background off (amended 2026-11-16): with no fill, the bare page is the surface in EVERY mode, so the
     *  resolution is Automatic's (tone, surface, ink and chrome from the host palette, exactly as Automatic) and the
     *  forced mode keeps only its accent: the Neon flare colour and glow. Without this a forced Dark / Neon ink stayed
     *  near white on a light page. On, or Automatic, or high contrast: the resolver's answer unchanged. */
    /** Shared-code round 2, rule 1 (owner 2026-11-20): Automatic follows a dark report theme where the report holds
     *  no Background colour. Only a PAINTED Background qualifies (transparency under 100, Show Background on: off
     *  already reads 100): an unpainted one paints nothing and the theme ladder already takes its tone from what is
     *  behind it, so nothing changes there. The Background Colour slice carries no selector, so a conditional-
     *  formatting rule's result arrives in metadata.objects.background.backgroundColor, the field
     *  backgroundColorIsUnset reads: a rule-resolved colour counts as set (false), exactly as a picked one does,
     *  white included. */
    private autoBgIsUnset(objects: powerbi.DataViewObjects | undefined, transparencyPct: number): boolean {
        return (transparencyPct ?? 100) < 100 && backgroundColorIsUnset(objects);
    }

    /** True when the resolver replaced Automatic's fill with the Dark card (rule 1 fired at this call site). */
    private static followsReportTheme(r: ResolvedCodexTheme, p: CodexThemeInput): boolean {
        return r.mode === "auto" && p.autoBgIsUnset === true && r.bgHex !== p.autoBgHex;
    }

    /** Desktop 2026-11-28 wildcard constant (audit of release 1.0.0.25, a236da1): Power BI Desktop saves a CONSTANT
     *  Text Color / Measure Text Color swatch for these wildcard-selector slices only as per-instance objects, so
     *  metadata.objects carries nothing, tableSet() reads "untouched", and every row arrives with the same colour,
     *  which the fx path painted verbatim (#F5F5F5 on forced Light, #101018 on forced Dark, ~1:1). A colour identical
     *  on every row (case-insensitive) is the author's constant, not a rule: under a forced mode it takes the swatch
     *  guard. "" when the mode is Automatic, the property is saved in metadata.objects (the swatch path already guards
     *  it), any row lacks the property, or the rows differ. Cached per dataView. */
    private wildcardConstantInk(dataView: powerbi.DataView, rows: RowData[], property: "textColor" | "measureTextColor",
        codex: ResolvedCodexTheme, resolve: (row: RowData) => string | null): string {
        if (codex.mode === "auto" || rows.length === 0) return "";
        if ((dataView.metadata?.objects?.tableSettings as Record<string, unknown> | undefined)?.[property] !== undefined) return "";
        if (this.wildcardInkCache.dataView !== dataView) this.wildcardInkCache = { dataView, inks: new Map() };
        const hit = this.wildcardInkCache.inks.get(property);
        if (hit !== undefined) return hit;
        let common = "";
        for (const row of rows) {
            const c = resolve(row);
            if (!c || (common && c.toLowerCase() !== common.toLowerCase())) { common = ""; break; }
            common = c;
        }
        this.wildcardInkCache.inks.set(property, common);
        return common;
    }

    private onPage(r: ResolvedCodexTheme, p: CodexThemeInput): ResolvedCodexTheme {
        if (!this.backgroundOff() || r.mode === "auto" || p.hcActive) return r;
        return {
            ...r, mode: "auto", theme: p.autoTheme, bgHex: p.autoBgHex, transparencyPct: p.autoTransparencyPct,
            surfaceHex: compositeOver(p.autoBgHex, p.autoTransparencyPct, p.behindHex),
        };
    }

    /** Show Background off: with no fill the surface is whatever the host puts behind the visual, so an untouched ink
     *  starts from the host palette's foreground (judged against colorPalette.background, which the theme ladder then
     *  reads as the surface) instead of from the saved Background Colour that is not painted. Every mode reaches here
     *  as Automatic (onPage); high contrast keeps its own rule. Undefined = today's ink.
     *  Not detectable: a page colour set on the report canvas that differs from the theme's background. */
    private hostInk(codex: ResolvedCodexTheme): string | undefined {
        if (!this.backgroundOff() || codex.mode !== "auto" || this.isHighContrast) return undefined;
        const fg = (this.host.colorPalette as any)?.foreground?.value;
        return typeof fg === "string" && /^#[0-9a-f]{6}$/i.test(fg) ? fg : undefined;
    }

    public getFormattingModel(): powerbi.visuals.FormattingModel {
        this.formattingSettings.codexTheme.reveal();
        this.formattingSettings.cycleSettings.reveal();
        this.revealContentPadding();
        return this.formattingSettingsService.buildFormattingModel(this.formattingSettings);
    }

    /** The box Content padding divides: the target less the visual's own border (resolved from the settings,
     *  because applyBorder runs at the end of a render). Measured on the target, not the container: a
     *  border-box container cannot shrink below its own padding, so its size would grow with the padding. */
    private paddingFrame(dataView: DataView | undefined): { width: number; height: number } {
        const b = this.settingsBorderWidth(dataView);
        return { width: Math.max(0, this.target.clientWidth - 2 * b), height: Math.max(0, this.target.clientHeight - 2 * b) };
    }

    /** Content padding on an empty/setup state (2026-11-16). Absent (or no side saved): untouched, so the
     *  message keeps today's place. Otherwise the message covers the container's padding box edge to edge and
     *  centres in the padded box: each side's AUTOMATIC value is today's distance from the inside of the border
     *  to the message box (the container's computed padding plus the message's own stylesheet padding), a saved
     *  side replaces it, and saved sides yield (starvation rule) before the message drops under EMPTY_MIN. */
    private padEmptyState(empty: HTMLElement): void {
        const saved = this.lastUpdateOptions?.dataViews?.[0]?.metadata?.objects?.contentPadding as Record<string, unknown> | undefined;
        const box = getComputedStyle(this.container), own = getComputedStyle(empty);
        const auto: Pad = { top: 0, right: 0, bottom: 0, left: 0 };
        for (const side of ["top", "right", "bottom", "left"] as const) {
            auto[side] = (parseFloat(box.getPropertyValue(`padding-${side}`)) || 0) + (parseFloat(own.getPropertyValue(`padding-${side}`)) || 0);
        }
        // the empty state does not repaint the border, so the clearance uses the border the container carries now
        const r = holdPad(resolvePad(saved, auto), this.strokeClearance(parseFloat(box.borderLeftWidth) || 0));
        if (!anyExplicit(r)) return;
        // the message box is the container's padding box (inside whatever border the container carries now;
        // the empty state does not repaint the border, so the settings may not describe it)
        const p = yieldPad(r, this.container.clientWidth, this.container.clientHeight, EMPTY_MIN.width, EMPTY_MIN.height);
        empty.style.position = "absolute";
        empty.style.inset = "0";
        empty.style.width = empty.style.height = "auto";
        empty.style.padding = `${p.top}px ${p.right}px ${p.bottom}px ${p.left}px`;
    }

    /** The visual border's width as the settings resolve it (0 when off): applyBorder paints it at the end of a
     *  render, so layout reads it from the settings. */
    private settingsBorderWidth(dataView: DataView | undefined): number {
        const border = resolveBorder(this.formattingSettings.visualBorder, {
            hcActive: this.isHighContrast, hcColor: this.hcForeground, palette: this.host.colorPalette,
            metadataObjects: colourSafeObjects(dataView?.metadata?.objects),
        });
        return border ? border.width : 0;
    }

    /** PA1: per side, how far the corner signature's strokes reach past a border of width `borderWidth` into the
     *  box Content padding divides. The brackets are drawn on the target at its edges (shared/cardSignature,
     *  default thickness 4, never overridden here): Corner Brackets cover top + left (+ bottom + right with Both
     *  Corners) with a 4 px stroke, Glass Tube the same sides with a 7 px tube (thickness + 3), Accent Bar the
     *  left side with 4 px. The border is the container's own (border-box), so content already sits inside it. */
    private strokeClearance(borderWidth: number): Pad {
        const reach: Pad = { top: 0, right: 0, bottom: 0, left: 0 };
        const card = this.formattingSettings?.cardSignature;
        const sig = resolveCardSignature(card, { autoHex: "#8f8ab8" });
        if (sig.visible) {
            const thickness = 4;
            if (sig.variant === "flatBar") reach.left = thickness;
            else {
                const w = sig.variant === "glassTube" ? thickness + 3 : thickness;
                reach.top = reach.left = w;
                if (card ? card.mirrorCorners.value : true) reach.bottom = reach.right = w;
            }
        }
        for (const side of ["top", "right", "bottom", "left"] as const) reach[side] = Math.max(0, reach[side] - borderWidth);
        return reach;
    }

    /** The left + right border widths currently painted on an element. */
    private borderAcross(el: HTMLElement): number {
        const cs = getComputedStyle(el);
        return (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
    }

    /** Pane-only: the Content padding card shows, per side, the value the visual is using: the saved value
     *  (cleaned to 0..64) or, for an unset side, the current mode's automatic spacing. Names from
     *  stringResources. Rendering never reads these slices; it reads the saved objects (resolvePad). */
    private revealContentPadding(): void {
        const card = this.formattingSettings.contentPadding;
        const objects = this.lastUpdateOptions?.dataViews?.[0]?.metadata?.objects;
        const cycleCard = this.formattingSettings.cycleSettings;
        const cycle = resolveCycleSettings({
            mode: cycleCard.mode.value?.value, style: cycleCard.style.value?.value,
            panelOrder: cycleCard.panelOrder.value?.value, bucketAggregation: cycleCard.bucketAggregation.value?.value,
            showMean: cycleCard.showMean.value
        }).mode === "cycle";
        let auto: Pad = CYCLE_AUTO_PAD;
        if (!cycle) {
            // the Table's automatic left/right, exactly as update() resolves them
            const sidePad = Math.max(0, Math.min(40, Number(this.formattingSettings.tableCardSettings.sidePadding.value ?? 16)));
            const resizeObj = objects?.columnResize as { insetLeft?: number; insetRight?: number } | undefined;
            auto = {
                top: 0, bottom: 0,
                left: Math.max(0, Math.min(400, Number(resizeObj?.insetLeft ?? sidePad))),
                right: Math.max(0, Math.min(400, Number(resizeObj?.insetRight ?? sidePad)))
            };
        }
        const shown = resolvePad(objects?.contentPadding as Record<string, unknown> | undefined, auto).pad;
        const describe = this.cycleText("ContentPadding_Description", "Space between the visual's edge and its content, in px (0 to 64). Unset sides keep the built-in spacing; a Left or Right value replaces Side Padding on that side.");
        card.displayName = this.cycleText("ContentPadding_Card", "Content padding");
        const sides: Array<[keyof Pad, string, string]> = [
            ["top", "ContentPadding_Top", "Top"], ["right", "ContentPadding_Right", "Right"],
            ["bottom", "ContentPadding_Bottom", "Bottom"], ["left", "ContentPadding_Left", "Left"]];
        for (const [side, key, fallback] of sides) {
            card[side].value = shown[side];
            card[side].displayName = this.cycleText(key, fallback);
            card[side].description = describe;
        }
    }
}
