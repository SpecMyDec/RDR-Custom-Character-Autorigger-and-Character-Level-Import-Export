# Blender (background): a level's collision imported, exported unchanged, then edited (a shell moved, one deleted,
# one's flags changed, a solid crate and a player-only wall added) and checked.
#   blender -b --factory-startup --python tests/blender_level_collision.py -- <folder with lvl_tomb.rsc ...> <out>
import os, sys, shutil, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, bnd, bnd_write  # noqa: E402
SRC, OUT = sys.argv[sys.argv.index('--') + 1:][:2]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
src = os.path.join(SRC, 'lvl_tomb.rsc')
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=src))
shells = [o for o in bpy.context.scene.objects if o.get('rdr_bound_chunk')]
print(f'   {len(shells)} collision shells, e.g. {[o.name for o in shells[:3]]}; faces '
      f'{sum(len(o.data.polygons) for o in shells)}; surfaces {sorted(bpy.context.scene["rdr_surfaces"])[:6]} ...')
print('   flags of', shells[0].name, ''.join('t' if getattr(shells[0].rdr_collision, f) else 'f'
                                             for f in addon.levelcollision.FLAGS))
orig = rsc.read_chunks(open(src, 'rb').read())


def export(out, sel=()):
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    for o in sel:
        o.select_set(True)
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform='PS2')
    sub = os.path.join(out, 'lvl_tomb')
    return r, sub, sorted(os.listdir(sub))


r, sub, files = export(os.path.join(OUT, 'same'))
new = rsc.read_chunks(open(os.path.join(sub, 'lvl_tomb.rsc'), 'rb').read())
print('== unchanged', r, files, 'identical', sum(a.data == b.data for a, b in zip(orig, new)), 'of', len(orig))

moved, gone, reflag = shells[2], shells[3], shells[4]
for v in moved.data.vertices:
    v.co.z += 0.5
gone_chunk, moved_chunk, reflag_chunk = gone['rdr_bound_chunk'], moved['rdr_bound_chunk'], reflag['rdr_bound_chunk']
bpy.data.objects.remove(gone)
reflag.rdr_collision.BoundFlagWater = True
bpy.ops.mesh.primitive_cube_add(size=2, location=(5, -20, 1))
crate = bpy.context.active_object
crate.name = 'crate'
bpy.ops.mesh.primitive_plane_add(size=4, location=(10, -20, 1), rotation=(1.5708, 0, 0))
wall = bpy.context.active_object
wall.name = 'wall_col'
for f, c in zip(addon.levelcollision.FLAGS, 'ffffffftffff'):
    setattr(wall.rdr_collision, f, c == 't')
wall.rdr_collision.surface = 'wood'
r, sub, files = export(os.path.join(OUT, 'edit'), [crate, wall])
ed = rsc.read_chunks(open(os.path.join(sub, 'lvl_tomb.rsc'), 'rb').read())
changed = [i for i, (a, b) in enumerate(zip(orig, ed), 1) if a.data != b.data]
print('== edited', r, files)
print(f'   chunks {len(orig)} -> {len(ed)}, added {[c.tag for c in ed[len(orig):]]}, changed {changed} '
      f'(moved {moved_chunk}, deleted {gone_chunk}, reflagged {reflag_chunk})')
a, b = bnd.read(orig[moved_chunk - 1].data), bnd.read(ed[moved_chunk - 1].data)
dy = sum(v[1] for v in b.vertices) / len(b.vertices) - sum(v[1] for v in a.vertices) / len(a.vertices)
print(f'   moved shell: {len(a.faces)} -> {len(b.faces)} faces, height +{dy:.3f}, materials {a.materials} -> {b.materials}, '
      f'audit {bnd_write.audit(ed[moved_chunk - 1].data) or "clean"}')
g = bnd.read(ed[gone_chunk - 1].data)
print(f'   deleted shell: {len(g.faces)} face at y {g.vertices[0][1]}')
for c in ed[len(orig):]:
    if c.tag == 'BND0':
        x = bnd.read(c.data)
        print(f'   new bound: {len(x.faces)} faces, materials {x.materials}, audit {bnd_write.audit(c.data) or "clean"}')
print('   custom .bnds nodes:', re.findall(r'node (\S+)', open(os.path.join(sub, 'lvl_tomb_custom.bnds')).read()))
for f in files:
    if f.endswith('.bnds') and 'custom' not in f:
        t = open(os.path.join(sub, f)).read()
        print(f'   rewritten {f}: Water true now:', 'BoundFlagWater\ttrue' in t)
print('DONE')
