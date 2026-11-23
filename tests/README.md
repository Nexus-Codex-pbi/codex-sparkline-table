# Test harness (Cycle plot, #1139)

Dev-only. Nothing here ships: `tsconfig.json` compiles only `src/visual.ts` and `pbiviz package` never reads `tests/`.

## The control (legacy Table must not move)

- `tests/baselines/` holds the DOM (`dom/*.txt`) and screenshots (`png/*.png`) of every legacy fixture, rendered from
  unchanged `main` (commit in `baselines/manifest.json`). 24 fixtures x (light/dark x narrow/wide + high contrast wide)
  = 120 cases. Two independent renders of main were byte-identical (DOM and PNG 120/120), so PNGs are control.
- `bash tests/control.sh` rebuilds the current source and re-renders every case with the `cycleSettings` object
  absent, `mode: "table"`, `mode: "bogus"` and `hidden` (Table with every Cycle-only setting saved non-default).
  Every variant must be N/N identical, and `tests/pane_check.py` must find the Table-mode formatting model identical to
  main's with only the new Cycle card removed.
- The baselines are never re-blessed. If the control moves, the change is wrong. Since Desktop fix round 2 the
  head renders are compared through the legacy view (`registered_deltas.json`): every difference must be undone by a
  registered transform that fired inside its scope.

## Can it fail?

`bash tests/mutation_check.sh` proves the control is not blind: a formatting-object positive control
(`tableSettings.rowHeight` 33) plus one-line source mutations to legacy geometry, header text and the empty state must
each change a non-zero number of cases, and a renamed pane slice must make the pane check fail. Source is restored with
`git checkout` and the tree must be clean afterwards.

## Pieces

