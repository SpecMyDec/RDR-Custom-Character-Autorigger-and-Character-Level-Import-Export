# Blender (background): make a skeleton for other characters' bodies from aka's (their weights and skeletons
# stripped; optionally posed as an A pose) and measure how near the made joints come to the characters' own .skel,
# against aka's skeleton as it was.
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import mathutils  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import autorig, skelfit  # noqa: E402
from io_rdr_revolver.rdrformats import skel  # noqa: E402
X = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
OUT = next((a for a in sys.argv[sys.argv.index('--') + 1:] if not a.startswith('case=')), '') if '--' in sys.argv else ''
KEY = ('root', 'pelvis', 'hip_l', 'knee_l', 'ankle_l', 'spine_01', 'spine_02', 'neck_01', 'head', 'clavicle_l',
       'shoulder_l', 'elbow_l', 'wrist_l', 'shoulder_r', 'elbow_r', 'wrist_r', 'knee_r')
addon.register()
CASES = (('srd', 0), ('cls', 0), ('bty', 0), ('dad', 0), ('srd', 40))
ONLY = [a for a in sys.argv if a.startswith('case=')]  # case=srd:40, one Blender a case (many in one run of
if ONLY:                                                # Blender ran out of Python objects)
    c, d = ONLY[0][5:].split(':')
    CASES = ((c, int(d)),)
for code, a_pose in CASES:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.rdr_bundle(filepath=X + code + '_lods.xrsc')
    body = bpy.data.objects[code + '_lod_01']
    if a_pose:
        arm0 = body.find_armature()
        for name, deg in (('shoulder_l', -a_pose), ('shoulder_r', a_pose)):
            pb = arm0.pose.bones[name]
            q = mathutils.Quaternion((0, 1, 0), math.radians(deg))
            r = (arm0.matrix_world @ pb.bone.matrix_local).to_quaternion()
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = r.inverted() @ q @ r
        bpy.context.view_layer.update()
    model = autorig.evaluated_copy(bpy.context, body)
    model.name = 'model'
    gn = {g.index: g.name for g in body.vertex_groups}
    own = [gn[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in body.data.vertices]
    model.vertex_groups.clear()
    for o in list(bpy.data.objects):  # the character itself gone: only its bare mesh is left
        if o is not model:
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.rdr_bundle(filepath=X + 'aka_lods.xrsc')
    ref = bpy.data.objects['aka_lod_01']
    bpy.ops.object.select_all(action='DESELECT')
    model.select_set(True)
    ref.select_set(True)
    bpy.context.view_layer.objects.active = ref
    r = bpy.ops.object.rdr_make_skeleton()
    arm = model.find_armature()
    sk = addon.skeleton_from_armature(arm)
    truth = skel.load(X + code + '.skel')
    aka = skel.load(X + 'aka.skel')

    def err(s):
        return np.array([np.linalg.norm(np.subtract(s.bones[s.index(n)].position, truth.bones[truth.index(n)].position))
                         for n in KEY])
    before, after = err(aka), err(sk)
    print(f'== {code}{" A pose" if a_pose else ""}: {r}, armature {arm.name}, groups {len(model.vertex_groups)}')
    print(f'==   joints vs {code}.skel: aka skeleton mean {before.mean()*100:.1f} cm (max {before.max()*100:.1f}), '
          f'made {after.mean()*100:.1f} cm (max {after.max()*100:.1f})')
    print('==   ' + ', '.join(f'{n} {b*100:.0f}->{a*100:.0f}' for n, b, a in zip(KEY, before, after)))
    gm = {g.index: g.name for g in model.vertex_groups}
    ours = [gm[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in model.data.vertices]
    ARM = ('shoulder', 'elbow', 'wrist', 'thumb', 'finger')
    same = sum(a == b for a, b in zip(own, ours))
    body_to_arm = sum(1 for a, b in zip(own, ours) if not a.startswith(ARM) and b.startswith(ARM))
    arm_to_body = sum(1 for a, b in zip(own, ours) if a.startswith(ARM) and not b.startswith(ARM))
    print(f'==   weights: strongest bone same as its own {same}/{len(own)}; body vertices on arm bones {body_to_arm}, '
          f'arm vertices on body bones {arm_to_body}')
    if OUT:
        os.makedirs(OUT, exist_ok=True)
        open(os.path.join(OUT, f'{code}_made.skel'), 'w', newline='').write(skel.write(sk))
print('DONE')
