// Builds ONLY this visual into a browser bundle for the test harness.
// Output goes outside the repo ($ST_OUT, default /tmp/st-cycle-harness) so eslint, git and
// the .pbiviz package never see it. TypeScript runs with noEmitOnError:false, so a successful
// build here is NOT a typecheck: run `npx tsc --noEmit -p tsconfig.json` separately.
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');
const { createRequire } = require('module');

const repoRoot = path.resolve(__dirname, '..');
const toolchain = path.join(execSync('npm root -g').toString().trim(), 'powerbi-visuals-tools');
const toolRequire = createRequire(path.join(toolchain, 'package.json'));
const ts = toolRequire('typescript');
const webpack = toolRequire('webpack');
const outputRoot = path.resolve(process.env.ST_OUT || '/tmp/st-cycle-harness');

async function build() {
    const sourceRoot = path.join(repoRoot, 'src');
    const entry = path.join(sourceRoot, 'visual.ts');
    const emitted = new Map();
    const program = ts.createProgram([entry], {
        target: ts.ScriptTarget.ES2020,
        module: ts.ModuleKind.ESNext,
        moduleResolution: ts.ModuleResolutionKind.NodeJs,
        skipLibCheck: true,
        esModuleInterop: true,
        allowSyntheticDefaultImports: true,
        noEmitOnError: false,
    });
    program.emit(undefined, (filename, contents, bom, onError, sources) => {
        for (const source of sources || []) emitted.set(source.fileName, contents);
    });
    const cache = path.join(outputRoot, 'compiled');
    fs.rmSync(cache, { recursive: true, force: true });
    fs.mkdirSync(cache, { recursive: true });
    const moduleMap = {};
    for (const [filename, contents] of emitted) {
        if (!filename.startsWith(sourceRoot + path.sep)) continue;
        const destination = path.join(cache, path.relative(sourceRoot, filename) + '.js');
        fs.mkdirSync(path.dirname(destination), { recursive: true });
        fs.writeFileSync(destination, contents);
        moduleMap[filename] = destination;
    }
    const mapPath = path.join(cache, 'modules.json');
    fs.writeFileSync(mapPath, JSON.stringify(moduleMap));
    const output = path.join(outputRoot, 'bundle');
    const configuration = {
        mode: 'none',
        entry,
        context: repoRoot,
        devtool: false,
        cache: false,
        output: { path: output, filename: 'visual.js', library: { name: 'ReviewVisual', type: 'window' } },
        resolve: { extensions: ['.ts', '.js', '.json'], fullySpecified: false, modules: [path.join(repoRoot, 'node_modules')] },
        resolveLoader: { modules: [path.join(toolchain, 'node_modules')] },
        module: { rules: [
            { test: /\.ts$/, exclude: /node_modules|\.claude/, use: [{ loader: path.join(__dirname, 'source-loader.cjs'), options: { mapPath } }] },
            { test: /\.less$/, use: [path.join(__dirname, 'style-loader.cjs')] },
            { test: /\.(woff2?|ttf|svg|png|jpg)$/, type: 'asset/inline' },
            { test: /\.m?js$/, resolve: { fullySpecified: false } },
        ] },
        performance: { hints: false },
        infrastructureLogging: { level: 'error' },
    };
    await new Promise((resolve, reject) => {
        webpack(configuration, (error, stats) => {
            if (error) return reject(error);
            if (stats.hasErrors()) return reject(new Error(stats.toString({ all: false, errors: true })));
            resolve();
        });
    });
    let head = 'not-a-git-checkout';  // tests/pane_check.py builds a git-archive copy of main
    try { head = execSync('git rev-parse HEAD', { cwd: repoRoot, stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim(); } catch { /* archive copy */ }
    const manifest = JSON.parse(fs.readFileSync(path.join(repoRoot, 'pbiviz.json'), 'utf8'));
    fs.writeFileSync(path.join(output, 'identity.json'), JSON.stringify({ head, version: manifest.visual.version, ownModules: emitted.size }, null, 2));
    console.log(JSON.stringify({ head, version: manifest.visual.version, modules: emitted.size, output }));
}

build().catch(error => { console.error(error); process.exitCode = 1; });
