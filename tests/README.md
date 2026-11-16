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
- The baselines are never re-blessed. If the control moves, the change is wrong.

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
| `cycle_tests.py` | the 59 named Cycle cases (B01-B20, L21-L24, S25-S34, fix round 1 RA1-RA9, RB1-RB7, RC1-RC2, RD2-RD3, fix round 2 RA10-RA11, RB8, RC3, fix round 3 RA12; listed in `docs/test_plan.md`) |
| `cycle_mutations.sh` | 22 one-line defects (21 in source, 1 a stale case title); each must make its guarding cases fail with a real assertion (`:: FAIL:`, not `ERROR:`); a missing browser, failed build, unfinished case run, any `ERROR:` line or failing clean pre-run is a HARNESS ERROR (exit 3); tree restored and checked |
| `padding_tests.py` | the 14 Content padding cases P01-P14 (T1 identity, T2 edges, T3 overflow, T4 right-click, T5 starvation, T6 clamping, T7 composition, pane) |
| `padding_mutations.sh` | 8 one-line Content padding defects, same harness-error rules as `cycle_mutations.sh` |
| `mutation_parser_probe.sh` | runs a copy of `cycle_mutations.sh` against synthetic runner output in a throwaway repo: an `ERROR:` line must give exit 3, clean failures exit 0 |

## Cycle plot cases

```
node tests/build.cjs && python3 tests/cycle_tests.py      # CYCLE CASES: 59/59 passed
bash tests/cycle_mutations.sh                             # MUTATIONS: 22 run, 0 not seen by their cases, 0 harness errors
```

Expected values come from `cycle_reference.py` or hard-coded literals, never from the production module.

## Content padding cases (2026-11-16)

Object `contentPadding` (top/right/bottom/left, 0..64 px). An unset side is AUTO, the spacing the mode always had:
Table 0 top/bottom and `columnResize.insetLeft/insetRight ?? tableSettings.sidePadding ?? 16` left/right; Cycle
8 / 12 / 6 / 12. A saved side replaces its automatic value (never adds). Starvation: only saved sides yield, in
proportion and floored, when the content box would drop under the mode's minimum (Table: its column floor across,
header + one row down; Cycle: the per-panel plot minimum). Odd values: finite numbers round and clamp to 0..64,
anything else is AUTO. Rule and wiring: `src/contentPadding.ts`.

```
node tests/build.cjs && python3 tests/padding_tests.py    # PADDING CASES: 14/14 passed
bash tests/padding_mutations.sh                           # MUTATIONS: 8 run, 0 not seen by their cases, 0 harness errors
```

`padding_tests.py` builds the pre-change head (`PRE_SHA`, by sha) from `git archive` into `$ST_OUT/pre-pad` for the
T1 identity cases. `control.sh` / `pane_check.py` / `schema_check.cjs` exclude the Content padding card / object
the same way they exclude the Cycle card / object (`PANE_KEEP_PADDING=1` keeps it, as a sensitivity proof).

Paths come from `__dirname` / `__file__`; nothing here hard-codes a machine path.
