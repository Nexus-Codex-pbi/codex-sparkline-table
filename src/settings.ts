"use strict";

import powerbi from "powerbi-visuals-api";

import { formattingSettings } from "powerbi-visuals-utils-formattingmodel";

import FormattingSettingsCard = formattingSettings.SimpleCard;
import FormattingSettingsSlice = formattingSettings.Slice;
import FormattingSettingsModel = formattingSettings.Model;

import { BackgroundSettings } from "./shared/backgroundSettings";
import { CodexThemeSettings } from "./shared/codexThemeSettings";
import { TitleSettings } from "./shared/titleSettings";
import { LicenceSettings } from "./shared/licenceSettings";
import { textAlignFor, makeFontControl } from "./shared/textFormatting";
import { CardSignatureSettings } from "./shared/cardSignatureSettings";
import { BorderSettings } from "./shared/borderSettings";

// TitleSettings + alignment helpers live in _shared/formatting/ (D-13,
// D-14 — frozen v2 standard from Plan 10). Re-exported so visual.ts can
// import them from "./settings" (stable import path, mirrors pbiKpiCard).
export { TitleSettings, textAlignFor };

const ConstantOrRule = powerbi.VisualEnumerationInstanceKinds.ConstantOrRule;

// Matches the pre-existing font-family on .sparkline-table-container in
// style/visual.less so the new font-family defaults render pixel-identical
// on old saved reports (D-06).
const FONT_STACK = "Segoe UI, Tahoma, Geneva, Verdana, sans-serif";

function persistedOnly(slice: FormattingSettingsSlice): FormattingSettingsSlice {
    slice.visible = false;
    return slice;
}

class TableCardSettings extends FormattingSettingsCard {
    // The container's left/right inset. Was hardcoded to 16px in visual.less, so
    // interior column widths auto-distributed but the OUTER edges could not be
    // pulled in (Neil 2026-09-14). Default 16 keeps every existing report
    // pixel-identical. Cert-safe at any value including 0: the contextmenu
    // listener sits on this.target, not on the padded container, so 1180.2.5
    // right-clicks still land. At 0 the last-column delta pill can clip — that is
    // the author's call, which is the point of exposing it.
    sidePadding = new formattingSettings.NumUpDown({
        name: "sidePadding",
        displayName: "Side Padding",
        description: "Space between the table and the left/right card edges (px)",
        value: 16,
        options: {
            minValue: { type: powerbi.visuals.ValidatorType.Min, value: 0 },
            maxValue: { type: powerbi.visuals.ValidatorType.Max, value: 40 },
        },
    });

    // Desktop fix round 2 (fx audit): the header is one row, so a rule has no row to vary by; the fx offer is
    // withdrawn (registered delta). A saved swatch colour is unchanged.
    headerBackground = new formattingSettings.ColorPicker({
        name: "headerBackground",
        displayName: "Header Background",
        value: { value: "#f8f6f0" }
    });

    // Desktop fix round 2 (fx audit): the header is one row, so a rule has no row to vary by; the fx offer is
    // withdrawn (registered delta). A saved swatch colour is unchanged.
    headerTextColor = new formattingSettings.ColorPicker({
        name: "headerTextColor",
        displayName: "Header Text Color",
        value: { value: "#333333" }
    });

    rowColor = new formattingSettings.ColorPicker({
        name: "rowColor",
        displayName: "Row Background",
        description: "Background color for normal (even) rows",
        value: { value: "#ffffff" },
        instanceKind: ConstantOrRule
    });

    alternateRowColor = new formattingSettings.ColorPicker({
        name: "alternateRowColor",
        displayName: "Alternate Row Color",
        value: { value: "#faf9f5" },
        instanceKind: ConstantOrRule
    });

    // Per-region transparency (D-05) sibling to the row-band colour pair
    // above — applied uniformly to both rowColor and alternateRowColor at
    // render (same "row background" region). Rows are ALWAYS painted a
    // colour today (never "unpainted"), so 0 (opaque) is the correct
    // no-override default (D-06).
    rowTransparency = new formattingSettings.Slider({
        name: "rowTransparency",
        displayName: "Row Background Transparency",
        description: "Transparency applied to both row background colours",
        value: 0,
        options: {
            minValue: { type: powerbi.visuals.ValidatorType.Min, value: 0 },
            maxValue: { type: powerbi.visuals.ValidatorType.Max, value: 100 }
        }
    });

