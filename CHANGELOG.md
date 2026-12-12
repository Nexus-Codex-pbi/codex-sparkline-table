# Codex Sparkline Table: release notes

## 1.0.0.28 (local pre-fix, not submitted)
- 1180.2.4 Many Rows: readings are grouped sparsely (no per-bucket arrays per row), at most 1,000 rows in display order are drawn (fewer when rows x buckets would pass 1,000,000), and a notice states "Showing the first N of M rows." 30,000 rows: first frame 0.8-1.8 s (1.0.0.27: 34.6 s with 12 buckets, >240 s with every row its own bucket).

## Unreleased

- Table: on narrow cards the Trend column no longer narrows below its header word plus the ellipsis, so its header reads "Trend" or "Trend…" (it could read "T…" at 400x250 and 320x200); the table scrolls sideways a little sooner, and every column stays reachable.
- In Codex Theme Dark, Light and Neon, a title, header, row label or value colour you set that would be dark on a dark card or light on a light card now switches to the mode's readable ink (it was drawn as set and could not be read); a colour that still reads is kept as set, and sparkline, band and conditional-formatting colours are unchanged.
- When the table has more rows than fit, the last row in view is now partly shown as the cue to scroll (it stopped at a whole row and left a blank strip).
- Table: the Δ change pill is no longer cut off on mid-sized cards (certified 1.0.0.24 cut it at card widths from about 552 to 800 px); each column is now at least as wide as its content, and the width left over is shared among the other columns in proportion. On narrow cards the Trend (sparkline) column gives way first, down to 48 px, so the text columns and the Δ pill stay in view; the table scrolls sideways only below that.
- A card too small to show one whole row (Table) or one readable panel or row (Cycle plot) shows only its corner brackets; it now says "Enlarge the visual to see data" on hover and to screen readers, and shows that message as centred, muted text at the card's font size whenever one line of it fits.
- The Δ change pill and its tooltip line follow the report's language: a comma-decimal report reads "▲ +12,3%" (it printed "▲ +12.3%" whatever the report locale), including very large changes in exponent form ("▲ +1,0E+22%").
- A number used as a Row Category, Text field or Sparkline Category with no format string now prints as Power BI prints it (General, in the report's language): 1234.56789 reads "1234.568" ("1234,568" in a comma-decimal report) in the cell, the row tooltip, the Trend header and screen-reader text, where it printed every raw digit.
- A measure total too large to print follows the report's language: a comma-decimal report reads "> 1,8E+308" (it printed "> 1.8E+308" whatever the report locale), in the cell and the row tooltip.
- A change too large to print reads with the comparison first: "▲ >+1.8E+310%" and "▼ <−1.8E+310%" (it read "▲ +>1.8E+310%"), in the Δ pill and its tooltip line.
- A change that rounds to zero at one decimal now reads "0.0%" with no arrow or sign, in the same plain pill as no change at all (it read "▲ +0.0%" or "▼ −0.0%" in a coloured pill).
