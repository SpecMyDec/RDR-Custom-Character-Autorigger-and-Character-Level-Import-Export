# Rebuild character bundles from their own .xmod and .xtex files and compare with the shipped ones, decoded:
# vertices (position, normal, uv, bones, weights), bone lists, triangles with their facing.
#   python rsc_rebuild.py <bundles dir> <xmod dir> <xtex dir> [names...]
import os, struct, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import mod, rsc, rscwrite, tex  # noqa: E402


def tri_set(mesh):
    out = Counter()
    for b in mesh.batches:
        for pk in b:
            for t in rsc.strip_triangles(mesh.indices[pk.first_index:pk.first_index + pk.indices]):
                ks = [tuple(round(v, 4) for v in mesh.vertices[i].position) for i in t]
                j = ks.index(min(ks))
                out[tuple(ks[j:] + ks[:j])] += 1
    return out


def weights(v):
    d = {}
    for s, w in zip((v.slots[1], v.slots[2], v.slots[0]), v.weights):  # w0 pairs byte 1, w1 byte 2, w2 byte 0
        d[s] = round(d.get(s, 0) + w, 3)
    return {k: x for k, x in d.items() if abs(x) > 1e-4}


src, xmods, xtexs = sys.argv[1:4]
picks = sys.argv[4:] or ['aka', 'akm', 'amg', 'bdg', 'bfl']
for code in picks:
    stem = code + '_lods'
    shipped = rsc.read_chunks(open(os.path.join(src, stem + '.xrsc'), 'rb').read())
    names = rsc.read_names(open(os.path.join(src, stem + '.xrnt'), 'rb').read())
    # meshes with a source (MPH0 morphs have none, see rsc.py); MOD0 only
    names = [e for e in names if e[0] == 'MOD0' and os.path.isfile(os.path.join(xmods, e[2] + '.xmod'))]
    try:
        meshes = [(n, mod.load(os.path.join(xmods, n + '.xmod'))) for t, num, n in names]
    except Exception as e:
        print(code, 'xmod unreadable', repr(e)[:120])
        continue
    # the textures by the names the materials ask for (shipped TEX0 names are often mangled, e.g. "1" for ag101),
    # in the shipped TEX0 order, matched up through the shipped materials' chunk numbers
    by_chunk = {}
    for (t, num, n), (_, m) in zip(names, meshes):
        for (ref, _r2, _c), mat in zip(rsc.read_mod0(shipped[num - 1].data).materials, m.materials):
            if mat.textures and not ref & 0xFFFF0000:
                by_chunk.setdefault(ref & 0x3FFF, mat.textures[0])
    textures = []
    for k, c in enumerate(shipped, 1):
        if c.tag == 'TEX0' and k in by_chunk:
            p = os.path.join(xtexs, by_chunk[k] + '.xtex')
            if os.path.isfile(p):
                textures.append((by_chunk[k], tex.load(p).image))
            else:
                print(code, 'no .xtex for', by_chunk[k])
    try:
        bundle, table = rscwrite.build(textures, meshes)
    except Exception as e:
        print(code, 'BUILD FAILED', repr(e)[:120])
        continue
    rebuilt = rsc.read_chunks(bundle)
    rnames = rsc.read_names(table)
    print(f'{code}: shipped {len(shipped)} chunks {[c.tag for c in shipped]}, rebuilt {[c.tag for c in rebuilt]}')
    for (t, num, n), (_, rnum, _) in zip(names, rnames):
        a, b = rsc.read_mod0(shipped[num - 1].data), rsc.read_mod0(rebuilt[rnum - 1].data)
        same_v = len(a.vertices) == len(b.vertices) and all(
            all(abs(x - y) < 1e-5 for x, y in zip(u.position + u.normal + u.uv, v.position + v.normal + v.uv))
            for u, v in zip(a.vertices, b.vertices))
        same_w = all(weights(u) == weights(v) for u, v in zip(a.vertices, b.vertices)) if a.format in (0x111A, 0x1116) else None
        same_bones = a.format == 0x112 or [p.bones for bb in a.batches for p in bb] == [p.bones for bb in b.batches for p in bb]
        ta, tb = tri_set(a), tri_set(b)
        hb = (shipped[num - 1].data[1], rebuilt[rnum - 1].data[1])
        print(f'   {n}: format {a.format:#x}/{b.format:#x}, bone byte {hb[0]}/{hb[1]}, vertices same {same_v}, weights same {same_w}, '
              f'bones same {same_bones}, triangles {sum(ta.values())}/{sum(tb.values())} '
              f'same {sum((ta & tb).values())}, indices {len(a.indices)}/{len(b.indices)}, '
              f'texture ref {a.materials[0][0]}/{b.materials[0][0]}')
