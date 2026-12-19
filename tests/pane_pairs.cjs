// Grouped Format pane check (pane-only regroup, #1184 standard).
//
//   node tests/pane_pairs.cjs <base.pbiviz> <new.pbiviz> [capabilities.json]
//
// Loads each SHIPPED package's content.js in jsdom, feeds the same dataViews to both
// (no saved objects; every capabilities property saved with a distinctive value;
// every boolean flipped), and compares the multiset of
//   objectName.propertyName selector = value
// over every slice in getFormattingModel(). A pane-only regroup leaves that multiset
// unchanged. Also: uids unique, card order Appearance > Chart settings > ... > Licence
// with Theme the first Appearance group (new package only), every bound pair in the
// card's revert list. PANE_DROP=<property> drops that property on the new side: the
// check must then FAIL (sensitivity proof). Exit 1 on any difference.
"use strict";
const path = require("path");
const fs = require("fs");
const { execFileSync } = require("child_process");
const JSDOM = require(process.env.JSDOM_PATH || path.resolve(__dirname, "..", "..", "..", "scripts", "node_modules", "jsdom")).JSDOM;

const [basePkg, newPkg, capPath] = process.argv.slice(2);
if (!basePkg || !newPkg) { console.error("usage: pane_pairs.cjs <base.pbiviz> <new.pbiviz> [capabilities.json]"); process.exit(2); }

function readPackage(p) {
    const inner = execFileSync("unzip", ["-Z1", p]).toString().split("\n").find(f => f.startsWith("resources/") && f.endsWith(".pbiviz.json"));
    return JSON.parse(execFileSync("unzip", ["-p", p, inner], { maxBuffer: 64 << 20 }).toString());
}

function load(pkg) {
    const res = readPackage(pkg);
    const dom = new JSDOM("<!doctype html><body><div id='v'></div></body>", { pretendToBeVisual: true });
    const { window } = dom; const { document } = window;
    for (const proto of [window.SVGElement.prototype, window.Element.prototype]) {
        proto.getBBox = proto.getBBox || (() => ({ x: 0, y: 0, width: 50, height: 12 }));
        proto.getComputedTextLength = proto.getComputedTextLength || (() => 50);
    }
    window.requestAnimationFrame = cb => setTimeout(cb, 0); window.cancelAnimationFrame = clearTimeout;
    window.matchMedia = window.matchMedia || (() => ({ matches: false, addEventListener() { }, removeEventListener() { }, addListener() { }, removeListener() { } }));
    window.ResizeObserver = window.ResizeObserver || class { observe() { } unobserve() { } disconnect() { } };
    window.IntersectionObserver = window.IntersectionObserver || class { observe() { } unobserve() { } disconnect() { } };
    window.HTMLCanvasElement.prototype.getContext = function () { return new Proxy({}, { get: (t, k) => (k === "measureText" ? () => ({ width: 50 }) : () => ({})) }); };
    window.powerbi = { visuals: { plugins: {} } };
    const sel = { showContextMenu() { return Promise.resolve(); }, registerOnSelectCallback() { }, select: () => Promise.resolve([]), clear: () => Promise.resolve(), getSelectionIds: () => [], hasSelection: () => false, toggleExpandCollapse() { } };
    const idb = { withCategory() { return idb; }, withMeasure() { return idb; }, withSeries() { return idb; }, withMatrixNode() { return idb; }, withTable() { return idb; }, createSelectionId: () => ({ getKey: () => "k", getSelector: () => ({}), equals: () => false, includes: () => false, hasIdentity: () => true }) };
    const host = {
        eventService: { renderingStarted() { }, renderingFinished() { }, renderingFailed() { } },
        createSelectionManager: () => sel, createSelectionIdBuilder: () => idb,
        tooltipService: { enabled: () => true, show() { }, hide() { }, move() { } },
        colorPalette: { isHighContrast: false, foreground: { value: "#000" }, background: { value: "#fff" }, foregroundSelected: { value: "#000" }, backgroundLight: { value: "#eee" }, foregroundNeutralSecondary: { value: "#666" }, foregroundNeutralLight: { value: "#ccc" }, hyperlink: { value: "#00f" }, getColor: () => ({ value: "#118DFF" }) },
        createLocalizationManager: () => ({ getDisplayName: k => { const t = (res.stringResources || {})["en-US"] || {}; return t[k] !== undefined ? t[k] : k; } }),
        persistProperties() { }, applyJsonFilter() { }, launchUrl() { }, displayWarningIcon() { }, fetchMoreData() { return false; },
        licenseManager: { getAvailableServicePlans: () => Promise.resolve({ plans: [], isLicenseUnsupportedEnv: false, isLicenseInfoAvailable: true }), notifyLicenseRequired: () => Promise.resolve(true), notifyFeatureBlocked: () => Promise.resolve(true), clearLicenseNotification: () => Promise.resolve(true) },
        storageService: { get: () => Promise.reject(new Error("none")), set: () => Promise.resolve(0), remove() { } },
        storageV2Service: { get: () => Promise.resolve(undefined), set: () => Promise.resolve(), remove: () => Promise.resolve(), status: () => Promise.resolve(1) },
        locale: "en-AU", allowInteractions: true, hostCapabilities: { allowInteractions: true },
        hostEnv: 1, instanceId: "x", refreshHostData() { }, downloadService: { exportVisualsContent: () => Promise.resolve() },
    };
    new Function("window", "document", "navigator", "globalThis", res.content.js)(window, document, window.navigator, window);
    const plugin = window.powerbi.visuals.plugins[res.visual.guid];
    const root = document.getElementById("v");
    Object.defineProperty(root, "clientWidth", { get: () => 900 }); Object.defineProperty(root, "clientHeight", { get: () => 500 });
    const visual = plugin.create({ element: root, host });
    return { visual, version: res.visual.version, root };
}