| File | Role |
|------|------|
| `build.cjs`, `source-loader.cjs`, `style-loader.cjs` | esbuild bundle of `src/visual.ts` + LESS into `$ST_OUT/bundle` (default `/tmp/st-cycle-harness`) |
| `host.js` | fake Power BI host: dataView builder, selection manager, tooltip/context-menu/event receipts |
| `make_fixtures.py` -> `fixtures.json` | the legacy fixtures (regenerate only with a reason; the baselines depend on them) |
| `render.py` | Playwright + Chrome render of a fixture matrix (UTC, en-US, reduced motion) |
| `normalize.js` | stable DOM serialisation |
| `make_manifest.py` | writes `baselines/manifest.json` |
| `schema_check.cjs` | `capabilities.json` vs main: roles and mappings unchanged, objects additive |
| `cycle_fixtures.py` | Cycle plot fixtures (kept apart from the legacy `fixtures.json`) |
| `cycle_render.py`, `overlap_check.py` | contact sheets per style x fixture x theme x viewport; text overlap / overflow / bad geometry check |
| `cycle_pure.cjs` | transpiles `src/cycle.ts` to `$ST_OUT/pure` and evaluates JSON calls from stdin |
| `cycle_reference.py` | independent reference: exact fractions, own typed keys, UTF-16 text order |
| `cycle_tests.py` | the 65 named Cycle cases (B01-B20, L21-L24, S25-S34, fix round 1 RA1-RA9, RB1-RB7, RC1-RC2, RD2-RD3, fix round 2 RA10-RA11, RB8, RC3, fix round 3 RA12, Desktop fix round 1 RE1-RE6; listed in `docs/test_plan.md`) |
| `scrollbar_gate.py` | the real-scrollbar gate: Chrome WITHOUT `--hide-scrollbars`; 24 sizes 120x80-1280x720 x quirks/standards x padding 0/16/32 x title on/off x every Cycle style (+ the 30-panel fixture), plus the Desktop round 2 Table sizes 90x60, 110x420, 552x233 x padding 0/32 x border 0/8; NAMES every scroller from `<html>` down; Table asserted by T0-T9 (Desktop fix round 2, owner rule 2026-11-19: the root and ancestors never scroll, only `.st-table-body` scrolls, inside the card padding and border, the title one line with an ellipsis, no row cut at rest, the header put on a vertical scroll and tracking a horizontal one); `--plant` proves it catches a scrolling Cycle box, an inline-svg strut, a Table strut, a Table horizontal bar and a root scroller |
| `registered_deltas.json` | the Table-mode changes from certified main the owner approved (Desktop fix round 2): DOM groups each name one inverse transform in `normalize.js` `stLegacyView`, pane groups a path and expected value, behaviour groups their gate |
| `legacy_compare.py` | compares a `render.py --legacy-view` run with a reference DOM set under the registered deltas: unexplained, unregistered (a transform outside its scope) and stale (a group that never fires) all fail; `--png` allows pixel differences only in the registered regions |
| `legacy_parity.py` | renders main 65abcf8 and the current source at the default tile (552x233) and full page (1280x720), light and dark, and runs `legacy_compare.py` |
| `desktop2_tests.py` | the 18 Desktop fix round 2 cases: S01-S05 a row selects its whole Row Category (click, Ctrl+click, Enter, context menu, tooltip, outline and dimming), K01-K05 Row Background / Text Color fx per row (plain, forced Dark, Neon, constant fallback), O01-O03 Sort Column Index (Δ, 0-2, out of range), M01-M04 setup and no-rows messages, H01 resize handles without a native tooltip |
| `desktop3_tests.py` | the Desktop fix round 3 cases. Chrome on Linux draws 15 px scrollbars, Power BI Desktop on Windows classic 17 px bars with arrow buttons: every page injects a 17 px `::-webkit-scrollbar` (the run prints both and exits 3 if the reserved bar is not 17 px; `--native` keeps 15 px). Z01-Z03 the small-card sweep, widths 60-200 x heights 40-140 in 10 px steps x title on/off x border 0/8 x padding 0/16 x 4/40 rows x light/dark = 5280 renders (no dead area, scrollbars never over half the rows box, a horizontal bar only with the header, one whole row and the label beside both bars, no-text only where nothing whole fits; `ST_SWEEP_LIMIT=N` runs the first N, `ST_SWEEP_WIDTHS=60,90` only those widths, both for mutation runs only); A01-A02 header and rows share one sideways offset (focus every handle and row at 300x200 and 552x233; wheel; programmatic header and body scroll; a planted listener block must misalign); C01-C06 ink on a row's own fx or explicit fill reaches 4.5:1 in Automatic, Light, Dark and Neon (default inks, pane colours with Keep report colours off and on, explicit Row / Alternate Row colours), an fx text colour is kept, other rows untouched; R01-R02 Keep report colours with low-contrast text and header colours in Dark and Light, and no change with default colours |
| `shared2_tests.py` | shared-code round 2 (owner 2026-11-20, registered B5-B8, P5), every render compared with the pre-round head d725a56 built from `git archive`: S01-S03 Automatic on a dark page with a painted Background and no colour saved paints the #0d0d24 card and renders exactly as d725a56 renders that card saved (Table incl. title and Row Background fx rows, every Cycle style, setup and no-rows messages; text 4.5:1, sparkline marks 3:1 on the card's own rows); S04 a saved #ffffff or rule-resolved colour, S05 light page / forced modes / transparency 100 / Show Background off / high contrast render as d725a56; S06 the corner accent arm on a size ladder down to 90x60 (and 30x14) with border 0/8; S07 scaling commas and quoted literals against Microsoft's formatter (`--oracle DIR` re-measures the recorded literals), unscaled formats byte-identical, two shared divergences pinned OPEN; S08 scaling commas in a Table render |
| `shared2_format.cjs` | evaluates `formatModelNumber` from `src/shared/numberFormat.ts` at the tree or a git revision for S07 |
| `cycle_mutations.sh` | 33 one-line defects (32 in source/style, 1 a stale case title; a mutant that fails `tsc` is a HARNESS ERROR); each must make its guarding cases fail with a real assertion (`:: FAIL:`, not `ERROR:`); a missing browser, failed build, unfinished case run, any `ERROR:` line or failing clean pre-run is a HARNESS ERROR (exit 3); tree restored and checked |
| `padding_tests.py` | the 17 Content padding cases P01-P17 (T1 identity, T2 edges, T3 overflow, T4 right-click, T5 starvation incl. the automatic-value floor P11/P15, T6 clamping, T7 composition, pane, P16 empty/setup states, P17 PA1 strokes vs content) |
| `padding_mutations.sh` | 12 one-line Content padding defects, same harness-error rules as `cycle_mutations.sh` |
| `cue_tests.py` | the scroll cue case U01 (owner rule 2026-11-24, registered U1): with rows overflowing, the last row in view is partly cut and the body reaches the card's inner bottom (gap under 2 px); a focused cut row and End scroll whole into view; the header stays; a row click selects. `CUE 1/1 passed` |
| `fxbg_tests.py` | the 9 forced-theme colour cases: K01-K05 author colours as set (R3e), G01-G04 Show Background off (fill, chrome, bare-page ink, measured contrast on a light and a dark page) |
| `fxbg_mutations.sh` | 16 one-line defects in author colours as set / Show Background, same harness-error rules |
| `lv_unit.py` | `legacy_view.explain()` unit (fix round 3, R3g): a value-text change on a group-matched key is unexplained; a registered line is explained. No build, no browser. `python3 tests/lv_unit.py` prints `LVUNIT PASS` |
| `mutation_parser_probe.sh` | runs a copy of `cycle_mutations.sh` against synthetic runner output in a throwaway repo: an `ERROR:` line must give exit 3, clean failures exit 0 |

