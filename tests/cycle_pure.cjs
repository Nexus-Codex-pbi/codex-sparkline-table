// Transpiles the pure Cycle module (src/cycle.ts) to CommonJS in $ST_OUT/pure and evaluates a batch of calls
// read as JSON from stdin:
//   [{"fn": "buildCycleModel", "args": [...]}, ...]  ->  [{"ok": true, "value": ...} | {"ok": false, "error": "..."}]
// Tagged strings decode to the JS values JSON cannot carry ('@@undef', '@@NaN', '@@Inf', '@@-Inf', '@@MAX',
// '@@-MAX', '@@date:2026-01-01' -> UTC midnight Date). buildCycleModel's labelOf is supplied here: String(raw),
// or the ISO date for a Date. Non-finite numbers in results come back as '@@Infinity' / '@@NaN' strings.
// Expected values never come from this module: tests/cycle_reference.py computes them independently.
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');
const { createRequire } = require('module');

const repo = path.resolve(__dirname, '..');
const toolchain = path.join(execSync('npm root -g').toString().trim(), 'powerbi-visuals-tools');
const ts = createRequire(path.join(toolchain, 'package.json'))('typescript');
const out = path.join(path.resolve(process.env.ST_OUT || '/tmp/st-cycle-harness'), 'pure');
fs.mkdirSync(out, { recursive: true });
const source = fs.readFileSync(path.join(repo, 'src', 'cycle.ts'), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
fs.writeFileSync(path.join(out, 'cycle.js'), js);
const cycle = require(path.join(out, 'cycle.js'));

const TAGS = { '@@undef': undefined, '@@Inf': Infinity, '@@-Inf': -Infinity, '@@NaN': NaN, '@@MAX': Number.MAX_VALUE, '@@-MAX': -Number.MAX_VALUE, '@@false': false, '@@true': true };
const decode = v => {
    if (Array.isArray(v)) return v.map(decode);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, decode(x)]));
    if (typeof v === 'string' && v.startsWith('@@date:')) return new Date(v.slice(7) + 'T00:00:00Z');
    const local = typeof v === 'string' && /^@@(local|isolocal|epochlocal):(\d{4})-(\d{2})-(\d{2})$/.exec(v);
    if (local) { const d = new Date(Number(local[2]), Number(local[3]) - 1, Number(local[4])); return local[1] === 'local' ? d : local[1] === 'isolocal' ? d.toISOString() : d.getTime(); }
    return typeof v === 'string' && v in TAGS ? TAGS[v] : v;
};
const labelOf = raw => raw instanceof Date ? raw.toISOString().slice(0, 10) : String(raw);
// {"repeat": {"value": x, "count": n}} expands to n copies (large-input cases without a huge stdin)
const expand = v => {
    if (Array.isArray(v)) return v.flatMap(x => (x && typeof x === 'object' && x.repeat) ? new Array(x.repeat.count).fill(x.repeat.value) : [expand(x)]);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, expand(x)]));
    return v;
};

const calls = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = calls.map(call => {
    try {
        const args = decode(expand(call.args));
        // call.label 'format': dates print in the column's format string (src/cycle.ts formatDateText, en-US),
        // the way visual.ts labels them; default: the ISO day, for the reference comparisons
        if (call.fn === 'buildCycleModel') args.push(call.label === 'format'
            ? (raw, col) => raw instanceof Date ? cycle.formatDateText(raw, col && col.format, 'en-US') : String(raw) : labelOf);
        let value = cycle[call.fn](...args);
        // the model carries the input columns (huge for cap cases): drop them from the reply
        if (value && value.model && value.model.roles) value = Object.assign({}, value, { model: Object.assign({}, value.model, { roles: { seriesSource: value.model.roles.seriesSource, rowIndex: value.model.roles.rowIndex, bucketIndex: value.model.roles.bucketIndex, valueIndex: value.model.roles.valueIndex } }) });
        if (value && value.roles && value.ok === false) value = Object.assign({}, value, { roles: undefined });
        if (call.fn === 'validateRoles' && value.ok) value = { ok: true, roles: { seriesSource: value.roles.seriesSource, rowIndex: value.roles.rowIndex, bucketIndex: value.roles.bucketIndex, valueIndex: value.roles.valueIndex } };
        return { ok: true, value };
    } catch (e) {
        return { ok: false, error: String(e && e.stack || e) };
    }
});
process.stdout.write(JSON.stringify(results, (k, v) => {
    if (typeof v === 'number' && !Number.isFinite(v)) return `@@${v}`;
    if (k === 'raw' && typeof v === 'string' && /^\d{4}-\d\d-\d\dT/.test(v)) return '@@date:' + v.slice(0, 10);
    return v;
}));
