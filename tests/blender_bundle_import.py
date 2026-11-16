# In Blender (background): import aka_lods.xrsc, check meshes / textures / weights, copy the weights to an unweighted
# copy, export that as a bundle and decode it.  blender -b --factory-startup --python tests/blender_bundle_import.py -- <out>
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc  # noqa: E402

OUT = sys.argv[sys.argv.index('--') + 1]
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=B + 'aka_lods.xrsc'))
for ob in bpy.context.scene.objects:
    if ob.type != 'MESH':
        print('   ', ob.name, ob.type, len(ob.data.bones) if ob.type == 'ARMATURE' else '')
        continue
    multi = sum(1 for v in ob.data.vertices if len([g for g in v.groups if g.weight > 0.001]) > 1)
    img = addon.material_image(ob.data.materials[0])
    print('   ', ob.name, len(ob.data.vertices), 'verts,', multi, 'blended, parent', ob.parent.name if ob.parent else None,
          'image', img.name if img else None, tuple(img.size) if img else '')
body = bpy.data.objects['aka_lod_01']
# a stand-in for a new model: the body's mesh with no groups, no parent, moved nothing
new = bpy.data.objects.new('mine', body.data.copy())
bpy.context.scene.collection.objects.link(new)
new.vertex_groups.clear()
bpy.ops.object.select_all(action='DESELECT')
new.select_set(True)
body.select_set(True)
bpy.context.view_layer.objects.active = body
print('== copy', bpy.ops.object.rdr_copy_weights())
multi = sum(1 for v in new.data.vertices if len(v.groups) > 1)
print('   mine groups', len(new.vertex_groups), 'blended verts', multi, 'parent', new.parent.name if new.parent else None)
import shutil  # noqa: E402
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
bpy.ops.object.select_all(action='DESELECT')
new.select_set(True)
bpy.context.view_layer.objects.active = new
print('== export', bpy.ops.export_scene.rdr_folder(directory=OUT, platform='XBOX', bundle_type='CHARACTER', bundle='aka'))
ch = rsc.read_chunks(open(os.path.join(OUT, 'aka', 'aka_lods.xrsc'), 'rb').read())
for t, k, n in rsc.read_names(open(os.path.join(OUT, 'aka', 'aka_lods.xrnt'), 'rb').read()):
    me = rsc.read_mod0(ch[k - 1].data)
    print(f'   {n}: format {me.format:#x}, bone byte {me.flags}, {len(me.vertices)} vertices, '
          f'{sum(map(len, me.batches))} packets, chunks {[c.tag for c in ch]}')
print('DONE')
