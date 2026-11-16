# Blender (background): a new character slot "zzc" from aka's files, with aka's imported body as its model.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc  # noqa: E402
OUT = sys.argv[sys.argv.index('--') + 1]
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=B + 'aka_lods.xrsc')
import shutil  # noqa: E402
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
D = os.path.join(OUT, 'zzc')  # the export's own folder, named for the character
bpy.ops.object.select_all(action='DESELECT')
body = bpy.data.objects['aka_lod_01']
body.select_set(True)
bpy.context.view_layer.objects.active = body
print('== export', bpy.ops.export_scene.rdr_folder(directory=OUT, platform='XBOX', bundle_type='CHARACTER', bundle='zzc',
                                                   copy_from='aka', textures=False))
print('== files', sorted(os.listdir(D)))
cr = open(os.path.join(D, 'zzc.cr')).read()
print('== cr', [l.strip() for l in cr.splitlines()[:6]])
print('== same as aka otherwise:', [l for l in cr.splitlines() if 'FileName' not in l] ==
      [l for l in open(B + 'aka.cr').read().splitlines() if 'FileName' not in l])
print('== names', rsc.read_names(open(os.path.join(D, 'zzc_lods.xrnt'), 'rb').read()))
