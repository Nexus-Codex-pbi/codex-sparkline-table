"use strict";

/**
 * Cycle plot renderers (#1139): A Weekday panels, B Table rows, C Share-of-month bars.
 *
 * Each renderer draws ONE resolved CycleModel (src/cycle.ts) into a body element that is already in the
 * document, and returns the interactive marks (panels and points) so visual.ts wires selection, tooltips,
 * keyboard and context menu once for all three. Nothing here computes a statistic: every number drawn
 * comes from the model. DOM is built with createElement / createElementNS and textContent only.
 *
 * Responsive behaviour (stated, not left to overflow):
 *  - A and C: panels sit side by side; when they do not fit at their minimum width (font-scaled) they wrap
 *    into rows of equal height, every row with its own copy of the one shared axis. Below the minimum
 *    panel height the plot scrolls vertically (the width is re-measured with the scrollbar in place); it
 *    never scrolls horizontally.
 *  - B: one row per panel; number columns take their measured width and are never truncated; the label
 *    column truncates with an ellipsis (full label in title and aria-label); below 28 font-widths each row
 *    stacks (label + numbers, spark underneath). Rows past the minimum height scroll under a sticky header.
 *  - Long labels: ellipsis + full text in title / aria-label. Large fonts scale every minimum above.
 */

import { CycleModel, CyclePanel, scaleTo } from "./cycle";

export interface CyclePalette {
    hc: boolean;
    surface: string;
    text: string;
    muted: string;
    mean: string;
    track: string;
    up: string;
    down: string;
}

export interface CycleView {
    font: number;
    palette: CyclePalette;
    /** the observation colour of panel i (host foreground in high contrast) */
    lineFor: (panel: number) => string;
    fmt: (v: number) => string;
    pct: (v: number) => string;
    t: (key: string, fallback: string, ...args: string[]) => string;
    rowName: string;
}

export interface CycleMark {
    el: HTMLElement | SVGElement;
    kind: "panel" | "point";
    panel: number;
    bucket: number;
}

const NS = "http://www.w3.org/2000/svg";
const DASH = "—";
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

/** Line path through observed buckets; a gap breaks the line, an isolated observation becomes a dot. */
function drawSeries(g: SVGGElement, values: (number | null)[], xOf: (j: number) => number, yOf: (v: number) => number, color: string, width: number): void {
    let d = "";
    let run = 0;
    for (let j = 0; j < values.length; j++) {
        const v = values[j];
        if (v === null) { run = 0; continue; }
        d += (run === 0 ? "M" : "L") + r1(xOf(j)) + " " + r1(yOf(v));
        run++;
        const nextGap = j === values.length - 1 || values[j + 1] === null;
        if (run === 1 && nextGap) svg("circle", { cx: r1(xOf(j)), cy: r1(yOf(v)), r: Math.max(1.5, width), fill: color, class: "st-cycle-isolated" }, g);
    }
    if (d) svg("path", { d, fill: "none", stroke: color, "stroke-width": width, "stroke-linejoin": "round", "stroke-linecap": "round", class: "st-cycle-line" }, g);
}

function legend(parent: HTMLElement, text: string, v: CycleView): HTMLDivElement {
    const el = div("st-cycle-legend", parent);
    el.textContent = text;
    el.title = text;
    el.style.color = v.palette.muted;
    el.style.fontSize = `${micro(v)}px`;
    return el;
}

function bucketSpan(model: CycleModel): [string, string] {
    const b = model.buckets;
    return [b.length ? b[0].label : "", b.length ? b[b.length - 1].label : ""];
}

interface PanelGrid { cols: number; rows: number; panelW: number; panelH: number; svgH: number }

function chromeH(v: CycleView): number {
    return Math.ceil(v.font * 1.35) + Math.ceil(micro(v) * 1.35) + 6;
}

function gridFor(n: number, buckets: number, gridW: number, height: number, v: CycleView): PanelGrid {
    const f = v.font;
    const minW = Math.max(40, f * 3.6, Math.min(buckets, 24) * 4 + 14);
    const minH = Math.max(72, f * 6);
    const usable = Math.max(minW, gridW);
    const cols = Math.max(1, Math.min(n, Math.floor((usable + GAP) / (minW + GAP))));
    const rows = Math.ceil(n / cols);
    const panelW = Math.floor(((usable - GAP * (cols - 1)) / cols) * 10) / 10;
    const panelH = Math.floor(Math.max(minH, (height - GAP * (rows - 1)) / rows));
    return { cols, rows, panelW, panelH, svgH: Math.max(24, panelH - chromeH(v)) };
}