const caps = JSON.parse(fs.readFileSync(capPath || path.resolve("capabilities.json"), "utf8"));
const roles = caps.dataRoles || [];

function dataView(objects) {
    const cats = [], vals = [];
    roles.forEach((r, i) => {
        const src = { displayName: r.displayName || r.name, queryName: `T.${r.name}`, roles: { [r.name]: true }, index: i };
        if (r.kind === "Grouping" || r.kind === 0) { src.type = { text: true }; cats.push({ source: src, values: ["Alpha", "Beta", "Gamma"], identity: [{}, {}, {}] }); }
        else { src.type = { numeric: true }; src.isMeasure = true; vals.push({ source: src, values: [12, 30, 7], highlights: undefined }); }
    });
    const columns = cats.map(c => c.source).concat(vals.map(v => v.source));
    const rows = [0, 1, 2].map(k => cats.map(c => c.values[k]).concat(vals.map(v => v.values[k])));
    return {
        metadata: { columns, objects },
        categorical: { categories: cats, values: Object.assign(vals, { grouped: () => [{ values: vals }] }) },
        table: { columns, rows },
        single: vals[0] ? { value: vals[0].values[0] } : undefined,
    };
}

function savedValue(type, flip) {
    if (!type) return undefined;
    if (type.bool) return flip;
    if (type.numeric || type.integer) return 7;
    if (type.text) return flip ? "zz text" : "";
    if (type.fill) return { solid: { color: flip ? "#123456" : "#654321" } };
    if (type.formatting && type.formatting.fontSize) return 13;
    if (type.formatting && type.formatting.alignment) return "center";
    if (type.formatting) return 9;
    if (type.enumeration && type.enumeration.length) return type.enumeration[flip ? type.enumeration.length - 1 : 0].value;
    return undefined;
}
function allObjects(flip) {
    const out = {};
    for (const [obj, def] of Object.entries(caps.objects || {})) {
        out[obj] = {};
        for (const [prop, pd] of Object.entries(def.properties || {})) {
            if (obj === "licence") continue;   // a saved key would change the licence state, not the pane
            const v = savedValue(pd.type, flip); if (v !== undefined) out[obj][prop] = v;
        }
    }
    return out;
}

