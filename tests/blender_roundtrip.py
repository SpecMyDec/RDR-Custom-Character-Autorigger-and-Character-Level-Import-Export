# In Blender (background): import shipped models with the add-on, export them again, and check the exports draw the
# same triangles as the originals.  blender -b --factory-startup --python tests/blender_roundtrip.py -- <out dir>
import os, sys
from collections import Counter

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import builder, mod, skel  # noqa: E402

OUT = sys.argv[sys.argv.index('--') + 1]
os.makedirs(OUT, exist_ok=True)
PS2 = os.environ.get('RDR_SAMPLES', 'samples') + '/@All PS2 character model files/'
MODS = os.environ.get('RDR_SAMPLES', 'samples') + '/mod/'
XMODS = os.environ.get('RDR_SAMPLES', 'samples') + '/@xmod/'
addon.register()


def tri_keys(tris):
    out = []
    for t in tris:
        cs = [(c.position, c.uv1, c.bone) for c in t.corners]
        out.append((t.material, cs))
    return out


def same(a, b, eps=5e-4, check_bone=True):
    """Every triangle of a in b, as a rotation (facing kept), within eps."""
    if len(a) != len(b):
        return f'{len(a)} triangles vs {len(b)}'
    pool = {}
    for mi, cs in b:
        pool.setdefault(round(sum(c[0][1] for c in cs), 2), []).append((mi, cs))
    unmatched = 0
    for mi, cs in a:
        cand = pool.get(round(sum(c[0][1] for c in cs), 2), [])
        hit = None
        for i, (mj, ds) in enumerate(cand):
            for r in range(3):
                rot = ds[r:] + ds[:r]
                if all(max(abs(x - y) for x, y in zip(ca[0] + ca[1], cb[0] + cb[1])) < eps
                       and (not check_bone or ca[2] == cb[2]) for ca, cb in zip(cs, rot)):
                    hit = i
                    break
            if hit is not None:
                break
        if hit is None:
            unmatched += 1
        else:
            cand.pop(hit)
    return 'same' if unmatched == 0 else f'{unmatched} unmatched'


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def case(label, src, skel_path, exports):
    clear()
    ob = addon.import_model(bpy.context, src, skel_path, 'AUTO', 'head', '', True)
    zs = [v.co.z for v in ob.data.vertices]
    me = ob.data
    cn = [n.vector for n in me.corner_normals] if hasattr(me, 'corner_normals') else None
    agree = sum(1 for poly in me.polygons
                if poly.normal.dot(sum((cn[li] for li in poly.loop_indices), poly.normal * 0)) > 0) if cn else -1
    print(f'   imported faces facing their game normals: {agree / max(len(me.polygons), 1):.1%}')
    print(f'== {label}: {len(ob.data.vertices)} verts, {len(ob.data.polygons)} faces, height {min(zs):.3f}..{max(zs):.3f}')
    sk = skel.load(skel_path) if skel_path else None
    m = mod.load(src)
    relative = src.lower().endswith('.mod')
    bone_pos = None
    if sk and relative:
        bone_pos = [b.position for b in sk.bones]
        if (m.header_totals[2] <= 1):
            bone_pos = [sk.bones[sk.index('head')].position] * len(sk.bones)
    want, _ = builder.triangles_of(m, bone_pos)
    for name, version in exports:
        path = os.path.join(OUT, name)
        bpy.ops.object.select_all(action='DESELECT')
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        attach = addon.is_attachment(path)
        out = addon.export_model(bpy.context, path, [ob], version, 'AUTO', skel_path or '',
                                 'head' if attach and sk else '')
        back = mod.load(path)
        rel = path.lower().endswith('.mod')
        anchor = None
        if rel and sk:
            anchor = [b.position for b in sk.bones] if not attach else [sk.bones[sk.index('head')].position]
        got, _ = builder.triangles_of(back, anchor)
        limits = all(len(p.adjuncts) <= 58 and len(p.matrices) <= 26 for p in back.packets())
        print(f'   {name} {version}: {os.path.getsize(path)} bytes, {sum(1 for _ in back.packets())} packets, '
              f'limits {"ok" if limits else "OVER"}, vs source: {same(tri_keys(want), tri_keys(got), check_bone=not attach)}')


case('PS2 character aka_lod_01.mod', MODS + 'aka_lod_01.mod', PS2 + 'aka.skel',
     [('aka_lod_01_out.xmod', '2.12'), ('aka_lod_01_out.mod', '2.12'), ('aka_lod_01_out_200.mod', '2.00')])
case('PS2 hat hat_aka_lod_01.mod', os.environ.get('RDR_SAMPLES', 'samples') + '/hats/hat_aka_lod_01.mod', PS2 + 'aka.skel',
     [('hat_aka_lod_01_out.mod', '2.12'), ('hat_aka_lod_01_out.xmod', '2.12')])
case('Xbox prop lvl_coach_wagonsb_dynalite.xmod',
     os.environ.get('RDR_SAMPLES', 'samples') + '/lvl xmod/lvl_coach_wagonsb_dynalite.xmod', '',
     [('lvl_coach_wagonsb_dynalite_out.xmod', '2.12'), ('lvl_coach_wagonsb_dynalite_out_200.xmod', '2.00')])

# transforms the add-on cannot assume away: a mirroring scale, and the 90 degree turn vollkorn2's importer uses
for label, setup in (('negative X scale', lambda o: setattr(o, 'scale', (-1.0, 1.0, 1.0))),
                     ('rotated 90 X', lambda o: setattr(o, 'rotation_euler', (1.5708, 0.0, 0.0))),
                     ('both', lambda o: (setattr(o, 'scale', (1.0, -1.0, 1.0)), setattr(o, 'rotation_euler', (0.5, 0.2, 0.0))))):
    clear()
    ob = addon.import_model(bpy.context, XMODS + 'bottle.xmod', '', 'AUTO', 'head', '', False)
    setup(ob)
    bpy.context.view_layer.update()
    path = os.path.join(OUT, 'bottle_' + label.replace(' ', '_') + '.xmod')
    out = addon.export_model(bpy.context, path, [ob], '2.12', 'AUTO', '')
    print(f'   facing with {label}: {addon.inward_share(out):.1%} inward (source {addon.inward_share(mod.load(XMODS + "bottle.xmod")):.1%})')

# a mesh made the way vollkorn2's mod2blender makes it: raw game coordinates in the game's corner order, no custom
# normals, the object turned 90 degrees on X. Its export must face outward.
clear()
src = mod.load(XMODS + 'bottle.xmod')
tris, _ = builder.triangles_of(src)
verts, faces, idx = [], [], {}
for t in tris:
    f = []
    for c in t.corners:
        k = builder._q(c.position)
        if k not in idx:
            idx[k] = len(verts)
            verts.append(c.position)
        f.append(idx[k])
    if len(set(f)) == 3:
        faces.append(f)
me = bpy.data.meshes.new('vk'); me.from_pydata(verts, [], faces); me.update()
ob = bpy.data.objects.new('vk', me); bpy.context.collection.objects.link(ob)
ob.rotation_euler = (1.570796, 0.0, 0.0); bpy.context.view_layer.update()
out = addon.export_model(bpy.context, os.path.join(OUT, 'bottle_vollkorn_style.xmod'), [ob], '2.12', 'AUTO', '')
print(f'   vollkorn style mesh export: {addon.inward_share(out):.1%} inward')
print('DONE')