## Cycle plot cases

```
node tests/build.cjs && python3 tests/cycle_tests.py      # CYCLE CASES: 65/65 passed
python3 tests/scrollbar_gate.py --plant                   # GATE PASS / FAIL with per-rule Table counts
bash tests/cycle_mutations.sh                             # MUTATIONS: 33 run, 0 not seen by their cases, 0 harness errors
```

Expected values come from `cycle_reference.py` or hard-coded literals, never from the production module.

## Content padding cases (2026-11-16)

Object `contentPadding` (top/right/bottom/left, 0..64 px). An unset side is AUTO, the spacing the mode always had:
Table 0 top/bottom and `columnResize.insetLeft/insetRight ?? tableSettings.sidePadding ?? 16` left/right; Cycle
8 / 12 / 6 / 12; empty/setup states today's distance from inside the border to the message (20 / 36 / 20 / 36).
A saved side replaces its automatic value (never adds) and is measured from the inside of the border and the corner
signature's strokes (PA1: a saved 0 touches the stroke, never sits under it). Starvation: saved sides shrink in
proportion but each stops at that side's automatic value (or its saved value if smaller), so starved content always
gets at least the room the untouched card gives it (minimum: Table its column floor across, header + one row down;
Cycle the per-panel plot minimum; empty state 64 x 20). Odd values: finite numbers round and clamp to 0..64,
anything else is AUTO. Rule and wiring: `src/contentPadding.ts`.

```
node tests/build.cjs && python3 tests/padding_tests.py    # PADDING CASES: 17/17 passed
bash tests/padding_mutations.sh                           # MUTATIONS: 12 run, 0 not seen by their cases, 0 harness errors
```

`padding_tests.py` builds the pre-change head (`PRE_SHA`, by sha) from `git archive` into `$ST_OUT/pre-pad` for the
T1 identity cases. `control.sh` / `pane_check.py` / `schema_check.cjs` exclude the Content padding card / object
the same way they exclude the Cycle card / object (`PANE_KEEP_PADDING=1` keeps it, as a sensitivity proof).

## Forced-theme colours (2026-11-16)

