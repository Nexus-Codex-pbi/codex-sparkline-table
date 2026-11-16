"use strict";

// Content padding (pane card "Content padding", object `contentPadding`).
//
// Each side is either AUTO (the property is absent from the saved report) or EXPLICIT (a saved number).
// AUTO means "the spacing this mode has always had", so a report that never touched the card renders exactly
// as before:
//   Table  top 0, bottom 0, left/right = columnResize.insetLeft/insetRight ?? tableSettings.sidePadding ?? 16
//   Cycle  top 8, right 12, bottom 6, left 12 (the .st-cycle-root stylesheet padding)
// An EXPLICIT side REPLACES that side's automatic value; it is never added to it. So a Table report with
// Side Padding 30 and Content padding Left 8 has 8 px on the left and 30 px on the right, never 38.
//
// Odd saved values: a finite number is rounded to an integer and clamped to 0..64; anything else (NaN,
// Infinity, text, null, an object) is treated as absent, i.e. AUTO.
//
// Starvation: only EXPLICIT sides yield. On each axis, when the box left for the content would be smaller
// than the mode's minimum content size, the explicit sides on that axis shrink in proportion toward 0 until
// the minimum fits (or they reach 0). AUTO sides never move, so a report that never set the card is unchanged.

export const CONTENT_PADDING_MAX = 64;

export type Side = "top" | "right" | "bottom" | "left";
export const SIDES: Side[] = ["top", "right", "bottom", "left"];

export interface Pad { top: number; right: number; bottom: number; left: number }
export interface ResolvedPad { pad: Pad; explicit: Record<Side, boolean> }

/** A saved side value -> integer px in 0..64, or null for AUTO (absent or unusable). */
export function cleanSide(raw: unknown): number | null {
    if (typeof raw !== "number" || !Number.isFinite(raw)) return null;
    return Math.max(0, Math.min(CONTENT_PADDING_MAX, Math.round(raw)));
}

/** Merge the saved `contentPadding` object over the mode's automatic spacing. */
export function resolvePad(saved: Record<string, unknown> | undefined | null, auto: Pad): ResolvedPad {
    const pad = { ...auto };
    const explicit = { top: false, right: false, bottom: false, left: false };
    for (const side of SIDES) {
        const v = cleanSide(saved ? saved[side] : undefined);
        if (v !== null) { pad[side] = v; explicit[side] = true; }
    }
    return { pad, explicit };
}

/** The starvation rule for one axis. `size` is the outer length on that axis, `min` the content minimum.
 *  Returns the [start, end] padding after the explicit sides have yielded. */
export function yieldAxis(start: number, end: number, startExplicit: boolean, endExplicit: boolean,
    size: number, min: number): [number, number] {
    const flex = (startExplicit ? start : 0) + (endExplicit ? end : 0);
    const shortBy = min - (size - start - end);
    if (!(shortBy > 0) || flex <= 0) return [start, end];
    const keep = Math.max(0, flex - shortBy) / flex;
    // floored to whole px so the content always gets at least its minimum
    return [startExplicit ? Math.floor(start * keep) : start, endExplicit ? Math.floor(end * keep) : end];
}

/** Apply the starvation rule on both axes. */
export function yieldPad(r: ResolvedPad, width: number, height: number, minW: number, minH: number): Pad {
    const [left, right] = yieldAxis(r.pad.left, r.pad.right, r.explicit.left, r.explicit.right, width, minW);
    const [top, bottom] = yieldAxis(r.pad.top, r.pad.bottom, r.explicit.top, r.explicit.bottom, height, minH);
    return { top, right, bottom, left };
}

export function anyExplicit(r: ResolvedPad): boolean {
    return r.explicit.top || r.explicit.right || r.explicit.bottom || r.explicit.left;
}
