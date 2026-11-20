// Shared-code round 2, rule 3 (scaling commas): evaluates formatModelNumber from src/shared/numberFormat.ts at the
// working tree, or at a git revision, for a batch of [value, format] pairs read as JSON from stdin, and prints a
// JSON array of the outputs (an exception prints "ERR <message>").
//   echo '[[12345, "#,0,"]]' | node tests/shared2_format.cjs [REV]
// Expected values never come from this module: tests/shared2_tests.py holds them as literals measured with
// Microsoft's powerbi-visuals-utils-formattingutils (and re-measures them with --oracle DIR when given).
const fs = require('fs');
const path = require('path');
const { execSync, execFileSync } = require('child_process');
const { createRequire } = require('module');

const repo = path.resolve(__dirname, '..');
const toolchain = path.join(execSync('npm root -g').toString().trim(), 'powerbi-visuals-tools');
const ts = createRequire(path.join(toolchain, 'package.json'))('typescript');
const rev = process.argv[2];
const source = rev
    ? execFileSync('git', ['-C', repo, 'show', `${rev}:src/shared/numberFormat.ts`]).toString()
    : fs.readFileSync(path.join(repo, 'src', 'shared', 'numberFormat.ts'), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
const outDir = path.join(path.resolve(process.env.ST_OUT || '/tmp/st-cycle-harness'), 'pure');
fs.mkdirSync(outDir, { recursive: true });
const file = path.join(outDir, `numberFormat-${(rev || 'tree').replace(/[^\w.-]/g, '_')}-${process.pid}.js`);
fs.writeFileSync(file, js);
const mod = { exports: require(file) };
fs.unlinkSync(file);
const pairs = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = pairs.map(([v, f]) => {
    try { return mod.exports.formatModelNumber(v, f, 'en-US'); } catch (e) { return 'ERR ' + String(e && e.message || e).slice(0, 120); }
});
process.stdout.write(JSON.stringify(out));
