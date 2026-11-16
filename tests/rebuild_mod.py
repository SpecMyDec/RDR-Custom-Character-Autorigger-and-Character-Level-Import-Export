# Rebuild every shipped model from its triangles with the builder, then check the result draws the same triangles
# (same corners, same facing, same material) and keeps the packet limits: python rebuild_mod.py <dir> [limit]
import os, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import builder, mod  # noqa: E402


def canon(tris):
    out = Counter()
    for t in tris:
        cs = [(builder._q(c.position, 4), builder._q(c.normal, 4), builder._q(c.uv1, 4), c.bone) for c in t.corners]
        i = cs.index(min(cs))
        out[(t.material, tuple(cs[i:] + cs[:i]))] += 1  # rotation, never reflection: facing is kept
    return out


def close_enough(a, b, eps=2e-4):
    """Two canon keys alike within eps (rounding to places can split values that sit on a boundary)."""
    if a[0] != b[0]:
        return False
    for ca, cb in zip(a[1], b[1]):
        if ca[3] != cb[3]:
            return False
        for va, vb in zip(ca[:3], cb[:3]):
            if any(abs(x - y) > eps for x, y in zip(va, vb)):
                return False
    return True


def same_triangles(src, built):
    a, b = canon(src), canon(built)
    if sum(a.values()) != sum(b.values()):
        return False
    missing, extra = list((a - b).elements()), list((b - a).elements())
    for k in missing:
        hit = next((i for i, e in enumerate(extra) if close_enough(k, e)), None)
        if hit is None:
            return False
        extra.pop(hit)
    return not extra


root = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 10 ** 9
res = Counter()
bad = []
ratio = []
n = 0
for f in sorted(os.listdir(root)):
    if n >= limit:
        break
    data = open(os.path.join(root, f), 'rb').read()
    if not data.startswith(b'version: 2'):
        continue
    try:
        m = mod.read(data)
    except Exception:
        continue
    n += 1
    for version in ('2.12', '2.00'):
        # a bone relative round trip too: made up bone positions must come back out exactly
        fake = [(i * 0.5, i * 0.25, -i * 0.125) for i in range(256)]
        for rel in (False, True):
            tris, mats = builder.triangles_of(m, fake if rel else None)
            opts = builder.BuildOptions(version=version, bone_relative=rel, bone_positions=fake)
            out = builder.build(tris, mats, opts)
            again = mod.read(mod.write(out))
            back, _ = builder.triangles_of(again, fake if rel else None)
            same = same_triangles(tris, back)
            within = all(len(p.adjuncts) <= builder.MAX_ADJUNCTS and len(p.matrices) <= builder.MAX_MATRICES
                         for p in again.packets())
            key = (version, 'relative' if rel else 'model', 'same' if same else 'DIFFERENT',
                   'in limits' if within else 'OVER LIMITS')
            res[key] += 1
            if (not same or not within) and len(bad) < 6:
                bad.append((f, key))
            if version == '2.12' and not rel:
                src = sum(len(p.primitives) for p in m.packets())
                ratio.append((sum(len(p.primitives) for p in again.packets()), src))
for k in sorted(res):
    print(k, res[k])
for b in bad:
    print(' ', b)
built, orig = sum(r[0] for r in ratio), sum(r[1] for r in ratio)
print(f'primitives: built {built} vs shipped {orig} ({built / max(orig, 1):.2f}x)')
