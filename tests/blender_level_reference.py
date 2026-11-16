# Blender (background): a level imported from one platform, written for the other with the unedited games set in
# the add-on's preferences as the reference (nothing of the other platform beside the import).
#   blender -b --factory-startup --python tests/blender_level_reference.py -- <xbox game> <ps2 game> <work>
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, disc  # noqa: E402
XREF, PREF, WORK = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()


def setup_prefs():
    # background Blender: the add-on is loaded by path, so its preferences are made by hand
    import addon_utils
    bpy.context.preferences.addons.new().module = 'io_rdr_revolver'
    prefs = bpy.context.preferences.addons['io_rdr_revolver'].preferences
    prefs.xbox_reference, prefs.ps2_reference = XREF, PREF


def run(ps2_import):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    setup_prefs()
    # the import alone in its folder: the bundle and its own zone files, nothing of the other platform
    src = os.path.join(WORK, 'src_ps2' if ps2_import else 'src_xbox')
    shutil.rmtree(src, ignore_errors=True)
    os.makedirs(src)
    _a, files = disc.level_files(disc.open_reference(PREF if ps2_import else XREF), 'lvl_tomb', ps2_import)
    for n, d in files.items():
        open(os.path.join(src, n), 'wb').write(d)
    path = os.path.join(src, 'lvl_tomb.rsc' if ps2_import else 'lvl_tomb.xrsc')
    print('== import', os.path.basename(path), bpy.ops.import_scene.rdr_bundle(filepath=path))
    obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    moved = next(o for o in obs if o.name.startswith('zone_bldgFrontNS'))
    for v in moved.data.vertices:
        v.co.z += 1.0
    bpy.ops.mesh.primitive_cube_add(size=2, location=(5, -20, 1))
    cube = bpy.context.active_object
    cube.name = 'my_crate'
    out = os.path.join(WORK, 'out_' + ('xbox' if ps2_import else 'ps2'))
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    cube.select_set(True)
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL',
                                        level_platform='XBOX' if ps2_import else 'PS2')
    sub = os.path.join(out, 'lvl_tomb')
    files = sorted(os.listdir(sub))
    print('   export', r, files)
    bundle = [f for f in files if f.endswith('rsc')][0]
    ref_files = disc.level_files(disc.open_reference(XREF if ps2_import else PREF), 'lvl_tomb', not ps2_import)[1]
    orig = rsc.read_chunks(ref_files[bundle])
    ed = rsc.read_chunks(open(os.path.join(sub, bundle), 'rb').read())
    changed = [i for i, (x, y) in enumerate(zip(orig, ed), 1) if x.data != y.data]
    print(f'   {bundle}: chunks {len(orig)} -> {len(ed)}, added {[c.tag for c in ed[len(orig):]]}, changed {changed}')


run(False)
run(True)
print('DONE')
