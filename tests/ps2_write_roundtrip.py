# PS2 writer round trip: shipped PS2 meshes and textures decoded, written again with ps2rsc.mod0 / texture_chunks,
# decoded again and compared (triangles: corners' positions, normals, uvs and bones; textures: pixels).
#   (Blender's python, for numpy)  python ps2_write_roundtrip.py [bundle.rsc ...]
import os, sys
from collections import Counter
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'io_rdr_revolver'))
from rdrformats import rsc, ps2rsc  # noqa: E402

D = os.environ.get('RDR_SAMPLES', 'samples') + '/@All PS2 character model files/'
files = sys.argv[1:] or [D + 'aka_lods.rsc', D + 'bookold2_lods.rsc', D + 'animpropcha_lods.rsc', D + 'cch_lods.rsc']


def corners(mesh):
    """Every drawn triangle as its corners (quantized), as a multiset, facing ignored (the GS culls nothing)."""
    out = Counter()
    for b in mesh.batches:
        vs = b.vertices
        for t in ps2rsc.triangles(b):
            cs = tuple(sorted((tuple(np.round(vs[i].position, 3)), tuple(np.round(vs[i].uv, 3)), vs[i].bone) for i in t))
            out[(b.material, cs)] += 1
    return out


def as_input(mesh):
    """A decoded mesh as the writer's input: per material, its vertices (deduplicated) and triangles."""
    mats = []
    for k, m in enumerate(mesh.materials):
        verts, index, tris = [], {}, []
        for b in mesh.batches:
            if b.material != k:
                continue
            for t in ps2rsc.triangles(b):
                tri = []
                for i in t:
                    v = b.vertices[i]
                    key = (tuple(np.round(v.position, 5)), tuple(np.round(v.normal, 3)), tuple(np.round(v.uv, 5)), v.bone)
                    if key not in index:
                        index[key] = len(verts)
                        verts.append((v.position, v.normal, v.uv, v.bone))
                    tri.append(index[key])
                tris.append(tuple(tri))
        mats.append((m.texture, verts, tris))
    return mats


for f in files:
    ch = rsc.read_chunks(open(f, 'rb').read())
    for i, c in enumerate(ch):
        if c.tag == 'MOD0':
            a = ps2rsc.read_mod0(c.data)
            data = ps2rsc.mod0(as_input(a), a.bones)
            b = ps2rsc.read_mod0(data)
            ca, cb = corners(a), corners(b)
            same = sum((ca & cb).values())
            na = sum(len(x.vertices) for x in a.batches)
            nb = sum(len(x.vertices) for x in b.batches)
            print(f'{os.path.basename(f)} MOD0 {i + 1}: bones {a.bones}, materials {len(a.materials)}->{len(b.materials)}, '
                  f'triangles {sum(ca.values())}->{sum(cb.values())} same {same}, vertices {na}->{nb} '
                  f'(counted {b.vertex_count}), batches {len(a.batches)}->{len(b.batches)}, bytes {len(c.data)}->{len(data)}')
        if c.tag == 'TEX0':
            name, rgba = ps2rsc.texture_of(ch, i + 1)
            h, w = rgba.shape[:2]
            if w < 16 or h < 16:
                continue
            mip, pal, tex0 = ps2rsc.texture_chunks(name, rgba, 2, 1)
            _w, _h, back = ps2rsc.read_texture(mip[1], pal[1])
            diff = np.abs(back.astype(int) - rgba.astype(int))
            colors = len(np.unique(rgba.reshape(-1, 4), axis=0))
            print(f'{os.path.basename(f)} TEX0 {i + 1} {name} {w}x{h}: {colors} colors, max pixel difference {diff.max()}, '
                  f'mean {diff.mean():.3f}; header the same as shipped: {mip[1][:0x60] == ch[i - 2].data[:0x60] if ch[i - 2].tag == "MIP0" else "-"}')
