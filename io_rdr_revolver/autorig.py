"""Rig a new model to a Red Dead Revolver skeleton from an imported character: fit its size, find how its arms and legs
are posed (I, A or T pose: anything from hanging to raised), pose the character's armature to match, copy the
character's weights from its posed mesh, then take the new model back to the skeleton's rest pose (the game's I pose)
by undoing each vertex's blend of bone transforms. The model ends bound to the unposed armature, as the exporter
wants it: the game draws a character from its rest pose.

A limb's pose is the direction from its joint (shoulder, hip) to the model's farthest point on that side; the same
measure on the character gives the rest direction, and the joint's bone turns from one to the other (the limb below it
follows, straight: bent elbows or knees are kept as the model has them).
"""
from __future__ import annotations

import bpy
import mathutils
import numpy as np

LIMBS = {  # joint bone: (bones whose weight marks the limb on the character, arm or leg)
    'shoulder_l': (('shoulder_l', 'elbow_l', 'wrist_l', 'thumb', 'finger'), 'arm'),
    'shoulder_r': (('shoulder_r', 'elbow_r', 'wrist_r', 'thumb', 'finger'), 'arm'),
    'hip_l': (('hip_l', 'knee_l', 'ankle_l', 'toe_l'), 'leg'),
    'hip_r': (('hip_r', 'knee_r', 'ankle_r', 'toe_r'), 'leg'),
}


def world_coords(ob, mesh=None):
    me = mesh or ob.data
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world)
    return co @ mw[:3, :3].T + mw[:3, 3]


def evaluated_copy(context, ob):
    """A new object holding ob's mesh as shown now (modifiers, the armature's pose), with its vertex groups."""
    dg = context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    cp = ob.copy()
    cp.data = me
    cp.modifiers.clear()
    cp.parent = None
    cp.matrix_world = ob.matrix_world
    context.scene.collection.objects.link(cp)
    return cp


def farthest(points, origin):
    if len(points) == 0:
        return None
    d = np.linalg.norm(points - origin, axis=1)
    return points[int(np.argmax(d))]


def limb_points(coords, side_x, joint, kind, scale, mask=None):
    """The model's points that can only be that limb: past the joint sideways (arms) or below the knee line on
    that side (legs)."""
    x, z = coords[:, 0] * np.sign(side_x), coords[:, 2]
    if kind == 'arm':
        sel = (x > abs(side_x) + 0.15 * scale) & (z > joint[2] - 0.75 * scale)
    else:
        sel = (x > 0.02 * scale) & (z < joint[2] - 0.35 * scale)
    if mask is not None:
        sel &= mask
    return coords[sel]


def bone_matrices(arm):
    """Each bone's pose transform in world space (rest -> posed), by bone name."""
    aw = arm.matrix_world
    aw_inv = aw.inverted()
    return {pb.name: aw @ pb.matrix @ pb.bone.matrix_local.inverted() @ aw_inv for pb in arm.pose.bones}


def unpose(ob, arm):
    """Move ob's vertices from the armature's current pose to its rest pose, by the inverse of each vertex's blended
    bone transforms (exact for the weights it has: posing it again gives back where it was)."""
    mats = bone_matrices(arm)
    names = {g.index: g.name for g in ob.vertex_groups}
    mw = ob.matrix_world
    mw_inv = mw.inverted()
    moved = 0
    for v in ob.data.vertices:
        acc = mathutils.Matrix(((0.0,) * 4,) * 4)
        total = 0.0
        for g in v.groups:
            m = mats.get(names.get(g.group))
            if m is None or g.weight <= 0:
                continue
            acc += m * g.weight
            total += g.weight
        if total <= 0:
            continue
        acc *= 1.0 / total
        try:
            inv = acc.inverted()
        except ValueError:
            continue
        v.co = mw_inv @ (inv @ (mw @ v.co))
        moved += 1
    ob.data.update()
    return moved


