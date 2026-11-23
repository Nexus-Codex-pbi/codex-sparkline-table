#!/usr/bin/env python3
"""Compare a legacy-view render run (tests/render.py --legacy-view) with a reference DOM set, under the
registered deltas (tests/registered_deltas.json). Desktop fix round 2.

  python3 tests/legacy_compare.py REF_DIR RUN_DIR LABEL [--png]

REF_DIR holds dom/<case>.txt (tests/baselines, or a main render); RUN_DIR holds the head run's dom/, png/ and
results.json (with the per-case 'fired' counts stLegacyView recorded). Verdict per case:
  identical    the legacy view equals the reference line for line
  UNEXPLAINED  it does not: a change no registered transform undoes
  UNREGISTERED a transform fired in a case outside its group's scope
Groups of kind 'dom-lines' (fix round 1) cover a change no DOM transform can undo because it is a different
calculation, not a different structure (exact totals and changes on the extreme legacy fixture): in a listed case
every line that differs from the reference, on either side, must match one of the group's 'lines' patterns, and
the case must differ (else STALE). A listed case whose differing lines all match is EXPLAINED by that group; any
other differing line leaves it UNEXPLAINED, and the patterns excuse nothing outside the listed cases.
Groups of kind 'dom-props' (sweep 2, 2026-11-23) cover a change confined to ONE property value inside a line (the
table's min-width; Chrome's serialisation of color-mix()): each 'subs' {find, replace} regex is applied to every line
of the reference AND the run before they are compared, so only that property's value is masked and any other change
in the same line, or in any other line, still shows. A case equal only after the subs is EXPLAINED by the groups whose
subs changed a line in it; a dom-lines case is checked on the substituted text. A dom-lines case is checked against
the union of the patterns of every dom-lines group that lists it (a case two registered changes both touch, such as
the narrow extreme fixture under F1 and T1); each group whose patterns matched at least one differing line fires.
Per group: STALE when it fired in none of its listed cases that this run rendered (or, for the
every-table-render scope, in no case at all).
Prints "LEGACY <label>: N/M identical through the legacy view (raw identical R); U unexplained; G unregistered;
S stale; F render findings; png identical P/M" and exits 1 on any unexplained, unregistered, stale or finding.
"""
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent


def registry_explains(name, ref_text, run_text):
    """The registered dom-props / dom-lines groups that explain every difference between a reference DOM and a
    legacy-view DOM of case `name` (the same rules as main(): props masked on both sides, then every differing line
    must match a pattern of a dom-lines group that lists the case), or None when a difference is left unexplained.
    Used by cycle_tests.py B01/B02 so a legacy Table compare honours the same registry as the control (sweep 2)."""
    if ref_text == run_text:
        return []
    reg = json.loads((HERE / 'registered_deltas.json').read_text())
    hit = set()

    def masked(lines):
        out = []
        for ln in lines:
            for g in reg['groups']:
                if g.get('kind') != 'dom-props' or (g['scope'] == 'listed' and name not in g['cases']):
                    continue
                for x in g['subs']:
                    new = re.sub(x['find'], x['replace'], ln)
                    if new != ln:
                        hit.add(g['name'])
                        ln = new
            out.append(ln)
        return out
    ra, rb = masked(ref_text.splitlines()), masked(run_text.splitlines())
    if ra == rb:
        return sorted(hit)
    pats = [(g['name'], re.compile(x)) for g in reg['groups'] if g.get('kind') == 'dom-lines' and name in g['cases'] for x in g['lines']]
    matched = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ra, rb, autojunk=False).get_opcodes():
        if tag != 'equal':
            for ln in ra[i1:i2] + rb[j1:j2]:
                m = {gn for gn, p in pats if p.search(ln.strip())}
                if not m:
                    return None
                matched |= m
    return sorted(hit | matched)