    textColor = new formattingSettings.ColorPicker({
        name: "textColor",
        displayName: "Text Color",
        description: "Color for category and text column cells",
        value: { value: "#333333" },
        instanceKind: ConstantOrRule
    });

    measureTextColor = new formattingSettings.ColorPicker({
        name: "measureTextColor",
        displayName: "Measure Text Color",
        description: "Color for numeric measure cells",
        value: { value: "#333333" },
        instanceKind: ConstantOrRule
    });

    // v2 board look (01-18 Task 3) — band-tints the FIRST measure column
    // (the "value column") via the shared v3 band engine, using each
    // row's own sparkline trend as a self-referential baseline (this
    // visual has no genuine target/goal data role — mirrors the 01-16
    // Callback Card precedent). Defaults ON (D-16 new-default look) but
    // a genuinely optional toggle (mirrors Progress Bar Card's Quantised
    // Mode) so a report author who has customised Measure Text Color or
    // set an fx rule can fall back to that flat colour untouched. An
    // active fx rule on measureTextColor always wins regardless of this
    // toggle (a rule is a more deliberate override than the flat default).
    bandTintValue = new formattingSettings.ToggleSwitch({
        name: "bandTintValue",
        displayName: "Band-Tint Value Column",
        description: "Tint the first measure column by this row's trend vs its own baseline",
        value: true
    });

    // ─── Per-surface text treatment (TEXT-01) ────────────────────────
    // Three FontControl composites via the shared makeFontControl helper
    // (distinct prefixes rowLabel/value/header). Every property is NEW/
    // additive; the pre-existing shared bare `fontSize` below stays the
    // suite-wide base size for all cells. Each composite's Font Size
    // defaults to 0 = "follow the shared Font Size" (the visual's own
    // established 0-as-auto idiom, cf. columnWidthSettings and
    // pbiBulletChart's valueFontSize) so an old saved report with a
    // customised shared Font Size renders pixel-identical (D-06) — a
    // per-surface size only takes over when explicitly set > 0.
    // Bold defaults track each surface's pre-existing hardcoded weight
    // (weightFor idiom): header th weight 600 → Bold true; category-cell
    // weight 500 → Bold false (rest 500); measure-cell no weight (400) →
    // Bold false (rest 400). Alignment omitted — column alignment is
    // layout-determined (category left, measure right, per CSS).
    private rowLabelFontBundle = makeFontControl("rowLabel", { fontFamily: FONT_STACK, fontSize: 0 });
    rowLabelFontFamily = this.rowLabelFontBundle.fontFamily;
    rowLabelFontSize = this.rowLabelFontBundle.fontSize;
    rowLabelBold = this.rowLabelFontBundle.bold;
    rowLabelItalic = this.rowLabelFontBundle.italic;
    rowLabelUnderline = this.rowLabelFontBundle.underline;
    rowLabelFont = this.rowLabelFontBundle.control;

    private valueFontBundle = makeFontControl("value", { fontFamily: FONT_STACK, fontSize: 0 });
    valueFontFamily = this.valueFontBundle.fontFamily;
    valueFontSize = this.valueFontBundle.fontSize;
    valueBold = this.valueFontBundle.bold;
    valueItalic = this.valueFontBundle.italic;
    valueUnderline = this.valueFontBundle.underline;
    valueFont = this.valueFontBundle.control;

    private headerFontBundle = makeFontControl("header", { fontFamily: FONT_STACK, fontSize: 0, bold: true });
    headerFontFamily = this.headerFontBundle.fontFamily;
    headerFontSize = this.headerFontBundle.fontSize;
    headerBold = this.headerFontBundle.bold;
    headerItalic = this.headerFontBundle.italic;
    headerUnderline = this.headerFontBundle.underline;
    // Desktop fix round 2 (minor list): the shared helper labels the composite "Font", so in the Table card it
    // read as the table's font while it styles the header row only; the label now says so.
    headerFont = Object.assign(this.headerFontBundle.control, { displayName: "Header font" });

