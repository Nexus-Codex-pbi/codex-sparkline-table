"""tests/legacy_view.explain() unit (fix round 3, R3g; written in fix round 2 as mutant M25's catcher).

explain() must call a value-text change 'unexplained' even when the case key IS matched by a registered dom-lines
group whose lines do not cover it (the suite's own plants are caught on the no-group path, so they cannot see a
group that waves every line through). A positive control checks that a line the group does register is explained.

  python3 tests/lv_unit.py      (no build, no browser)
Prints "LVUNIT PASS" or "LVUNIT FAIL"; exit 0 only when both hold."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import legacy_view as L  # noqa: E402

KEY = 'shared2:table light page T0'   # matched by F7-body-height-not-floored
BASE = 'd725a56'                        # shared2's PRE_SHA
groups = [g for g in L.groups_since(BASE, ('dom-lines',)) if any(re.search(k, KEY) for k in g.get('keys', []))]
if not groups:
    print('LVUNIT FAIL: no dom-lines group matches the key, so this unit cannot see a group that explains too much')
    sys.exit(1)
ref = '<div>\n<td class="measure-cell">$308,000</td>\n</div>'
got = '<div>\n<td class="measure-cell">$308,0009</td>\n</div>'
v1 = L.explain(ref, got, KEY, BASE)
print('LV value change on a group-matched key:', v1[0], v1[1], v1[2][:120], '| groups matching:', [g['name'] for g in groups])
# positive control: the body height line F7 registers may differ
ref2 = '<div>\n<div class="st-table-body" style="height: 160px; flex: 0 0 auto;">\n</div>'
got2 = '<div>\n<div class="st-table-body" style="height: 160.5px; flex: 0 0 auto;">\n</div>'
v2 = L.explain(ref2, got2, KEY, BASE)
print('LV registered body-height change on the same key:', v2[0], v2[1])
ok = v1[0] == 'unexplained' and v2[0] == 'explained'
print('LVUNIT', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
