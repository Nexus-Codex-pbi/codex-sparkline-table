"use strict";

/**
 * Cycle plot renderers (#1139): A Weekday panels, B Table rows, C Share-of-month bars.
 *
 * Each renderer draws ONE resolved CycleModel (src/cycle.ts) into a body element that is already in the
 * document, and returns the interactive marks (panel controls and points) so visual.ts wires selection,
 * tooltips, keyboard and context menu once for all three. Nothing here computes a statistic: every number
 * drawn comes from the model. DOM is built with createElement / createElementNS and textContent only.
 *
 * Structure (accessibility): every panel (A, C) and row (B) is a labelled, non-interactive role="group".
 * Inside it sit ONE panel-selection control (role="button": A/C the label + figure chrome, B the row
 * label) and the point controls (role="button" SVG marks). No control is nested inside another. Above
 * CYCLE_LIMITS.maxPointNodes observations no point control is built: lines and bars still draw every point.
 *
 * Responsive behaviour (stated, not left to overflow). The visual never shows a scrollbar (owner rule, Desktop
 * fix round 1); when the content does not fit it gives way in this order:
 *  1. the key line and the notices are shed (their text stays in the group's accessible description and in
 *     every mark's tooltip, view.shed);
 *  2. the plot minimum shrinks (A/C: 2 font-sizes / 24px instead of 3.4 / 40px; B: rows of 1.6 font-sizes);
 *  3. whole rows of panels (A/C) or rows (B) page behind a pager ("‹ Panels 1–4 of 7 ›");
 *  4. on a page of one row too short for the chrome, the panel figure, then the label, give way.
 *  - A and C: panels sit side by side in balanced rows (7 panels that need two rows lay out 4 + 3); the
 *    PLOT area holds the minimum (width from the bucket count, height 3.4 font-sizes, both at least 40px),
 *    the chrome is added on top. Long panel labels wrap to two lines and every panel's chrome grows to
 *    match.
 *  - B: one row per panel; rows share the body height (no fixed cap), and the spark fills what the row has
 *    left. Number columns take their measured width and are never truncated. When the side-by-side layout
 *    does not fit, each row stacks: label, then the three figures (in columns when they fit, else one
 *    captioned line each), then the spark.
 *  - Key lines wrap to two lines; if the full key needs more, the period span drops first; the line /
 *    dashed / figure / scale wording is never dropped.
 */

import { axisTicks, CYCLE_LIMITS, CycleModel, CyclePanel, scaleTo, shareTop } from "./cycle";

export interface CyclePalette {
    hc: boolean;
    surface: string;
    text: string;
    muted: string;
    mean: string;
    track: string;
    up: string;
    down: string;
    /** fix round 1 (R3): the Share-bars context bar colour and opacity on this palette's surface (absent: muted at
     *  0.45, as before) */
    bar?: string;
    barOpacity?: number;
    /** fix round 1 (R3): the palette resolved against the surface actually behind a stripe (absent: this one) */
    at?: (stripe: CycleStripe) => CyclePalette;
}

/** The surfaces a Cycle mark or text can sit on: a panel track at its even (0.8) or odd (0.45) opacity over the
 *  card, a Table-rows row on the track stripe, or a row on the card surface itself. */
export type CycleStripe = "panelEven" | "panelOdd" | "rowTrack" | "rowSurface";

/** fix round 1 (R3): the palette for stripe k (the base palette when no per-surface resolution is offered) */
export function paletteOn(p: CyclePalette, stripe: CycleStripe): CyclePalette {
    return p.at ? p.at(stripe) : p;
}

export interface CycleView {
    font: number;
    palette: CyclePalette;
    /** the observation colour of panel i (host foreground in high contrast) */
    lineFor: (panel: number) => string;
    /** fix round 1 (R3): the observation colour of panel i drawn on `stripe` (a default colour reaches 3:1 there) */
    lineOn?: (panel: number, stripe: CycleStripe) => string;
    /** model number in the series format, negative sign as U+2212 */
    fmt: (v: number) => string;
    /** a share as 0.0%, negative sign as U+2212 */
    pct: (v: number) => string;
    /** a difference of two percentages, unsigned, as percentage points ("4.5 pts") */
    pts: (v: number) => string;
    /** the series is formatted as a percentage (B's difference reads in points) */
    percent: boolean;
    t: (key: string, fallback: string, ...args: string[]) => string;
    rowName: string;
    /** texts shed to fit the card (key line, notices): visual.ts adds them to every tooltip */
    shed: string[];
    /** listener on this render's AbortController */
    on: (el: Element, type: string, fn: (e: Event) => void) => void;
}

export interface CycleMark {
    /** the focusable control (panel/row selection control, or a point) */
    el: HTMLElement | SVGElement;
    kind: "panel" | "point";
    panel: number;
    bucket: number;
    /** panels: the labelled group the pointer acts on and the selection ring sits on */
    surface?: HTMLElement;
    /** points: the drawn mark that dims with the selection (Share bars; fix round 3, R3f) */
    drawn?: SVGElement;
}

const NS = "http://www.w3.org/2000/svg";
const DASH = "—";
const MINUS = "−";
const GAP = 4;

function div(className: string, parent?: HTMLElement): HTMLDivElement {
    const el = document.createElement("div");
    el.className = className;
    if (parent) parent.appendChild(el);
    return el;
}

function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, parent?: Element): SVGElementTagNameMap[K] {
    const el = document.createElementNS(NS, tag);
    for (const k of Object.keys(attrs)) el.setAttribute(k, String(attrs[k]));
    if (parent) parent.appendChild(el);
    return el;
}

function r1(n: number): string {
    return (Math.round(n * 10) / 10).toString();
}

let measureCtx: CanvasRenderingContext2D | null = null;
export function textWidth(text: string, font: string): number {
    if (!measureCtx) measureCtx = document.createElement("canvas").getContext("2d");
    if (!measureCtx) return text.length * 7;
    measureCtx.font = font;
    return measureCtx.measureText(text).width;
}

export function panelLabel(panel: CyclePanel, v: CycleView): string {
    return panel.blank ? v.t("Cycle_BlankLabel", "(Blank)") : (panel.label === "" ? v.t("Cycle_EmptyLabel", "(Empty)") : panel.label);
}

export function micro(v: CycleView): number {
    // secondary text (figures, axis, headers, legend) never drops below the 11px functional floor
    return Math.max(11, Math.round(v.font * 0.92 * 10) / 10);
}