    // Header alignment (Neil 2026-09-14). An ItemDropdown, not the shared
    // alignSlice/AlignmentGroup, because AlignmentGroup has no "auto" and the
    // header alignment today is LAYOUT-determined per column (category left,
    // measure right, sparkline centre — visual.less). Defaulting a three-way
    // control to "left" would silently re-align every measure header in every
    // saved report. "auto" keeps that per-column behaviour and is the default;
    // the other three override every header at once.
    headerAlign = new formattingSettings.ItemDropdown({
        name: "headerAlign",
        displayName: "Header Alignment",
        description: "Automatic follows each column (labels left, values right, trend centred)",
        items: [
            { displayName: "Automatic", value: "auto" },
            { displayName: "Left", value: "left" },
            { displayName: "Center", value: "center" },
            { displayName: "Right", value: "right" },
        ],
        value: { displayName: "Automatic", value: "auto" },
    });

    fontSize = new formattingSettings.NumUpDown({
        name: "fontSize",
        displayName: "Font Size",
        value: 12
    });

    rowHeight = new formattingSettings.NumUpDown({
        name: "rowHeight",
        displayName: "Row Height",
        value: 32
    });

    showGridLines = new formattingSettings.ToggleSwitch({
        name: "showGridLines",
        displayName: "Show Grid Lines",
        value: true
    });

    // #657 — value formatting was HARDCODED at the render path (formatValue(num,"auto",0|1)),
    // so a column could mix "3M" with "988,559" and the customer had no lever at all.
    // Both default to "auto": auto units + decimals driven by the measure's own detected format,
    // which is byte-identical to the previous hardcoded behaviour. Additive, saved reports safe.
    displayUnits = new formattingSettings.ItemDropdown({
        name: "displayUnits",
        displayName: "Display Units",
        items: [
            { displayName: "Auto", value: "auto" },
            { displayName: "None", value: "none" },
            { displayName: "Thousands (K)", value: "thousands" },
            { displayName: "Millions (M)", value: "millions" },
            { displayName: "Billions (B)", value: "billions" }
        ],
        value: { displayName: "Auto", value: "auto" }
    });

    decimalPlaces = new formattingSettings.ItemDropdown({
        name: "decimalPlaces",
        displayName: "Decimal Places",
        items: [
            { displayName: "Auto", value: "auto" },
            { displayName: "0", value: "0" },
            { displayName: "1", value: "1" },
            { displayName: "2", value: "2" }
        ],
        value: { displayName: "Auto", value: "auto" }
    });

    name: string = "tableSettings";
    displayName: string = "Table";
    // Lean control set (Neil 2026-07-15 rebuild — "a lot less tweakable
    // fields"). The hidden properties stay DECLARED in capabilities (saved
    // reports safe) but are removed from the pane; their sensible defaults
    // (adaptive header/text, band-tinted value, auto alt-row) now govern.
    slices: Array<FormattingSettingsSlice> = [
        this.rowColor,
        this.textColor,
        this.fontSize,
        this.rowHeight,
        this.sidePadding,
        this.showGridLines,
        this.displayUnits,
        this.decimalPlaces,
        // Header treatment is author-facing (Neil 2026-09-14): these were
        // persisted-only, so the properties existed and were applied at render
        // but no control was reachable in the pane.
        this.headerFont,
        this.headerAlign,
        this.headerBackground,
        this.headerTextColor,
        ...[
            this.alternateRowColor,
            this.rowTransparency, this.measureTextColor, this.bandTintValue,
            this.rowLabelFont, this.valueFont
        ].map(persistedOnly)
    ];
}

class SparklineCardSettings extends FormattingSettingsCard {
    sparklineWidth = new formattingSettings.NumUpDown({
        name: "sparklineWidth",
        displayName: "Sparkline Width",
        value: 120
    });

    sparklineHeight = new formattingSettings.NumUpDown({
        name: "sparklineHeight",
        displayName: "Sparkline Height",
        value: 24
    });

    sparklineColor = new formattingSettings.ColorPicker({
        name: "sparklineColor",
        displayName: "Sparkline Color",
        value: { value: "#130064" },
        instanceKind: ConstantOrRule
    });

