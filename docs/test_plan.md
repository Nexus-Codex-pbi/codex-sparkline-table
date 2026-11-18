# Test Plan – Codex Sparkline Table

## 1. Functional Tests
- [ ] Visual loads without errors
- [ ] Visual renders with sample data
- [ ] Visual handles empty data gracefully
- [ ] All format pane options apply correctly
- [ ] Selection / cross-filter works (if applicable)
- [ ] Tooltips appear on hover

## 2. Performance Tests
- [ ] update() completes < 250ms
- [ ] No memory leaks
- [ ] Bundle size < 2.5 MB

## 3. Accessibility Tests
- [ ] Keyboard navigation works
- [ ] High contrast mode supported
- [ ] ARIA labels present
- [ ] No flashing content

## 4. Security Tests
- [ ] No external network calls
- [ ] No telemetry
- [ ] No external scripts or fonts
- [ ] No DOM escape or eval

## 5. Packaging Tests
- [ ] pbiviz builds successfully
- [ ] Bundle size < 2.5 MB
- [ ] capabilities.json valid

## 6. Sample PBIX Verification
- [ ] Demonstrates all features
- [ ] Demonstrates formatting options
- [ ] Demonstrates interactions

## 7. Outer Background Transparency (TRANS-01/02/03)
- [ ] Background card exposes Colour + Transparency (0-100) controls
- [ ] Transparency 0 = opaque (matches pre-upgrade default; old saved reports render pixel-identical)
- [ ] Transparency 50 shows report canvas bleeding through the container evenly
- [ ] Transparency 100 = fully transparent container
- [ ] Verified in both light and dark report themes

## 8. Per-Row and Per-Sparkline Transparency (D-05)
- [ ] Row Background Transparency slider (Table card) affects both Row Color and Alternate Row Color identically
- [ ] Row Background Transparency 0 = opaque (matches pre-upgrade default)
- [ ] Sparkline Transparency slider (Sparkline card) affects line/area/bar rendering, NOT the Dot Color last-point highlight
- [ ] Sparkline Transparency 0 = opaque (matches pre-upgrade default); area/bar retain their existing fill-opacity design (0.15/0.7) multiplicatively

## 9. Conditional Formatting / fx (TRANS-04)
- [ ] Sparkline Color swatch shows the fx button in the format pane
- [ ] Setting a rule on Sparkline Color resolves per-row via the row's own category instance
- [ ] Rows without a rule override still show the static Sparkline Color swatch value

## 10. Data Model Confirmation
- [ ] Confirmed this visual uses a categorical dataView (dataView.categorical.categories/values), NOT a true matrix dataRole — fx wiring is fully supported
## 11. Visual Title (TITLE-01, shared _shared/formatting/ v2)
- [ ] Visual Title card appears in the format pane (Show Title, Title Text, Font, Alignment, Font Color)
- [ ] Show Title default OFF — an old saved report renders pixel-identical (no title strip appears)
- [ ] Show Title ON + empty Title Text renders nothing (render gate is showTitle && titleText)
- [ ] Title font family/size/bold/italic/underline apply; alignment left/center/right applies
- [ ] Right-click on the title shows the PBI context menu (title is a child of the container, listener bubbles)

## 12. Per-Surface Text Treatment (TEXT-01)
- [ ] Header Font (family/size/bold/italic/underline) applies to column header text
- [ ] Row Label Font applies to the category column AND text columns
- [ ] Value Font applies to numeric measure cells (badge cells keep their own badge chrome — colour/background/weight)
- [ ] Each composite's Font Size 0 (default) = follow the shared Font Size — a saved report with a customised shared Font Size renders identically at defaults; setting a per-surface size > 0 takes over for that surface only
- [ ] Bold OFF renders each surface's own pre-existing weight (header 600, row label 500, value 400); Header Bold defaults ON (pre-existing 600, renders 700 — documented negligible increase)
- [ ] All defaults untouched → pixel-identical to the pre-upgrade render (D-06)

## 13. Measure Text Colour fx (TEXT-02)
- [ ] Measure Text Color swatch shows the fx button in the format pane
- [ ] Setting a rule on Measure Text Color resolves PER-ROW via the row's own category instance (rowCatColumn.objects[firstRawIndex] — the aggregated-row resolution, not a loop counter)
- [ ] Sparkline line/area/bar and Dot Color rendering are unaffected by a Measure Text Color rule
- [ ] Badge cells are unaffected (badge chrome keeps its own colour scheme)

