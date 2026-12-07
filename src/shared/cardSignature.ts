"use strict";

// ─── Shared Card Signature (v3) ──────────────────────────────
// The corner-bracket card signature (DESIGN-LANGUAGE §4): a band-or-
// accent-tinted L at the card's top-left, mirrored to bottom-right on
// request, rendered ABOVE any title panel so nothing is chopped. Built
// via the DOM API only (createElement + style + appendChild) — never a
// markup string — so it is cert-safe by construction. Exposes the flat
// flush-bar and glass-tube alternatives as `opts.variant`.
//
// `_shared/formatting/` v3 is additive-only (D-11); this module is
// proven by the Plan 15 pbiKpiCard pilot then frozen for the batch.

import { accentBarGradient } from "./designTokens";

export type CardSignatureVariant = "cornerBracket" | "flatBar" | "glassTube";

export interface CardSignatureOptions {
    variant?: CardSignatureVariant;
    /** Mirror a second bracket to the bottom-right corner (cornerBracket/glassTube only). */
    mirror?: boolean;
    size?: number;
    thickness?: number;
    cardRadius?: number;
    /** 0-100 color-mix glow budget; pass 0 for light theme / high-contrast. */
    glowMix?: number;
    /** Muted/no-data state — dims the signature and disables glow. */
    muted?: boolean;
    mutedColor?: string;
    /** High-contrast mode: paint every variant as SOLID system colour — no
     *  gradients, specular strips, glow or muted fade. Flat Bar / Glass Tube
     *  synthesised non-palette stops (pale/olive from a yellow foreground,
     *  white shine) after receiving the right HC hex (astra pass three:
     *  Progress Bar §A6, Zone Gauge §A4, KPI Wall §A8). */
    highContrast?: boolean;
}

export interface CardSignatureHandle {
    elements: HTMLElement[];
    update(bandHex: string, opts?: CardSignatureOptions): void;
    destroy(): void;
}

type ResolvedOptions = Required<Omit<CardSignatureOptions, "mutedColor">> & { mutedColor: string };

const DEFAULTS: ResolvedOptions = {
    variant: "cornerBracket",
    mirror: true,
    size: 52,
    thickness: 4,
    cardRadius: 10,
    glowMix: 55,
    muted: false,
    mutedColor: "#8f8ab8",
    highContrast: false,
};

function resolveOptions(opts: CardSignatureOptions, base: ResolvedOptions = DEFAULTS): ResolvedOptions {
    return {
        variant: opts.variant ?? base.variant,
        mirror: opts.mirror ?? base.mirror,
        size: opts.size ?? base.size,
        thickness: opts.thickness ?? base.thickness,
        cardRadius: opts.cardRadius ?? base.cardRadius,
        glowMix: opts.glowMix ?? base.glowMix,
        muted: opts.muted ?? base.muted,
        mutedColor: opts.mutedColor ?? base.mutedColor,
        highContrast: opts.highContrast ?? base.highContrast,
    };
}

function glowFilter(hex: string, glowMix: number): string {
    return glowMix > 0 ? `drop-shadow(0 0 6px color-mix(in srgb, ${hex} ${glowMix}%, transparent))` : "none";
}

// Uniform arm (Neil, 2026-12-05: "thickness only as long as the length is uniform
// for all"): every visual draws the same `size` arm on every card, so corners
// match across a report. The 2026-11-20 downward-only shrink is removed. Only
// the overflow guards below (capToRoot / hideIfNoRoom) act, and only when the
// card itself is smaller than the accent. Stroke width is the pane's Thickness.

function clearChildren(el: HTMLElement): void {
    while (el.firstChild) el.removeChild(el.firstChild);
}