    // Per-region transparency (D-05) sibling to the sparkline colour above
    // — applied to the line/area/bar stroke+fill colour at render (never
    // to Dot Color, a distinct last-point highlight left unchanged, out of
    // scope per D-09/"invent no new colour surfaces"). Sparklines are
    // ALWAYS painted a colour today (never "unpainted"), so 0 (opaque) is
    // the correct no-override default (D-06).
    sparklineTransparency = new formattingSettings.Slider({
        name: "sparklineTransparency",
        displayName: "Sparkline Transparency",
        description: "Transparency applied to the sparkline line/area/bar colour",
        value: 0,
        options: {
            minValue: { type: powerbi.visuals.ValidatorType.Min, value: 0 },
            maxValue: { type: powerbi.visuals.ValidatorType.Max, value: 100 }
        }
    });

    // v2 board look (01-18 Task 3) — the shared spark grammar (mirrors
    // 01-16's pbiKpiSparklineCard Task 3) ships "soft area fill" as the
    // new default the same way that visual's Show Area Fill flipped
    // false->true: this declared enum default flips Line->Area. An old
    // saved report with an explicit Line/Bar selection keeps its value
    // (D-06/D-16) — only the never-before-set default changes.
    sparklineType = new formattingSettings.ItemDropdown({
        name: "sparklineType",
        displayName: "Sparkline Type",
        items: [
            { displayName: "Line", value: "line" },
            { displayName: "Area", value: "area" },
            { displayName: "Bar", value: "bar" }
        ],
        value: { displayName: "Area", value: "area" }
    });

    showDot = new formattingSettings.ToggleSwitch({
        name: "showDot",
        displayName: "Show Last Point Dot",
        value: true
    });

    dotColor = new formattingSettings.ColorPicker({
        name: "dotColor",
        displayName: "Dot Color",
        value: { value: "#e60e22" },
        instanceKind: ConstantOrRule
    });

    // Endpoint-dot half of the shared spark grammar: same self-referential
    // trend-vs-baseline band as bandTintValue above, applied to the
    // last-point dot (matching pbiKpiSparklineCard's band/direction-tinted
    // endpoint dot). Defaults ON; toggling off restores the flat Dot
    // Color exactly as it rendered before this plan (D-16).
    bandTintDot = new formattingSettings.ToggleSwitch({
        name: "bandTintDot",
        displayName: "Band-Tint Endpoint Dot",
        description: "Tint the last-point dot by this row's trend vs its own baseline",
        value: true
    });

    lineWidth = new formattingSettings.NumUpDown({
        name: "lineWidth",
        displayName: "Line Width",
        value: 1.5
    });

    name: string = "sparklineSettings";
    displayName: string = "Sparkline";
    // Lean set: colour override + dot toggle + line width. Dimensions,
    // transparency, type and band-tint toggle are hidden (auto/always-on).
    slices: Array<FormattingSettingsSlice> = [
        this.sparklineColor,
        this.showDot,
        this.lineWidth,
        ...[
            this.sparklineWidth, this.sparklineHeight, this.sparklineTransparency,
            this.sparklineType, this.dotColor, this.bandTintDot
        ].map(persistedOnly)
    ];
}

// ColumnWidthSettings REMOVED (Neil 2026-07-15) — the manual per-column width
// controls were never right; columns now auto-size to content and the sparkline
// absorbs the remainder to fill the card. Capability object dropped too.

class SortCardSettings extends FormattingSettingsCard {
    sortColumn = new formattingSettings.NumUpDown({
        name: "sortColumn",
        displayName: "Sort Column Index",
        description: "Counts from 0: 0 Row Category; 1 to N each Measure in field order; N+1 the trend's latest value; then each Text Column; then Δ. One Measure, no Text Columns: 0 Row Category, 1 the Measure, 2 trend, 3 Δ. Any other number keeps the data order.",
        value: 0
    });

    sortDirection = new formattingSettings.ItemDropdown({
        name: "sortDirection",
        displayName: "Sort Direction",
        items: [
            { displayName: "Ascending", value: "asc" },
            { displayName: "Descending", value: "desc" }
        ],
        value: { displayName: "Ascending", value: "asc" }
    });

    name: string = "sortSettings";
    displayName: string = "Sort";
    slices: Array<FormattingSettingsSlice> = [
        this.sortColumn,
        this.sortDirection
    ];
}