A colour the report sets (static or a conditional-formatting rule) is painted verbatim through the ink and chrome
guards in every mode; untouched defaults keep the mode ink, high contrast wins. (`codexTheme.keepReportColours`, added
on 2026-11-16 to opt into this, was removed in fix round 3, R3e: it never shipped, and a report that saved it renders
exactly as one without it.) `background.show` off, in every mode: no Codex surface or Background fill; ink and chrome resolve as
Automatic does against the host palette, lifted to 1.3:1 for chrome where needed; the forced mode keeps its accent
(Neon flare and glow); border, brackets and the context menu stay. On or absent: unchanged.

```
node tests/build.cjs && python3 tests/fxbg_tests.py       # FXBG CASES: 9/9 passed
bash tests/fxbg_mutations.sh                              # MUTATIONS: 16 run, 0 not seen by their cases, 0 harness errors
```

## Fix round 1 (independent review 1, 2026-11-20)

`tests/fix_r1_tests.py` holds the cases for this round (F1 exact totals and changes, F2 any CSS colour, F3 author
colours as set / Alternate Row and Dot rules / saved-equal-default, F4 default inks and marks on their real
surface). `tests/legacy_compare.py` gained group kind `dom-lines` (a listed legacy case may differ only in the
named line classes, for a change that is a different calculation rather than a different structure).

```
node tests/build.cjs && python3 tests/fix_r1_tests.py   # FIXR1 n/n passed (--only F1a,F4b ... for a subset)
```

### Orchestrator rulings (fix round 1; the owner reviews them with the visual)

- **R1 Growth priority.** Table, highest first: (1) at least one whole row; (2) the header and every column being
  reachable (drawn, or reachable by the horizontal scrollbar); (3) the number of whole rows in view; (4) other
  furniture. Cycle, highest first: (1) panels (or rows) in view; (2) points and their value text; (3) labels,
  headers and figures; (4) pager and other furniture. A fall at a lower priority is permitted ONLY at a step where
  a strictly higher priority rises at that same step: class `yields-to-higher-priority`, counted, breakpoints
  listed with what rose and what fell. Any other fall is a failure.
- **R2 Saved equal to default counts as set.** A saved colour equal to its pane default counts as set, decided by
  presence in the data view objects (as on KPI Driver Tree). The evidence that the author set a colour is kept
  apart from its resolved RGB.