/** Whether point controls are built: at most CYCLE_LIMITS.maxPointNodes observations (stated in a notice). */
export function interactivePoints(model: CycleModel): boolean {
    return model.observedPoints <= CYCLE_LIMITS.maxPointNodes;
}

export interface CycleRender {
    marks: CycleMark[];
    /** bring panel / row i onto the visible page (keyboard focus on a mark of another page) */
    reveal: (panel: number) => void;
}

/** Line path through observed buckets; a gap breaks the line, an isolated observation becomes a dot. `join`
 *  (partitioned input: the empty buckets are other panels' days, not gaps) joins every observation. */
function drawSeries(g: SVGGElement, values: (number | null)[], xOf: (j: number) => number, yOf: (v: number) => number, color: string, width: number, join = false): void {
    let d = "";
    let run = 0;
    for (let j = 0; j < values.length; j++) {
        const v = values[j];
        if (v === null) { if (!join) run = 0; continue; }
        d += (run === 0 ? "M" : "L") + r1(xOf(j)) + " " + r1(yOf(v));
        run++;
        let next = j + 1;
        if (join) while (next < values.length && values[next] === null) next++;
        const nextGap = next >= values.length || values[next] === null;
        if (run === 1 && nextGap) svg("circle", { cx: r1(xOf(j)), cy: r1(yOf(v)), r: Math.max(1.5, width), fill: color, class: "st-cycle-isolated" }, g);
    }
    if (d) svg("path", { d, fill: "none", stroke: color, "stroke-width": width, "stroke-linejoin": "round", "stroke-linecap": "round", class: "st-cycle-line" }, g);
}

/** A key line: the first candidate that fits in two lines, else the last candidate on as many lines as it
 *  needs (so its wording is never cut). The full text rides in the title. */
function legend(parent: HTMLElement, candidates: string[], v: CycleView): HTMLDivElement {
    const el = div("st-cycle-legend", parent);
    el.style.color = v.palette.muted;
    el.style.fontSize = `${micro(v)}px`;
    el.title = candidates[0];
    const lineH = micro(v) * 1.3;
    for (let k = 0; k < candidates.length; k++) {
        el.textContent = candidates[k];
        if (k === candidates.length - 1 || el.scrollHeight <= lineH * 2 + 1.5) break;
    }
    return el;
}

function bucketSpan(model: CycleModel): [string, string] {
    const b = model.buckets;
    return [b.length ? b[0].label : "", b.length ? b[b.length - 1].label : ""];
}

interface PanelGrid {
    cols: number; rows: number; panelW: number; panelH: number; svgH: number; labelLines: number;
    /** panels per page (every panel when nothing pages) and the page count */
    perPage: number; pages: number;
    /** the chrome under the plot: the label, then the figure, give way on a page too short for them */
    showLabel: boolean; showFigure: boolean;
}

function chromeH(v: CycleView, labelLines: number, showLabel = true, showFigure = true): number {
    if (!showLabel && !showFigure) return 0;
    return (showLabel ? labelLines * Math.ceil(v.font * 1.35) : 0) + (showFigure ? Math.ceil(micro(v) * 1.35) : 0) + 6;
}

/** The per-panel plot minimum (the readable minimum: layoutPlot admits no plot smaller). Also the Cycle mode's minimum content size for the Content
 *  padding starvation rule: saved padding yields before the content box gets smaller than this. */
export function cycleMinimumPlot(font: number, buckets: number): { width: number; height: number } {
    return { width: Math.max(40, font * 3.6, Math.min(buckets, 24) * 4 + 14), height: Math.ceil(Math.max(40, font * 3.4)) };
}

/** The key line(s) and the notices give way first: hidden, their text kept in the plot group's accessible
 *  description and in every tooltip (view.shed). */
function shedKey(body: HTMLElement, v: CycleView): void {
    const root = body.parentElement;
    const shed = Array.from((root ?? body).querySelectorAll<HTMLElement>(".st-cycle-legend, .st-cycle-notice"));
    for (const el of shed) {
        if (el.style.display === "none") continue;
        const text = el.classList.contains("st-cycle-notice")
            ? Array.from(el.children).map(c => (c as HTMLElement).title || c.textContent || "")
            : [el.title || el.textContent || ""];
        for (const t of text) if (t) v.shed.push(t);
        el.style.display = "none";
        el.classList.add("st-cycle-shed");
    }
}

/** A native-looking pager under the plot: "‹ Panels 1–4 of 7 ›" (the cue keeps its st-cycle-panels-cue class). */
function pager(parent: HTMLElement, v: CycleView, cueClass: string): { el: HTMLDivElement; set: (text: string, first: boolean, last: boolean) => void; prev: HTMLDivElement; next: HTMLDivElement } {
    const el = div("st-cycle-pager", parent);
    el.style.color = v.palette.muted;
    el.style.fontSize = `${micro(v)}px`;
    const button = (glyph: string, key: string, fallback: string) => {
        const b = div("st-cycle-pager-button", el);
        b.textContent = glyph;
        b.setAttribute("role", "button");
        b.setAttribute("aria-label", v.t(key, fallback));
        b.tabIndex = 0;
        return b;
    };
    const prev = button("‹", "Cycle_PagePrev", "Previous page");
    const cue = div(cueClass, el);
    cue.setAttribute("aria-live", "polite");
    const next = button("›", "Cycle_PageNext", "Next page");
    const set = (text: string, first: boolean, last: boolean) => {
        cue.textContent = text;
        prev.setAttribute("aria-disabled", String(first));
        next.setAttribute("aria-disabled", String(last));
        prev.style.opacity = first ? "0.35" : "";
        next.style.opacity = last ? "0.35" : "";
    };
    return { el, set, prev, next };
}