// Cycle plot (#1139). Mode is the only slice shown in Table mode; the four Cycle-only slices appear once
// Mode is "Cycle plot" and keep their saved values while hidden. A saved value outside the enumeration
// (populate() yields undefined for it) is DISPLAYED as the default and never written back.
const CYCLE_MODE_ITEMS = [
    { displayName: "Table", value: "table" },
    { displayName: "Cycle plot", value: "cycle" }
];
const CYCLE_STYLE_ITEMS = [
    { displayName: "Weekday panels", value: "weekdayPanels" },
    { displayName: "Table rows", value: "tableRows" },
    { displayName: "Share-of-month bars", value: "shareOfMonthBars" }
];
const CYCLE_ORDER_ITEMS = [
    { displayName: "Model order", value: "model" },
    { displayName: "Category ascending", value: "ascending" },
    { displayName: "Category descending", value: "descending" }
];
const CYCLE_AGGREGATION_ITEMS = [
    { displayName: "Sum", value: "sum" },
    { displayName: "Mean of observations", value: "mean" }
];

class CycleCardSettings extends FormattingSettingsCard {
    mode = new formattingSettings.ItemDropdown({
        name: "mode",
        displayName: "Mode",
        items: CYCLE_MODE_ITEMS,
        value: CYCLE_MODE_ITEMS[0]
    });

    style = new formattingSettings.ItemDropdown({
        name: "style",
        displayName: "Style",
        items: CYCLE_STYLE_ITEMS,
        value: CYCLE_STYLE_ITEMS[0]
    });

    panelOrder = new formattingSettings.ItemDropdown({
        name: "panelOrder",
        displayName: "Panel order",
        items: CYCLE_ORDER_ITEMS,
        value: CYCLE_ORDER_ITEMS[0]
    });

    bucketAggregation = new formattingSettings.ItemDropdown({
        name: "bucketAggregation",
        displayName: "Duplicate bucket aggregation",
        items: CYCLE_AGGREGATION_ITEMS,
        value: CYCLE_AGGREGATION_ITEMS[0]
    });

    showMean = new formattingSettings.ToggleSwitch({
        name: "showMean",
        displayName: "Show panel mean",
        value: true
    });

    name: string = "cycleSettings";
    displayName: string = "Cycle";
    slices: Array<FormattingSettingsSlice> = [
        this.mode, this.style, this.panelOrder, this.bucketAggregation, this.showMean
    ];

    /** Pane-only: fill an unrecognised saved enum with its default for display, and show the Cycle-only
     *  slices only in Cycle mode. Rendering reads the saved values through resolveCycleSettings. */
    reveal(): void {
        if (!this.mode.value) this.mode.value = CYCLE_MODE_ITEMS[0];
        if (!this.style.value) this.style.value = CYCLE_STYLE_ITEMS[0];
        if (!this.panelOrder.value) this.panelOrder.value = CYCLE_ORDER_ITEMS[0];
        if (!this.bucketAggregation.value) this.bucketAggregation.value = CYCLE_AGGREGATION_ITEMS[0];
        const cycle = this.mode.value.value === "cycle";
        for (const slice of [this.style, this.panelOrder, this.bucketAggregation, this.showMean]) slice.visible = cycle;
    }
}

// Content padding (2026-11-16). Every side defaults to AUTO: the property stays absent and the visual keeps
// the spacing each mode has always had (Table: 0 top/bottom, Side Padding / dragged edge insets left/right;
// Cycle: 8 / 12 / 6 / 12). A saved side replaces that side's automatic value (never added to it). The value
// shown in the pane for an absent side is the automatic value currently in effect (set by visual.ts at
// getFormattingModel time), so the pane never shows a number the visual is not using. Display names come
// from stringResources (resolved by visual.ts; the literals below are the en-US fallbacks).
function paddingSide(name: string, displayName: string): formattingSettings.NumUpDown {
    return new formattingSettings.NumUpDown({
        name,
        displayName,
        displayNameKey: "ContentPadding_" + name.charAt(0).toUpperCase() + name.slice(1),
        value: 0,
        options: {
            minValue: { type: powerbi.visuals.ValidatorType.Min, value: 0 },
            maxValue: { type: powerbi.visuals.ValidatorType.Max, value: 64 },
        },
    });
}

