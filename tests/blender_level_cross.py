# Blender (background): a level imported from one platform, edited, written for the other: matched by zone names.
#   blender -b --factory-startup --python tests/blender_level_cross.py -- <xbox folder> <ps2 folder> <out>
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, ps2rsc, bnd  # noqa: E402
XB, PS, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()


def run(src, other, platform, out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    print('== import', os.path.basename(src), bpy.ops.import_scene.rdr_bundle(filepath=src))
    obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    moved = next(o for o in obs if o.name.startswith('zone_bldgFrontNS'))
    for v in moved.data.vertices:
        v.co.z += 1.0
    gone = next(o for o in obs if o.name.startswith('zone_houseFrontS'))
    gone_name = gone.name
    bpy.data.objects.remove(gone)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(5, -20, 1))
    cube = bpy.context.active_object
    cube.name = 'my_crate'
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    cube.select_set(True)
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform=platform,
                                        level_target=other)
    sub = os.path.join(out, os.listdir(out)[0])
    files = sorted(os.listdir(sub))
    print('   export', r, os.path.basename(sub), files)
    orig = rsc.read_chunks(open(other, 'rb').read())
    bundle = [f for f in files if f.endswith('rsc')][0]
    ed = rsc.read_chunks(open(os.path.join(sub, bundle), 'rb').read())
    changed = [i for i, (x, y) in enumerate(zip(orig, ed), 1) if x.data != y.data]
    print(f'   chunks {len(orig)} -> {len(ed)}, added {[c.tag for c in ed[len(orig):]]}, changed {changed}')
    from io_rdr_revolver import levelexport
    ps2 = bundle.endswith('.rsc') and not bundle.endswith('.xrsc')
    names = levelexport.zone_names(os.path.dirname(other), ps2, 'lvl_tomb')
    print('   changed are:', [names.get(i, '?') for i in changed], '| deleted', gone_name)


run(os.path.join(XB, 'lvl_tomb.xrsc'), os.path.join(PS, 'lvl_tomb.rsc'), 'PS2', os.path.join(OUT, 'to_ps2'))
run(os.path.join(PS, 'lvl_tomb.rsc'), os.path.join(XB, 'lvl_tomb.xrsc'), 'XBOX', os.path.join(OUT, 'to_xbox'))
print('DONE')
