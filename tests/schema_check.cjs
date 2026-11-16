// P2: capabilities.json against main. Roles count, mappings deep-equal, objects +2 exactly (cycleSettings, and
// contentPadding since 2026-11-16), every
// pre-existing object deep-equal, every non-objects top-level key deep-equal; then ajv against the
// installed API schema. Usage: node tests/schema_check.cjs [baseRef=<base sha>]. The default is the base commit
// of feat/cycle-plot BY SHA (main 65abcf8 at branch time), so a moved or missing local `main` cannot change it.
const { execSync } = require('child_process');
const path = require('path');
const assert = require('assert');
const repo = path.resolve(__dirname, '..');
const BASE_SHA = '65abcf8e34b4f9309a9c1d401f4027fbb2317b70';
const ref = process.argv[2] || BASE_SHA;
const before = JSON.parse(execSync(`git show ${ref}:capabilities.json`, { cwd: repo }).toString());
const after = require(path.join(repo, 'capabilities.json'));
const same = (a, b) => { try { assert.deepStrictEqual(a, b); return true; } catch { return false; } };
const added = Object.keys(after.objects).filter(k => !(k in before.objects));
const removed = Object.keys(before.objects).filter(k => !(k in after.objects));
const changed = Object.keys(before.objects).filter(k => k in after.objects && !same(before.objects[k], after.objects[k]));
const topChanged = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(k => k !== 'objects' && !same(before[k], after[k]));
console.log(`dataRoles ${before.dataRoles.length} -> ${after.dataRoles.length}; dataRoles deep-equal ${same(before.dataRoles, after.dataRoles)}`);
console.log(`dataViewMappings deep-equal ${same(before.dataViewMappings, after.dataViewMappings)}`);
console.log(`objects ${Object.keys(before.objects).length} -> ${Object.keys(after.objects).length}; added [${added.join(',')}]; removed [${removed.join(',')}]; pre-existing changed [${changed.join(',')}]`);
console.log(`other top-level keys changed [${topChanged.join(',')}]`);
const Ajv = require(path.join(repo, 'node_modules', 'ajv'));
const ajv = new (Ajv.default || Ajv)({ strict: false, allErrors: true, logger: false });
const schema = require(path.join(repo, 'node_modules', 'powerbi-visuals-api', 'schema.capabilities.json'));
const valid = ajv.validate(schema, after);
console.log(`ajv valid ${valid}; errors ${JSON.stringify(ajv.errors)}`);
process.exitCode = (after.dataRoles.length === before.dataRoles.length && same(before.dataViewMappings, after.dataViewMappings)
    && added.length === 2 && added.includes('cycleSettings') && added.includes('contentPadding') && removed.length === 0 && changed.length === 0 && topChanged.length === 0 && valid) ? 0 : 1;