def fit_to(targets, ref_coords):
    """Scale and move the targets together (their data, so their objects keep no transform) to stand where the
    character does and be as tall."""
    allc = np.concatenate([world_coords(o) for o in targets])
    lo, hi = allc.min(0), allc.max(0)
    rlo, rhi = ref_coords.min(0), ref_coords.max(0)
    s = (rhi[2] - rlo[2]) / max(hi[2] - lo[2], 1e-6)
    src_c = mathutils.Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))
    dst_c = mathutils.Vector(((rlo[0] + rhi[0]) / 2, (rlo[1] + rhi[1]) / 2, rlo[2]))
    m = mathutils.Matrix.Translation(dst_c) @ mathutils.Matrix.Scale(s, 4) @ mathutils.Matrix.Translation(-src_c)
    for o in targets:
        if o.data.users > 1:
            o.data = o.data.copy()
        o.data.transform(m @ o.matrix_world)
        o.parent = None
        o.matrix_world = mathutils.Matrix.Identity(4)
    return s


def arm_direction(rest_dir, side, angle):
    """The rest direction turned out sideways to angle degrees from straight down (0 an I pose, 90 a T pose),
    in its own front-back plane."""
    a = np.radians(angle)
    out = np.array((np.sign(side) * np.sin(a), rest_dir[1], -np.cos(a)))
    return out / np.linalg.norm(out)


def pose_to_match(src, arm, targets, arm_angle=None):
    """Turn the armature's shoulders and hips so its limbs point where the targets' do. Returns {bone: degrees}.
    arm_angle: the model's arms, degrees out from straight down, instead of finding them (None finds them)."""
    src_co = world_coords(src)
    groups = {g.index: g.name for g in src.vertex_groups}
    # which character points belong to each limb: weighted mostly to its bones
    owner = np.full(len(src_co), '', dtype=object)
    for v in src.data.vertices:
        if v.groups:
            g = max(v.groups, key=lambda g: g.weight)
            owner[v.index] = groups.get(g.group, '')
    tgt_co = np.concatenate([world_coords(o) for o in targets])
    rlo, rhi = src_co.min(0), src_co.max(0)
    scale = rhi[2] - rlo[2]
    aw = arm.matrix_world
    turned = {}
    for joint, (marks, kind) in LIMBS.items():
        pb = arm.pose.bones.get(joint)
        if pb is None:
            continue
        head = np.array(aw @ pb.bone.head_local)
        side = head[0] if abs(head[0]) > 1e-4 else (1.0 if joint.endswith('_l') else -1.0)
        suffix = joint[-2:]
        mask = np.array([any(o.startswith(mk) for mk in marks) and o.endswith(suffix) for o in owner])
        rest_tip = farthest(src_co[mask], head)
        if rest_tip is None:
            continue
        if kind == 'arm' and arm_angle is not None:
            rest_dir = (rest_tip - head) / np.linalg.norm(rest_tip - head)
            pose_tip = head + arm_direction(rest_dir, side, arm_angle)
        else:
            pose_tip = farthest(limb_points(tgt_co, side, head, kind, scale), head)
        if pose_tip is None:
            continue
        a = mathutils.Vector(rest_tip - head).normalized()
        b = mathutils.Vector(pose_tip - head).normalized()
        q_world = a.rotation_difference(b)
        # the turn in the bone's own space, about its head
        rest = (aw @ pb.bone.matrix_local).to_quaternion()
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = rest.inverted() @ q_world @ rest
        turned[joint] = round(np.degrees(a.angle(b)), 1)
        bpy.context.view_layer.update()
    return turned


def bake_shown(context, ob, keep=None):
    """ob's mesh made what is shown: its own armature's pose and its shape keys applied (its other modifiers left
    as modifiers), its armature modifiers and vertex groups removed and its parent let go, so the rig starts from
    the model as it is seen. keep: an armature whose modifier is left alone. Returns whether it changed anything."""
    arms = [md for md in ob.modifiers if md.type == 'ARMATURE' and md.object is not keep]
    parent_arm = ob.parent is not None and ob.parent.type == 'ARMATURE' and ob.parent is not keep
    if not arms and not ob.data.shape_keys and not parent_arm:
        return False
    others = [md for md in ob.modifiers if md.type != 'ARMATURE' and md.show_viewport]
    for md in others:
        md.show_viewport = False
    try:
        dg = context.evaluated_depsgraph_get()
        dg.update()
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    finally:
        for md in others:
            md.show_viewport = True
    old = ob.data
    ob.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    for md in arms:
        ob.modifiers.remove(md)
    if me.shape_keys:
        ob.shape_key_clear()
    if parent_arm:
        mw = ob.matrix_world.copy()
        ob.parent = None
        ob.matrix_world = mw
    ob.vertex_groups.clear()
    return True


