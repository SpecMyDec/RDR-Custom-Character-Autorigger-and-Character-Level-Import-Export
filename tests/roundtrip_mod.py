# Byte exact round trip of every binary model under a folder, and what the header totals and trailer would be if
# derived instead of kept: python roundtrip_mod.py <dir>
import os, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import mod  # noqa: E402

root = sys.argv[1]
res = Counter()
examples = {}
for dp, _, fs in os.walk(root):
    for f in fs:
        if not f.endswith(('.mod', '.xmod')):
            continue
        p = os.path.join(dp, f)
        data = open(p, 'rb').read()
        if not data.startswith(b'version: 2'):
            continue
        v = data[9:13].decode()
        try:
            m = mod.read(data)
        except Exception as e:
            res[(v, 'read error')] += 1
            examples.setdefault((v, 'read error'), (f, repr(e)[:90]))
            continue
        exact = mod.write(m) == data
        res[(v, 'exact' if exact else 'DIFFERS')] += 1
        if not exact:
            examples.setdefault((v, 'DIFFERS'), f)
        # would deriving the header totals and the trailer reproduce the file too?
        if m.header_totals == mod.derived_totals(m):
            res[(v, 'totals derivable')] += 1
        else:
            res[(v, 'totals differ')] += 1
            examples.setdefault((v, 'totals differ'), (f, m.header_totals, mod.derived_totals(m)))
        if m.trailer is not None:
            key = 'trailer derivable' if m.trailer == mod.derived_trailer(m) else 'trailer differs'
            res[(v, key)] += 1
            if key == 'trailer differs':
                examples.setdefault((v, key), (f, m.trailer, mod.derived_trailer(m)))
for k in sorted(res): print(k, res[k])
for k, e in examples.items(): print(k, str(e)[:300])
