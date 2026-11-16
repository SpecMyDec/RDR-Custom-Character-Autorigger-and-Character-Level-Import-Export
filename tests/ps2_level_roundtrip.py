# PS2 level writer round trip: each shipped level mesh decoded (ps2rsc.read_mod0 -> to_model), written again as a
# level mesh (model_input(level=True) -> mod0(level=True)), decoded again, and compared: the triangles (by their
# corners' positions, uvs and colors, either winding) must be the same set.
#   python ps2_level_roundtrip.py [lvl_x.rsc ...]   (default: every PS2 level bundle in the builder cache)
import glob, os, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'io_rdr_revolver'))
from rdrformats import rsc, ps2rsc  # noqa: E402


def tri_set(mesh):
    out = Counter()
    for b in mesh.batches:
        vs = b.vertices
        for t in ps2rsc.triangles(b):
            cs = []
            for i in t:
                v = vs[i]
                cs.append((tuple(round(x, 2) for x in v.position), tuple(round(x, 3) for x in v.uv),
                           tuple(round(x * 128) for x in (v.color or (1, 1, 1, 1)))))
            if len({c[0] for c in cs}) < 3:
                continue  # zero size: draws nothing
            k = min(cs[i:] + cs[:i] for i in range(3))
            r = min(cs[::-1][i:] + cs[::-1][:i] for i in range(3))
            out[tuple(min(k, r)) + (b.material,)] += 1
    return out


def main():
    files = sys.argv[1:] or sorted(f for f in glob.glob(os.path.join(os.path.dirname(__file__), '..', 'tools',
                                                                     '_ps2cache', 'clean', 'lvls_*', 'lvl_*.rsc'))
                                   if not f.endswith(('_nav.rsc', '_view.rsc')))
    seen, total, bad, skipped = set(), 0, 0, 0
    for f in files:
        if os.path.basename(f) in seen:
            continue
        seen.add(os.path.basename(f))
        chunks = rsc.read_chunks(open(f, 'rb').read())
        names = {i: f'tex{i}' for i, c in enumerate(chunks, 1) if c.tag == 'TEX0'}
        numbers = {v.lower(): k for k, v in names.items()}
        for i, c in enumerate(chunks, 1):
            if c.tag != 'MOD0' or len(c.data) < 0x20:
                continue
            mesh = ps2rsc.read_mod0(c.data)
            if mesh.bones or not mesh.lit:
                skipped += 1  # skinned / normal-lit props: not level meshes
                continue
            total += 1
            m = ps2rsc.to_model(mesh, names)
            mats, _ = ps2rsc.model_input(m, numbers, level=True)
            again = ps2rsc.read_mod0(ps2rsc.mod0(mats, 0, level=True))
            # materials are renumbered by the model (only used ones, in order): compare by texture
            def by_tex(ms):
                out = Counter()
                for k, n in tri_set(ms).items():
                    out[k[:-1] + (ms.materials[k[-1]].texture,)] += n
                return out
            a, b = by_tex(mesh), by_tex(again)
            if a != b:
                bad += 1
                if bad <= 5:
                    print(f'{os.path.basename(f)} chunk {i}: {sum((a - b).values())} missing, '
                          f'{sum((b - a).values())} extra of {sum(a.values())}')
    print(f'{len(seen)} level bundles, {total} level meshes, {bad} different, {skipped} other meshes skipped')
    empty = ps2rsc.read_mod0(ps2rsc.empty_mod0())
    print('empty mesh triangles drawn:', sum(tri_set(empty).values()))


if __name__ == '__main__':
    main()