export class ContentPaddingCardSettings extends FormattingSettingsCard {
    top = paddingSide("top", "Top");
    right = paddingSide("right", "Right");
    bottom = paddingSide("bottom", "Bottom");
    left = paddingSide("left", "Left");

    name: string = "contentPadding";
    displayName: string = "Content padding";
    displayNameKey: string = "ContentPadding_Card";
    slices: Array<FormattingSettingsSlice> = [this.top, this.right, this.bottom, this.left];
}

// Show Background (2026-11-16, owner: "the actual background needs an on off toggle too"): the shared Background
// card plus a top-level toggle, extended here so src/shared stays untouched. Default on = today. Off: no fill is
// painted (the Background colour, and a forced Codex surface), whatever Colour / Transparency say.
export class SparklineBackgroundSettings extends BackgroundSettings {
    show = new formattingSettings.ToggleSwitch({
        name: "show",
        displayName: "Show Background",
        value: true
    });
    topLevelSlice = this.show;
}

// Keep report colours (2026-11-16, owner's Desktop finding): the shared Codex Theme card extended here, not in
// src/shared. A conditional-formatting rule result and a static swatch arrive on the same metadata.objects field,
// so the forced-mode contrast guard (forcedInk) cannot exempt a rule on its own; this opt-in keeps every colour the
// report set. Shown only when a mode is forced (the guard does nothing in Automatic). Absent or false = today.
export class SparklineCodexThemeSettings extends CodexThemeSettings {
    keepReportColours = new formattingSettings.ToggleSwitch({
        name: "keepReportColours",
        displayName: "Keep report colours",
        description: "In Dark, Light and Neon modes, keep every colour set in this report (including conditional formatting) instead of replacing low-contrast ones",
        value: false,
    });

    slices: FormattingSettingsSlice[] = [
        this.mode,
        this.surfaceTransparency,
        this.keepReportColours,
        this.neon,
        this.neonColor,
        this.neonScope,
        this.glowStrength,
    ];

    reveal(): void {
        super.reveal();
        this.keepReportColours.visible = this.currentMode() !== "auto";
    }

    /** True when an explicitly set ink must be painted as set under a forced mode. */
    keepsReportColours(): boolean {
        return this.currentMode() !== "auto" && this.keepReportColours.value === true;
    }
}

export class VisualFormattingSettingsModel extends FormattingSettingsModel {
    contentPadding = new ContentPaddingCardSettings();
    cycleSettings = new CycleCardSettings();
    cardSignature = new CardSignatureSettings();
    titleSettings = new TitleSettings();
    tableCardSettings = new TableCardSettings();
    sparklineCardSettings = new SparklineCardSettings();
    sortCardSettings = new SortCardSettings();
    background = new SparklineBackgroundSettings();
    codexTheme = new SparklineCodexThemeSettings();
    visualBorder = new BorderSettings();

    constructor() {
        super();
        // D-06 default-preservation override (per-visual instance only —
        // _shared/formatting/backgroundSettings.ts itself is untouched,
        // D-11): pbiSparklineTable's PRE-EXISTING default was "no
        // background ever painted" — confirmed via direct inspection of
        // src/visual.ts: `this.container` (the outer render root appended
        // to options.element) never has a background-color set anywhere;
        // only row-level (tableCardSettings.rowColor/alternateRowColor)
        // and sparkline-level (sparklineCardSettings.sparklineColor)
        // colours are painted, on distinct DOM layers (each <tr>/<svg>),
        // never the container. The frozen shared Background card's own
        // default (opaque white, transparency 0) would regress every old
        // saved report to a suddenly-opaque white container. Overriding
        // the TRANSPARENCY default to 100 makes toRgba(...) resolve to
        // alpha 0 regardless of colour — pixel-identical to "nothing
        // painted".
        this.background.transparency.value = 100;
    }

    // columnWidthSettings retired from the pane (Neil 2026-07-15 — the px-by-px
    // width tweaking was the worst offender; widths now auto-distribute). The
    // card + its properties stay declared elsewhere for saved-report safety.
    licence = new LicenceSettings();
    cards = [this.titleSettings, this.cycleSettings, this.tableCardSettings, this.sparklineCardSettings, this.sortCardSettings, this.background,
        this.codexTheme, this.cardSignature, this.visualBorder, this.contentPadding,
        this.licence
    ];
}
