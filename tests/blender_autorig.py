# Blender (background): pose aka into an A pose and a T pose, bake each as an unrigged model, auto rig it back and
# measure how close it comes to aka's own rest mesh and weights.
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import mathutils  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import autorig  # noqa: E402
B = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
addon.register()
for label, arm_deg, leg_deg, scale in (('A pose', 45, 8, 1.0), ('T pose', 88, 0, 1.0), ('A pose, taller', 40, 5, 1.15)):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.rdr_bundle(filepath=B + 'aka_lods.xrsc')
    body = bpy.data.objects['aka_lod_01']
    arm = body.find_armature()
    rest = autorig.world_coords(body)
    for name, deg in (('shoulder_l', -arm_deg), ('shoulder_r', arm_deg), ('hip_l', -leg_deg), ('hip_r', leg_deg)):
        pb = arm.pose.bones[name]
        q = mathutils.Quaternion((0, 1, 0), math.radians(deg))  # out to the side, about the forward axis
        r = (arm.matrix_world @ pb.bone.matrix_local).to_quaternion()
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = r.inverted() @ q @ r
    bpy.context.view_layer.update()
    mine = autorig.evaluated_copy(bpy.context, body)
    mine.name = 'mine'
    mine.vertex_groups.clear()
    mine.data.transform(mathutils.Matrix.Scale(scale, 4))
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    mine.select_set(True)
    body.select_set(True)
    bpy.context.view_layer.objects.active = body
    r = bpy.ops.object.rdr_auto_rig()
    got = autorig.world_coords(mine)
    err = np.linalg.norm(got - rest, axis=1)
    # weights: the strongest bone per vertex, against aka's own
    def top(ob):
        names = {g.index: g.name for g in ob.vertex_groups}
        return [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in ob.data.vertices]
    same = sum(a == b for a, b in zip(top(body), top(mine)))
    print(f'== {label}: {r}, back to rest within 1 cm {int((err < 0.01).sum())}/{len(err)}, mean {err.mean()*100:.2f} cm, '
          f'max {err.max()*100:.1f} cm; strongest bone same {same}/{len(err)}; parent {mine.parent.name if mine.parent else None}')
print('DONE')