/** Wire a pager over items that are already built: page p shows items [p*per, (p+1)*per). Returns reveal(i). */
function paginate(items: HTMLElement[], per: number, p: ReturnType<typeof pager> | null, v: CycleView, cueKey: string, cueFallback: string): (i: number) => void {
    const n = items.length;
    const pages = Math.max(1, Math.ceil(n / per));
    let page = 0;
    const show = (to: number) => {
        page = Math.max(0, Math.min(pages - 1, to));
        items.forEach((el, i) => { el.style.display = Math.floor(i / per) === page ? "" : "none"; });
        const a = page * per + 1, b = Math.min(n, (page + 1) * per);
        p?.set(v.t(cueKey, cueFallback, String(a), String(b), String(n)), page === 0, page === pages - 1);
    };
    if (p) {
        const go = (d: number) => () => show(page + d);
        v.on(p.prev, "click", go(-1));
        v.on(p.next, "click", go(1));
        for (const [b, d] of [[p.prev, -1], [p.next, 1]] as Array<[HTMLElement, number]>) {
            v.on(b, "keydown", e => {
                const k = (e as KeyboardEvent).key;
                if (k === "Enter" || k === " ") { e.preventDefault(); e.stopPropagation(); show(page + d); }
            });
        }
    }
    show(0);
    return i => { if (pages > 1 && Math.floor(i / per) !== page) show(Math.floor(i / per)); };
}

/** Rank a over b in one total order: the first item that differs decides (higher wins). */
function ranksAbove(a: number[], b: number[] | null): boolean {
    if (!b) return true;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] > b[i];
    return false;
}

/** Lay the plot out to fit the card with no scrollbar.
 *  Fix round 3 (ruling R3a, from R1 and RB4): every candidate layout is laid out from the room alone (the key
 *  shown or shed, the pager shown or not, the number of columns and rows) and only READABLE candidates are
 *  admissible: every plot at least the readable minimum (cycleMinimumPlot) with its label and figure whole. Among
 *  them R1's one order chooses: panels in view first, then the furniture (the key shown, no pager), then the
 *  fewest rows and columns (the largest plots). Each candidate's admissibility only grows with the room, so a
 *  larger card never shows fewer readable panels, an update equals a fresh mount, and the pager turns off at most
 *  once as a card grows. A card too small for one readable panel draws no panel (it drew a half-sized plot). */
function layoutPlot(body: HTMLElement, plot: HTMLElement, labels: string[], buckets: number, axisW: number, v: CycleView): PanelGrid & { pager: ReturnType<typeof pager> | null } {
    const labelFont = `600 ${v.font}px "Segoe UI", sans-serif`;
    const widest = Math.max(0, ...labels.map(t => textWidth(t, labelFont)));
    const n = labels.length;
    const min = cycleMinimumPlot(v.font, buckets);
    const usable = Math.max(1, plot.clientWidth - axisW);
    // the room of each furniture choice, measured once with nothing in the plot
    const root = body.parentElement ?? body;
    const keyEls = Array.from(root.querySelectorAll<HTMLElement>(".st-cycle-legend, .st-cycle-notice")).filter(el => el.style.display !== "none");
    const roomKey = plot.clientHeight;
    const p = pager(body, v, "st-cycle-rows-cue st-cycle-panels-cue");
    const roomKeyPager = plot.clientHeight;
    keyEls.forEach(el => { el.style.display = "none"; });
    const roomPager = plot.clientHeight;
    p.el.remove();
    const roomBare = plot.clientHeight;
    keyEls.forEach(el => { el.style.display = ""; });
    type Pick = { key: boolean; paged: boolean; cols: number; rows: number; lines: number; panelW: number; panelH: number; label: boolean; figure: boolean };
    let chosen: Pick | null = null;
    let best: number[] | null = null;
    // R1 (3): the panel's figure gives way before a readable panel does (its text stays in the panel's accessible
    // name and tooltip). The label stays: it names the panel and carries its keyboard control and focus ring.
    const furniture: Array<[boolean, boolean]> = [[true, true], [true, false]];
    for (const key of keyEls.length ? [true, false] : [false]) {
        for (const paged of [false, true]) {
            const avail = key ? (paged ? roomKeyPager : roomKey) : (paged ? roomPager : roomBare);
            for (const [label, figure] of furniture) for (let cols = 1; cols <= n; cols++) {
                const panelW = Math.floor(((usable - GAP * (cols - 1)) / cols) * 10) / 10;
                if (panelW < min.width) break;
                const lines = label && widest > panelW - 6 ? 2 : 1;
                const minH = min.height + chromeH(v, lines, label, figure);
                const fitRows = Math.floor((avail + GAP) / (minH + GAP));
                const need = Math.ceil(n / cols);
                const rows = paged ? Math.min(fitRows, need) : need;
                // the key is admitted by room alone: shown only when every panel fits beside it (no pager), so it
                // never comes and goes as panels are added one row at a time
                if (key && paged) continue;
                if (rows < 1 || fitRows < rows || (paged && rows * cols >= n)) continue;
                const panels = paged ? rows * cols : n;
                const rank = [panels, (label ? 1 : 0) + (figure ? 1 : 0), (key ? 1 : 0) + (paged ? 0 : 1), -rows, -cols];
                if (!ranksAbove(rank, best)) continue;
                best = rank;
                chosen = { key, paged, cols, rows, lines, panelW, panelH: Math.floor(Math.max(minH, (avail - GAP * (rows - 1)) / rows)), label, figure };
            }
        }
    }
    if (!chosen || !chosen.key) shedKey(body, v);
    if (!chosen) {
        // nothing readable fits: no panel is drawn (each one's text stays in its group's accessible name)
        return { cols: 1, rows: 0, panelW: 0, panelH: 0, svgH: 0, labelLines: 1, perPage: 0, pages: 0, showLabel: false, showFigure: false, pager: null };
    }
    if (chosen.paged) body.appendChild(p.el);
    const chrome = chromeH(v, chosen.lines, chosen.label, chosen.figure);
    return { cols: chosen.cols, rows: chosen.rows, panelW: chosen.panelW, panelH: chosen.panelH, svgH: chosen.panelH - chrome,
        labelLines: chosen.lines, perPage: chosen.paged ? chosen.cols * chosen.rows : n,
        pages: chosen.paged ? Math.ceil(n / (chosen.cols * chosen.rows)) : 1, showLabel: chosen.label, showFigure: chosen.figure,
        pager: chosen.paged ? p : null };
}

/** Shared y axis: the labels of the one shared domain, repeated beside every row of panels. */
function axis(plot: HTMLElement, labels: Array<[string, number]>, width: number, g: PanelGrid, v: CycleView): void {
    if (g.rows === 0) return;
    const col = div("st-cycle-axis", plot);
    col.style.width = `${width}px`;
    col.style.height = `${g.rows * g.panelH + GAP * (g.rows - 1)}px`;
    col.setAttribute("aria-hidden", "true");
    for (let row = 0; row < g.rows; row++) {
        const top = row * (g.panelH + GAP);
        for (const [text, y] of labels) {
            const t = div("st-cycle-axis-label", col);
            t.textContent = text;
            t.style.top = `${r1(top + y)}px`;
            t.style.color = v.palette.muted;
            t.style.fontSize = `${micro(v)}px`;
        }
    }
}

