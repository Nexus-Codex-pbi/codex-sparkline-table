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

Paths come from `__dirname` / `__file__`; nothing here hard-codes a machine path.
