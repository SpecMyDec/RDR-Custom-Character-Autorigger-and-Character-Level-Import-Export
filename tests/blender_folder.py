# In Blender (background): import a character with its .xtex textures, export the folder for Xbox and PS2, and check
# the models and textures that come out.  blender -b --factory-startup --python tests/blender_folder.py -- <out dir>
import os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import builder, mod, tex  # noqa: E402

OUT = sys.argv[sys.argv.index('--') + 1]
XMODS = os.environ.get('RDR_SAMPLES', 'samples') + '/@xmod/'
XTEX = os.environ.get('RDR_SAMPLES', 'samples') + '/@xtex/'
SKEL = os.environ.get('RDR_SAMPLES', 'samples') + '/@All PS2 character model files/aka.skel'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)

obs = []
for name in ('aka_lod_01', 'hat_aka_lod_01'):
    ob = addon.import_model(bpy.context, XMODS + name + '.xmod', SKEL, 'AUTO', 'head', XTEX, True)
    obs.append(ob)
    mat = ob.data.materials[0]
    img = addon.material_image(mat)
    print(f'== {name}: material {mat.name}, texture {addon.material_textures(mat)}, image '
          f'{img.name if img else None} {tuple(img.size) if img else ""}')

for platform, folder in (('XBOX', 'xbox'), ('PS2', 'ps2')):
    out = os.path.join(OUT, folder)
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    bpy.ops.object.select_all(action='DESELECT')
    for ob in obs:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    r = bpy.ops.export_scene.rdr_folder(directory=out, platform=platform, join=False)
    files = sorted(os.listdir(out))
    print(f'== {platform}: {r}, files {files}')
    for f in files:
        p = os.path.join(out, f)
        if f.endswith(('.xmod', '.mod')):
            m = mod.load(p)
            print(f'   {f}: {m.version}, {len(m.positions)} positions, {m.header_totals[1]} triangles, '
                  f'textures {[x.textures for x in m.materials]}')
        else:
            t = tex.load(p)
            src = tex.load(XTEX + os.path.splitext(f)[0] + '.xtex')
            a, b = src.image.astype(np.float64), t.image.astype(np.float64)
            if not t.type in (tex.DXT5, tex.PA8, tex.RGBA8888):
                a, b = a[..., :3], b[..., :3]
            mse = ((a - b) ** 2).mean()
            print(f'   {f}: type {t.type}, {t.width}x{t.height}, {len(t.mips)} mips, vs game texture '
                  f'{99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse):.1f} dB')
print('DONE')
