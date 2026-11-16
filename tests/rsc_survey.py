# Decode every character bundle (.xrsc + .xrnt) in a folder and check each mesh against its source .xmod:
#   python rsc_survey.py <folder with *_lods.xrsc/.xrnt> <folder with .xmod>
import os, struct, sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import builder, mod, rsc  # noqa: E402


def key(ps):
    ks = [tuple(round(v, 3) for v in p) for p in ps]
    i = ks.index(min(ks))
    return tuple(ks[i:] + ks[:i])


src, xmods = sys.argv[1], sys.argv[2]
stats = Counter()
shapes = Counter()
bad = []
for f in sorted(os.listdir(src)):
    if not f.endswith('.xrsc'):
        continue
    stem = f[:-5]
    try:
        chunks = rsc.read_chunks(open(os.path.join(src, f), 'rb').read())
    except Exception as e:
        stats['bundle read error'] += 1
        continue
    shapes[tuple(c.tag for c in chunks if c.tag != 'MOD0') + (f'{sum(c.tag == "MOD0" for c in chunks)} MOD0',)] += 1
    names = {}
    p = os.path.join(src, stem + '.xrnt')
    if os.path.isfile(p):
        names = {num: name for tag, num, name in rsc.read_names(open(p, 'rb').read())}
    for num, c in enumerate(chunks, 1):
        if c.tag == 'MIP0':
            fmt = struct.unpack_from('<I', c.data, 0x78)[0]
            stats[('MIP0 format', hex((fmt >> 8) & 0xFF))] += 1
        if c.tag != 'MOD0':
            continue
        try:
            mesh = rsc.read_mod0(c.data)
        except Exception as e:
            stats['MOD0 read error'] += 1
            bad.append((f, num, repr(e)[:80]))
            continue
        nb = max((len(p.bones) for b in mesh.batches for p in b), default=0)
        stats[('format', hex(mesh.format), 'stride', mesh.stride, 'shader', mesh.shader, 'flags', hex(mesh.flags))] += 1
        stats[('max bones a packet', min(nb, 99) // 5 * 5)] += 1
        name = names.get(num)
        xp = os.path.join(xmods, (name or '') + '.xmod')
        if not name or not os.path.isfile(xp):
            stats['no source xmod'] += 1
            continue
        try:
            m = mod.load(xp)
        except Exception:
            stats['xmod unreadable'] += 1
            continue
        got = Counter()
        for b in mesh.batches:
            for pk in b:
                seg = mesh.indices[pk.first_index:pk.first_index + pk.indices]
                for t in rsc.strip_triangles(seg):
                    got[key([mesh.vertices[i].position for i in t])] += 1
        tris, _ = builder.triangles_of(m)
        want = Counter(key([c.position for c in t.corners]) for t in tris)
        share = sum((got & want).values()) / max(sum(want.values()), 1)
        stats[('triangles match', 'all' if share > 0.999 else ('most' if share > 0.9 else 'NO'))] += 1
        if share <= 0.9 and len(bad) < 10:
            bad.append((f, name, f'{share:.0%}', sum(got.values()), sum(want.values())))
for k, v in sorted(stats.items(), key=lambda kv: str(kv[0])):
    print(k, v)
print('bundle shapes:', shapes.most_common(6))
for b in bad:
    print('  ', b)