- **R3 Default inks and marks on their real surface.** Default inks and default marks are resolved against the
  surface actually behind them (row fill or stripe, composited over card and page at the card's transparency):
  text 4.5:1; marks, dots, lines and focus strokes 3:1. Author-set inks and marks are drawn as given (fix round 3,
  R3e: in every mode outside high contrast).
- **R4 One divisor.** An explicit Display units setting and a format with scaling commas apply ONE divisor: the
  explicit unit wins and the format's scaling commas are not applied a second time. With Display units on Auto or
  None the format's own scaling applies as before.

## Fix round 3 (2026-11-22)

### Orchestrator rulings (fix round 3; they go to the owner for review with the visual)

- **R3a Readable candidates only.** RB4 (a plot at least max(40, 3.4 x font) high and 40 wide) is a constraint, and
  R1 ranks only readable candidates: Weekday panels, Share-of-month bars and Table rows are each laid out by ONE
  argmax over the admissible candidates, chosen from the room alone (an update equals a fresh mount). The key is
  admissible only with every panel or row in view, so it turns off at most once along a ladder. A card with no room
  for one readable panel or row draws none and no pager (cycle_tests RE4). `tests/growth_check.py` counts a panel
  only when its plot is readable, counts a `.st-cycle-point` hit target by its centre (fix round 1's F4 rule:
  transparent hit targets are not marks), and prints the class steps by kind (`CLASS-KIND`).
- **R3b Table rows scroll only when a row is not whole.** The body's scroll test is the whole-row count. The table's
  box ends half a collapsed grid line below its last row; that overhang alone never scrolls (the body gets
  `overflow-y: hidden` when the chosen layout has every row whole), so a vertical bar no longer narrows the
  columns into a horizontal bar that leaves no whole row (n 1, height 71 -> 72 at 186 px). The horizontal
  scrollbar stays when the columns are wider than the card.
- **R3c The pager is admitted by room alone.** It turns on-to-off at most once per ladder (the growth gate's blink
  bar). The two ladders over the bar at fe2f846, Share of month pad 0 / pad 8, font 12, 8 stations, width @120 px,
  turned the pager off three times (at 328, 375, 422 and 336, 383, 430 px); after R3a's one argmax they turn it off
  once (at 422 and 430 px). R3c needed no code of its own.
- **R3d The layout budgets the bar it draws.** A lone label column that cannot show three characters and the
  ellipsis beside a real vertical scrollbar is not an admissible layout; the bar is never hidden
  (`scrollbar-width: none`) to make room for it. `scrollbar_gate.py` names it as T10 and plants it
  (`PLANT hidden bar`). Under `--sb17`: HIDDEN-BAR 12 of 624 at R3c, 0 of 624 after.
- **R3e Author colours as set in every mode.** `codexTheme.keepReportColours` is removed from capabilities.json, the
  settings and every reader; an explicit colour is drawn verbatim in Light, Dark, Neon and Automatic, and only high
  contrast replaces it. The Codex Theme card lists exactly the certified six (mode, surfaceTransparency, neon,
  neonColor, neonScope, glowStrength; fxbg K04 prints them per mode). capabilities.json stays additive against
  main (schema_check). A report saved with keepReportColours (true or false) loads with no page error and renders as
  one without it (fxbg K01, K02, K05; desktop3 R01, R02). Registered: behaviour
  `R3e-author-colours-as-set-in-every-mode` and its DOM lines `R3e-explicit-row-fill-as-set-in-forced-light` (fxbg
  K03, explicit-settings sample in forced Light).
- **R3f Selection as in Power BI's own visuals.** Printed first (desktop2 on d0d0ced): click, Ctrl+click, clear on
  empty space and padding, kept through resize, data update and a fresh mount, context menu on empty space all held;
  Shift+click and the fading of the other Share bars inside the selected bar's panel were missing (S06, S10) and
  are added (registered `R3f-shift-click-adds-to-the-selection`). `tests/host.js` presets a selection
  (`config.selectedKeys`), adds on a multi select, and runs the registered callback (`inst.onSelect`). The harness
  keys a row's identity by its index, so S08's data update keeps the row order.
- **R3a follow-up (shared2).** shared2 compares Cycle renders with the pre-round head d725a56 and failed S02, S04,
  S05, S06 from 3d123c2 (passing at fe2f846): at 552x233 the Rows view now draws its key with 21 px rows (the
  pre-round head shed the key with 24 px rows) and the Weekday panels at 300x200 (border 8) re-lay. Registered as
  dom-lines `R3a-cycle-layout-by-room-alone`: on those keys only geometry, shown/hidden, the shed key's class and
  aria-description, added axis labels and the pager count may differ; every colour still compares (F4's Cycle masks
  carried along, because one group must explain a whole case). Plants: geometry only explained; a row fill colour,
  a label text, or the same change on a key outside the group unexplained.
- **R3d follow-up (desktop3 Z01/Z03, fix_r1 F6).** The R3d layout no longer draws a lone label over a hidden bar, so
  where the label cannot read beside the drawn bar no grid is drawn. Z01/Z03 asked whether a label "would have
  fitted" without the bar: `fitPossible` now budgets the bar (thickness measured on the page) when the rows cannot
  all fit one under another. In the 5280-render sweep this moves 500 renders from "label over a hidden bar" (fe2f846)
  to "no whole text, nothing whole fits" (568 -> 1068): an owner-visible consequence of R3d, listed for review. F6
  (90x60, font 24) is restated: at 90x60 a body with a drawn bar and every row reachable, or no grid; at 110x60, the
  first width where the label reads beside the 17 px bar at both paddings, every row reachable as before. F6 fails
  at fe2f846 (hidden bar at 90x60, both paddings) and passes at the head. F6 also holds text whole or absent: a drawn
  body's first label shows three characters and the ellipsis beside the bar (mutant M32, the lone label admitted
  without budgeting the bar, draws a real bar over a cut label: HIDDEN-BAR cannot see it, F6 catches it).
