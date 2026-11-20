"use strict";

/**
 *  Power BI model format-string → fraction digits.
 *
 *  WHY THIS EXISTS. Six visuals each carried a copy of the same hand-rolled
 *  formatter, and every copy derived ONE decimal count and used it as BOTH
 *  minimumFractionDigits and maximumFractionDigits:
 *
 *      const dm = format.match(/\.([0#]+)/);
 *      const dec = dm ? dm[1].replace(/#/g, "").length : 0;
 *
 *  `#` is an OPTIONAL digit and `0` is a REQUIRED one, so stripping the `#`s
 *  yields the minimum and throws the maximum away. A model format of `0.##`
 *  therefore rendered 12.34 as `12` — the author's optional decimals were
 *  silently truncated (NEXUS cycle-02 F3). The currency branch had the same
 *  defect through `/\.([0]+)/`, which cannot see the `##` in `$#,##0.##`.
 *
 *  The correct reading of a .NET/Power BI custom numeric format's fraction
 *  section is two numbers, not one:
 *      min = count of `0` after the decimal point   (required digits)
 *      max = min + count of `#`                     (plus optional digits)
 *
 *  Deliberately NOT powerbi-visuals-utils-formattingutils: none of the six
 *  visuals depend on it today, and adding a runtime package to the bundle is
 *  a certification-surface change. This is a pure function over a string.
 */

