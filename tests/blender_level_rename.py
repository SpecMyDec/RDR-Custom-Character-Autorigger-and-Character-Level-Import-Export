# Blender (background): a level imported, a crate added, written as another level (Export as level).
#   blender -b --factory-startup --python tests/blender_level_rename.py -- <lvl_x.rsc> <new name> <out>
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc  # noqa: E402
SRC, NEW, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=SRC))
bpy.ops.mesh.primitive_cube_add(size=2, location=(5, -20, 1))
cube = bpy.context.active_object
cube.name = 'crate'
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
bpy.ops.object.select_all(action='DESELECT')
cube.select_set(True)
ps2 = SRC.lower().endswith('.rsc')
r = bpy.ops.export_scene.rdr_folder(directory=OUT, bundle_type='LEVEL', level_platform='PS2' if ps2 else 'XBOX',
                                    level_rename=NEW)
print('== export', r, sorted(os.listdir(OUT)))
sub = os.path.join(OUT, NEW)
files = sorted(os.listdir(sub))
old = os.path.splitext(os.path.basename(SRC))[0]
print(f'   {len(files)} files, e.g. {files[:6]}')
print('   files still named', old, ':', [f for f in files if f.lower().startswith(old + '_') or f.lower().startswith(old + '.')])
left = []
for f in files:
    if f.lower().endswith(('.lvl', '.znes', '.xznes', '.bnds', '.lnes', '.bxes', '.spwn', '.aisp', '.lgt', '.shadows')):
        t = open(os.path.join(sub, f), errors='ignore').read().lower()
        if old + '_' in t or old + '.' in t:
            left.append(f)
print('   text files still naming', old, ':', left)
lvl = open(os.path.join(sub, NEW + '.lvl')).read()
print('   .lvl lists:', [l.strip() for l in lvl.splitlines() if l.strip().lower().startswith(NEW)][:5], '...')
bundle = rsc.read_chunks(open(os.path.join(sub, NEW + ('.rsc' if ps2 else '.xrsc')), 'rb').read())
orig = rsc.read_chunks(open(SRC, 'rb').read())
print(f'   bundle: {len(orig)} -> {len(bundle)} chunks, added {[c.tag for c in bundle[len(orig):]]}')
print('DONE')
