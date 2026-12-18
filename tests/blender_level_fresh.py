# Blender (background): a brand-new level exported from no level bundle -- a textured ground and a box, nothing
# imported -- for the PS2 (.rsc) and the Xbox (.xrsc), single and as a Showdown map; read back and checked.
#   blender -b --factory-startup --python tests/blender_level_fresh.py -- <unedited PS2 ISO> <unedited Xbox folder> <out>
import os, sys, shutil, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, bnd  # noqa: E402
PS2_ISO, XBOX_DIR, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
# the add-on's preferences (the unedited games), as the user sets them
addon.addon_prefs = lambda: types.SimpleNamespace(ps2_reference=PS2_ISO, xbox_reference=XBOX_DIR)

# a ground with a texture and a box
img = bpy.data.images.new('fresh_ground', 64, 64)
img.pixels = [0.4, 0.3, 0.2, 1.0] * (64 * 64)
mat = bpy.data.materials.new('fresh_ground')
mat.use_nodes = True
tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
tex.image = img
mat.node_tree.links.new(tex.outputs['Color'], mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
bpy.ops.mesh.primitive_plane_add(size=40)
ground = bpy.context.object
ground.name = 'ground'
ground.data.materials.append(mat)
bpy.ops.mesh.primitive_cube_add(size=2, location=(3, 0, 1))
box = bpy.context.object
box.name = 'crate'
box.data.materials.append(mat)

ok = True
for plat, mode, name in (('PS2', 'SINGLE', 'lvl_myfresh'), ('XBOX', 'SINGLE', 'lvl_myfresh'),
                         ('PS2', 'SHOWDOWN', 'lvl_myarena')):
    out = os.path.join(OUT, f'{plat}_{mode}')
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform=plat, level_mode=mode,
                                        level_rename=name)
    ext = '.rsc' if plat == 'PS2' else '.xrsc'
    stems = [name] if mode == 'SINGLE' else [name + '2', name + '4']
    for stem in stems:
        sub = os.path.join(out, stem)
        files = sorted(os.listdir(sub)) if os.path.isdir(sub) else []
        bundle = os.path.join(sub, stem + ext)
        if not os.path.isfile(bundle):
            print('FAIL', plat, mode, stem, r, files)
            ok = False
            continue
        chunks = rsc.read_chunks(open(bundle, 'rb').read())
        tags = [c.tag for c in chunks]
        bounds = [bnd.read(c.data) for c in chunks if c.tag == 'BND0']
        lvl = open(os.path.join(sub, stem + '.lvl'), errors='ignore').read()
        zone = [f for f in files if f.endswith('.znes' if plat == 'PS2' else '.xznes')]
        base = 'saloon' if mode == 'SINGLE' else 'ranch'
        extras = [f for f in files if f.endswith(('.spwn', '.aisp', '.lgt', '_nav.rsc', '_nav.xrsc', '.lnes', '.bxes'))]
        foreign = [f for f in files if base in f.lower() and 'shbox' not in f.lower()]
        lines_listed = all(f.lower() in lvl.lower() for f in files if f.endswith(('.lnes', '.bxes')))
        good = tags.count('MOD0') == 2 and tags.count('PMT0') > 0 and bounds and zone and \
            all(z.replace('.xznes', '.znes') in lvl for z in zone) and any(f.endswith('.bnds') for f in files) and \
            len(extras) >= 5 and not foreign and lines_listed and stem + '.spwn' in files and \
            not any(f.endswith('.enm') for f in files) and len([f for f in files if f.endswith('.bnds')]) == 1
        print('   base files:', len(extras), '| base-named left:', foreign[:3], '| lines/boxes listed in .lvl:',
              lines_listed)
        ok &= bool(good)
        print('OK ' if good else 'FAIL', plat, mode, stem, r, files,
              {t: tags.count(t) for t in sorted(set(tags))}, 'collision faces', sum(len(b.faces) for b in bounds))
print('RESULT', 'PASS' if ok else 'FAIL')