/** Digits after the decimal point that a model format requires / permits. */
export function fractionDigitsFor(format: string | null | undefined): { min: number; max: number } {
    if (!format) return { min: 0, max: 0 };
    // First fraction section only — matches the legacy regex so multi-section
    // formats ("0.00%;-0.00%;0.00%") keep reading their positive section.
    const dm = format.match(/\.([0#]+)/);
    if (!dm) return { min: 0, max: 0 };
    const section = dm[1];
    const min = (section.match(/0/g) || []).length;
    const optional = (section.match(/#/g) || []).length;
    return { min, max: min + optional };
}

export function numericSections(format: string): string[] {
    const sections: string[] = [];
    let start = 0;
    let quote = "";
    for (let i = 0; i < format.length; i++) {
        const c = format[i];
        if (c === "\\") { i++; continue; }
        if (quote) {
            if (c === quote) quote = "";
        } else if (c === '"' || c === "'") {
            quote = c;
        } else if (c === ";") {
            sections.push(format.slice(start, i));
            start = i + 1;
        }
    }
    sections.push(format.slice(start));
    return sections;
}

/**
 *  Render a number the way the six visuals' duplicated `formatValue` did, with
 *  the min/max split above applied. Behaviour preserved verbatim otherwise:
 *
 *    - no format          → plain locale string
 *    - contains `%`       → value * 100, fixed to the `0.(0+)%` digit count
 *    - leading $ £ € ¥    → symbol prefix + grouped locale string
 *    - anything else      → grouped locale string
 *
 *  `locale` is passed straight to toLocaleString; undefined means the host
 *  default, which is what four of the six callers used. Callback Card pins
 *  "en-AU" and must keep doing so.
 *
 *  Callers keep their own null/non-finite guard — the five copies disagreed on
 *  it (`n == null || !isFinite(n)` vs `!isFinite(n)`) and that is not this
 *  function's business to unify.
 */
export function formatModelNumber(n: number, format: string | null | undefined, locale?: string): string {
    // No format string: no thousands separator, as Power BI prints it (owner
    // decision 2026-11-20, "no comma by default"). Decimals as before.
    if (!format) return n.toLocaleString(locale, { useGrouping: false });
    // Multi-section formats (`pos;neg[;zero]`): route a non-negative value to
    // its own section instead of feeding the whole string to the branches below
    // (astra pass three added only the accounting negative). Then unescape .NET
    // backslash literals — Desktop's own default currency format is
    // `\$#,0.00;(\$#,0.00);\$#,0.00` and the visuals printed "\$300K"
    // (Neil 2026-09-12). Sections split BEFORE the unescape so `\;` never splits.
    const sections = numericSections(format);
    if (sections.length > 1) {
        if (n < 0) {
            const negative = sections[1]?.trim();
            if (negative?.startsWith("(") && negative.endsWith(")")) {
                const body = formatModelNumber(Math.abs(n), negative.slice(1, -1), locale);
                // .NET: a negative that rounds to zero in its own section is
                // rendered with the positive section, never as "(0.00)".
                return /[1-9]/.test(body) ? `(${body})` : formatModelNumber(0, sections[0], locale);
            }
            // Any other explicit negative section prints the magnitude with
            // that section as written (shared-code round 3, 2026-11-20):
            // `0.0" gain";0.0" loss"` printed -3.5 as "-3.5", never "3.5 loss".
            if (negative && typeof n === "number" && isFinite(n)) {
                const own = formatNegativeSection(n, sections[1], locale);
                if (own !== null) return own;
            }
            // An empty negative section means the positive one, with a minus.
            if (!negative && typeof n === "number" && isFinite(n)) return formatModelNumber(n, sections[0], locale);
        } else if (n === 0 && sections.length >= 3 && sections[2].trim()) {
            return formatModelNumber(0, sections[2], locale);
        } else {
            return formatModelNumber(n, sections[0], locale);
        }
    }
    // Number scaling commas (shared-code round 2, 2026-11-20, owner: "match"):
    // `#,0,,.0"M"` prints 4567890 as "4.6M". The value is divided here and the
    // scaling commas dropped, so every branch below sees an ordinary pattern.
    if (typeof n === "number" && isFinite(n)) {
        const scaled = scaleCommas(format, sections.length > 1 ? sections[0] : format);
        if (scaled.power > 0) {
            const out = formatModelNumber(n / Math.pow(1000, scaled.power), scaled.format, locale);
            // A value that scales to zero carries no sign ("0", never "-0").
            return out.charAt(0) === "-" && !/[1-9]/.test(out) ? out.slice(1) : out;
        }
    }
    // Quoted ("kg", 'hrs') and backslash-escaped literals around the number
    // (shared-code round 1, 2026-11-19). The branches below read only the digit
    // pattern, so `0.0" kg"` printed 12.25 as "12.3" and `#,0.00 "hrs"` lost
    // its unit. A section whose literals the legacy path already renders (no
    // literal at all, or an escaped currency prefix such as Desktop's own
    // `\$#,0.00`) keeps that path byte for byte.
    // Exponent formats, literals inside the digit run, zero-padded integer
    // patterns and unquoted text around the number (shared-code round 3,
    // 2026-11-20). The branches below read only a decimal count, so `0.00E+00`
    // printed 0.00125 as "0.00", `00000` printed 42 as "42", `"part "00"-"00`
    // printed 1234 as "1,234", and `0.0 kg` and `+0.0;-0.0` lost " kg" and "+".
    if (typeof n === "number" && isFinite(n)) {
        const plan = placementPlan(format);
        if (plan && (planIsStrict(plan) || plan.rawText)) {
            return formatPlaced(n, plan, locale, planIsStrict(plan), true).text;
        }
    }
    if (typeof n === "number" && isFinite(n)) {
        const layout = literalLayout(format);
        if (layout) return formatWithLiterals(n, layout, locale);
    }
    return formatSection(n, format, locale);
}

/**
 *  Number scaling: each comma immediately left of the decimal point, or
 *  closing the section, divides the value by 1000. Measured against
 *  powerbi-visuals-utils-formattingutils 6.1.2, which scales in exactly those
 *  two positions: `0,` and `#,0,,.0"M"` scale; `#,0.0,,"M"` and `#,0,,"M"`
 *  (commas after the decimals, or followed by a literal) do not, and stay on
 *  the paths below unchanged. Quoted and escaped characters never count.
 *
 *  `format` may hold several sections (only on the negative fall-through of
 *  formatModelNumber): the power is read from `reference` (the positive
 *  section) and the scaling commas are dropped from every section.
 */
function scaleCommas(format: string, reference: string): { format: string; power: number } {
    const power = scalePowerOf(reference).power;
    if (!power) return { format, power: 0 };
    if (format === reference) return { format: scalePowerOf(format).stripped, power };
    return { format: numericSections(format).map((s) => scalePowerOf(s).stripped).join(";"), power };
}

function scalePowerOf(section: string): { stripped: string; power: number } {
    const none = { stripped: section, power: 0 };
    const raw: boolean[] = [];
    let dot = -1;
    for (let i = 0; i < section.length; i++) {
        const c = section[i];
        if (c === "\\" && i + 1 < section.length) {
            i++;
        } else if (c === '"' || c === "'") {
            const end = section.indexOf(c, i + 1);
            if (end < 0) return none;
            i = end;
        } else {
            raw[i] = true;
            if (c === "." && dot < 0) dot = i;
        }
    }
    const anchor = dot < 0 ? section.length : dot;
    let start = anchor;
    while (start > 0 && raw[start - 1] && section[start - 1] === ",") start--;
    if (start === anchor || start === 0 || !raw[start - 1] || "0#".indexOf(section[start - 1]) < 0) return none;
    return { stripped: section.slice(0, start) + section.slice(anchor), power: anchor - start };
}

/**
 *  Thousands separators are printed only where the pattern asks for them: an
 *  unquoted comma followed by a digit placeholder in the integer part
 *  (`#,0`, `#,##0.00`, `$#,0`). `0`, `0.0`, `0.0%` and `$0.00` print 2000 as
 *  "2000", as Power BI does (owner decision 2026-11-20: "no comma by
 *  default"; before it every non-percent pattern was grouped and no percent
 *  pattern was). Standard format strings keep .NET's rule: G, F, D, E and X
 *  are not grouped, the others (N, C, P) are; "General" is not.
 */
function wantsGrouping(section: string): boolean {
    const word = section.trim();
    if (/^[A-Za-z]\d*$/.test(word)) return !/^[GgFfDdEeXx]/.test(word);
    if (/^general$/i.test(word)) return false;
    const tokens = tokenizeSection(section);
    if (!tokens) return true;
    const isDigit = (t: FormatToken): boolean => t.raw && (t.text === "0" || t.text === "#");
    if (!tokens.some(isDigit)) return true;
    let pendingComma = false;
    for (const t of tokens) {
        if (!t.raw) continue;
        if (t.text === ".") break;
        if (isDigit(t) && pendingComma) return true;
        if (t.text === ",") pendingComma = true;
    }
    return false;
}

/** One numeric section through the legacy branches (no literal handling). */
function formatSection(n: number, format: string, locale?: string): string {
    const useGrouping = wantsGrouping(format);
    if (format.indexOf("\\") >= 0) format = format.replace(/\\(.)/g, "$1");

    // Percentage formats: "0.00%;-0.00%;0.00%", "0%", "0.0%". Power BI stores
    // percentages as decimals (0.046 = 4.6%).
    if (format.indexOf("%") >= 0) {
        // Same min/max reading as the decimal branch: "0.##%" permits two optional
        // digits, "0.0#%" requires one and permits two. The old `/0\.(0+)%/` regex
        // saw only required digits and rendered 0.1234 as "12%" for both (NEXUS
        // re-review 2026-09-11, Callback Card and Equaliser Bar). Grouped only
        // where the pattern has a grouping comma (`#,0.0%`).
        const { min, max } = fractionDigitsFor(format);
        return `${percentDigits(n, min, max, locale, useGrouping)}%`;
    }

    const { min, max } = fractionDigitsFor(format);

    // Currency formats: "$#,##0", "$#,##0.00", "$#,##0.##", "£#,##0", "$0.00"…
    // The visuals' original regex required the digit run to START with `#`, so
    // "$0.00" — a format Power BI itself emits — matched nothing and rendered
    // 12.34 with no symbol (NEXUS cycle-04 §2, found 2026-09-11 after the
    // min/max fix shipped). The digit run may begin with `0` or `#`.
    const cm = format.match(/^([^#0]*)([#0][,#0]*(?:\.[0#]+)?)/);
    if (cm && cm[1] && /[$£€¥]/.test(cm[1])) {
        const sym = cm[1].trim();
        // Sign OUTSIDE the symbol: "-$10.00", never "$-10.00" (NEXUS cycle-14 §6
        // caught the helper emitting the latter). A value that rounds to zero at
        // `max` digits carries no sign.
        const body = Math.abs(n).toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping });
        const sign = n < 0 && /[1-9]/.test(body) ? "-" : "";
        return `${sign}${sym}${body}`;
    }

    // Decimal formats: "0.0", "0.00", "#,##0", "#,##0.00", "0.##"…
    return n.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping });
}

/**
 *  `n * 100` at the percent branch's digits. A finite n above ~1.8e306
 *  overflowed the multiplication and printed "∞%" (shared-code round 1). The
 *  decimal exponent is shifted in text instead: such a value is an integer
 *  (|n| * 100 >= 1.8e308), so the exact digits of n's shortest decimal form,
 *  zero-padded, then `min` zero decimals, are what the locale formatter
 *  would print with grouping off. Intl cannot do it: it clamps a decimal
 *  string above the binary64 range to infinity as well (measured, V8 11.3).
 */
function percentDigits(n: number, min: number, max: number, locale?: string, useGrouping = false): string {
    const scaled = n * 100;
    if (isFinite(scaled) || !isFinite(n)) {
        return scaled.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping });
    }
    const parts = Math.abs(n).toExponential().split("e");
    const exponent = Number(parts[1]) + 2;
    const mantissa = parts[0].replace(".", "");
    let whole = mantissa + "0".repeat(Math.max(0, exponent + 1 - mantissa.length));
    if (useGrouping) {
        const sep = ((12345678).toLocaleString(locale).match(/\D/) || [","])[0];
        whole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, sep);
    }
    const point = (1.5).toLocaleString(locale).replace(/\d/g, "") || ".";
    return `${n < 0 ? "-" : ""}${whole}${min > 0 ? point + "0".repeat(min) : ""}`;
}

interface FormatToken { text: string; raw: boolean; quoted: boolean; }

interface LiteralLayout { prefix: string; suffix: string; core: string; percent: boolean; currency: boolean; only?: boolean; }

/** Split one section into raw characters and literal runs ("…", '…', \x). Null on an unterminated quote. */
function tokenizeSection(format: string): FormatToken[] | null {
    const out: FormatToken[] = [];
    for (let i = 0; i < format.length; i++) {
        const c = format[i];
        if (c === "\\" && i + 1 < format.length) {
            out.push({ text: format[i + 1], raw: false, quoted: false });
            i++;
        } else if (c === '"' || c === "'") {
            const end = format.indexOf(c, i + 1);
            if (end < 0) return null;
            out.push({ text: format.slice(i + 1, end), raw: false, quoted: true });
            i = end;
        } else {
            out.push({ text: c, raw: true, quoted: false });
        }
    }
    return out;
}

/**
 *  Where the literals of a single section sit around its digit pattern, or
 *  null when the legacy branches already render the section correctly (or it
 *  is a shape this pass does not take over: literals inside the digit run,
 *  scale commas, exponents, per-mille, unterminated quotes).
 */
function literalLayout(format: string): LiteralLayout | null {
    const tokens = tokenizeSection(format);
    if (!tokens || !tokens.some((t) => !t.raw)) return null;
    const isDigit = (t: FormatToken): boolean => t.raw && (t.text === "0" || t.text === "#");
    let first = -1;
    let last = -1;
    tokens.forEach((t, i) => { if (isDigit(t)) { if (first < 0) first = i; last = i; } });
    if (first < 0) {
        // A section that is only a literal (`$#,##0;($#,##0);"-"` zero section,
        // `"n/a"`) prints the literal; legacy printed the bare number.
        if (tokens.some((t) => t.raw && !/^\s$/.test(t.text))) return null;
        const whole = tokens.map((t) => t.text).join("");
        return { prefix: whole, suffix: "", core: "", percent: false, currency: false, only: true };
    }
    const core = tokens.slice(first, last + 1);
    if (core.some((t) => !t.raw || "0#,.".indexOf(t.text) < 0)) return null;
    const prefix = tokens.slice(0, first);
    const suffix = tokens.slice(last + 1);
    if (prefix.some((t) => t.raw && !/^[\s%$£€¥]$/.test(t.text))) return null;
    if (suffix.some((t) => t.raw && !/^[\s%]$/.test(t.text))) return null;

    // Legacy already right: nothing quoted, nothing escaped after the number,
    // and any escaped prefix is one the currency branch prints (`\$#,0.00`).
    if (!tokens.some((t) => t.quoted) && !suffix.some((t) => !t.raw)) {
        const unescaped = format.replace(/\\(.)/g, "$1");
        const cm = unescaped.match(/^([^#0]*)([#0][,#0]*(?:\.[0#]+)?)/);
        const currencyBranch = unescaped.indexOf("%") < 0 && !!cm && !!cm[1] && /[$£€¥]/.test(cm[1]);
        if (currencyBranch || !prefix.some((t) => !t.raw)) return null;
    }

    const text = (list: FormatToken[]): string => list.map((t) => t.text).join("");
    const prefixText = text(prefix);
    return {
        prefix: prefixText,
        suffix: text(suffix),
        core: text(core),
        percent: tokens.some((t) => t.raw && t.text === "%"),
        currency: /[$£€¥]/.test(prefixText),
    };
}

/** Sign first (as .NET and the currency branch do), then prefix, digits, suffix. */
function formatWithLiterals(n: number, layout: LiteralLayout, locale?: string): string {
    if (layout.only) return layout.prefix;
    const { min, max } = fractionDigitsFor(layout.core);
    const useGrouping = wantsGrouping(layout.core);
    let digits: string;
    if (layout.percent) {
        digits = percentDigits(n, min, max, locale, useGrouping);
    } else if (layout.currency) {
        const body = Math.abs(n).toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping });
        return `${n < 0 && /[1-9]/.test(body) ? "-" : ""}${layout.prefix}${body}${layout.suffix}`;
    } else {
        digits = n.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping });
    }
    const negative = digits.charAt(0) === "-";
    return `${negative ? "-" : ""}${layout.prefix}${negative ? digits.slice(1) : digits}${layout.suffix}`;
}