function walk(model) {
    const pairs = [], uids = [];
    const rec = o => {
        if (!o || typeof o !== "object") return;
        if (Array.isArray(o)) { o.forEach(rec); return; }
        if (typeof o.uid === "string") uids.push(o.uid);
        if (o.descriptor && o.descriptor.objectName && "value" in o)
            pairs.push(`${o.descriptor.objectName}.${o.descriptor.propertyName} ${JSON.stringify(o.descriptor.selector || null)} = ${JSON.stringify(o.value)}`);
        for (const k of Object.keys(o)) if (k !== "revertToDefaultDescriptors") rec(o[k]);
    };
    rec(model.cards);
    const reverts = new Set([].concat(...model.cards.map(c => (c.revertToDefaultDescriptors || []).map(d => `${d.objectName}.${d.propertyName}`))));
    const order = model.cards.map(c => `${c.displayName}:${(c.groups || []).map(g => g.displayName || "").join("|")}`);
    return { pairs, uids, reverts, order };
}

const scenarios = { "no saved objects": {}, "all saved (a)": allObjects(false), "all saved (b)": allObjects(true) };
const drop = process.env.PANE_DROP;
let fails = 0, n = 0, domSame = 0;
const tick = () => new Promise(r => setTimeout(r, 20));
(async () => {
    let lastOrder = "", sizes = [];
    for (const [name, objects] of Object.entries(scenarios)) {
        const runs = [];
        for (const pkg of [basePkg, newPkg]) {
            const v = load(pkg);
            try { v.visual.update({ dataViews: [dataView(objects)], viewport: { width: 900, height: 500 }, type: 2 }); } catch (e) { console.log(`  note: update threw on ${v.version}: ${e.message}`); }
            await tick();
            runs.push(Object.assign(walk(v.visual.getFormattingModel()), { html: v.root.innerHTML }));
        }
        const [a, b] = runs; n++;
        const bp = b.pairs.filter(p => !(drop && p.split(" ")[0].endsWith("." + drop)));
        const count = arr => arr.reduce((m, x) => m.set(x, (m.get(x) || 0) + 1), new Map());
        const ca = count(a.pairs), cb = count(bp);
        const onlyA = [...ca].filter(([k, c]) => (cb.get(k) || 0) < c).map(([k]) => k);
        const onlyB = [...cb].filter(([k, c]) => (ca.get(k) || 0) < c).map(([k]) => k);
        const dup = [...count(b.uids)].filter(([, c]) => c > 1).map(([k]) => k);
        const noRevert = [...new Set(b.pairs.map(p => p.split(" ")[0]))].filter(k => !b.reverts.has(k) && !k.startsWith("licence."));
        const ord = b.order.map(o => o.split(":")[0]);
        const orderOk = ord[0] === "Appearance" && ord[1] === "Chart settings" && ord[ord.length - 1] === "Licence" && /^Appearance:Theme\|/.test(b.order[0]);
        const sameDom = a.html === b.html;
        if (sameDom) domSame++;
        const ok = !onlyA.length && !onlyB.length && !dup.length && !noRevert.length && orderOk;
        if (!ok) fails++;
        sizes.push(a.pairs.length);
        console.log(`${ok ? "PASS" : "FAIL"} ${name}: ${a.pairs.length} base pairs, ${bp.length} new${onlyA.length ? `; only base ${onlyA.slice(0, 3)}` : ""}${onlyB.length ? `; only new ${onlyB.slice(0, 3)}` : ""}${dup.length ? `; dup uids ${dup.slice(0, 3)}` : ""}${noRevert.length ? `; no revert ${noRevert.slice(0, 3)}` : ""}${orderOk ? "" : "; order " + b.order.join(" > ")}`);
        lastOrder = b.order.join(" > ");
    }
    console.log(`ORDER ${lastOrder}`);
    console.log(`DOM: ${domSame}/${n} scenarios render identical HTML`);
    console.log(`PAIRS: ${n - fails}/${n} scenarios bind the same descriptors and values (pairs per model ${Math.min(...sizes)}-${Math.max(...sizes)})`);
    process.exit(fails ? 1 : 0);
})();
