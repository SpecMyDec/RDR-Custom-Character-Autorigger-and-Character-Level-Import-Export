# Which derivation of the header and material counts matches the shipped files? python counts_hypotheses.py <dir>
import os, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import mod  # noqa: E402

hits = Counter()
total = Counter()
miss = {}


def check(v, name, got, want, f):
    total[(v, name)] += 1
    if got == want:
        hits[(v, name)] += 1
    elif (v, name) not in miss:
        miss[(v, name)] = (f, got, want)


for dp, _, fs in os.walk(sys.argv[1]):
    for f in fs:
        if not f.endswith(('.mod', '.xmod')):
            continue
        data = open(os.path.join(dp, f), 'rb').read()
        if not data.startswith(b'version: 2'):
            continue
        try:
            m = mod.read(data)
        except Exception:
            continue
        v = m.version
        nadj, nprim, nmtx, nres = m.header_totals
        pks = list(m.packets())
        tris = sum(len(p.triangles()) for pk in pks for p in pk.primitives)
        idx_total = sum(len(p.indices) for pk in pks for p in pk.primitives)
        uniq_global = {(a.position, a.normal, a.color, a.uv1, a.uv2, pk.matrices[a.matrix] if a.matrix < len(pk.matrices) else -1)
                       for pk in pks for a in pk.adjuncts}
        uniq_nomtx = {(a.position, a.normal, a.color, a.uv1, a.uv2) for pk in pks for a in pk.adjuncts}
        bones = {b for pk in pks for b in pk.matrices}
        check(v, 'adj=unique(with bone)', len(uniq_global), nadj, f)
        check(v, 'adj=unique(no bone)', len(uniq_nomtx), nadj, f)
        check(v, 'prim=triangles', tris, nprim, f)
        check(v, 'prim=raw tri indices/3', idx_total // 3, nprim, f)
        check(v, 'mtx=max bone+1', (max(bones) + 1) if bones else 0, nmtx, f)
        check(v, 'mtx=distinct bones', len(bones), nmtx, f)
        check(v, 'res=distinct reskins', len({r for pk in pks for r in pk.reskins}), nres, f)
        for mat in m.materials:
            check(v, 'mat prims=triangles', mod.derived_material_count(mat), mat.declared_primitives, f)
        if m.trailer:
            per_bone_v = [len({a.position for pk in pks for a in pk.adjuncts if pk.matrices and pk.matrices[a.matrix] == b})
                          for b in range(nmtx)]
            check(v, 'mtxv=positions per bone', per_bone_v, m.trailer[0][1] if m.trailer else None, f)
for k in sorted(total):
    print(f'{k[0]} {k[1]:28} {hits[k]}/{total[k]}')
for k, e in miss.items():
    print(k, str(e)[:200])
