# Blender (background): import lvl_tomb (with its zone files beside it), export it unchanged (every chunk the same),
# then edit (move a mesh, delete one, add a textured cube, repaint a texture), export and decode what changed.
#   blender -b --factory-startup --python tests/blender_level_export.py -- <folder with lvl_tomb.xrsc, .xznes, .lvl> <out>
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc  # noqa: E402
SRC, OUT = sys.argv[sys.argv.index('--') + 1:][:2]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=os.path.join(SRC, 'lvl_tomb.xrsc')))
obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
print('   ', len(obs), 'meshes, e.g.', sorted(o.name for o in obs)[:4])
orig = rsc.read_chunks(open(os.path.join(SRC, 'lvl_tomb.xrsc'), 'rb').read())


def export(out):
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    bpy.ops.object.select_all(action='DESELECT')
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL')
    return r, sorted(os.listdir(out))


r, files = export(os.path.join(OUT, 'same'))
new = rsc.read_chunks(open(os.path.join(OUT, 'same', 'lvl_tomb.xrsc'), 'rb').read())
print('== unchanged export', r, files, 'chunks', len(orig), len(new),
      'identical', sum(a.tag == b.tag and a.data == b.data for a, b in zip(orig, new)))

# edits
moved = next(o for o in obs if o.name.startswith('zone_bldgFrontNS'))
moved_chunk = moved['rdr_chunk']
for v in moved.data.vertices:
    v.co.z += 1.0
gone = next(o for o in obs if o is not moved and o.name.startswith('zone_houseFront'))
gone_chunk = gone['rdr_chunk']
bpy.data.objects.remove(gone)
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 3))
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
painted = next(i for i in bpy.data.images if i.get('rdr_tex_chunk'))
px = list(painted.pixels)
px[0:4] = [1.0, 0.0, 1.0, 1.0]
painted.pixels[:] = px
os.makedirs(os.path.join(OUT, 'edit'), exist_ok=True)
for f in os.listdir(os.path.join(OUT, 'edit')):
    os.remove(os.path.join(OUT, 'edit', f))
bpy.ops.object.select_all(action='DESELECT')
cube.select_set(True)
r = bpy.ops.export_scene.rdr_folder(directory=os.path.join(OUT, 'edit'), bundle_type='LEVEL')
files = sorted(os.listdir(os.path.join(OUT, 'edit')))
ed = rsc.read_chunks(open(os.path.join(OUT, 'edit', 'lvl_tomb.xrsc'), 'rb').read())
a, b = rsc.read_mod0(orig[moved_chunk - 1].data), rsc.read_mod0(ed[moved_chunk - 1].data)
dz = sum(v.position[1] for v in b.vertices) / len(b.vertices) - sum(v.position[1] for v in a.vertices) / len(a.vertices)
g = rsc.read_mod0(ed[gone_chunk - 1].data)
changed = [i for i, (x, y) in enumerate(zip(orig, ed), 1) if x.data != y.data]
print('== edited export', r, files)
print(f'   chunks {len(orig)} -> {len(ed)}, added {[c.tag for c in ed[len(orig):]]}, changed chunks {changed}')
print(f'   moved mesh {moved.name}: game height shift {dz:.3f} (want 1.0), format {a.format:#x}->{b.format:#x}, '
      f'vertices {len(a.vertices)}->{len(b.vertices)}')
print(f'   deleted mesh chunk {gone_chunk}: now {len(g.vertices)} vertices')
print(f'   painted texture chunk {painted["rdr_tex_chunk"]}')
cm = rsc.read_mod0([c for c in ed if c.tag == 'MOD0'][-1].data)
print(f'   new mesh: format {cm.format:#x}, {len(cm.vertices)} vertices, texture ref {cm.materials[0][0]} '
      f'({ed[cm.materials[0][0] - 1].tag})')
print('   zone file:', open(os.path.join(OUT, 'edit', 'lvl_tomb_custom.xznes')).read().split('\n')[2:6])
print('   lvl lists it:', 'lvl_tomb_custom.znes' in open(os.path.join(OUT, 'edit', 'lvl_tomb.lvl')).read())
print('DONE')
print('   bounds file:', os.path.isfile(os.path.join(OUT, 'edit', 'lvl_tomb_custom.bnds')), 'BND0 added:', ed[-1].tag == 'BND0' or any(c.tag == 'BND0' for c in ed[len(orig):]))
