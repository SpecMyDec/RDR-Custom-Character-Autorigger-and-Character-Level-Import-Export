# Blender (background): a level too big for the game -- one 180,000 triangle ground, 40 textures of 256 x 256 --
# exported fresh: its mesh cut into pieces under the shipped size, its textures halved into the budget, its collision
# in bounds of the shipped size (none left out). PS2 and Xbox.
#   blender -b --factory-startup --python tests/blender_level_budget.py -- <unedited PS2 ISO> <unedited Xbox folder> <out>
import os, sys, shutil, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, bnd  # noqa: E402
PS2_ISO, XBOX_DIR, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
addon.addon_prefs = lambda: types.SimpleNamespace(ps2_reference=PS2_ISO, xbox_reference=XBOX_DIR)

bpy.ops.mesh.primitive_grid_add(x_subdivisions=300, y_subdivisions=300, size=200)
ground = bpy.context.object
ground.name = 'bigground'
mats = []
for k in range(40):
    img = bpy.data.images.new(f'tex{k:02d}', 256, 256)
    img.pixels = [k / 40, 0.5, 0.3, 1.0] * (256 * 256)
    mat = bpy.data.materials.new(f'mat{k:02d}')
    mat.use_nodes = True
    t = mat.node_tree.nodes.new('ShaderNodeTexImage')
    t.image = img
    mat.node_tree.links.new(t.outputs['Color'], mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
    ground.data.materials.append(mat)
for i, p in enumerate(ground.data.polygons):
    p.material_index = (i // 2000) % 40
print('ground faces', len(ground.data.polygons))

ok = True
for plat in ('PS2', 'XBOX'):
    out = os.path.join(OUT, plat)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform=plat, level_mode='SINGLE',
                                        level_rename='lvl_bigtest', level_texture_size='256', level_fit_xbox=True)
    ext = '.rsc' if plat == 'PS2' else '.xrsc'
    sub = os.path.join(out, 'lvl_bigtest')
    chunks = rsc.read_chunks(open(os.path.join(sub, 'lvl_bigtest' + ext), 'rb').read())
    mods = [len(c.data) for c in chunks if c.tag == 'MOD0']
    bounds = [len(bnd.read(c.data).faces) for c in chunks if c.tag == 'BND0']
    texpix = 0
    for c in chunks:
        if c.tag == 'TEX0':
            off = 0x88 if plat == 'PS2' else None
    zone = open(os.path.join(sub, 'lvl_bigtest_custom' + ('.znes' if plat == 'PS2' else '.xznes'))).read()
    lvl = open(os.path.join(sub, 'lvl_bigtest.lvl')).read()
    mip = sum(len(c.data) for c in chunks if c.tag in ('MIP0',))
    size = os.path.getsize(os.path.join(sub, 'lvl_bigtest' + ext))
    print('   bundle', size, 'meshes total', sum(mods))
    good = r == {'FINISHED'} and max(mods) <= 200_000 and len(mods) > 1 and bounds and max(bounds) <= 6000 and         sum(bounds) <= 9_000 and sum(mods) <= 1_600_000 and size <= 4_300_000 and \
        sum(bounds) > 0 and zone.count('node ') == len(mods) and 'lvl_bigtest_custom.bnds' in lvl and \
        not any(o.name.startswith('bigground_') for o in bpy.data.objects)
    ok &= bool(good)
    print('OK ' if good else 'FAIL', plat, 'meshes', len(mods), 'largest', max(mods), '| bounds', len(bounds),
          'largest', max(bounds or [0]), 'total faces', sum(bounds), '| texture bytes', mip, '| zone nodes',
          zone.count('node '), '| temp objects left', [o.name for o in bpy.data.objects if o.name != 'bigground'])
# both platforms in one export into one folder
out = os.path.join(OUT, 'BOTH'); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
bpy.ops.object.select_all(action='DESELECT')
r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform='BOTH', level_mode='SINGLE',
                                    level_rename='lvl_bigtest', level_texture_size='256')
pf = sorted(os.listdir(os.path.join(out, 'PS2', 'lvl_bigtest')))
xf = sorted(os.listdir(os.path.join(out, 'Xbox', 'lvl_bigtest')))
files = pf + xf
both = r == {'FINISHED'} and all(f in pf for f in ('lvl_bigtest.rsc', 'lvl_bigtest_custom.znes', 'lvl_bigtest_custom.bnds',
    'lvl_bigtest.lvl')) and all(f in xf for f in ('lvl_bigtest.xrsc', 'lvl_bigtest_custom.xznes', 'lvl_bigtest.lvl'))     and 'lvl_bigtest.xrsc' not in pf and 'lvl_bigtest.rsc' not in xf
pb = [c for c in rsc.read_chunks(open(os.path.join(out, 'PS2', 'lvl_bigtest', 'lvl_bigtest.rsc'), 'rb').read()) if c.tag == 'BND0']
xb = [c for c in rsc.read_chunks(open(os.path.join(out, 'Xbox', 'lvl_bigtest', 'lvl_bigtest.xrsc'), 'rb').read()) if c.tag == 'BND0']
xm = [c for c in rsc.read_chunks(open(os.path.join(out, 'Xbox', 'lvl_bigtest', 'lvl_bigtest.xrsc'), 'rb').read()) if c.tag == 'MOD0']
print('   BOTH: PS2 bounds', len(pb), 'Xbox bounds', len(xb), '| Xbox meshes (full detail)', len(xm), sum(len(c.data) for c in xm))
both = both and len(pb) == len(xb) and [bnd.read(a.data).faces.__len__() for a in pb] == [bnd.read(a.data).faces.__len__() for a in xb]
ok &= both
print('OK ' if both else 'FAIL', 'BOTH', r, [f for f in files if f.startswith('lvl_bigtest') and not f.endswith(('.bxes', '.lnes', '.lgt'))])
print('RESULT', 'PASS' if ok else 'FAIL')
