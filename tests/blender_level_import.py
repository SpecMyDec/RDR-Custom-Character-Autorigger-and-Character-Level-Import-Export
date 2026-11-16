# Blender (background): import a level bundle and report what came in.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
name = sys.argv[sys.argv.index('--') + 1]
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=B + name))
obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
mats = {m for o in obs for m in o.data.materials}
noimg = [m.name for m in mats if m.get('rdr_textures') and not addon.material_image(m)]
print(f'   {len(obs)} meshes, {sum(len(o.data.polygons) for o in obs)} faces, {len(mats)} materials, '
      f'{len(bpy.data.images)} images, materials without image {noimg[:8]}')
o = max(obs, key=lambda o: len(o.data.polygons))
print('   biggest', o.name, len(o.data.polygons), 'uv layers', [l.name for l in o.data.uv_layers],
      'colors', [a.name for a in o.data.color_attributes])
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index('--') + 2])
print('DONE')