function styleBracket(el: HTMLElement, corner: "tl" | "br", bandHex: string, opts: ResolvedOptions): void {
    clearChildren(el);
    const hc = opts.highContrast;
    const color = opts.muted && !hc ? opts.mutedColor : bandHex;
    const arm = opts.size;

    el.style.position = "absolute";
    el.style.pointerEvents = "none";
    el.style.background = "none";
    el.style.border = "none";
    el.style.top = el.style.right = el.style.bottom = el.style.left = "";
    el.style.width = `${arm}px`;
    el.style.height = `${arm}px`;
    el.style.maxWidth = el.style.maxHeight = "";
    el.style.boxSizing = "";
    el.style.opacity = opts.muted && !hc ? "0.4" : "1";
    el.style.filter = opts.muted || hc ? "none" : glowFilter(color, opts.glowMix);
    el.style.borderRadius = "0";

    if (opts.variant === "flatBar") {
        if (corner === "br") {
            // Flat bar has no mirror element — hide the second slot.
            el.style.display = "none";
            return;
        }
        el.style.display = "";
        el.style.top = "0";
        el.style.bottom = "0";
        el.style.left = "0";
        el.style.height = "auto";
        el.style.width = `${opts.thickness}px`;
        capToRoot(el, opts.thickness, 0, "100%");
        el.style.background = hc ? color : accentBarGradient(color);
        el.style.borderRadius = `${opts.cardRadius}px 0 0 ${opts.cardRadius}px`;
        // The bar runs the card's full height, so only its width can be too small.
        hideIfNoRoom(el, opts.thickness, true);
        return;
    }

    el.style.display = "";

    if (opts.variant === "glassTube") {
        // A real tube, not a bordered L (the border version was visually
        // identical to cornerBracket — Neil, 2026-07-10). Two rounded
        // translucent arms with a fade-out gradient, neon glow, and a
        // specular highlight running along each arm. DOM API only.
        el.style.top = el.style.right = el.style.bottom = el.style.left = "";
        if (corner === "tl") { el.style.top = "0"; el.style.left = "0"; }
        else { el.style.bottom = "0"; el.style.right = "0"; }
        const tubeW = opts.thickness + 3;
        capToRoot(el, arm, arm, "100%");
        const glow = opts.muted || hc || opts.glowMix === 0 ? "none" : `0 0 8px color-mix(in srgb, ${color} ${Math.max(opts.glowMix, 35)}%, transparent)`;
        const mkArm = (horizontal: boolean): HTMLElement => {
            const arm = document.createElement("div");
            arm.style.position = "absolute";
            arm.style.pointerEvents = "none";
            // Corner-end cap takes the configurable corner radius; the
            // free end keeps the pill cap.
            const rr = `${Math.max(2, opts.cardRadius)}px`;
            arm.style.borderRadius = horizontal
                ? (corner === "tl" ? `${rr} 99px 99px 99px` : `99px 99px ${rr} 99px`)
                : (corner === "tl" ? `${rr} 99px 99px 99px` : `99px 99px ${rr} 99px`);
            const fadeDir = horizontal
                ? (corner === "tl" ? "90deg" : "270deg")
                : (corner === "tl" ? "180deg" : "0deg");
            arm.style.background = hc ? color : `linear-gradient(${fadeDir}, ${color}, color-mix(in srgb, ${color} 55%, transparent) 70%, transparent)`;
            arm.style.boxShadow = glow;
            if (horizontal) {
                arm.style.height = `${tubeW}px`;
                arm.style.left = "0"; arm.style.right = "0";
                arm.style[corner === "tl" ? "top" : "bottom"] = "0";
            } else {
                arm.style.width = `${tubeW}px`;
                arm.style.top = "0"; arm.style.bottom = "0";
                arm.style[corner === "tl" ? "left" : "right"] = "0";
            }
            // Specular highlight strip along the arm (the "glass") — a white
            // shine is a non-palette colour under high contrast, so none there.
            if (hc) return arm;
            const spec = document.createElement("div");
            spec.style.position = "absolute";
            spec.style.pointerEvents = "none";
            spec.style.borderRadius = "99px";
            spec.style.background = horizontal
                ? "linear-gradient(180deg, rgba(255,255,255,0.85), rgba(255,255,255,0) 65%)"
                : "linear-gradient(90deg, rgba(255,255,255,0.85), rgba(255,255,255,0) 65%)";
            if (horizontal) {
                spec.style.left = "8%"; spec.style.right = "35%";
                spec.style.top = "1px"; spec.style.height = `${Math.max(1, Math.floor(tubeW / 3))}px`;
            } else {
                spec.style.top = "8%"; spec.style.bottom = "35%";
                spec.style.left = "1px"; spec.style.width = `${Math.max(1, Math.floor(tubeW / 3))}px`;
            }
            arm.appendChild(spec);
            return arm;
        };
        el.appendChild(mkArm(true));
        el.appendChild(mkArm(false));
        el.style.filter = "none"; // glow lives on the arms' box-shadow
        hideIfNoRoom(el, tubeW);
        return;
    }

    // The L's stroke is a border. It is drawn border-box in every visual so the
    // painted arm is exactly `size` whatever the Thickness (Neil 2026-12-05:
    // "thickness only as long as the length is uniform for all"); before, a
    // content-box visual painted size + thickness and a border-box one (KPI
    // Card, Progress Bar Card) painted size. The painted box is capped at the root's inner box: it shrinks instead of
    // overflowing (shared-code round 1: Zone Gauge 90 x 60 with an 8 px border
    // scrolled the document 15/19 px). An accent that already fits is
    // unchanged, inline style included: the cap is written only on an axis
    // where the accent is larger than the root's inner box, so saved reports
    // whose accent fitted keep an identical DOM.
    el.style.boxSizing = "border-box";
    const stroke = isBorderBox(el) ? 0 : opts.thickness;
    capToRoot(el, arm + stroke, arm + stroke, stroke ? `calc(100% - ${stroke}px)` : "100%");

    if (corner === "tl") {
        el.style.top = "0";
        el.style.left = "0";
        el.style.borderTop = `${opts.thickness}px solid ${color}`;
        el.style.borderLeft = `${opts.thickness}px solid ${color}`;
        el.style.borderRadius = `${opts.cardRadius}px 0 0 0`;
    } else {
        el.style.right = "0";
        el.style.bottom = "0";
        el.style.borderBottom = `${opts.thickness}px solid ${color}`;
        el.style.borderRight = `${opts.thickness}px solid ${color}`;
        el.style.borderRadius = `0 0 ${opts.cardRadius}px 0`;
    }
    hideIfNoRoom(el, opts.thickness);
}

