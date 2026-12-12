// 1180.2.4 Many Rows guard (Now vs Then rejected 2026-12-12; same class). Checks src/rowLimit.ts and that
// visual.ts still routes rows through it before drawing. FAIL exits 1, other errors exit 2.
// Usage: node tests/rowlimit-unit.cjs
const fs = require("fs"), path = require("path"), vm = require("vm"), ts = require("typescript");
const SRC = path.resolve(__dirname, "../src");
let mod;
try {
    const code = ts.transpileModule(fs.readFileSync(path.join(SRC, "rowLimit.ts"), "utf8"),
        { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
    const module = { exports: {} };
    vm.runInContext(code, vm.createContext({ module, exports: module.exports }));
    mod = module.exports;
} catch (e) { console.log(`ERROR load: ${e.message}`); process.exit(2); }
const visual = fs.readFileSync(path.join(SRC, "visual.ts"), "utf8");
const strings = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../stringResources/en-US/resources.resjson"), "utf8"));
const range = n => Array.from({ length: n }, (_, i) => i);
const cases = [
    ["limit is at most 1000", () => mod.ROW_RENDER_LIMIT > 0 && mod.ROW_RENDER_LIMIT <= 1000],
    ["below the limit: same array, not limited", () => { const a = range(12); const r = mod.limitRows(a); return r.rows === a && r.total === 12 && !r.limited; }],
    ["at the limit: not limited", () => { const r = mod.limitRows(range(mod.ROW_RENDER_LIMIT)); return !r.limited && r.rows.length === mod.ROW_RENDER_LIMIT; }],
    ["30000 rows: first LIMIT kept in order", () => { const r = mod.limitRows(range(30000)); return r.limited && r.total === 30000 && r.rows.length === mod.ROW_RENDER_LIMIT && r.rows[0] === 0 && r.rows[r.rows.length - 1] === mod.ROW_RENDER_LIMIT - 1; }],
    ["visual.ts limits rows after the sort, then builds full series", () => { const s = visual.indexOf("rows.sort((a, b) => {"), i = visual.indexOf("limitRows(rows, rowLimitFor(bucketCount))"), f = visual.indexOf("row.sparklineValues = series;"); return s > 0 && i > s && f > i && !/Array\.from\(\{ length: bucketCount \}/.test(visual); }],
    ["rows x buckets bounded", () => mod.rowLimitFor(12) === mod.ROW_RENDER_LIMIT && mod.rowLimitFor(1000) === mod.ROW_RENDER_LIMIT && mod.rowLimitFor(30000) * 30000 <= mod.CELL_RENDER_BUDGET && mod.rowLimitFor(1e9) === 1],
    ["visual.ts announces the limit", () => /if \(rowLimitNotice\)/.test(visual) && visual.includes("\"Visual_RowLimit\"")],
    ["notice string exists with both counts", () => typeof strings.Visual_RowLimit === "string" && strings.Visual_RowLimit.includes("{0}") && strings.Visual_RowLimit.includes("{1}")],
];
let fail = 0;
for (const [name, fn] of cases) { let ok = false; try { ok = !!fn(); } catch (e) { console.log(`  error ${name}: ${e.message}`); } console.log(`${ok ? "PASS" : "FAIL"} ${name}`); if (!ok) fail++; }
console.log(`${cases.length - fail}/${cases.length} passed`);
process.exit(fail ? 1 : 0);
