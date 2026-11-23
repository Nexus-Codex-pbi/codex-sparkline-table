# Codex Sparkline Table — Cert Notes (licensing resubmission wave)

**Version:** 1.0.0.19 (visual.version) · production GUID unchanged (`codexSparklineTable…`) · API 5.11.0 / pbiviz 7.0.2 (pinned).

**Live version:** 1.0.0.17, certified 4 Aug 2026. Everything shipped before that date has been
reviewed — this wave carries the licensing change **and nothing else**.

## Licensing (the only change this wave carries)

The visual now calls the Power BI **licensing API** and raises Power BI's own licence
notification. It is deliberately a **prompt, never a block**:

- `licenseManager.getAvailableServicePlans()` is called once on construction.
- When no Active/Warning plan is present, `notifyLicenseRequired(LicenseNotificationType.General)`
  is raised. `General` is used, **not** `VisualIsBlocked` — Microsoft enforces `General` only in
  Edit scenarios, so a report viewer is never interrupted and the visual keeps rendering for
  everyone. Verified in the built bundle: the compiled call is `notifyLicenseRequired(0)` and the
  string `VisualIsBlocked` does not appear.
- The check **fails open** in every case where the platform cannot answer truthfully —
  `isLicenseInfoAvailable === false`, `isLicenseUnsupportedEnv === true` (Publish to Web, PaaS
  embed, national clouds, Report Server, PDF/PPT export), or the API being absent on an older
  host. A licence check must never blank a customer's report.
- **No network calls of any kind were added.** Verified in the built bundle: no `fetch`, no
  `XMLHttpRequest`, no `WebSocket`. Licence state comes solely from the host API.
- `capabilities.json` is **byte-identical** to the certified 1.0.0.17 — no new privileges,
  `"privileges": []`, `"supportsHighlight": false`.

`src/shared/suiteKey.ts` is present in the repo but imported by nothing, so webpack tree-shakes it
out: the bundle contains no `crypto.subtle`, no `NCX1`, no `ECDSA`.

Sample `.pbix` re-embedded to this exact build (1.0.0.19) and verified byte-level before upload.

## Already certified — do not re-litigate

- **1180.2.2 cross-filtering** (`accad30`, shipped 1.0.0.17): `"supportsHighlight": true` was
  declared but never honoured, which suppressed row filtering. Removed; the host now filters
  `values[]` per the documented default.
- eslint 9 → 10 for the `npm audit` gate (`cd78c0b`, shipped 1.0.0.16). devDependencies only.

## Pending fixes riding this wave

- Registered change `T1-column-holds-its-measured-minimum` (certified bug): a Table column is at least as wide as its measured content and the rest is shared in proportion, so the Δ pill is no longer clipped between about 552 and 800 px. The Trend column is the flexible one: its minimum is 48 px (was 120), so the text columns and Δ stay in view on narrow cards. Release note in CHANGELOG.md.
- Registered change `SW1-delta-pill-report-locale` (certified bug, class sweep 2026-11-23): the Δ pill (cell and tooltip) prints through the shared formatter in the report locale at one decimal, with the 0.0E+0 form from 1E+21; English output is unchanged. Release note in CHANGELOG.md.
- Registered change `SW2-unformatted-numeric-captions-as-general` (certified bug, class sweep 2026-11-23): a numeric Row Category, Text field or Sparkline Category value with no format string prints through the shared formatter's General rule in the report locale (was String()); identity keys and sort keys are unchanged. Release note in CHANGELOG.md.
- Registered change `SW3-out-of-range-total-report-locale` (certified bug, sweep 2 2026-11-23): a measure total beyond the double range prints "> 1.8E+308" / "< −1.8E+308" with its digits through the shared formatter in the report locale ("> 1,8E+308" in a comma-decimal report); English output is unchanged. Release note in CHANGELOG.md.
- Registered change `SW4-delta-past-range-comparator-first` (certified bug, sweep 2 2026-11-23): a Δ change past the double range reads comparator then sign, "▲ >+1.8E+310%" and "▼ <−1.8E+310%" (was "▲ +>1.8E+310%" and "▼ −>1.8E+310%"), in the pill and its tooltip line. Release note in CHANGELOG.md.
- Registered change `SW5-delta-printing-zero-is-neutral` (owner ruling 2026-11-23, sweep 2, as Now vs Then): a Δ change that prints as zero at one decimal ("0.0%") has no arrow and no sign and takes the neutral pill of an exact zero (no band fill or halo), whatever the raw ratio's sign (was "▲ +0.0%" / "▼ −0.0%" in a band-tinted pill). Pill and tooltip line; the row's value ink and sparkline keep their band. Release note in CHANGELOG.md.
