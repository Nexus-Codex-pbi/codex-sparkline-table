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
    if (!format) return n.toLocaleString(locale);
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

/** One numeric section through the legacy branches (no literal handling). */
function formatSection(n: number, format: string, locale?: string): string {
    if (format.indexOf("\\") >= 0) format = format.replace(/\\(.)/g, "$1");

    // Percentage formats: "0.00%;-0.00%;0.00%", "0%", "0.0%". Power BI stores
    // percentages as decimals (0.046 = 4.6%).
    if (format.indexOf("%") >= 0) {
        // Same min/max reading as the decimal branch: "0.##%" permits two optional
        // digits, "0.0#%" requires one and permits two. The old `/0\.(0+)%/` regex
        // saw only required digits and rendered 0.1234 as "12%" for both (NEXUS
        // re-review 2026-09-11, Callback Card and Equaliser Bar). No grouping, so
        // "0.00%" keeps rendering exactly as before for large percentages.
        const { min, max } = fractionDigitsFor(format);
        return `${percentDigits(n, min, max, locale)}%`;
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
        const body = Math.abs(n).toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max });
        const sign = n < 0 && /[1-9]/.test(body) ? "-" : "";
        return `${sign}${sym}${body}`;
    }

    // Decimal formats: "0.0", "0.00", "#,##0", "#,##0.00", "0.##"…
    return n.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max });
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
function percentDigits(n: number, min: number, max: number, locale?: string): string {
    const scaled = n * 100;
    if (isFinite(scaled) || !isFinite(n)) {
        return scaled.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping: false });
    }
    const parts = Math.abs(n).toExponential().split("e");
    const exponent = Number(parts[1]) + 2;
    const mantissa = parts[0].replace(".", "");
    const whole = mantissa + "0".repeat(Math.max(0, exponent + 1 - mantissa.length));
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
    let digits: string;
    if (layout.percent) {
        digits = percentDigits(n, min, max, locale);
    } else if (layout.currency) {
        const body = Math.abs(n).toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max });
        return `${n < 0 && /[1-9]/.test(body) ? "-" : ""}${layout.prefix}${body}${layout.suffix}`;
    } else {
        digits = n.toLocaleString(locale, { minimumFractionDigits: min, maximumFractionDigits: max });
    }
    const negative = digits.charAt(0) === "-";
    return `${negative ? "-" : ""}${layout.prefix}${negative ? digits.slice(1) : digits}${layout.suffix}`;
}