type SlotKind = "int" | "frac" | "lit" | "point" | "exp";

interface PlacementSlot { kind: SlotKind; text: string; raw?: boolean; }

interface PlacementPlan {
    slots: PlacementSlot[];
    /** A grouping comma sits between integer digit placeholders. */
    group: boolean;
    percent: boolean;
    exp: { letter: string; sign: string; digits: number } | null;
    /** A literal sits between the first and the last digit placeholder. */
    interior: boolean;
    /** Unquoted text the older branches drop (`0.0 kg`, `+0.0`, `0.00 EUR`). */
    rawText: boolean;
    /** Integer positions that always print (from the leftmost `0` rightwards). */
    intRequired: number;
    intSlots: number;
    fracMin: number;
    fracMax: number;
}

/**
 *  One section read position by position, the way .NET custom numeric formats
 *  (and powerbi-visuals-utils-formattingutils 6.1.2, the measured reference)
 *  place digits: integer digits fill the placeholders right to left, surplus
 *  digits join the first placeholder, and every literal prints where it was
 *  written. Null for shapes this reader does not take (no integer placeholder,
 *  a second decimal point, per-mille, a section separator, an unterminated
 *  quote); those stay on the older branches.
 */
function placementPlan(section: string): PlacementPlan | null {
    // Standard format strings ("N0", "P1", "F2") are not custom patterns.
    if (/^\s*[A-Za-z]\d*\s*$/.test(section)) return null;
    const tokens = tokenizeSection(section);
    if (!tokens) return null;
    const isDigit = (t: FormatToken | undefined): boolean => !!t && t.raw && (t.text === "0" || t.text === "#");
    let point = -1;
    let lastIntDigit = -1;
    for (let i = 0; i < tokens.length; i++) {
        const t = tokens[i];
        if (!t.raw) continue;
        if (t.text === ";" || t.text === "\u2030") return null;
        if (t.text === ".") { if (point >= 0) return null; point = i; }
        if (isDigit(t) && point < 0) lastIntDigit = i;
    }
    if (lastIntDigit < 0) return null;

    const slots: PlacementSlot[] = [];
    const plan: PlacementPlan = { slots, group: false, percent: false, exp: null, interior: false, rawText: false, intRequired: 0, intSlots: 0, fracMin: 0, fracMax: 0 };
    let seenDigit = false;
    let firstZero = -1;
    let fracZeros = 0;
    for (let i = 0; i < tokens.length; i++) {
        const t = tokens[i];
        if (!t.raw) { slots.push({ kind: "lit", text: t.text }); continue; }
        const c = t.text;
        if (c === "0" || c === "#") {
            seenDigit = true;
            if (point < 0 || i < point) {
                if (c === "0" && firstZero < 0) firstZero = plan.intSlots;
                plan.intSlots++;
                slots.push({ kind: "int", text: c });
            } else {
                plan.fracMax++;
                if (c === "0") fracZeros++;
                slots.push({ kind: "frac", text: c });
            }
        } else if (c === ".") {
            slots.push({ kind: "point", text: c });
        } else if (c === ",") {
            // Between integer placeholders a comma asks for grouping. Any other
            // comma still here is one the scaling step did not take (`#,0,K`,
            // `#,0,"K"`): the reference prints the unscaled number with the
            // "K" (1234.5 as "1,235K"), which reads a thousand times too large.
            // Those patterns stay on the older path (the number, no unit) until
            // the owner rules on them.
            if (seenDigit && i < lastIntDigit) plan.group = true;
            else return null;
        } else if ((c === "E" || c === "e") && seenDigit && !plan.exp) {
            let j = i + 1;
            let sign = "";
            if (tokens[j] && tokens[j].raw && (tokens[j].text === "+" || tokens[j].text === "-")) { sign = tokens[j].text; j++; }
            let digits = 0;
            while (tokens[j] && tokens[j].raw && tokens[j].text === "0") { digits++; j++; }
            if (digits > 0) {
                plan.exp = { letter: c, sign, digits };
                slots.push({ kind: "exp", text: c });
                i = j - 1;
            } else {
                slots.push({ kind: "lit", text: c, raw: true });
            }
        } else {
            if (c === "%") plan.percent = true;
            slots.push({ kind: "lit", text: c, raw: true });
        }
    }
    // Same reading as fractionDigitsFor: required = the `0`s, permitted = all.
    plan.fracMin = fracZeros;
    plan.intRequired = firstZero < 0 ? 0 : plan.intSlots - firstZero;
    let first = -1;
    let last = -1;
    slots.forEach((s, i) => { if (s.kind === "int" || s.kind === "frac") { if (first < 0) first = i; last = i; } });
    plan.interior = slots.some((s, i) => s.kind === "lit" && i > first && i < last);
    // The older currency branch prints a whole prefix that holds a currency
    // symbol, so raw text there is already kept.
    const dropped = (s: PlacementSlot): boolean => s.kind === "lit" && !!s.raw && !/^[\s%]$/.test(s.text);
    const currencyPrefix = slots.slice(0, first).some((s) => s.kind === "lit" && /[$\u00a3\u20ac\u00a5]/.test(s.text));
    plan.rawText = slots.some((s, i) => dropped(s) && (i > first || !currencyPrefix));
    return plan;
}

