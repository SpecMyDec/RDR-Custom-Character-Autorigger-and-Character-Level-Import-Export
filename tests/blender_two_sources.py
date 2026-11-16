# Blender (background): models + collision from one level, the scene (spawns, paths, volumes) from another with some
# files left out, exported as the scene's level.
#   blender -b --factory-startup --python tests/blender_two_sources.py -- <geometry lvl.rsc> <scene lvl.rsc> <out>
import os, sys, shutil, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import levellayout as L  # noqa: E402
GEO, SCENE, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.addons.new().module = 'io_rdr_revolver'
bpy.context.preferences.addons['io_rdr_revolver'].preferences.ps2_reference = \
    os.environ.get('RDR_ISO', 'RDR_VANILLA.iso')
scene_stem = os.path.splitext(os.path.basename(SCENE))[0]
files = L.layout_files(os.path.dirname(SCENE), scene_stem)
skip = [f for f in files if f.lower().endswith('_fire_lines.lnes')]
print('== scene files of', scene_stem, len(files), files, '| leaving out', skip)
# the operator's checklist is filled by its check(): here the same call the dialog makes
# two imports: the models and collision of one level, then only the scene of the other
r1 = bpy.ops.import_scene.rdr_bundle('EXEC_DEFAULT', filepath=GEO, import_scene=False)
r2 = bpy.ops.import_scene.rdr_bundle('EXEC_DEFAULT', filepath=SCENE, models=False, collision=False,
                                      scene_items=[{'name': f, 'use': f not in skip} for f in files], scene_listed=SCENE)
print('== imports', r1, r2, '| images', len(bpy.data.images))
root = bpy.data.collections[L.ROOT]
print('   layout collections:', [c.name for c in root.children])
meshes = [o for o in bpy.context.scene.objects if o.get('rdr_chunk')]
shells = [o for o in bpy.context.scene.objects if o.get('rdr_bound_chunk')]
print(f'   {len(meshes)} meshes and {len(shells)} collision shells from {os.path.basename(GEO)}')
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
bpy.ops.object.select_all(action='DESELECT')
r = bpy.ops.export_scene.rdr_folder(directory=OUT, bundle_type='LEVEL', level_platform='PS2', level_rename=scene_stem)
sub = os.path.join(OUT, scene_stem)
out = sorted(os.listdir(sub))
print('== export', r, len(out), 'files')
lvl = open(os.path.join(sub, scene_stem + '.lvl')).read()
sec = lambda name: re.findall(r'\S+', re.search(name + r'\s*\{(.*?)\}', lvl, re.S)[1])
print('   .lvl Lines:', sec('Lines'))
print('   .lvl Boxes:', sec('Boxes'))
missing = [f for f in sec('Lines') + sec('Boxes') + sec('Zones') + sec('Bounds')
           if not any(o.lower() == f.lower() for o in out)]
print('   listed but missing:', missing)
same_spawns = open(os.path.join(sub, scene_stem + '.spwn')).read().split() == \
    open(os.path.join(os.path.dirname(SCENE), scene_stem + '.spwn')).read().split()
print('   spawns are', scene_stem + "'s own:", same_spawns)
print('DONE')