- **R3g lv_unit.py and M22.** `tests/lv_unit.py` (no build, no browser) is committed as mutant M25's catcher:
  `legacy_view.explain()` must call a value-text change unexplained on a key a registered dom-lines group matches
  (F7-body-height-not-floored on `shared2:table light page T0`), and must explain the body-height line F7 registers
  (positive control). Mutant M22 (Table tier chosen by columns kept: rank[2] = kept * 1000 + wholeRows) is
  equivalent after R3a/R3b: over the full growth station set (stations 1, 8, 16, 60; 216 Table ladders) the Table
  layout signature (growth p, title, header, header and first-row cells shown, bars, grid) was identical at all
  95472 steps on 93caef2 and on the M22 build (54 distinct signatures, 0 errors). Reason: overflow is now "fewer
  whole rows than rows", so two chromes with equal whole rows have the same bars and the same widest kept set.
  M22 is removed from the mutant catalogue with that reason.

Paths come from `__dirname` / `__file__`; nothing here hard-codes a machine path.

## Sweep 2 (2026-11-23): stale legacy baselines registered by property, not re-recorded

`tests/legacy_compare.py` gained group kind `dom-props`: each `subs` regex masks ONE property value on both the
baseline and the run line before they are compared, so any other change in that line or elsewhere still shows.
Two groups: `T1b-table-min-width-follows-the-trend-minimum` (33527c8, owner-ruled "the Trend column gives way first":
the `<table>` min-width value only) and `ENV-chrome-color-mix-serialisation` (the current Chrome writes
`color-mix(in srgb, C 55%, transparent 45%)` where the recording Chrome wrote `transparent)`: the trailing percentage
only). A dom-lines case is now checked against the union of every dom-lines group that lists it (the narrow extreme
fixture is touched by both F1 and T1). Evidence: the 42 cases unexplained at 424a987 are exactly the 42 color-mix
cases, and the baseline commit e60b863 rendered in today's Chrome shows the same 42 DOM differences with PNG
identical 120/120, so no commit caused them. Planted changes beside each masked value (table `width: 99%`, a glow
`7px` in a color-mix line) each leave 1 case unexplained. The PNG differences on the wide cases predate 424a987 and
are not registered (sweep 2 report).

## desk5 (2026-11-24): coordinator rulings and follow-ups