## 14. Shared Spark Grammar (01-18 Task 3 — matches pbiKpiSparklineCard exactly)
- [ ] Sparkline Type's declared default is now Area (soft fill under the line) — matches pbiKpiSparklineCard's Show Area Fill flip; an old saved report with an explicit Line or Bar selection keeps that value (D-06/D-16)
- [ ] Min/max whisper ticks (short muted vertical dashes) render at the series' two extreme points on Line/Area types; skipped when the series is flat (min===max) and skipped entirely under high contrast
- [ ] Bar type sparklines do not render whisker ticks (no line to annotate, matches KPI Sparkline Card's own scope)
- [ ] Endpoint dot band-tints via the shared v3 band engine by default (Band-Tint Endpoint Dot ON) — colour reflects the row's latest sparkline point vs. the mean of its own prior points
- [ ] Band-Tint Endpoint Dot OFF restores the flat, per-row Dot Color exactly as it rendered before this plan
- [ ] High contrast: the dot always renders the flat HC foreground colour regardless of the Band-Tint Endpoint Dot toggle

## 15. Band-Tinted Value Column (01-18 Task 3)
- [ ] Band-Tint Value Column ON (default): the FIRST measure column's text colour reflects the row's own trend band (success/warning/danger vs. its own baseline), the SAME token driving the endpoint dot
- [ ] Band-Tint Value Column OFF: the first measure column falls back to the flat/fx-resolved Measure Text Color exactly as before this plan
- [ ] A per-row Measure Text Color fx RULE always wins over the band tint regardless of the toggle state
- [ ] Badge-format cells are unaffected (badge chrome keeps its own colour scheme, unchanged from Plan 14)
- [ ] Secondary measure columns (index > 0) are unaffected by the band tint — only the first/value column changes
- [ ] High contrast: all measure cells render the flat HC foreground colour, band tint never applies

## 16. Row Hover Lift + Corner-Bracket Signature (01-18 Task 3)
- [ ] Hovering a row lifts its background one elevation step (a faint, theme-aware muted-surface-token tint) rather than the old static rgba(19,0,100,0.06)
- [ ] The hover lift transition stays within the shared 120-200ms glow-transition band (existing 0.15s CSS transition)
- [ ] Mouse-leave restores the row's exact resting background (row/alternate colour + Row Background Transparency), matching pre-hover state
- [ ] High contrast: no hover lift is applied (rows keep their flat HC background)
- [ ] A cyan corner-bracket card signature (mirrored top-left/bottom-right) appears on the visual and survives every re-render (attached to the persistent host element, not the per-update-cleared table container)
- [ ] Corner brackets mute to the neutral grey on the empty/no-fields state
- [ ] tnum (tabular-nums) is already applied to measure cells (pre-existing, unaffected by this plan)

## 17. Cycle plot (#1139): Weekday panels, Table rows, Share-of-month bars

Automated: `node tests/build.cjs && python3 tests/cycle_tests.py` runs the 59 named cases below against the
real bundle and the real `src/cycle.ts`; expected numbers come from `tests/cycle_reference.py` (exact
fractions) or hard-coded literals. `bash tests/cycle_mutations.sh` shows the cases failing under deliberate
one-line defects. The legacy Table control is `bash tests/control.sh` (see tests/README.md).

- [ ] B01 old report without cycleSettings renders Table identical to the legacy baseline
- [ ] B02 mode table / bogus keep the Table; Cycle -> Table switch leaves no Cycle node or listener
- [ ] B03 capabilities/card parity: +2 objects (contentPadding, cycleSettings); Table mode shows only the Mode slice, Cycle mode five; reset covers them
- [ ] B04 Category + Bucket + Sparkline Value, no Measure/Text Column: Cycle draws all styles; Table keeps its guard
- [ ] B05 missing / multiple singular roles and field removal give the stated diagnostics
- [ ] B06 typed keys: 1 vs "1" vs null vs "" stay apart; equal dates are one bucket
- [ ] B07 date buckets chronological, text buckets as delivered; panel order model/asc/desc in UTF-16 order, blank last
- [ ] B08 headline Mon x Jan/Jan/Feb 0.1/0.3/0.9: Sum [0.4,0.9] mean 0.65; Mean [0.2,0.9] mean 0.55 (literals)
- [ ] B09 1180.2.4 battery: blank/text/numeric-text/NaN/Inf excluded, never zero; overflow is a diagnostic
- [ ] B10 missing buckets and a panel with no readings stay gaps / no mean; leading and trailing zeros count
- [ ] B11 one shared y-domain: the same value sits at the same height in every A panel and B row; edge domains finite
- [ ] B12 tooltips: model formats, panel mean, duplicate provenance (Sum / Mean of n readings), percent format
- [ ] B13 panel selects every member row id; a point selects its composite (row x month) id, the right month
- [ ] B14 reordered and duplicate raw rows keep their own source ids, with a Text Column grouping; nothing fabricated
- [ ] B15 Ctrl/Meta multi, arrows/Home/End/Enter/Escape, focus ring, context menu on panel/point, background clears
- [ ] B16 high contrast uses host colours only; fx and constant sparkline colours reach their panels
- [ ] B17 narrow / short / long labels / large font: no overlap, no horizontal overflow, aligned panel heights
- [ ] B18 caps: 30,000 rows ok (unverified) / 30,001 refused; 52 / 53 panels; 20,000 / 20,001 points; partial
- [ ] B19 empty / restored data, repeated mode switches and destroy: one root, no stale nodes, balanced events
- [ ] B20 cert snapshot: capabilities top level unchanged, highlights false, privileges empty; preflight clean
- [ ] L21 old and new plan ids, Active and Warning, all draw Cycle
- [ ] L22 definitive no-plan blocks Cycle; missing / rejected / unavailable / unsupported fail open
- [ ] L23 suite key: an invalid key never unblocks or blocks; removing it changes nothing (valid-signature path not run)
- [ ] L24 pending licence check across style/mode switches and destroy: last settings win, nothing after destroy
- [ ] S25 style / order / aggregation defaults, invalid saved values fall back without rewriting, round trip
- [ ] S26 A: latest figures, panel means, axis extent labels and point count against the reference
- [ ] S27 B: Average, latest and latest minus Average per row, blank final bucket leaves both blank
- [ ] S28 B: panel order asc/desc and resize keep rows and identities; panel vs point identity
- [ ] S29 C: per-period shares sum to 1 with duplicate Sum and equal the reference; bars and tooltips agree
- [ ] S30 C: missing cells, zero totals, negative values, Mean setting and overflow totals
- [ ] S31 C: filtered subset uses the visible period total; scroll/size never changes it; capped and partial refuse
- [ ] S32 every renderer: HC, keyboard select, tooltip, one terminal rendering event
- [ ] S33 A/B parity of members, means and ids across order changes; C mean of shares, not share of means
- [ ] S34 style-capability coverage: enum = renderers = test plan; every Cycle string shipped (sample/guide are G6/G7)

Fix round 1 (Codex review 2026-11-15): numerics and model (RA), layout (RB), interaction and accessibility
(RC), the oracle itself (RD). D1 is `tests/cycle_mutations.sh` refusing harness errors (a missing browser,
a failed build, a case that errors instead of failing): it exits non-zero rather than report a mutation as seen.

- [ ] RA1 aggregation: [MAX,-MAX,0] mean 0; same-bucket Mean [MAX,-MAX] is 0 not overflow; Sum [1e16,1,-1e16] is 1; B never prints infinity
- [ ] RA2 scaleTo / domain at the float edges: (0,[-1e308,1e308]) -> 50, 5e307 -> 25; constant MAX and subnormal draw mid-panel
- [ ] RA3 C raw-input contract: a negative reading inside a Sum and an infinite reading both refuse C; A/B unchanged
- [ ] RA4 non-additive measure: a percentage format refuses C with its own message; A and B draw
- [ ] RA5 C denominator overflow: its own message when no period totals; mixed periods draw and name the overflowing one
- [ ] RA6 C with gaps: figure from the latest complete period, labelled; that bar highlighted; dashed stubs; capped period list
- [ ] RA7 point limit: above the interactive-node cap the lines keep every point, point nodes are not built, a notice says so
- [ ] RA8 transient no-DataView update after a Cycle render: Cycle empty state; first load and Table keep the main empty state
- [ ] RA9 Cycle title size is clamped to 8..40 px
- [ ] RB1 B at 240x280, font 12, 1,234,567,890 / 2,000,000,000: stacked rows, label / stats / spark apart, nothing clipped
- [ ] RB2 B spark uses the row height (side by side and stacked)
- [ ] RB3 key line and notice wrap to two lines, never an ellipsis; the date span drops first; B8 scale wording survives
- [ ] RB4 many narrow panels (A and C): the plot area, not the panel, holds the minimum
- [ ] RB5 long panel labels wrap to two lines; chrome makes room; full label in title and the group label
- [ ] RB6 last-measure notice only in edit mode, with the stated wording
- [ ] RB7 polish: balanced grid; round axis and C top; U+2212; "+5.0 pts"; C negative recovery; rows n of N; uppercase header
- [ ] RC1 focus on a point shows its tooltip, blur hides it; Escape is consumed only when it dismisses a tooltip or a selection
- [ ] RC2 labelled non-interactive panel group, separate panel control and point controls, no button in a button; menu identity
- [ ] RD2 oracle self-test: cardinality, finiteness, tiny-value, share-origin, domain-order and numeric-order injections are all caught; [2,10] sorts numerically
- [ ] RD3 archive-only checks resolve the base commit by sha, never by the branch name

Fix round 2 (Codex re-review of 011a864, 2026-11-15): R1 exact sums across exponent ranges (RA10), R5 C bars batched
above the node cap (RA11), R6 panel-range cue (RB8), R3 hover tooltip and Escape (RC3), R4 share-origin and
domain-order injections (inside RD2). R2 is `tests/mutation_parser_probe.sh`: a mutation run whose output carries an
`ERROR:` line exits 3.

- [ ] RA10 exact sums across exponent ranges: [1e308, 1e-100, -1e308] Sum 1e-100, duplicate-bucket Mean and panel mean 1e-100/3
- [ ] RA11 C above the node cap: bars batch into a few paths per panel, every bar kept, geometry and styling equal to the rect form; bars start at zero
- [ ] RB8 A and C: when the panels do not fit they page (no scroll); "Panels n–m of N" names the panels shown, all fully in view; none when all fit (Desktop fix round 1 replaced the scroll cue)
- [ ] RC3 mixed keyboard and pointer: Escape dismisses a hover tooltip first, then the selection, then reaches the host (A, B, C)

Fix round 3 (Codex re-check of 3e16894, 2026-11-15): P2 C paint order. Dense bars are wider than their slot, so
whatever paints after the figure bar covers it: the batched paths above the node cap, and the suppressed stubs that
follow the figure below it. The figure bar now paints after every other bar and stub (mutation figure-under-batch).

- [ ] RA12 C dense, above and below the node cap, light/dark/hc: the figure bar paints over every other bar and stub

Desktop fix round 1 (owner's Power BI Desktop test of c9bccbe, 2026-11-19; 90 daily rows 1 Jan - 31 Mar 2025, Date
delivered as ISO strings of local midnight). Owner rule: the Cycle plot never shows a scrollbar; it sheds the key line
and notices (kept in tooltips and the accessible description), then pages at the readable panel minimum, then shrinks
to the compact minimum on cards too small for one readable row. RB7 and RB8 changed contract with this rule.
`tests/scrollbar_gate.py` is the permanent real-scrollbar gate (Chrome without --hide-scrollbars).

- [ ] RE1 dates Desktop-shaped (ISO string / Date / epoch) in three time zones print in the column format on their local day: legend, B header, aria, tooltip
- [ ] RE2 Share-of-month bars on daily dates under Weekday: periods are local calendar months, shares are the reference, in three zones and both row orders
- [ ] RE3 lines, not dots, and Mon..Sun "Model order" for both Desktop row orders; Latest is each panel's own last reading; order recovered from monthly data
- [ ] RE4 no scrollable box at the Desktop sizes (560x233, 400x300, 300x200, 200x150, 90x60): key and notices shed into tooltip and description, then panels page; title one line
- [ ] RE5 B header: the Row Category display name as spelled ("MonthOfYear"), not upper-cased, never cut at 400x300 / 700x400
- [ ] RE6 a point tooltip is anchored on the point (not the pointer), inside the card, top row included; panel tooltips stay at the pointer, clamped to the card

Manual, Power BI Desktop (G7, not automated here): real selection propagation and cross-filtering with
two grouping fields plus a Text Column, model Sort by Column, date hierarchy vs raw dates, slicers/RLS
changing C's denominator, bookmarks and style persistence, Format pane reset, export to PDF/PowerPoint,
upgrade of an unchanged shipped .pbix, and a signed suite key granting access.