interface PanelBox { el: HTMLDivElement; control: HTMLDivElement; g: SVGGElement; w: number; h: number }

/** One panel: a labelled group holding the selection control (label + figure, drawn under the plot) and
 *  the plot. The control comes first in the DOM so it precedes its points in focus and mark order. */
function panelBox(grid: HTMLElement, i: number, g: PanelGrid, v: CycleView, label: string, figure: string, aria: string): PanelBox {
    const el = div("st-cycle-panel", grid);
    el.style.width = `${g.panelW}px`;
    el.style.height = `${g.panelH}px`;
    el.setAttribute("role", "group");
    el.setAttribute("aria-label", label);
    const control = div("st-cycle-panel-select", el);
    control.setAttribute("role", "button");
    control.setAttribute("aria-pressed", "false");
    control.setAttribute("aria-label", aria);
    control.tabIndex = i === 0 ? 0 : -1;
    const lab = div("st-cycle-panel-label", control);
    lab.textContent = label;
    lab.title = label;
    lab.style.fontSize = `${v.font}px`;
    lab.style.color = v.palette.text;
    lab.style.height = `${g.labelLines * Math.ceil(v.font * 1.35)}px`;
    if (g.labelLines > 1) lab.classList.add("st-cycle-panel-label-wrap");
    if (!g.showLabel) lab.style.display = "none";
    const fig = div("st-cycle-panel-figure", control);
    fig.textContent = figure;
    fig.title = figure;
    fig.style.fontSize = `${micro(v)}px`;
    fig.style.color = v.palette.muted;
    if (!g.showFigure) fig.style.display = "none";
    const plot = svg("svg", { width: r1(g.panelW), height: r1(g.svgH), class: "st-cycle-svg" }, el);
    // not aria-hidden: the point marks inside are focusable (aria-hidden-focus)
    const gg = svg("g", {}, plot);
    return { el, control, g: gg, w: g.panelW, h: g.svgH };
}

function track(b: PanelBox, i: number, v: CycleView): void {
    const p = v.palette;
    if (p.hc) svg("rect", { x: 0.5, y: 0.5, width: r1(b.w - 1), height: r1(b.h - 1), rx: 6, fill: "none", stroke: p.muted, "stroke-width": 1, class: "st-cycle-track" }, b.g);
    else svg("rect", { x: 0, y: 0, width: r1(b.w), height: r1(b.h), rx: 6, fill: p.track, "fill-opacity": i % 2 ? 0.45 : 0.8, class: "st-cycle-track" }, b.g);
}

function meanLine(g: SVGGElement, x1: number, x2: number, y: number, color: string): void {
    svg("line", { x1: r1(x1), x2: r1(x2), y1: r1(y), y2: r1(y), stroke: color, "stroke-width": 1.2, "stroke-dasharray": "3 3", class: "st-cycle-mean" }, g);
}

function pointLabel(model: CycleModel, v: CycleView, p: CyclePanel, j: number, value: string, period = false): string {
    return `${panelLabel(p, v)}, ${period ? model.periods[j].label : model.buckets[j].label}: ${value}`;
}

function hitCircle(g: SVGGElement, x: number, y: number, r: number, aria: string): SVGCircleElement {
    return svg("circle", { cx: r1(x), cy: r1(y), r: r1(r), fill: "transparent", class: "st-cycle-point", tabindex: -1, role: "button", "aria-pressed": "false", "aria-label": aria }, g);
}

function plotGrid(body: HTMLElement): { plot: HTMLDivElement; grid: HTMLDivElement } {
    // the grid is mounted after the axis column so it sits to the axis's right
    return { plot: div("st-cycle-plot", body), grid: div("st-cycle-grid") };
}

function mountGrid(plot: HTMLElement, grid: HTMLElement, v: CycleView): void {
    grid.setAttribute("role", "group");
    grid.setAttribute("aria-label", v.rowName);
    // what was shed to fit stays in the accessible description
    if (v.shed.length) grid.setAttribute("aria-description", v.shed.join(" · "));
    plot.appendChild(grid);
}

/** A/B: axis labels on round values inside the data extent (src/cycle.ts axisTicks). */
function quantityAxis(model: CycleModel, v: CycleView, svgH: number): { texts: string[]; at: (yOf: (n: number) => number) => Array<[string, number]> } {
    const ticks = axisTicks(model.extent[0], model.extent[1]);
    const texts = ticks.map(t => v.fmt(t));
    return { texts, at: yOf => ticks.map((t, k) => [texts[k], yOf(t)] as [string, number]).filter(([, y]) => y >= -1 && y <= svgH + 1) };
}

/** After the panels are built: page them when the layout pages, else drop nothing. */
function finishPages(grid: HTMLElement, g: PanelGrid & { pager: ReturnType<typeof pager> | null }, v: CycleView): (i: number) => void {
    const items = Array.from(grid.children) as HTMLElement[];
    // fix round 3 (R3a): no readable panel fits, so none is drawn
    if (g.perPage === 0) { items.forEach(el => { el.style.display = "none"; }); return () => undefined; }
    if (!g.pager) return () => undefined;
    if (g.pages <= 1) { g.pager.el.remove(); return () => undefined; }
    return paginate(items, g.perPage, g.pager, v, "Cycle_PanelsCue", "Panels {0}–{1} of {2}");
}

// ─── A: Weekday panels ─────────────────────────────────────────────

