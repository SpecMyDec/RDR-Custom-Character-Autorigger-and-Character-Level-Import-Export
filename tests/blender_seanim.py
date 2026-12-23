# In Blender (background): import aka_lods.xrsc, put CoD .seanim clips on it (codanim.py, the model's .semodel), keep
# the CoD rig, and compare: every N frames both rigs' joint positions, and how far each matched limb points from the
# CoD one.   blender -b --factory-startup --python tests/blender_seanim.py -- <out.json> <semodel> <seanim>... [--blend f]
import json, math, os, sys, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402

args = sys.argv[sys.argv.index('--') + 1:]
blend = None
if '--blend' in args:
    i = args.index('--blend')
    blend = args[i + 1]
    args = args[:i] + args[i + 2:]
OUT, MODEL, CLIPS = args[0], args[1], args[2:]
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=B + 'aka_lods.xrsc')
arm = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE'][0]
bpy.ops.object.select_all(action='DESELECT')
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
t = time.time()
res = bpy.ops.import_anim.rdr_seanim_to_character(
    directory=os.path.dirname(CLIPS[0]), files=[{'name': os.path.basename(c)} for c in CLIPS], model=MODEL,
    keep_source=True)
print('== seanim import', res, f'{time.time() - t:.1f} s')
from io_rdr_revolver import retarget  # noqa: E402
out = {}
sc = bpy.context.scene
for clip in CLIPS:
    stem = os.path.splitext(os.path.basename(clip))[0]
    act = bpy.data.actions[f'{arm.name}_{stem}']
    src = bpy.data.objects[stem + '_cod']
    arm.animation_data.action = act
    mapping = retarget.match_bones(arm, src)
    print('  ', stem, 'matched', len(mapping), 'markers', len(act.pose_markers), 'range', tuple(act.frame_range))
    limbs = [('shoulder_l', 'elbow_l'), ('elbow_l', 'wrist_l'), ('shoulder_r', 'elbow_r'), ('elbow_r', 'wrist_r'),
             ('hip_l', 'knee_l'), ('knee_l', 'ankle_l'), ('hip_r', 'knee_r'), ('knee_r', 'ankle_r'),
             ('spine_02', 'neck_01'), ('neck_01', 'head')]
    worst = {}
    frames = {}
    low = 9
    f0, f1 = int(act.frame_range[0]), int(act.frame_range[1])
    for f in range(f0, f1 + 1):
        sc.frame_set(f)
        for a, b in limbs:
            if a in mapping and b in mapping:
                vt = (arm.matrix_world @ arm.pose.bones[b].head) - (arm.matrix_world @ arm.pose.bones[a].head)
                vs = (src.matrix_world @ src.pose.bones[mapping[b]].head) - (src.matrix_world @ src.pose.bones[mapping[a]].head)
                ang = math.degrees(vt.angle(vs))
                worst[f'{a}>{b}'] = max(worst.get(f'{a}>{b}', 0), ang)
        for n in ('ankle_l', 'ankle_r', 'toe_l', 'toe_r'):
            low = min(low, (arm.matrix_world @ arm.pose.bones[n].head).z)
        if (f - f0) % 8 == 0:
            frames[f] = {'rdr': {pb.name: [list(arm.matrix_world @ pb.head), pb.parent.name if pb.parent else None]
                                 for pb in arm.pose.bones},
                         'cod': {pb.name: [list(src.matrix_world @ pb.head), pb.parent.name if pb.parent else None]
                                 for pb in src.pose.bones if pb.name.startswith('j_')}}
    print('   worst limb direction difference (deg):', {k: round(v, 1) for k, v in worst.items()})
    print(f'   lowest foot point {low:.3f}, rest ankle {arm.data.bones["ankle_l"].head_local.z:.3f}')
    out[stem] = frames
json.dump(out, open(OUT, 'w'))
if blend:
    bpy.ops.wm.save_as_mainfile(filepath=blend)
