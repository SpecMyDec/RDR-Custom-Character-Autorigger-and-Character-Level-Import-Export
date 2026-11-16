# Blender (background): import a PS2 bundle (aka_lods.rsc) and compare its meshes with the shipped PS2 .mod imported
# the established way (same skeleton), and with the Xbox bundle: vertices, weights, texture, faces' facing.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import autorig  # noqa: E402
D = os.environ.get('RDR_SAMPLES', 'samples') + '/'
PS2 = D + '@All PS2 character model files/'
addon.register()


def scene(fn):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    r = fn()
    return r, {o.name: o for o in bpy.data.objects if o.type == 'MESH'}


def top_bone(ob):
    names = {g.index: g.name for g in ob.vertex_groups}
    return [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in ob.data.vertices]


r, ps2 = scene(lambda: bpy.ops.import_scene.rdr_bundle(filepath=PS2 + 'aka_lods.rsc', skeleton=PS2 + 'aka.skel'))
print('== PS2 bundle import', r, sorted(ps2))
for name in ('aka_lod_01', 'hat_aka_lod_01'):
    ob = ps2[name]
    co = autorig.world_coords(ob)
    mats = [s.material for s in ob.material_slots]
    img = addon.material_image(mats[0]) if mats else None
    me = ob.data
    me.calc_loop_triangles()
    # faces against their vertex normals (split normals as imported)
    me_n = np.array([v.normal for v in me.vertices])
    face_ok = sum(1 for p in me.polygons if np.dot(p.normal, me_n[list(p.vertices)].sum(0)) > 0)
    print(f'== {name}: {len(me.vertices)} vertices, {len(me.polygons)} faces ({face_ok} facing their normals), '
          f'groups {len(ob.vertex_groups)}, armature {ob.find_armature().name if ob.find_armature() else None}, '
          f'image {img.name if img else None} {tuple(img.size) if img else ""}')
    has_groups = bool(ob.vertex_groups)
    ta = top_bone(ob) if has_groups else []
    src = 'All PS2 Mod files/' + name + '.mod'
    _, ref = scene(lambda: bpy.ops.import_scene.rdr_model(filepath=D + src, skeleton=PS2 + 'aka.skel'))
    rob = ref[name] if name in ref else list(ref.values())[0]
    rc = autorig.world_coords(rob)
    d = np.array([np.min(np.linalg.norm(rc - p, axis=1)) for p in co])
    same_bone = None
    if has_groups and rob.vertex_groups:
        tb = top_bone(rob)
        near = [int(np.argmin(np.linalg.norm(rc - p, axis=1))) for p in co]
        same_bone = sum(ta[i] == tb[j] for i, j in enumerate(near))
    print(f'==   vs the PS2 .mod import: nearest vertex mean {d.mean()*1000:.2f} mm, max {d.max()*1000:.2f} mm; '
          f'reference {len(rob.data.vertices)} vertices, {len(rob.data.polygons)} faces; strongest bone same '
          f'{same_bone}/{len(co)}')
    _, again = scene(lambda: bpy.ops.import_scene.rdr_bundle(filepath=PS2 + 'aka_lods.rsc', skeleton=PS2 + 'aka.skel'))
    ps2 = again
print('DONE')
