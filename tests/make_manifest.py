#!/usr/bin/env python3
"""Write tests/baselines/manifest.json for a directory of rendered baseline cases."""
import hashlib, json, subprocess, sys
from pathlib import Path
import importlib.metadata as md

base = Path(sys.argv[1])
pngs_control = sys.argv[2] == 'true'
kind = sys.argv[3] if len(sys.argv) > 3 else 'legacy-baseline'
repo = base.resolve().parents[1]
run = lambda *a: subprocess.run(a, capture_output=True, text=True, cwd=repo).stdout.strip()
doms = sorted((base / 'dom').glob('*.txt'))
manifest = {
    'kind': kind,
    'sourceCommit': run('git', 'rev-parse', 'HEAD'),
    'pbivizVersion': run('pbiviz', '--version').splitlines()[-1] if run('pbiviz', '--version') else None,
    'chrome': run('google-chrome', '--version'),
    'playwright': md.version('playwright'),
    'pngsAreControl': pngs_control,
    'cases': [p.stem for p in doms],
    'domSha256': {p.stem: hashlib.sha256(p.read_bytes()).hexdigest() for p in doms},
}
(base / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
print(len(doms), 'dom files;', manifest['chrome'], manifest['pbivizVersion'], manifest['playwright'])