/** Lay the plot out: measure, and if the panel rows overflow the height, turn the vertical scrollbar on
 *  and re-measure the width with it in place so the last column never wraps under the scrollbar. */
function layoutPlot(plot: HTMLElement, n: number, buckets: number, axisW: number, v: CycleView): PanelGrid {
    let g = gridFor(n, buckets, plot.clientWidth - axisW, plot.clientHeight, v);
    if (g.rows * g.panelH + GAP * (g.rows - 1) > plot.clientHeight + 0.5) {
        plot.style.overflowY = "scroll";
        g = gridFor(n, buckets, plot.clientWidth - axisW, plot.clientHeight, v);
    }
    return g;
}

/** Shared y axis: the labels of the one shared domain, repeated beside every row of panels. */
function axis(plot: HTMLElement, labels: Array<[string, number]>, width: number, g: PanelGrid, v: CycleView): void {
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

interface PanelBox { el: HTMLDivElement; g: SVGGElement; w: number; h: number }

function panelBox(grid: HTMLElement, i: number, g: PanelGrid, v: CycleView, label: string, figure: string, aria: string): PanelBox {
    const el = div("st-cycle-panel", grid);
    el.style.width = `${g.panelW}px`;
    el.style.height = `${g.panelH}px`;
    el.setAttribute("role", "button");
    el.setAttribute("aria-pressed", "false");
    el.setAttribute("aria-label", aria);
    el.tabIndex = i === 0 ? 0 : -1;
    const plot = svg("svg", { width: r1(g.panelW), height: r1(g.svgH), class: "st-cycle-svg" }, el);
    // not aria-hidden: the point marks inside are focusable (aria-hidden-focus)
    const gg = svg("g", {}, plot);
    const lab = div("st-cycle-panel-label", el);
    lab.textContent = label;
    lab.title = label;
    lab.style.fontSize = `${v.font}px`;
    lab.style.color = v.palette.text;
    const fig = div("st-cycle-panel-figure", el);
    fig.textContent = figure;
    fig.style.fontSize = `${micro(v)}px`;
    fig.style.color = v.palette.muted;
    return { el, g: gg, w: g.panelW, h: g.svgH };
}

function track(b: PanelBox, i: number, v: CycleView): void {
    const p = v.palette;
    if (p.hc) svg("rect", { x: 0.5, y: 0.5, width: r1(b.w - 1), height: r1(b.h - 1), rx: 6, fill: "none", stroke: p.muted, "stroke-width": 1, class: "st-cycle-track" }, b.g);
    else svg("rect", { x: 0, y: 0, width: r1(b.w), height: r1(b.h), rx: 6, fill: p.track, "fill-opacity": i % 2 ? 0.45 : 0.8, class: "st-cycle-track" }, b.g);
}

function meanLine(g: SVGGElement, x1: number, x2: number, y: number, color: string): void {
    svg("line", { x1: r1(x1), x2: r1(x2), y1: r1(y), y2: r1(y), stroke: color, "stroke-width": 1.2, "stroke-dasharray": "3 3", class: "st-cycle-mean" }, g);
}

function pointLabel(model: CycleModel, v: CycleView, p: CyclePanel, j: number, value: string): string {
    return `${panelLabel(p, v)}, ${model.buckets[j].label}: ${value}`;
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
    plot.appendChild(grid);
}

// ─── A: Weekday panels ─────────────────────────────────────────────

export function renderWeekdayPanels(body: HTMLElement, model: CycleModel, v: CycleView): CycleMark[] {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const [first, last] = bucketSpan(model);
    legend(body, model.settings.showMean
        ? v.t("Cycle_LegendA", "Line: {0} to {1} · dashed: panel mean · figure: {1}", first, last)
        : v.t("Cycle_LegendANoMean", "Line: {0} to {1} · figure: {1}", first, last), v);
    const { plot, grid } = plotGrid(body);
    const microFont = `${micro(v)}px "Segoe UI", sans-serif`;
    const [lo, hi] = model.domain;
    const [emin, emax] = model.extent;
    const axisTexts = emin === emax ? [v.fmt(emax)] : [v.fmt(emax), v.fmt(emin)];
    if (lo < 0 && hi > 0) axisTexts.push(v.fmt(0));
    const axisW = Math.ceil(Math.max(...axisTexts.map(t => textWidth(t, microFont)))) + 8;
    const g = layoutPlot(plot, model.panels.length, model.buckets.length, axisW, v);
    const yOf = (val: number) => scaleTo(val, model.domain, g.svgH - 3, 3);
    const labels: Array<[string, number]> = [[axisTexts[0], yOf(emax)]];
    if (emin !== emax) labels.push([axisTexts[1], yOf(emin)]);
    if (lo < 0 && hi > 0) labels.push([v.fmt(0), yOf(0)]);
    axis(plot, labels, axisW, g, v);
    mountGrid(plot, grid, v);
    const nb = model.buckets.length;
    model.panels.forEach((panel, i) => {
        const line = v.lineFor(i);
        const latest = panel.latest === null ? DASH : v.fmt(panel.latest);
        const label = panelLabel(panel, v);
        const aria = v.t("Cycle_PanelAria", "{0}: mean {1}, {2} {3}", label, panel.mean === null ? DASH : v.fmt(panel.mean), last, latest);
        const b = panelBox(grid, i, g, v, label, latest, aria);
        marks.push({ el: b.el, kind: "panel", panel: i, bucket: -1 });
        track(b, i, v);
        const pad = 7;
        const xOf = (j: number) => nb === 1 ? b.w / 2 : pad + j * (b.w - 2 * pad) / (nb - 1);
        if (lo < 0 && hi > 0) svg("line", { x1: 2, x2: r1(b.w - 2), y1: r1(yOf(0)), y2: r1(yOf(0)), stroke: p.muted, "stroke-width": 1, class: "st-cycle-zero" }, b.g);
        if (model.settings.showMean && panel.mean !== null) meanLine(b.g, 4, b.w - 4, yOf(panel.mean), p.mean);
        const values = panel.cells.map(c => c.value);
        drawSeries(b.g, values, xOf, yOf, line, 1.8);
        if (panel.latest !== null) svg("circle", { cx: r1(xOf(nb - 1)), cy: r1(yOf(panel.latest)), r: 3.2, fill: line, stroke: p.surface, "stroke-width": 1.5, class: "st-cycle-latest" }, b.g);
        const hitR = Math.max(5, Math.min(10, (b.w - 2 * pad) / Math.max(1, nb - 1) / 2));
        values.forEach((val, j) => {
            if (val === null) return;
            const c = hitCircle(b.g, xOf(j), yOf(val), hitR, pointLabel(model, v, panel, j, v.fmt(val)));
            marks.push({ el: c, kind: "point", panel: i, bucket: j });
        });
    });
    return marks;
}

// ─── C: Share-of-month bars ────────────────────────────────────────

export function renderShareBars(body: HTMLElement, model: CycleModel, v: CycleView): CycleMark[] {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const s = model.shares;
    const [first, last] = bucketSpan(model);
    legend(body, model.settings.showMean
        ? v.t("Cycle_LegendC", "Bars: share of each period's visible total, {0} to {1}, {1} solid · dashed: mean share · figure: {1}", first, last)
        : v.t("Cycle_LegendCNoMean", "Bars: share of each period's visible total, {0} to {1}, {1} solid · figure: {1}", first, last), v);
    const { plot, grid } = plotGrid(body);
    const microFont = `${micro(v)}px "Segoe UI", sans-serif`;
    const hi = s.domain[1];
    const axisTexts = [v.pct(hi), v.pct(0)];
    const axisW = Math.ceil(Math.max(...axisTexts.map(t => textWidth(t, microFont)))) + 8;
    const g = layoutPlot(plot, model.panels.length, model.buckets.length, axisW, v);
    const yOf = (val: number) => scaleTo(val, s.domain, g.svgH - 4, 6);
    axis(plot, [[axisTexts[0], yOf(hi)], [axisTexts[1], yOf(0)]], axisW, g, v);
    mountGrid(plot, grid, v);
    const nb = model.buckets.length;
    model.panels.forEach((panel, i) => {
        const line = v.lineFor(i);
        const shares = s.shares[i];
        const lastShare = shares[nb - 1];
        const figure = lastShare === null ? DASH : v.pct(lastShare);
        const label = panelLabel(panel, v);
        const meanShare = s.meanShare[i];
        const aria = v.t("Cycle_PanelAriaShare", "{0}: mean share {1}, {2} {3}", label, meanShare === null ? DASH : v.pct(meanShare), last, figure);
        const b = panelBox(grid, i, g, v, label, figure, aria);
        marks.push({ el: b.el, kind: "panel", panel: i, bucket: -1 });
        track(b, i, v);
        const pad = 5;
        const slot = (b.w - 2 * pad) / nb;
        const bw = Math.max(2, Math.min(14, slot * 0.62));
        const base = yOf(0);
        svg("line", { x1: 2, x2: r1(b.w - 2), y1: r1(base), y2: r1(base), stroke: p.muted, "stroke-width": 1, class: "st-cycle-baseline" }, b.g);
        shares.forEach((sh, j) => {
            const cx = pad + slot * (j + 0.5);
            if (sh === null) {
                // a suppressed share is marked, never drawn as 0%: a short dotted tick above the baseline
                svg("line", { x1: r1(cx - bw / 2), x2: r1(cx + bw / 2), y1: r1(base - 2.5), y2: r1(base - 2.5), stroke: p.muted, "stroke-width": 1, "stroke-dasharray": "1 1.5", class: "st-cycle-suppressed" }, b.g);
                return;
            }
            const y = yOf(sh);
            const isLast = j === nb - 1;
            const attrs: Record<string, string | number> = { x: r1(cx - bw / 2), y: r1(y), width: r1(bw), height: r1(Math.max(0, base - y)), rx: 1, class: isLast ? "st-cycle-bar st-cycle-bar-last" : "st-cycle-bar" };
            if (p.hc) Object.assign(attrs, isLast ? { fill: line } : { fill: p.surface, stroke: line, "stroke-width": 1 });
            else Object.assign(attrs, isLast ? { fill: line } : { fill: p.muted, "fill-opacity": 0.45 });
            svg("rect", attrs, b.g);
            const hit = svg("rect", { x: r1(cx - slot / 2), y: 0, width: r1(slot), height: r1(b.h), fill: "transparent", class: "st-cycle-point", tabindex: -1, role: "button", "aria-pressed": "false", "aria-label": pointLabel(model, v, panel, j, v.pct(sh)) }, b.g);
            marks.push({ el: hit, kind: "point", panel: i, bucket: j });
        });
        if (model.settings.showMean && meanShare !== null) meanLine(b.g, 3, b.w - 3, yOf(meanShare), p.mean);
    });
    return marks;
}

// ─── B: Table rows ─────────────────────────────────────────────────

export function renderTableRows(body: HTMLElement, model: CycleModel, v: CycleView): CycleMark[] {
    const marks: CycleMark[] = [];
    const p = v.palette;
    const f = v.font;
    const nb = model.buckets.length;
    const [first, last] = bucketSpan(model);
    const fontCss = (weight: number, size: number) => `${weight} ${size}px "Segoe UI", sans-serif`;
    const avgText = model.panels.map(pn => pn.mean === null ? DASH : v.fmt(pn.mean));
    const latestText = model.panels.map(pn => pn.latest === null ? DASH : v.fmt(pn.latest));
    const diffText = model.panels.map(pn => pn.latestMinusMean === null ? DASH
        : (pn.latestMinusMean > 0 ? "+" : pn.latestMinusMean < 0 ? "−" : "") + v.fmt(Math.abs(pn.latestMinusMean)));
    const heads = [v.t("Cycle_HeadAverage", "Average"), last, v.t("Cycle_HeadDiff", "{0} − Average", last)];
    // a number column is as wide as its widest value or the widest single WORD of its header (headers wrap)
    const colW = [avgText, latestText, diffText].map((texts, k) => Math.ceil(Math.max(
        ...heads[k].split(/\s+/).map(word => textWidth(word, fontCss(600, micro(v)))),
        ...texts.map(t => textWidth(t, fontCss(k === 1 ? 600 : 400, f))))) + 12);
    // side by side only when label (5 font-widths) + spark (8) + the three number columns + gaps fit
    const stacked = body.clientWidth < 16 + 40 + f * 13 + colW.reduce((a, b) => a + b, 0);
    const template = stacked
        ? `minmax(0, 1fr) ${colW.map(w => `${w}px`).join(" ")}`
        : `minmax(${Math.round(f * 4)}px, 1.1fr) minmax(${Math.round(f * 4)}px, 2fr) ${colW.map(w => `${w}px`).join(" ")}`;

    const table = div("st-cycle-rows", body);
    table.setAttribute("role", "group");
    table.setAttribute("aria-label", v.rowName);
    const head = div("st-cycle-rows-head", table);
    head.style.gridTemplateColumns = template;
    head.style.color = p.muted;
    head.style.fontSize = `${micro(v)}px`;
    head.style.backgroundColor = p.surface;
    head.style.borderBottomColor = p.hc ? p.text : p.track;
    const headCells = stacked ? [v.rowName, ...heads] : [v.rowName, v.t("Cycle_HeadSpan", "{0} to {1}", first, last), ...heads];
    headCells.forEach((text, k) => {
        const c = div("st-cycle-rows-hcell" + (k >= headCells.length - 3 ? " st-cycle-num" : ""), head);
        c.textContent = text;
        c.title = text;
    });
    const rowsEl = div("st-cycle-rows-body", table);
    const footer = legend(body, model.settings.showMean
        ? v.t("Cycle_LegendB", "Every row on one scale, {0} to {1} · dashed: the row's average", v.fmt(model.extent[0]), v.fmt(model.extent[1]))
        : v.t("Cycle_LegendBNoMean", "Every row on one scale, {0} to {1}", v.fmt(model.extent[0]), v.fmt(model.extent[1])), v);
    footer.classList.add("st-cycle-legend-foot");

    const available = rowsEl.clientHeight;
    const minH = stacked ? Math.max(f * 4.4, 46) : Math.max(f * 2.3, 26);
    const maxH = f * 6;
    const rowH = Math.floor(Math.max(minH, Math.min(maxH, available / Math.max(1, model.panels.length))));
    const [lo, hi] = model.domain;
    model.panels.forEach((panel, i) => {
        const line = v.lineFor(i);
        const label = panelLabel(panel, v);
        const row = div("st-cycle-row" + (stacked ? " st-cycle-row-stacked" : ""), rowsEl);
        row.style.gridTemplateColumns = template;
        row.style.height = `${rowH}px`;
        row.setAttribute("role", "button");
        row.setAttribute("aria-pressed", "false");
        row.tabIndex = i === 0 ? 0 : -1;
        row.setAttribute("aria-label", v.t("Cycle_RowAria", "{0}: average {1}, {2} {3}, difference {4}", label, avgText[i], last, latestText[i], diffText[i]));
        if (p.hc) row.style.borderBottomColor = p.text;
        else if (i % 2 === 0) row.style.backgroundColor = p.track;
        marks.push({ el: row, kind: "panel", panel: i, bucket: -1 });
        const lab = div("st-cycle-row-label", row);
        lab.textContent = label;
        lab.title = label;
        lab.style.fontSize = `${f}px`;
        lab.style.color = p.text;
        const sparkCell = div("st-cycle-row-spark", row);
        const cells = [avgText[i], latestText[i], diffText[i]].map((text, k) => {
            const c = div("st-cycle-num st-cycle-row-value" + (k === 1 ? " st-cycle-row-latest" : ""), row);
            c.textContent = text;
            c.style.fontSize = `${f}px`;
            c.style.color = k === 0 ? p.muted : p.text;
            return c;
        });
        const d = panel.latestMinusMean;
        if (d !== null && d !== 0 && !p.hc) cells[2].style.color = d > 0 ? p.up : p.down;
        // the spark is measured after layout so it fills its real cell
        const sw = Math.max(20, sparkCell.clientWidth);
        const sh = Math.max(12, sparkCell.clientHeight || (stacked ? rowH * 0.45 : rowH - 6));
        const sp = svg("svg", { width: r1(sw), height: r1(sh), class: "st-cycle-svg" }, sparkCell);
        // not aria-hidden: the point marks inside are focusable (aria-hidden-focus)
        const gg = svg("g", {}, sp);
        const pad = 5;
        const xOf = (j: number) => nb === 1 ? sw / 2 : pad + j * (sw - 2 * pad) / (nb - 1);
        const yOf = (val: number) => scaleTo(val, model.domain, sh - 3, 3);
        if (lo < 0 && hi > 0) svg("line", { x1: 0, x2: r1(sw), y1: r1(yOf(0)), y2: r1(yOf(0)), stroke: p.muted, "stroke-width": 1, class: "st-cycle-zero" }, gg);
        if (model.settings.showMean && panel.mean !== null) meanLine(gg, xOf(0), xOf(nb - 1), yOf(panel.mean), p.mean);
        const values = panel.cells.map(c => c.value);
        drawSeries(gg, values, xOf, yOf, line, 1.6);
        if (panel.latest !== null) svg("circle", { cx: r1(xOf(nb - 1)), cy: r1(yOf(panel.latest)), r: 2.8, fill: line, stroke: p.surface, "stroke-width": 1.2, class: "st-cycle-latest" }, gg);
        const hitR = Math.max(4, Math.min(9, (sw - 2 * pad) / Math.max(1, nb - 1) / 2));
        values.forEach((val, j) => {
            if (val === null) return;
            const c = hitCircle(gg, xOf(j), yOf(val), hitR, pointLabel(model, v, panel, j, v.fmt(val)));
            marks.push({ el: c, kind: "point", panel: i, bucket: j });
        });
    });
    return marks;
}