export function renderWeekdayPanels(body: HTMLElement, model: CycleModel, v: CycleView): CycleRender {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const [first, last] = bucketSpan(model);
    const scale = v.t("Cycle_Key_Scale", "Shared scale · data range, not anchored to zero");
    // partitioned input (daily dates under weekday panels): each panel's figure is its own latest reading
    if (model.partitioned) legend(body, model.settings.showMean
        ? [v.t("Cycle_LegendAPart", "Line: {0} to {1} · dashed: panel mean · figure: each panel's latest", first, last) + " · " + scale,
            v.t("Cycle_LegendAPartShort", "Line · dashed: panel mean · figure: latest") + " · " + scale]
        : [v.t("Cycle_LegendAPartNoMean", "Line: {0} to {1} · figure: each panel's latest", first, last) + " · " + scale,
            v.t("Cycle_LegendAPartNoMeanShort", "Line · figure: latest") + " · " + scale], v);
    else legend(body, model.settings.showMean
        ? [v.t("Cycle_LegendA", "Line: {0} to {1} · dashed: panel mean · figure: {1}", first, last) + " · " + scale,
            v.t("Cycle_LegendAShort", "Line · dashed: panel mean · figure: {0}", last) + " · " + scale]
        : [v.t("Cycle_LegendANoMean", "Line: {0} to {1} · figure: {1}", first, last) + " · " + scale,
            v.t("Cycle_LegendANoMeanShort", "Line · figure: {0}", last) + " · " + scale], v);
    const { plot, grid } = plotGrid(body);
    const microFont = `${micro(v)}px "Segoe UI", sans-serif`;
    const [lo, hi] = model.domain;
    const quantity = quantityAxis(model, v, 0);
    const axisW = Math.ceil(Math.max(...quantity.texts.map(t => textWidth(t, microFont)))) + 8;
    const labels = model.panels.map(panel => panelLabel(panel, v));
    const g = layoutPlot(body, plot, labels, model.buckets.length, axisW, v);
    const yOf = (val: number) => scaleTo(val, model.domain, g.svgH - 3, 3);
    axis(plot, quantityAxis(model, v, g.svgH).at(yOf), axisW, g, v);
    mountGrid(plot, grid, v);
    const nb = model.buckets.length;
    const interactive = interactivePoints(model);
    model.panels.forEach((panel, i) => {
        const stripe: CycleStripe = i % 2 ? "panelOdd" : "panelEven";
        const q = paletteOn(p, stripe);
        const line = v.lineOn ? v.lineOn(i, stripe) : v.lineFor(i);
        const latest = panel.latest === null ? DASH : v.fmt(panel.latest);
        const label = labels[i];
        const at = model.partitioned && panel.latestBucket >= 0 ? model.buckets[panel.latestBucket].label : last;
        const aria = v.t("Cycle_PanelAria", "{0}: mean {1}, {2} {3}", label, panel.mean === null ? DASH : v.fmt(panel.mean), at, latest);
        const b = panelBox(grid, i, g, v, label, latest, aria);
        marks.push({ el: b.control, kind: "panel", panel: i, bucket: -1, surface: b.el });
        track(b, i, v);
        const pad = 7;
        const xOf = (j: number) => nb === 1 ? b.w / 2 : pad + j * (b.w - 2 * pad) / (nb - 1);
        if (lo < 0 && hi > 0) svg("line", { x1: 2, x2: r1(b.w - 2), y1: r1(yOf(0)), y2: r1(yOf(0)), stroke: q.muted, "stroke-width": 1, class: "st-cycle-zero" }, b.g);
        if (model.settings.showMean && panel.mean !== null) meanLine(b.g, 4, b.w - 4, yOf(panel.mean), q.mean);
        // the point focus stroke is currentColor: the ink that reads on this panel's track
        // fix round 2: only where the stripe's ink differs from the ink the group inherits (no no-op style)
        if (q.text !== p.text) b.g.style.color = q.text;
        const values = panel.cells.map(c => c.value);
        drawSeries(b.g, values, xOf, yOf, line, 1.8, model.partitioned);
        if (panel.latest !== null) svg("circle", { cx: r1(xOf(panel.latestBucket)), cy: r1(yOf(panel.latest)), r: 3.2, fill: line, stroke: p.surface, "stroke-width": 1.5, class: "st-cycle-latest" }, b.g);
        if (!interactive) return;
        const hitR = Math.max(5, Math.min(10, (b.w - 2 * pad) / Math.max(1, nb - 1) / 2));
        values.forEach((val, j) => {
            if (val === null) return;
            const c = hitCircle(b.g, xOf(j), yOf(val), hitR, pointLabel(model, v, panel, j, v.fmt(val)));
            marks.push({ el: c, kind: "point", panel: i, bucket: j });
        });
    });
    return { marks, reveal: finishPages(grid, g, v) };
}

// ─── C: Share-of-month bars ────────────────────────────────────────

