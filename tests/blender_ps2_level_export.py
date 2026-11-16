# Blender (background): import the PS2 lvl_tomb.rsc (its .znes and .lvl beside it), export it unchanged, then edit
# (move a mesh, delete one, add a textured crate with collision and a collision-only ramp), export, and decode it.
#   blender -b --factory-startup --python tests/blender_ps2_level_export.py -- <folder with lvl_tomb.rsc ...> <out>
import os, sys, struct, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, ps2rsc, bnd, bnd_write  # noqa: E402
SRC, OUT = sys.argv[sys.argv.index('--') + 1:][:2]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
src = os.path.join(SRC, 'lvl_tomb.rsc')
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=src))
obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
named = [o for o in obs if o.name.startswith('zone_')]
cols = sum(1 for o in obs if o.data.color_attributes)
print('   ', len(obs), 'meshes,', len(named), 'named by the zone files,', cols, 'with vertex colors, e.g.',
      sorted(o.name for o in named)[:3])
orig = rsc.read_chunks(open(src, 'rb').read())


def export(out, sel=()):
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        shutil.rmtree(os.path.join(out, f)) if os.path.isdir(os.path.join(out, f)) else os.remove(os.path.join(out, f))
    bpy.ops.object.select_all(action='DESELECT')
    for o in sel:
        o.select_set(True)
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL')
    sub = os.path.join(out, 'lvl_tomb')
    return r, sorted(os.listdir(sub)) if os.path.isdir(sub) else sorted(os.listdir(out))


r, files = export(os.path.join(OUT, 'same'))
new = rsc.read_chunks(open(os.path.join(OUT, 'same', 'lvl_tomb', 'lvl_tomb.rsc'), 'rb').read())
print('== unchanged export', r, files, 'chunks', len(orig), len(new),
      'identical', sum(a.tag == b.tag and a.data == b.data for a, b in zip(orig, new)))

moved = next(o for o in named if len(o.data.vertices) > 50)
moved_chunk = moved['rdr_chunk']
for v in moved.data.vertices:
    v.co.z += 1.0
gone = next(o for o in named if o is not moved)
gone_chunk = gone['rdr_chunk']
bpy.data.objects.remove(gone)
bpy.ops.mesh.primitive_cube_add(size=2, location=(5, -20, 1))
cube = bpy.context.active_object
cube.name = 'my_crate'
img = bpy.data.images.new('my_crate_tex', 64, 64)
img.pixels.foreach_set([0.8, 0.2, 0.1, 1.0] * 64 * 64)
mat = bpy.data.materials.new('crate')
mat.use_nodes = True
tn = mat.node_tree.nodes.new('ShaderNodeTexImage')
tn.image = img
mat.node_tree.links.new(tn.outputs['Color'], mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
cube.data.materials.append(mat)
bpy.ops.mesh.primitive_plane_add(size=4, location=(10, -20, 0.5), rotation=(0.3, 0, 0))
ramp = bpy.context.active_object
ramp.name = 'ramp_col'
r, files = export(os.path.join(OUT, 'edit'), [cube, ramp])
ed = rsc.read_chunks(open(os.path.join(OUT, 'edit', 'lvl_tomb', 'lvl_tomb.rsc'), 'rb').read())
print('== edited export', r, files)
changed = [i for i, (x, y) in enumerate(zip(orig, ed), 1) if x.data != y.data]
print(f'   chunks {len(orig)} -> {len(ed)}, added {[c.tag for c in ed[len(orig):]]}, changed {changed}')
a, b = ps2rsc.read_mod0(orig[moved_chunk - 1].data), ps2rsc.read_mod0(ed[moved_chunk - 1].data)
ya = [v.position[1] for bb in a.batches for v in bb.vertices]
yb = [v.position[1] for bb in b.batches for v in bb.vertices]
print(f'   moved {moved.name}: height shift {sum(yb) / len(yb) - sum(ya) / len(ya):.3f} (want ~1.0), lit {b.lit}, '
      f'colors kept {sum(1 for bb in b.batches for v in bb.vertices if v.color and v.color[0] < 0.99)} of {len(yb)}')
g = ps2rsc.read_mod0(ed[gone_chunk - 1].data)
print(f'   deleted chunk {gone_chunk}: {sum(len(bb.vertices) for bb in g.batches)} vertices (a triangle of no size)')
mods = [i for i, c in enumerate(ed, 1) if i > len(orig) and c.tag == 'MOD0']
cm = ps2rsc.read_mod0(ed[mods[0] - 1].data)
print(f'   new mesh chunk {mods[0]}: {sum(len(bb.vertices) for bb in cm.batches)} vertices, texture chunk '
      f'{cm.materials[0].texture} ({ed[cm.materials[0].texture - 1].tag})')
bn = [i for i, c in enumerate(ed, 1) if c.tag == 'BND0' and i > len(orig)]
bd = ed[bn[0] - 1].data
bb = bnd.read(bd)
print(f'   new bound chunk {bn[0]}: {len(bb.vertices)} points, {len(bb.faces)} faces, box '
      f'{[round(x, 2) for x in struct.unpack_from("<6f", bd, 8)]}, audit {bnd_write.audit(bd) or "clean"}')
print('   .znes:', [l.strip() for l in open(os.path.join(OUT, 'edit', 'lvl_tomb', 'lvl_tomb_custom.znes')).read().split('\n')[2:5]])
print('   .bnds:', [l.strip() for l in open(os.path.join(OUT, 'edit', 'lvl_tomb', 'lvl_tomb_custom.bnds')).read().split('\n')[2:5]])
lvl = open(os.path.join(OUT, 'edit', 'lvl_tomb', 'lvl_tomb.lvl')).read()
print('   .lvl lists both:', 'lvl_tomb_custom.znes' in lvl, 'lvl_tomb_custom.bnds' in lvl)
# the edited level imports again
bpy.ops.wm.read_factory_settings(use_empty=True)
print('== re-import', bpy.ops.import_scene.rdr_bundle(filepath=os.path.join(OUT, 'edit', 'lvl_tomb', 'lvl_tomb.rsc')),
      len([o for o in bpy.context.scene.objects if o.type == 'MESH']), 'meshes')
print('DONE')