- **Forced-mode text ink (SW-forced-text-ink, owner rule 2026-11-23).** `adaptiveInk` no longer returns a set ink
  verbatim under a forced mode (R3e): title, header, row label and value inks go through the shared `forcedInk`, kept
  where they read 4.5:1 on the surface they are painted on, flipped to that surface's mode ink otherwise. Sparkline,
  band and fx data colours do not come through it. Case `fxbg_tests.py` K06 (#101018 under Dark and #f4f4f4 under
  Light flip at every site; #ff8c00 under Dark stays; a sparkline #101018 stays); mutant `text-ink-verbatim`.
  fxbg K01 ("every set colour painted as set") is moved by this on purpose: listed for a ruling, not re-fixed.
- **Bookmark restore (desktop2_tests.py S11).** Checked, no fix needed: `applySelection` already matches a held id
  with `equals()` (`own.equals(id) || id.includes?.(own)`), and the getKey dedupe (~src 2996) runs on the visual's
  own row ids, never on restored ones. `host.js` identities carry `canon` (equals compares it) and
  `inst.onRestore(keys)` plays the Desktop form (same identity, another `getKey()` text) through the registered
  callback. S11 passes at 344cc1b and at head (Table row and Cycle point, after the callback and after an update).
- **Coordinator ruling: F7 and scrollbar_gate T8 retired as written, rewritten to the U1 cue.** The owner rule is a
  partly cut last row as the scroll cue (U1), so "whole rows at every resting position" (fix_r1_tests F7) and "no row
  cut at rest" (scrollbar_gate T8) now assert the cue instead of being deleted: at rest the last row in view is
  partly cut and the body reaches the card's inner bottom (no blank strip, < 2 px); F7 keeps its header-offset walk
  and End still shows the last row whole; a planted whole-row body is caught. T8 allows a cut under 1.5 px (it
  reads as whole; first T8 run caught 2 such renders, standards 300x200 many body 95 px and quirks 120x80 single).
- **padding P02/P03 and shared2 S01, S03-S06 (failing at 46f0eaa and 344cc1b): harness gaps, not product changes.**
  Bisect (shared2 S01): 424a987^ PASS, 424a987 FAIL on the `<col>` width line (T1, registered for the control by
  case name only); 33527c8^ / 33527c8: S03 PASS / FAIL on the `<table>` min-width (T1b, registered as dom-props in
  1a23088, honoured only by legacy_compare.py). Fixed in the harness: `legacy_view.explain` and padding's
  `dom_lines_explained` apply the dom-props masks; `explain` combines the dom-lines groups that cover a key; T1 carries
  the shared2 key; `U1-body-height-not-set` names U1's body line (the whole-row height is no longer written).


## desk7 (2026-11-24): coordinator rulings

- **fxbg K01 rewritten to the forcedInk rule** (as KPI Wall K01 was). Under forced Dark / Neon / Light a set title,
  header, row label or value ink (six colours plus #101018 and #f4f4f4, static or by rule) is painted as set exactly
  when it reads >= 4.5:1 on what it sits on (the page composited through every HTML ancestor's background), and
  flipped to a mode ink that reads >= 4.5:1 there otherwise; both outcomes must occur; a legacy saved
  keepReportColours false / true renders the same ink as absent.
- **fix_r1 F3a: forcedInk judged against the fx row fill.** #ffff00 on a white row fill by rule reads 1.07:1, so under
  forced Dark it flips to a mode ink that reads >= 4.5:1 on that fill (on the dark card it would read and be kept, so
  the flip proves the row fill is the judge); Automatic paints it as set.
- **fix_r1 F3c: a saved default counts as set, judged by forcedInk.** Forced Dark: a saved #333333 Text colour is judged
  on its row and flips; forced Light: it reads and is kept (forced Light's own row ink is #333333 as well, so
  only the saved Row / Alternate Row fills, painted as saved, tell saved from absent).
- **fxbg K03 compares through legacy_view.explain, as shared2 does:** the registered dom-lines groups
  `T1-column-holds-its-measured-minimum` and `U1-body-height-not-set` carry the `^fxbg:table/` key as well as the
  shared2 key, so K03's Table cases are explained by the same registered changes.

## desk9 (2026-11-24): coordinator ruling, the Trend header floor

- **Ruling: the sideways bar stays** (ruled 2026-11-20: every column reachable), **and the Trend column never shrinks
  below its header word plus the ellipsis**: the header reads "Trend" or "Trend…", never "T…". The floor is measured
  from the header's own rendered font (canvas measure of the header's first word plus "…", plus the cell padding and
  the 4 px every text column gets), not a hard-coded width; the sparkline cells keep their 48 px floor (33527c8), the
  column takes the larger. desktop3 H01 (owner shape, Table, 400x250 and 320x200, light/dark, title on/off) reads what
  the header shows off the page: at 1547004 it fails ("320x200 light title=1: header shows 'TR…', want 'TREND' whole");
  at the fix every render shows "TREND · …" (400x250) or "TREND …" (320x200). Mutant (ad hoc, a built copy with
  `if (spark) return SPARK_MIN_COLUMN_PX;` for the header too): H01 fails as at 1547004. On the forced-ink 'multi'
  scene the Trend column grows 48 -> 78 px and the body's sideways scroll width 413 -> 443 px at both sizes.