export function renderShareBars(body: HTMLElement, model: CycleModel, v: CycleView): CycleRender {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const s = model.shares;
    // C draws one bar per PERIOD (a bucket, or a calendar month of date buckets: model.periods)
    const periods = model.periods;
    const nb = periods.length;
    const first = nb ? periods[0].label : "", last = nb ? periods[nb - 1].label : "";
    // the figure period: the latest period whose shares exist (the last one unless it has a gap)
    const fb = s.figureBucket >= 0 ? s.figureBucket : nb - 1;
    const figLabel = periods[fb].label;
    legend(body, model.settings.showMean
        ? [v.t("Cycle_LegendC", "Bars: share of each period's visible total, {0} to {1}, {2} solid · dashed: mean share · figure: {2}", first, last, figLabel),
            v.t("Cycle_LegendCShort", "Bars: share of period total, {0} solid · dashed: mean share · figure: {0}", figLabel)]
        : [v.t("Cycle_LegendCNoMean", "Bars: share of each period's visible total, {0} to {1}, {2} solid · figure: {2}", first, last, figLabel),
            v.t("Cycle_LegendCNoMeanShort", "Bars: share of period total, {0} solid · figure: {0}", figLabel)], v);
    const { plot, grid } = plotGrid(body);
    const microFont = `${micro(v)}px "Segoe UI", sans-serif`;
    // zero-based percent scale, its top rounded up to a round step
    const top = shareTop(s.domain[1]);
    const domain: [number, number] = [0, top];
    const axisTexts = [v.pct(top), v.pct(0)];
    const axisW = Math.ceil(Math.max(...axisTexts.map(t => textWidth(t, microFont)))) + 8;
    const labels = model.panels.map(panel => panelLabel(panel, v));
    const g = layoutPlot(body, plot, labels, nb, axisW, v);
    const yOf = (val: number) => scaleTo(val, domain, g.svgH - 4, 6);
    axis(plot, [[axisTexts[0], yOf(top)], [axisTexts[1], yOf(0)]], axisW, g, v);
    mountGrid(plot, grid, v);
    const interactive = interactivePoints(model);
    const short = periods[fb].shortLabel || figLabel;
    model.panels.forEach((panel, i) => {
        const stripe: CycleStripe = i % 2 ? "panelOdd" : "panelEven";
        const q = paletteOn(p, stripe);
        const line = v.lineOn ? v.lineOn(i, stripe) : v.lineFor(i);
        const shares = s.shares[i];
        const figShare = shares[fb];
        const figure = figShare === null ? DASH : fb === nb - 1 ? v.pct(figShare) : v.t("Cycle_FigureAt", "{0} · {1}", v.pct(figShare), short);
        const label = labels[i];
        const meanShare = s.meanShare[i];
        const aria = v.t("Cycle_PanelAriaShare", "{0}: mean share {1}, {2} {3}", label, meanShare === null ? DASH : v.pct(meanShare), figLabel, figShare === null ? DASH : v.pct(figShare));
        const b = panelBox(grid, i, g, v, label, figure, aria);
        marks.push({ el: b.control, kind: "panel", panel: i, bucket: -1, surface: b.el });
        track(b, i, v);
        const pad = 5;
        const slot = (b.w - 2 * pad) / nb;
        const bw = Math.max(2, Math.min(14, slot * 0.62));
        const base = yOf(0);
        const stubH = Math.max(6, Math.min(14, (base - yOf(top)) * 0.25));
        // fix round 2: only where the stripe's ink differs from the ink the group inherits (no no-op style)
        if (q.text !== p.text) b.g.style.color = q.text;
        svg("line", { x1: 2, x2: r1(b.w - 2), y1: r1(base), y2: r1(base), stroke: q.muted, "stroke-width": 1, class: "st-cycle-baseline" }, b.g);
        const suppressedLook = { fill: "none", stroke: q.muted, "stroke-width": 1, "stroke-dasharray": "2 2" };
        const barLook = (isFigure: boolean): Record<string, string | number> => p.hc
            ? (isFigure ? { fill: line } : { fill: p.surface, stroke: line, "stroke-width": 1 })
            : (isFigure ? { fill: line } : { fill: q.bar ?? q.muted, "fill-opacity": q.barOpacity ?? 0.45 });
        // Above the node cap the bars are batched: every normal bar into one path and every suppressed stub into
        // another, each bar a closed rectangle at the same coordinates the rect form uses. No bar is omitted.
        // Paint order, in both forms: other bars and stubs, then the figure bar (dense bars are wider than their
        // slot and overlap, so anything painted later would cover the highlight), then the transparent point
        // targets in bucket order, then the mean line.
        let normalPath = "", suppressedPath = "";
        let figureBar: Record<string, string | number> | null = null;
        const targets: [number, number][] = [];
        const drawnBars = new Map<number, SVGElement>();
        const rectPath = (x: string, y: string, w: string, h: string) => `M${x} ${y}h${w}v${h}h${(-Number(w)).toString()}Z`;
        shares.forEach((sh, j) => {
            const cx = pad + slot * (j + 0.5);
            if (sh === null) {
                // a suppressed share is marked, never drawn as 0%: a dashed outline stub standing on the baseline
                if (!interactive) { suppressedPath += rectPath(r1(cx - bw / 2), r1(base - stubH), r1(bw), r1(stubH)); return; }
                svg("rect", { x: r1(cx - bw / 2), y: r1(base - stubH), width: r1(bw), height: r1(stubH), rx: 1, ...suppressedLook, class: "st-cycle-suppressed" }, b.g);
                return;
            }
            const y = yOf(sh);
            const isFigure = j === fb;
            if (interactive) targets.push([j, sh]);
            if (!interactive && !isFigure) { normalPath += rectPath(r1(cx - bw / 2), r1(y), r1(bw), r1(Math.max(0, base - y))); return; }
            const attrs: Record<string, string | number> = { x: r1(cx - bw / 2), y: r1(y), width: r1(bw), height: r1(Math.max(0, base - y)), rx: 1, class: isFigure ? "st-cycle-bar st-cycle-bar-figure" : "st-cycle-bar" };
            Object.assign(attrs, barLook(isFigure));
            if (isFigure) figureBar = attrs;
            else drawnBars.set(j, svg("rect", attrs, b.g));
        });
        if (normalPath) svg("path", { d: normalPath, ...barLook(false), class: "st-cycle-bar st-cycle-bars-batched" }, b.g);
        if (suppressedPath) svg("path", { d: suppressedPath, ...suppressedLook, class: "st-cycle-suppressed st-cycle-bars-batched" }, b.g);
        if (figureBar) drawnBars.set(fb, svg("rect", figureBar, b.g));
        for (const [j, sh] of targets) {
            const cx = pad + slot * (j + 0.5);
            const hit = svg("rect", { x: r1(cx - slot / 2), y: 0, width: r1(slot), height: r1(b.h), fill: "transparent", class: "st-cycle-point", tabindex: -1, role: "button", "aria-pressed": "false", "aria-label": pointLabel(model, v, panel, j, v.pct(sh), true) }, b.g);
            marks.push({ el: hit, kind: "point", panel: i, bucket: j, drawn: drawnBars.get(j) });
        }
        if (model.settings.showMean && meanShare !== null) meanLine(b.g, 3, b.w - 3, yOf(meanShare), q.mean);
    });
    return { marks, reveal: finishPages(grid, g, v) };
}

// ─── B: Table rows ─────────────────────────────────────────────────