/** Writes max-width / max-height only on an axis where the accent's painted
 *  footprint exceeds the laid-out root's inner box. A footprint of 0 skips
 *  that axis. Nothing is written for an accent that fits. */
function capToRoot(el: HTMLElement, footprintW: number, footprintH: number, cap: string): void {
    const parent = el.parentElement;
    if (!parent) return;
    const w = parent.clientWidth;
    const h = parent.clientHeight;
    if (w > 0 && footprintW > w) el.style.maxWidth = cap;
    if (h > 0 && footprintH > h) el.style.maxHeight = cap;
}

function isBorderBox(el: HTMLElement): boolean {
    return el.isConnected && window.getComputedStyle(el).boxSizing === "border-box";
}

/** Shrinking stops at the stroke itself: below that the accent is not drawn.
 *  Only a laid-out parent (non-zero inner box) is judged, so an update that
 *  runs before the visual sizes its root never hides a fitting accent. */
function hideIfNoRoom(el: HTMLElement, minimum: number, widthOnly = false): void {
    const parent = el.parentElement;
    if (!parent) return;
    const w = parent.clientWidth;
    const h = parent.clientHeight;
    if (w > 0 && h > 0 && (w < minimum || (!widthOnly && h < minimum))) el.style.display = "none";
}

/**
 * makeCornerBrackets(parent, bandHex, opts): inserts the band/accent
 * tinted card-signature elements into `parent` (which should be
 * `position: relative` or `absolute`) and returns a handle whose
 * `update()` re-tints on every visual `update()` and whose `destroy()`
 * tears down on visual `destroy()`. Elements are appended LAST so they
 * paint above a title panel in normal DOM stacking order.
 */
export function makeCornerBrackets(
    parent: HTMLElement,
    bandHex: string,
    opts: CardSignatureOptions = {}
): CardSignatureHandle {
    const resolved = resolveOptions(opts);
    const elements: HTMLElement[] = [];

    const topLeft = document.createElement("div");
    topLeft.className = "codex-card-signature codex-card-signature-tl";
    // Append BEFORE styling: the cap and the no-room hide
    // all read the parent's size, and an element with no parent keeps the full
    // size. A visual that rebuilds the accent on every render (and never calls
    // update) would otherwise never shrink it.
    parent.appendChild(topLeft);
    styleBracket(topLeft, "tl", bandHex, resolved);
    elements.push(topLeft);

    const bottomRight = document.createElement("div");
    bottomRight.className = "codex-card-signature codex-card-signature-br";
    parent.appendChild(bottomRight);
    if (resolved.variant === "flatBar" || !resolved.mirror) {
        bottomRight.style.display = "none";
    } else {
        styleBracket(bottomRight, "br", bandHex, resolved);
    }
    elements.push(bottomRight);

    function update(nextBandHex: string, nextOpts: CardSignatureOptions = {}): void {
        const nextResolved = resolveOptions(nextOpts, resolved);
        Object.assign(resolved, nextResolved);
        styleBracket(topLeft, "tl", nextBandHex, resolved);
        if (resolved.variant === "flatBar" || !resolved.mirror) {
            bottomRight.style.display = "none";
        } else {
            styleBracket(bottomRight, "br", nextBandHex, resolved);
        }
    }

    function destroy(): void {
        elements.forEach((el) => el.parentElement?.removeChild(el));
        elements.length = 0;
    }

    return { elements, update, destroy };
}