def arm_check(src, arm, targets):
    """After the rig: how far each of the model's arms is from the character's rest direction, in degrees (the
    farthest point of the vertices weighted mostly to the arm, from the shoulder); {} for arms not found."""
    out = {}
    aw = arm.matrix_world
    src_co = world_coords(src)
    sg = {g.index: g.name for g in src.vertex_groups}
    s_owner = np.array([sg.get(max(v.groups, key=lambda g: g.weight).group, '') if v.groups else ''
                        for v in src.data.vertices], dtype=object)
    t_co, t_owner = [], []
    for o in targets:
        tg = {g.index: g.name for g in o.vertex_groups}
        t_co.append(world_coords(o))
        t_owner += [tg.get(max(v.groups, key=lambda g: g.weight).group, '') if v.groups else ''
                    for v in o.data.vertices]
    t_co = np.concatenate(t_co)
    t_owner = np.array(t_owner, dtype=object)
    for side in ('l', 'r'):
        pb = arm.pose.bones.get(f'shoulder_{side}')
        if pb is None:
            continue
        head = np.array(aw @ pb.bone.head_local)
        marks = ('shoulder', 'elbow', 'wrist', 'thumb', 'finger')

        def tip(co, owner):
            m = np.array([o.startswith(marks) and o.endswith('_' + side) for o in owner])
            return farthest(co[m], head)
        a, b = tip(src_co, s_owner), tip(t_co, t_owner)
        if a is None or b is None:
            continue
        out[side] = round(float(np.degrees(mathutils.Vector(a - head).angle(mathutils.Vector(b - head), 0.0))), 1)
    return out


def auto_rig(context, src, targets, fit=True, most=3, arm_angle=None):
    """src: an imported character mesh bound to its armature; targets: the new model's meshes.
    arm_angle: the model's arms in degrees out from straight down (0 I pose, 45 an A pose, 90 T pose); None
    finds them."""
    arm = src.find_armature()
    if arm is None:
        raise ValueError(f'{src.name} is not bound to an armature: import the character with its skeleton')
    for o in targets:
        if o.data.users > 1:
            o.data = o.data.copy()
        bake_shown(context, o, keep=arm)
    for pb in arm.pose.bones:  # start from rest
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    context.view_layer.update()
    scale = fit_to(targets, world_coords(src)) if fit else 1.0
    turned = pose_to_match(src, arm, targets, arm_angle)
    posed = evaluated_copy(context, src)  # the character in the model's pose, carrying its weights
    try:
        with context.temp_override(active_object=posed, object=posed, selected_objects=[posed] + targets,
                                   selected_editable_objects=[posed] + targets):
            bpy.ops.object.data_transfer(use_reverse_transfer=False, data_type='VGROUP_WEIGHTS', use_create=True,
                                         vert_mapping='POLYINTERP_NEAREST', layers_select_src='ALL',
                                         layers_select_dst='NAME', mix_mode='REPLACE')
    finally:
        me = posed.data
        bpy.data.objects.remove(posed, do_unlink=True)
        bpy.data.meshes.remove(me)
    for o in targets:
        with context.temp_override(active_object=o, object=o, selected_objects=[o], selected_editable_objects=[o]):
            bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=most)
            bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL', lock_active=False)
        unpose(o, arm)
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
    context.view_layer.update()
    for o in targets:
        mw = o.matrix_world.copy()
        o.parent = arm
        o.matrix_world = mw
        mdf = next((md for md in o.modifiers if md.type == 'ARMATURE'), None)
        if mdf is None:
            mdf = o.modifiers.new('Armature', 'ARMATURE')
        mdf.object = arm
    return scale, turned