export function renderTableRows(body: HTMLElement, model: CycleModel, v: CycleView): CycleRender {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const f = v.font;
    const nb = model.buckets.length;
    const n = model.panels.length;
    const [first, last] = bucketSpan(model);
    const fontCss = (weight: number, size: number) => `${weight} ${size}px "Segoe UI", sans-serif`;
    const avgText = model.panels.map(pn => pn.mean === null ? DASH : v.fmt(pn.mean));
    const latestText = model.panels.map(pn => pn.latest === null ? DASH : v.fmt(pn.latest));
    const diffText = model.panels.map(pn => {
        const d = pn.latestMinusMean;
        if (d === null) return DASH;
        const sign = d > 0 ? "+" : d < 0 ? MINUS : "";
        // a difference of two percentages is in percentage points, not a percent of anything
        return sign + (v.percent ? v.pts(Math.abs(d)) : v.fmt(Math.abs(d)));
    });
    // partitioned input: every row's Latest is its own last reading, on its own date
    const latestHead = model.partitioned ? v.t("Cycle_HeadLatest", "Latest") : last;
    const heads = [v.t("Cycle_HeadAverage", "Average"), latestHead, v.t("Cycle_HeadDiff", "{0} − Average", latestHead)];
    // a number column is as wide as its widest value or the widest single WORD of its header (headers wrap)
    const headFont = fontCss(600, micro(v));
    const colW = [avgText, latestText, diffText].map((texts, k) => Math.ceil(Math.max(
        ...heads[k].split(/\s+/).map(word => textWidth(word, headFont) * 1.12),
        ...texts.map(t => textWidth(t, fontCss(k === 1 ? 600 : 400, f))))) + 12);
    const inner = body.clientWidth - 16;
    const numW = colW.reduce((a, b) => a + b, 0);
    const sideTemplate = `minmax(${Math.round(f * 4)}px, 1.1fr) minmax(${Math.round(f * 4)}px, 2fr) ${colW.map(w => `${w}px`).join(" ")}`;
    // three layouts, each admitted by the width alone: side by side when label (5 font-widths) + spark (8) + the
    // three number columns + gaps fit; stacked figures in three columns under a header when those fit; else one
    // captioned line each (always admissible)
    type Layout = "side" | "three" | "list";
    const layouts: Layout[] = [...(inner >= 40 + f * 13 + numW ? ["side" as Layout] : []), ...(inner >= numW + 20 ? ["three" as Layout] : []), "list"];

    const table = div("st-cycle-rows", body);
    table.setAttribute("role", "group");
    table.setAttribute("aria-label", v.rowName);
    const makeHead = (layout: Layout) => {
        const head = div("st-cycle-rows-head", table);
        head.style.gridTemplateColumns = layout === "three" ? `repeat(3, minmax(0, 1fr))` : sideTemplate;
        head.style.color = p.muted;
        head.style.fontSize = `${micro(v)}px`;
        head.style.backgroundColor = p.surface;
        head.style.borderBottomColor = p.hc ? p.text : p.track;
        const headCells = layout === "three" ? heads : [v.rowName, v.t("Cycle_HeadSpan", "{0} to {1}", first, last), ...heads];
        headCells.forEach((text, k) => {
            // the Row Category's own display name, as the model spells it (never upper-cased), wrapping to two lines
            const c = div("st-cycle-rows-hcell" + (k >= headCells.length - 3 ? " st-cycle-num" : "") + (layout === "side" && k === 0 ? " st-cycle-rows-hname" : ""), head);
            c.textContent = text;
            c.title = text;
        });
        return head;
    };
    const rowsEl = div("st-cycle-rows-body", table);
    const scale = v.t("Cycle_Key_Scale", "Shared scale · data range, not anchored to zero");
    const lo0 = v.fmt(model.extent[0]), hi0 = v.fmt(model.extent[1]);
    const footer = legend(body, model.settings.showMean
        ? [v.t("Cycle_LegendB", "Every row on one scale, {0} to {1} · dashed: the row's average", lo0, hi0) + " · " + scale,
            v.t("Cycle_LegendBShort", "Dashed: the row's average") + " · " + scale]
        : [v.t("Cycle_LegendBNoMean", "Every row on one scale, {0} to {1}", lo0, hi0) + " · " + scale,
            v.t("Cycle_LegendBNoMeanShort", "One scale for every row") + " · " + scale], v);
    footer.classList.add("st-cycle-legend-foot");

    const lineH = Math.ceil(f * 1.35);
    const minSpark = Math.max(24, f * 2);
    const minFor = (compact: boolean, layout: Layout) => layout !== "side"
        ? 8 + lineH + 2 + (layout === "list" ? 3 * lineH : lineH) + 2 + (compact ? Math.max(12, f) : minSpark)
        : (compact ? Math.max(f * 1.6, 20) : Math.max(f * 2.3, 30));
    // Fix round 3 (ruling R3a, from R1): no scrollbar (owner rule), and the layout is ONE argmax over every
    // admissible candidate, laid out from the room alone: the layout (side by side, three columns, captioned
    // lines), the key shown or shed, regular or compact rows, the pager shown or not. Admissible: every row in view
    // at least its minimum height (a part row is never drawn). R1's order chooses: rows in view, then the header
    // cells, then the furniture (the key, no pager), then regular rows over compact. Each candidate's admissibility
    // only grows with the room, so a larger card never shows fewer rows and an update equals a fresh mount. It shed
    // the key, then shrank, then paged, in that order, and the header row's return could take a row
    // (padding 32, font 8: rows 2 -> 1 at 261 -> 262 px).
    const root = body.parentElement ?? body;
    const keyEls = Array.from(root.querySelectorAll<HTMLElement>(".st-cycle-legend, .st-cycle-notice")).filter(el => el.style.display !== "none");
    const headH: Record<Layout, number> = { side: 0, three: 0, list: 0 };
    for (const layout of layouts) {
        if (layout === "list") continue;
        const h = makeHead(layout);
        table.insertBefore(h, rowsEl);
        headH[layout] = h.offsetHeight;
        h.remove();
    }
    const roomKey = rowsEl.clientHeight;
    const pg0 = pager(table, v, "st-cycle-rows-cue");
    const roomKeyPager = rowsEl.clientHeight;
    keyEls.forEach(el => { el.style.display = "none"; });
    const roomPager = rowsEl.clientHeight;
    pg0.el.remove();
    const roomBare = rowsEl.clientHeight;
    keyEls.forEach(el => { el.style.display = ""; });
    const headCount: Record<Layout, number> = { side: 5, three: 3, list: 0 };
    type Pick = { layout: Layout; key: boolean; paged: boolean; minH: number; avail: number; rows: number };
    let chosen: Pick | null = null;
    let best: number[] | null = null;
    for (const layout of layouts) {
        for (const key of keyEls.length ? [true, false] : [false]) {
            for (const paged of [false, true]) {
                const avail = (key ? (paged ? roomKeyPager : roomKey) : (paged ? roomPager : roomBare)) - headH[layout];
                for (const compact of [false, true]) {
                    const minH = minFor(compact, layout);
                    const fit = Math.floor((avail + 0.5) / minH);
                    const rows = paged ? Math.min(fit, n) : n;
                    if (key && paged) continue; // the key is admitted by room alone: shown only when every row fits with it
                    if (rows < 1 || fit < rows || (paged && rows >= n)) continue;
                    const rank = [rows, headCount[layout], (key ? 1 : 0) + (paged ? 0 : 1), compact ? 0 : 1];
                    if (!ranksAbove(rank, best)) continue;
                    best = rank;
                    chosen = { layout, key, paged, minH, avail, rows };
                }
            }
        }
    }
    if (!chosen || !chosen.key) {
        shedKey(body, v);
        if (v.shed.length) table.setAttribute("aria-description", v.shed.join(" · "));
    }
    const layout: Layout = chosen ? chosen.layout : "list";
    const stacked = layout !== "side";
    const list = layout === "list";
    const template = stacked ? `repeat(3, minmax(0, 1fr))` : sideTemplate;
    if (!list) table.insertBefore(makeHead(layout), rowsEl);
    const pg = chosen?.paged ? pg0 : null;
    if (pg) table.appendChild(pg.el);
    const minH = chosen ? chosen.minH : 1;
    const available = Math.max(1, rowsEl.clientHeight);
    const perPage = !chosen ? 0 : pg ? chosen.rows : n;
    const rowH = pg ? Math.max(1, Math.floor(available / perPage)) : Math.floor(Math.max(minH, available / Math.max(1, n)));
    const [lo, hi] = model.domain;
    const interactive = interactivePoints(model);
    model.panels.forEach((panel, i) => {
        // fix round 1 (R3): this row's inks and marks are resolved on its own stripe (track or card surface)
        const stripe: CycleStripe = i % 2 === 0 ? "rowTrack" : "rowSurface";
        const q = paletteOn(p, stripe);
        const line = v.lineOn ? v.lineOn(i, stripe) : v.lineFor(i);
        const label = panelLabel(panel, v);
        const row = div("st-cycle-row" + (stacked ? " st-cycle-row-stacked" : ""), rowsEl);
        if (!stacked) row.style.gridTemplateColumns = template;
        row.style.height = `${rowH}px`;
        row.setAttribute("role", "group");
        row.setAttribute("aria-label", label);
        if (p.hc) row.style.borderBottomColor = p.text;
        else if (i % 2 === 0) row.style.backgroundColor = p.track;
        const lab = div("st-cycle-row-label", row);
        lab.textContent = label;
        lab.title = label;
        lab.style.fontSize = `${f}px`;
        lab.style.color = q.text;
        lab.setAttribute("role", "button");
        lab.setAttribute("aria-pressed", "false");
        lab.tabIndex = i === 0 ? 0 : -1;
        lab.setAttribute("aria-label", v.t("Cycle_RowAria", "{0}: average {1}, {2} {3}, difference {4}", label, avgText[i],
            model.partitioned && panel.latestBucket >= 0 ? model.buckets[panel.latestBucket].label : last, latestText[i], diffText[i]));
        marks.push({ el: lab, kind: "panel", panel: i, bucket: -1, surface: row });
        const stats = stacked ? div("st-cycle-row-stats" + (list ? " st-cycle-row-stats-list" : ""), row) : row;
        if (stacked && !list) stats.style.gridTemplateColumns = template;
        const sparkCell = div("st-cycle-row-spark", stacked ? undefined : row);
        const cells = [avgText[i], latestText[i], diffText[i]].map((text, k) => {
            const host = list ? div("st-cycle-row-stat", stats) : stats;
            if (list) {
                const cap = div("st-cycle-row-caption", host);
                cap.textContent = heads[k];
                cap.title = heads[k];
                cap.style.color = q.muted;
                cap.style.fontSize = `${micro(v)}px`;
            }
            const c = div("st-cycle-num st-cycle-row-value" + (k === 1 ? " st-cycle-row-latest" : ""), host);
            c.textContent = text;
            c.style.fontSize = `${f}px`;
            c.style.color = k === 0 ? q.muted : q.text;
            return c;
        });
        if (stacked) row.appendChild(sparkCell);
        const d = panel.latestMinusMean;
        if (d !== null && d !== 0 && !p.hc) cells[2].style.color = d > 0 ? q.up : q.down;
        // the spark is measured after layout so it fills what the row has left
        const sw = Math.max(20, sparkCell.clientWidth);
        const sh = Math.max(12, sparkCell.clientHeight - 2);
        const sp = svg("svg", { width: r1(sw), height: r1(sh), class: "st-cycle-svg" }, sparkCell);
        // not aria-hidden: the point marks inside are focusable (aria-hidden-focus)
        const gg = svg("g", {}, sp);
        const pad = 5;
        const xOf = (j: number) => nb === 1 ? sw / 2 : pad + j * (sw - 2 * pad) / (nb - 1);
        const yOf = (val: number) => scaleTo(val, model.domain, sh - 3, 3);
        if (lo < 0 && hi > 0) svg("line", { x1: 0, x2: r1(sw), y1: r1(yOf(0)), y2: r1(yOf(0)), stroke: q.muted, "stroke-width": 1, class: "st-cycle-zero" }, gg);
        if (model.settings.showMean && panel.mean !== null) meanLine(gg, xOf(0), xOf(nb - 1), yOf(panel.mean), q.mean);
        if (q.text !== p.text) sp.style.color = q.text;
        const values = panel.cells.map(c => c.value);
        drawSeries(gg, values, xOf, yOf, line, 1.6, model.partitioned);
        if (panel.latest !== null) svg("circle", { cx: r1(xOf(panel.latestBucket)), cy: r1(yOf(panel.latest)), r: 2.8, fill: line, stroke: p.surface, "stroke-width": 1.2, class: "st-cycle-latest" }, gg);
        if (!interactive) return;
        const hitR = Math.max(4, Math.min(9, (sw - 2 * pad) / Math.max(1, nb - 1) / 2));
        values.forEach((val, j) => {
            if (val === null) return;
            const c = hitCircle(gg, xOf(j), yOf(val), hitR, pointLabel(model, v, panel, j, v.fmt(val)));
            marks.push({ el: c, kind: "point", panel: i, bucket: j });
        });
    });
    // "‹ Rows n–m of N ›" while the rows page
    if (perPage === 0) (Array.from(rowsEl.children) as HTMLElement[]).forEach(el => { el.style.display = "none"; });
    const reveal = pg && Math.ceil(n / perPage) > 1
        ? paginate(Array.from(rowsEl.children) as HTMLElement[], perPage, pg, v, "Cycle_RowsCue", "Rows {0}–{1} of {2}")
        : (pg?.el.remove(), () => undefined);
    return { marks, reveal };
}