/** Shapes whose grouping follows the pattern itself; the rest keep the older grouping. */
function planIsStrict(plan: PlacementPlan): boolean {
    return !!plan.exp || plan.interior || plan.intRequired > 1;
}

/**
 *  Print |n| through a placement plan. Thousands separators are printed only
 *  where the section has a grouping comma (owner decision 2026-11-20, as the
 *  reference prints). `strict` also drops a lone integer "0" under a pattern
 *  with no required integer digit. An exponent never groups, and a percent
 *  sign does not scale an exponent mantissa (reference behaviour).
 */
function formatPlaced(n: number, plan: PlacementPlan, locale: string | undefined, strict: boolean, signed: boolean): { text: string; nonZero: boolean } {
    const v = Math.abs(n);
    let intDigits: string;
    let fracDigits: string;
    let expText = "";
    if (plan.exp) {
        const parts = (v === 0 ? "0e+0" : v.toExponential(Math.min(plan.fracMax, 100))).split("e");
        const mantissa = parts[0].split(".");
        intDigits = mantissa[0];
        fracDigits = mantissa[1] || "";
        while (fracDigits.length < plan.fracMin) fracDigits += "0";
        while (fracDigits.length > plan.fracMin && fracDigits.charAt(fracDigits.length - 1) === "0") fracDigits = fracDigits.slice(0, -1);
        const e = Number(parts[1]);
        const sign = e < 0 ? "-" : plan.exp.sign === "+" ? "+" : "";
        let magnitude = String(Math.abs(e));
        while (magnitude.length < plan.exp.digits) magnitude = "0" + magnitude;
        expText = plan.exp.letter + sign + magnitude;
    } else {
        const options = { minimumFractionDigits: plan.fracMin, maximumFractionDigits: plan.fracMax, useGrouping: false };
        const plain = plan.percent ? percentDigits(v, plan.fracMin, plan.fracMax, "en-US") : v.toLocaleString("en-US", options);
        const split = plain.split(".");
        intDigits = split[0];
        fracDigits = split[1] || "";
    }
    const nonZero = /[1-9]/.test(intDigits + fracDigits);
    if (strict && intDigits === "0" && plan.intRequired === 0) intDigits = "";
    while (intDigits.length < plan.intRequired) intDigits = "0" + intDigits;

    const sample = (1234.5).toLocaleString(locale);
    const pointChar = sample.replace(/[\d\s]/g, "").slice(-1) === "," ? "," : ".";
    const groupMatch = (12345678).toLocaleString(locale).match(/\D/);
    const groupChar = groupMatch ? groupMatch[0] : ",";
    const group = !plan.exp && plan.group;

    // Each integer digit, with its separator, goes to a placeholder from the
    // right; digits beyond the placeholders stay with the first one.
    const pieces: string[] = [];
    for (let k = 0; k < intDigits.length; k++) {
        const right = intDigits.length - 1 - k;
        pieces.push(intDigits.charAt(k) + (group && right > 0 && right % 3 === 0 ? groupChar : ""));
    }
    const surplus = Math.max(0, pieces.length - plan.intSlots);
    const empty = Math.max(0, plan.intSlots - pieces.length);
    let intIndex = 0;
    let fracIndex = 0;
    let out = "";
    for (const slot of plan.slots) {
        if (slot.kind === "lit") {
            out += slot.text;
        } else if (slot.kind === "int") {
            if (intIndex === 0) out += pieces.slice(0, surplus + (empty > 0 ? 0 : 1)).join("");
            else if (intIndex >= empty) out += pieces[intIndex - empty + surplus] || "";
            intIndex++;
        } else if (slot.kind === "point") {
            if (fracDigits) out += pointChar;
        } else if (slot.kind === "frac") {
            out += fracDigits.charAt(fracIndex);
            fracIndex++;
        } else {
            out += expText;
        }
    }
    return { text: (signed && n < 0 && nonZero ? "-" : "") + out, nonZero };
}

/**
 *  A negative value through its own (second) section: the magnitude, with the
 *  section's text exactly as written and no added sign (the reference prints
 *  "-0.00" for -0.004 through `0.00;-0.00`, and so does this). Null leaves
 *  the caller on its older path.
 */
function formatNegativeSection(n: number, negative: string, locale?: string): string | null {
    const scaled = scalePowerOf(negative);
    const plan = placementPlan(scaled.stripped);
    if (!plan) {
        const tokens = tokenizeSection(negative);
        if (!tokens || tokens.some((t) => t.raw && !/^\s$/.test(t.text))) return null;
        return tokens.map((t) => t.text).join("");
    }
    return formatPlaced(Math.abs(n) / Math.pow(1000, scaled.power), plan, locale, planIsStrict(plan), false).text;
}
