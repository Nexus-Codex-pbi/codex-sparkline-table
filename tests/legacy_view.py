"""The one legacy view every DOM comparison against an older reference goes through (fix round 2).

tests/legacy_compare.py (control.sh, legacy_parity.py) and tests/padding_tests.py compare a head render with an
older DOM through the registered deltas in tests/registered_deltas.json:
  kind 'dom'        an inverse transform (tests/normalize.js stLegacyView) undoes one registered structural change
  kind 'dom-lines'  a registered change no transform can undo (a different calculation or a different colour):
                    in a listed case every differing line, on either side, must match one of the group's 'lines'
                    patterns, after the group's 'swaps' (exact substitutions of the registered new value by the old
                    one, each on lines matching its own pattern) are applied to the head's lines, and after its
                    'masks' (a registered paint, e.g. a default mark colour, replaced by a fixed token on lines of
                    one shape, on BOTH sides) are applied, so geometry and every other attribute still compare.
fxbg_tests.py K03 and shared2_tests.py use this module so a registered delta is honoured there too and anything
else still fails.

Which groups apply depends on the reference: a group whose 'introduced' commit is already in the reference build
(git merge-base --is-ancestor) is part of that build's own output, so its transform must NOT run (shared2's
d725a56 already has the split grid; fxbg's fa75f30 does not).

A dom-lines group lists the cases it covers as legacy render names ('cases', read by legacy_compare.py) and, for
the other suites, as 'keys': regular expressions searched in the caller's key '<suite>:<case label>'. A group
excuses nothing outside its listed cases and keys.

ST_LEGACY_PLANT (tests only, never shipped) plants an unregistered change in the head's DOM text before the
comparison, to prove the view is not a blanket pass:
  text    the first total or value text line gains a trailing '9'
  stroke  the first rgba(...) stroke on a sparkline path moves by one in its blue channel
"""
import difflib
import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def registry():
    return json.loads((HERE / 'registered_deltas.json').read_text())


@lru_cache(maxsize=None)
def _in_build(commit, base):
    """True when `commit` is already part of the build `base` (so its change is in the reference output)."""
    r = subprocess.run(['git', '-C', str(REPO), 'merge-base', '--is-ancestor', commit, base], capture_output=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(f'git merge-base {commit} {base}: {r.stderr.decode()[-200:]}')
    return r.returncode == 0


def groups_since(base=None, kinds=('dom', 'dom-lines')):
    """The registered DOM groups whose change is NOT in the reference build `base` (all of them when base is None)."""
    out = []
    for g in registry()['groups']:
        if g.get('kind') not in kinds:
            continue
        if base and g.get('introduced') and _in_build(g['introduced'], base):
            continue
        out.append(g)
    return out


def transforms(base=None):
    """stLegacyView's argument: the inverse transforms of the 'dom' groups that apply against `base`."""
    return [{'id': g['transform'], **{k: g[k] for k in ('text', 'restore') if k in g}}
            for g in groups_since(base, ('dom',))]


def view(page, base=None):
    """The head page's DOM through the legacy view for reference `base`: (dom text, fired counts)."""
    r = page.evaluate('t => stLegacyView(t)', transforms(base))
    return plant(r['dom']), r['fired']


def plant(dom):
    mode = os.environ.get('ST_LEGACY_PLANT')
    if not mode:
        return dom
    lines = dom.split('\n')
    for i, ln in enumerate(lines):
        s = ln.strip()
        if mode == 'text' and re.match(r'^"[$−\-]?[\d$][^"]*"$', s):
            lines[i] = ln[:-1] + '9"'
            break
        if mode == 'stroke' and s.startswith('<path ') and 'fill="none"' in s:
            m = re.search(r'stroke="rgba\((\d+),(\d+),(\d+),', ln)
            if m:
                blue = int(m.group(3))
                lines[i] = ln[:m.start(3)] + str(blue + 1 if blue < 255 else blue - 1) + ln[m.end(3):]
                break
    return '\n'.join(lines)


def _bad_lines(ref_lines, got_lines, patterns):
    bad = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ref_lines, got_lines, autojunk=False).get_opcodes():
        if tag != 'equal':
            bad += [ln for ln in ref_lines[i1:i2] + got_lines[j1:j2] if not any(p.search(ln.strip()) for p in patterns)]
    return bad


def apply_swaps(lines, swaps):
    out = []
    for ln in lines:
        shape = ln.strip()  # every swap's line pattern is matched against the head's own line
        for sw in swaps:
            if re.search(sw['line'], shape):
                ln = ln.replace(sw['from'], sw['to'])
        out.append(ln)
    return out


def apply_masks(lines, masks):
    """Masks (both sides): on a line of the mask's shape, every match of its pattern becomes its fixed text, so
    the line must still match the reference in everything else (geometry, attributes, order)."""
    out = []
    for ln in lines:
        shape = ln.strip()
        for mk in masks:
            if re.search(mk['line'], shape):
                ln = re.sub(mk['pattern'], mk['with'], ln)
        out.append(ln)
    return out


def explain(ref, got, key, base=None):
    """Compare a reference DOM with the head's legacy-view DOM for the case `key` ('<suite>:<label>').
    Returns (verdict, group, detail): ('identical', None, ''), ('explained', group name, ''), or
    ('unexplained', None, first offending lines)."""
    if ref == got:
        return 'identical', None, ''
    ra, rb = ref.splitlines(), got.splitlines()
    first_bad = None
    for g in groups_since(base, ('dom-lines',)):
        if not any(re.search(k, key) for k in g.get('keys', [])):
            continue
        pats = [re.compile(x) for x in g.get('lines', [])]
        masks = g.get('masks', [])
        bad = _bad_lines(apply_masks(ra, masks), apply_masks(apply_swaps(rb, g.get('swaps', [])), masks), pats)
        if not bad:
            return 'explained', g['name'], ''
        first_bad = first_bad or (g['name'], bad)
    if first_bad is None:
        first_bad = (None, _bad_lines(ra, rb, []))
    name, bad = first_bad
    return 'unexplained', None, (f'[{name}] ' if name else '') + ' | '.join(x.strip()[:160] for x in bad[:2])


def same(ref, got, key, base=None):
    return explain(ref, got, key, base)[0] != 'unexplained'
