# In Blender (background): import aka_lods.xrsc, put an FBX animation on it with the add-on's retarget, dump bone
# positions every N frames.   blender -b --factory-startup --python tests/blender_retarget.py -- <fbx> <out.json> [step] [blend]
import json, os, sys, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402

args = sys.argv[sys.argv.index('--') + 1:]
FBX, OUT = args[0], args[1]
STEP = int(args[2]) if len(args) > 2 else 15
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=B + 'aka_lods.xrsc')
arm = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE'][0]
bpy.ops.object.select_all(action='DESELECT')
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
t = time.time()
print('== retarget', bpy.ops.import_anim.rdr_fbx_to_character(filepath=FBX, directory=os.path.dirname(FBX),
      files=[{'name': os.path.basename(FBX)}]), f'{time.time() - t:.1f} s')
print('   objects left', [o.name for o in bpy.context.scene.objects], 'action', arm.animation_data.action.name,
      'actions', [a.name for a in bpy.data.actions])
sc = bpy.context.scene
frames = {}
low = 9
for f in range(sc.frame_start, sc.frame_end + 1):
    sc.frame_set(f)
    for n in ('toe_l', 'toe_r', 'ankle_l', 'ankle_r'):
        low = min(low, (arm.matrix_world @ arm.pose.bones[n].head).z)
    if (f - sc.frame_start) % STEP == 0:
        frames[f] = {pb.name: [list(arm.matrix_world @ pb.head), list(arm.matrix_world @ pb.tail),
                               pb.parent.name if pb.parent else None] for pb in arm.pose.bones}
sc.frame_set(sc.frame_start)
rest_ankle = arm.data.bones['ankle_l'].head_local.z
print(f'   lowest foot point {low:.3f} (rest ankle height {rest_ankle:.3f}), frames {sc.frame_start}-{sc.frame_end}')
json.dump(frames, open(OUT, 'w'))
if len(args) > 3:
    bpy.ops.wm.save_as_mainfile(filepath=args[3])
