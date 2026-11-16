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
// than the mode's minimum content size, the explicit sides on that axis shrink in proportion until the minimum
// fits, but each stops at its FLOOR: that side's automatic value, or its saved value when that is smaller
// (2026-11-16: on a narrow scrolling Table a saved 64 used to fall to 0, below the 16 the untouched card has).
// So starved content always gets at least the room the untouched card gives it, and padding never goes below
// what the mode always had. AUTO sides never move, so a report that never set the card is unchanged.

export const CONTENT_PADDING_MAX = 64;

export type Side = "top" | "right" | "bottom" | "left";
export const SIDES: Side[] = ["top", "right", "bottom", "left"];

export interface Pad { top: number; right: number; bottom: number; left: number }
/** `floor` is how far each explicit side may yield (see Starvation above); for an AUTO side it equals `pad`. */
export interface ResolvedPad { pad: Pad; explicit: Record<Side, boolean>; floor: Pad }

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
    const floor = { ...pad };
    for (const side of SIDES) floor[side] = Math.min(pad[side], auto[side]);
    return { pad, explicit, floor };
}

/** The starvation rule for one axis. `size` is the outer length on that axis, `min` the content minimum,
 *  `startFloor` / `endFloor` the least each explicit side may yield to (ResolvedPad.floor).
 *  Returns the [start, end] padding after the explicit sides have yielded. */
export function yieldAxis(start: number, end: number, startExplicit: boolean, endExplicit: boolean,
    size: number, min: number, startFloor = 0, endFloor = 0): [number, number] {
    const s0 = Math.min(start, Math.max(0, startFloor)), e0 = Math.min(end, Math.max(0, endFloor));
    const flex = (startExplicit ? start - s0 : 0) + (endExplicit ? end - e0 : 0);
    const shortBy = min - (size - start - end);
    if (!(shortBy > 0) || flex <= 0) return [start, end];
    const kept = Math.max(0, flex - shortBy);
    // the part above the floor shrinks in proportion (multiplied before dividing, so an exact share stays exact),
    // floored to whole px so the content gets at least its minimum
    return [startExplicit ? s0 + Math.floor((start - s0) * kept / flex) : start, endExplicit ? e0 + Math.floor((end - e0) * kept / flex) : end];
}

/** Apply the starvation rule on both axes. */
export function yieldPad(r: ResolvedPad, width: number, height: number, minW: number, minH: number): Pad {
    const [left, right] = yieldAxis(r.pad.left, r.pad.right, r.explicit.left, r.explicit.right, width, minW, r.floor.left, r.floor.right);
    const [top, bottom] = yieldAxis(r.pad.top, r.pad.bottom, r.explicit.top, r.explicit.bottom, height, minH, r.floor.top, r.floor.bottom);
    return { top, right, bottom, left };
}

/** PA1 (2026-11-16): Content padding is measured from the INSIDE of the strokes the visual draws at its edge, so a
 *  saved 0 means "touching the stroke", never "under it". `clear` is, per side, how far a stroke reaches into the
 *  box the padding divides (the corner-bracket thickness less the border the box already sits inside). Each SAVED
 *  side is held at least that far in, and its starvation floor with it, so yielding never pushes content back
 *  under a stroke. AUTO sides are untouched, so a report without the object keeps today's pixels. */
export function holdPad(r: ResolvedPad, clear: Pad): ResolvedPad {
    const pad = { ...r.pad }, floor = { ...r.floor };
    for (const side of SIDES) {
        if (!r.explicit[side]) continue;
        const c = Math.max(0, Math.ceil(clear[side] || 0));
        pad[side] = Math.max(pad[side], c);
        floor[side] = Math.max(floor[side], c);
    }
    return { pad, explicit: r.explicit, floor };
}

export function anyExplicit(r: ResolvedPad): boolean {
    return r.explicit.top || r.explicit.right || r.explicit.bottom || r.explicit.left;
}