def main():
    ref, run, label = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    png = '--png' in sys.argv
    reg = json.loads((HERE / 'registered_deltas.json').read_text())
    groups = [g for g in reg['groups'] if g.get('kind') == 'dom']
    line_groups = [g for g in reg['groups'] if g.get('kind') == 'dom-lines']
    prop_groups = [g for g in reg['groups'] if g.get('kind') == 'dom-props']
    # desk5: kind 'png' names a pixel class with no DOM line of its own; a listed case may differ ONLY inside the
    # group's region (region 'cut-row-band': from the bottom of the body's last whole row in view, minus 1 px of
    # antialias, down to the image bottom, across the card). Counted as "png class <name>" in the summary.
    png_groups = [g for g in reg['groups'] if g.get('kind') == 'png']
    prop_subs = [(g, [(re.compile(x['find']), x['replace']) for x in g['subs']]) for g in prop_groups]

    def masked(lines, n, hit):
        out = []
        for ln in lines:
            for g, subs in prop_subs:
                if g['scope'] == 'listed' and n not in g['cases']:
                    continue
                for rx, rep in subs:
                    new = rx.sub(rep, ln)
                    if new != ln:
                        hit.add(g['name'])
                        ln = new
            out.append(ln)
        return out
    results = {r['case']: r for r in json.loads((run / 'results.json').read_text())}
    names = sorted(results)
    identical, raw_identical, png_same, png_clipped, png_unexplained = 0, 0, 0, 0, []
    png_join, png_message = 0, 0
    png_class = {}
    unexplained, unregistered, findings = [], [], []
    fired_in = {g['name']: [] for g in groups + line_groups + prop_groups}
    props_explained = []
    explained = []
    for n in names:
        r = results[n]
        if r.get('exception') or r.get('pageErrors') or r.get('renderingFailed') or not r.get('started') or r.get('finished') != r.get('started'):
            findings.append(n)
        a, b = ref / 'dom' / f'{n}.txt', run / 'dom' / f'{n}.txt'
        if not a.exists():
            findings.append(f'{n} (no reference)')
            continue
        if b.exists() and a.read_bytes() == b.read_bytes():
            identical += 1
        else:
            hit = set()
            ra = masked(a.read_text().splitlines(), n, hit) if b.exists() else []
            rb = masked(b.read_text().splitlines(), n, hit) if b.exists() else None
            covering = [g for g in line_groups if n in g['cases']] if b.exists() else []
            ok_groups = []
            if b.exists() and ra == rb:
                # equal once the registered property values are masked: explained by the groups whose subs fired
                props_explained.append(n)
                for gname in hit:
                    fired_in[gname].append(n)
            else:
                if covering:
                    pats = [(g['name'], re.compile(x)) for g in covering for x in g['lines']]
                    bad, matched = [], set()
                    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ra, rb, autojunk=False).get_opcodes():
                        if tag != 'equal':
                            for ln in ra[i1:i2] + rb[j1:j2]:
                                m = {gn for gn, p in pats if p.search(ln.strip())}
                                if m:
                                    matched |= m
                                else:
                                    bad.append(ln)
                    if not bad:
                        ok_groups = [g for g in covering if g['name'] in matched]
                if ok_groups:
                    explained.append(n)
                    for g in ok_groups:
                        fired_in[g['name']].append(n)
                    for gname in hit:
                        fired_in[gname].append(n)
                else:
                    unexplained.append(n)
        fired = r.get('fired') or {}
        if r.get('rawDomSha256') == hashlib.sha256(a.read_bytes()).hexdigest():
            raw_identical += 1
        for g in groups:
            if fired.get(g['transform']):
                fired_in[g['name']].append(n)
                if g['scope'] == 'listed' and n not in g['cases']:
                    unregistered.append(f'{n} ({g["name"]})')
        if png:
            pa, pb = ref / 'png' / f'{n}.png', run / 'png' / f'{n}.png'
            if pa.exists() and pb.exists() and pa.read_bytes() == pb.read_bytes():
                png_same += 1
            else:
                # D1's only pixel change: main let a wide table run through the right padding to the card edge and
                # a part row run to the card's bottom edge; the body box now clips both. Pixels may differ ONLY
                # right of the body box when it overflows sideways, or below it when it overflows downward.
                box = r.get('bodyBox')
                d = ImageChops.difference(Image.open(pa).convert('RGB'), Image.open(pb).convert('RGB')) if pa.exists() and pb.exists() else None
                ok = False
                message_groups = [g for g in groups if g['scope'] == 'listed' and fired.get(g['transform']) and n in g['cases']]
                if n in explained:
                    # a dom-lines case: its pixels follow its DOM, which was checked line class by line class above
                    message_groups = [True]
                # fix round 1: a registered colour change (group flag pngFollowsDom) that fired in a case whose DOM
                # is identical through the legacy view: its pixels follow that DOM (the inverse transform restored
                # exactly the changed paint attributes, so nothing else in the DOM moved)
                # desk5: "identical through the legacy view" includes a DOM equal once the registered dom-props
                # values are masked (T1b's table min-width, 33527c8, sits on every Table render's <table> line)
                if b.exists() and (a.read_bytes() == b.read_bytes() or n in props_explained) and any(
                        g.get('pngFollowsDom') and fired.get(g['transform']) for g in groups):
                    message_groups = [True]
                band_groups = [g for g in png_groups if n in g['cases']]
                if not message_groups and band_groups and d is not None and box and box.get('lastWholeBottom') is not None:
                    top = max(0, int(box['lastWholeBottom']) - 1)
                    if d.crop((0, 0, d.size[0], top)).getbbox() is None:
                        for g in band_groups:
                            png_class[g['name']] = png_class.get(g['name'], 0) + 1
                        continue
                if message_groups:
                    # D4 / D5 change the message itself; their DOM is checked line for line above
                    png_message += 1
                    continue
                if d is not None and box:
                    w, h = d.size
                    keep = d.crop((0, 0, int(box['right']) if box['hOverflow'] else w, int(box['bottom']) if box['vOverflow'] else h))
                    # The header's 2 px bottom border, where the top-left corner accent's glow reaches it: in the
                    # single table that border was painted in the table's background layer, under the accent and its
                    # glow; it now belongs to the header box, which stacks above them (as the sticky thead's cells
                    # always did). Allowed only inside the border's two pixel rows and left of the accent's right
                    # edge plus its 16 px glow reach.
                    hb, acc = box.get('headBottom'), box.get('accentRight')
                    join = []
                    bb = keep.getbbox() or (0, 0, 0, 0)
                    for y in range(bb[1], bb[3]):
                        for x in range(bb[0], bb[2]):
                            px = keep.getpixel((x, y))
                            if px != (0, 0, 0):
                                join.append((x, y, max(px)))
                    ok = all(hb is not None and acc is not None and hb - 2 <= y < hb and x < acc for x, y, _ in join)
                    if ok and join:
                        png_join += 1
                    elif ok:
                        png_clipped += 1
                if not ok:
                    png_unexplained.append(n)
    stale = []
    for g in groups + line_groups + prop_groups:
        if g.get('scope') == 'every-table-render':
            if not fired_in[g['name']]:
                stale.append(g['name'])
        else:
            listed = [c for c in g['cases'] if c in results]
            missing = [c for c in listed if c not in fired_in[g['name']]]
            if missing:
                stale.append(f'{g["name"]} (did not fire in {missing})')
    by_group = {k: len(v) for k, v in fired_in.items()}
    print(f'LEGACY {label}: {identical}/{len(names)} identical through the legacy view (raw identical {raw_identical}); '
          f'{len(explained)} explained by dom-lines groups; {len(props_explained)} explained by dom-props groups alone; {len(unexplained)} unexplained; {len(unregistered)} unregistered; {len(stale)} stale; {len(findings)} render findings'
          + (f'; png identical {png_same}/{len(names)}, differing only past the body clip {png_clipped}, only on the header border under the corner accent {png_join}, message cases {png_message}, png class {png_class or 0}, unexplained {len(png_unexplained)}' if png else '') + f'; transforms fired by group {by_group}')
    for n in unexplained[:30]:
        print('  UNEXPLAINED', n)
    for n in unregistered[:30]:
        print('  UNREGISTERED', n)
    for n in png_unexplained[:30]:
        print('  PNG-UNEXPLAINED', n)
    for n in stale:
        print('  STALE', n)
    for n in findings[:30]:
        print('  FINDING', n)
    sys.exit(1 if unexplained or unregistered or stale or findings or png_unexplained else 0)


if __name__ == '__main__':
    main()
