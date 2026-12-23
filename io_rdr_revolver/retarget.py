"""Put an animation from another rig (an FBX from Unity, Mixamo, or the unity_anim_to_fbx converter; a Call of Duty
clip through codanim.py; or another RDR character) onto a Red Dead Revolver character's armature.

How: each RDR bone is matched to a source bone by name (Unity humanoid, Mixamo and common names; same names for
RDR to RDR). The RDR rig is first posed into the source's rest pose (arms hanging down -> the source's T-pose, bone
by bone, by turning each bone onto the source bone's direction), then every frame each matched bone gets the
source bone's turn away from its rest, in world space -- so the bones' own axes and rolls do not matter. Bones with
no match (pelvis, coattail ...) follow their parent. The hips' movement is scaled by the two rigs' hip heights;
"Keep feet planted" then bends the legs (two-bone IK) so the ankles follow the source's feet, scaled the same way,
and the feet keep the source's turn.

The result is a new action on the RDR armature, keyed every frame.
"""
import math
import os
import re

import bpy
from bpy_extras.io_utils import ExportHelper
from mathutils import Matrix, Quaternion, Vector

SIDES = (('_l', 'left', 'l', 'le'), ('_r', 'right', 'r', 'ri'))

# RDR bone (with {s} for _l/_r) -> source names, normalized (lower case, letters and digits only, {S} = left/right,
# {x} = l/r, {c} = le/ri as Call of Duty names them). The first a source has, and no earlier RDR bone took, wins; spine_02 is matched before spine_01.
CANDIDATES = [
    ('root', ['jmainroot', 'hips', 'pelvis', 'bip01pelvis', 'bippelvis']),
    ('spine_02', ['jspine4', 'upperchest', 'spine2', 'chest', 'spine1', 'spine02', 'bip01spine2', 'bip01spine1']),
    ('spine_01', ['jspineupper', 'chest', 'spine1', 'spine', 'spine01', 'bip01spine1', 'bip01spine']),
    ('neck_01', ['jneck', 'neck', 'neck1', 'neck01', 'bip01neck']),
    ('head', ['jhead', 'head', 'bip01head']),
    ('clavicle{s}', ['jclavicle{c}', '{S}shoulder', 'clavicle{x}', '{x}clavicle', 'shoulder{x}', 'bip01{x}clavicle']),
    ('shoulder{s}', ['jshoulder{c}', '{S}upperarm', '{S}arm', 'upperarm{x}', '{x}upperarm', 'bip01{x}upperarm']),
    ('elbow{s}', ['jelbow{c}', '{S}lowerarm', '{S}forearm', 'forearm{x}', 'lowerarm{x}', '{x}forearm', 'bip01{x}forearm']),
    ('wrist{s}', ['jwrist{c}', '{S}hand', 'hand{x}', '{x}hand', 'bip01{x}hand']),
    ('thumb_01{s}', ['jthumb{c}1', '{S}thumbproximal', '{S}handthumb1', 'thumb01{x}', 'thumb1{x}', 'bip01{x}finger0']),
    ('thumb_02{s}', ['jthumb{c}2', '{S}thumbintermediate', '{S}handthumb2', 'thumb02{x}', 'thumb2{x}', 'bip01{x}finger01']),
    ('thumb_03{s}', ['jthumb{c}3', '{S}thumbdistal', '{S}handthumb3', 'thumb03{x}', 'thumb3{x}', 'bip01{x}finger02']),
    ('finger_11{s}', ['jindex{c}1', '{S}indexproximal', '{S}handindex1', 'index01{x}', 'index1{x}', 'bip01{x}finger1']),
    ('finger_12{s}', ['jindex{c}2', '{S}indexintermediate', '{S}handindex2', 'index02{x}', 'index2{x}', 'bip01{x}finger11']),
    ('finger_13{s}', ['jindex{c}3', '{S}indexdistal', '{S}handindex3', 'index03{x}', 'index3{x}', 'bip01{x}finger12']),
    ('finger_21{s}', ['jmid{c}1', '{S}middleproximal', '{S}handmiddle1', 'middle01{x}', 'middle1{x}', 'bip01{x}finger2']),
    ('finger_22{s}', ['jmid{c}2', '{S}middleintermediate', '{S}handmiddle2', 'middle02{x}', 'middle2{x}', 'bip01{x}finger21']),
    ('finger_23{s}', ['jmid{c}3', '{S}middledistal', '{S}handmiddle3', 'middle03{x}', 'middle3{x}', 'bip01{x}finger22']),
    ('finger_31{s}', ['jring{c}1', '{S}ringproximal', '{S}handring1', 'ring01{x}', 'ring1{x}', 'bip01{x}finger3']),
    ('finger_32{s}', ['jring{c}2', '{S}ringintermediate', '{S}handring2', 'ring02{x}', 'ring2{x}', 'bip01{x}finger31']),
    ('finger_33{s}', ['jring{c}3', '{S}ringdistal', '{S}handring3', 'ring03{x}', 'ring3{x}', 'bip01{x}finger32']),
    ('finger_41{s}', ['jpinky{c}1', '{S}littleproximal', '{S}handpinky1', 'pinky01{x}', 'pinky1{x}', 'little1{x}',
                      'bip01{x}finger4']),
    ('finger_42{s}', ['jpinky{c}2', '{S}littleintermediate', '{S}handpinky2', 'pinky02{x}', 'pinky2{x}', 'little2{x}',
                      'bip01{x}finger41']),
    ('finger_43{s}', ['jpinky{c}3', '{S}littledistal', '{S}handpinky3', 'pinky03{x}', 'pinky3{x}', 'little3{x}',
                      'bip01{x}finger42']),
    ('hip{s}', ['jhip{c}', '{S}upperleg', '{S}upleg', '{S}thigh', 'thigh{x}', 'upperleg{x}', '{x}thigh', 'bip01{x}thigh']),
    ('knee{s}', ['jknee{c}', '{S}lowerleg', '{S}leg', '{S}calf', '{S}shin', 'shin{x}', 'calf{x}', 'lowerleg{x}', '{x}calf',
                 'bip01{x}calf']),
    ('ankle{s}', ['jankle{c}', '{S}foot', 'foot{x}', '{x}foot', 'bip01{x}foot']),
    ('toe{s}', ['jball{c}', '{S}toes', '{S}toebase', '{S}toe', 'toe{x}', 'toes{x}', '{x}toe0', 'bip01{x}toe0']),
]

# the bone each RDR bone points at, for the rest-pose match
AIM = {'spine_01': 'spine_02', 'spine_02': 'neck_01', 'neck_01': 'head'}
for _s, _S, _x, _c in SIDES:
    AIM.update({f'clavicle{_s}': f'shoulder{_s}', f'shoulder{_s}': f'elbow{_s}', f'elbow{_s}': f'wrist{_s}',
                f'wrist{_s}': f'finger_21{_s}', f'thumb_01{_s}': f'thumb_02{_s}', f'thumb_02{_s}': f'thumb_03{_s}',
                f'hip{_s}': f'knee{_s}', f'knee{_s}': f'ankle{_s}', f'ankle{_s}': f'toe{_s}'})
    for _f in '1234':
        AIM[f'finger_{_f}1{_s}'] = f'finger_{_f}2{_s}'
        AIM[f'finger_{_f}2{_s}'] = f'finger_{_f}3{_s}'


# bones that copy only their turn away from the source's rest, not the source's rest direction: RDR collarbones slope
# down at rest while T-pose rigs have them level, so matching the direction would lift the shoulders into a constant
# shrug (the arms are copied on their own, so they still point the same way)
DELTA_ONLY = {'clavicle_l', 'clavicle_r'}


def norm(name):
    name = name.split(':')[-1].split('|')[-1]
    return re.sub(r'[^a-z0-9]', '', name.lower())


def is_rdr_rig(arm_ob):
    names = {b.name for b in arm_ob.data.bones}
    return {'root', 'spine_01', 'hip_l', 'knee_l', 'shoulder_l'} <= names


def match_bones(target, source):
    """{rdr bone: source bone} for the bones both have."""
    tnames = {b.name for b in target.data.bones}
    snames = [b.name for b in source.data.bones]
    if is_rdr_rig(source):
        return {n: n for n in tnames if n in set(snames)}
    by_norm = {}
    for n in snames:
        by_norm.setdefault(norm(n), n)
    used, out = set(), {}
    for pattern, cands in CANDIDATES:
        sides = SIDES if '{s}' in pattern else (('', '', '', ''),)
        for s, S, x, c in sides:
            rdr = pattern.format(s=s)
            if rdr not in tnames:
                continue
            for cand in cands:
                src = by_norm.get(cand.format(S=S, x=x, c=c))
                if src and src not in used:
                    out[rdr] = src
                    used.add(src)
                    break
    return out


def _rot(m):
    return m.to_3x3().normalized()


def _fcurves(action, ob):
    if hasattr(action, 'fcurves'):
        try:
            return action.fcurves
        except Exception:  # noqa: BLE001
            pass
    from bpy_extras import anim_utils
    return anim_utils.action_get_channelbag_for_slot(action, ob.animation_data.action_slot).fcurves


def _two_bone_ik(h, k, a, target, la, lb):
    """New knee and ankle positions for a leg hip h, knee k, ankle a reaching for target, the knee kept in its
    current bend plane."""
    ht = target - h
    d = max(min(ht.length, (la + lb) * 0.9995), abs(la - lb) * 1.001 + 1e-6)
    dirv = ht.normalized()
    hk = k - h
    bend = hk - dirv * hk.dot(dirv)
    if bend.length < 1e-6:
        return k, a
    bend.normalize()
    x = (la * la - lb * lb + d * d) / (2 * d)
    y = max(la * la - x * x, 0.0) ** 0.5
    return h + dirv * x + bend * y, h + dirv * d


def lock_feet(path, ground, lift=0.035, still=0.008, blend=4):
    """A foot's ankle path with its planted stretches pinned: where the ankle is within `lift` of its resting height
    and moving less than `still` a frame sideways (for 3 frames or more), it is held at that stretch's average spot,
    easing in and out over `blend` frames; then lightly smoothed (a 5-frame binomial). Takes out the small slides
    and shakes a planted foot picks up from the source. Returns (new path, frames locked)."""
    n = len(path)
    if n < 3:
        return list(path), 0
    speed = []
    for i in range(n):
        a, b = path[max(i - 1, 0)], path[min(i + 1, n - 1)]
        d = b - a
        speed.append((d.x * d.x + d.y * d.y) ** 0.5 / (min(i + 1, n - 1) - max(i - 1, 0)))
    contact = [path[i].z - ground < lift and speed[i] < still for i in range(n)]
    runs, i = [], 0
    while i < n:
        if contact[i]:
            j = i
            while j + 1 < n and contact[j + 1]:
                j += 1
            if j - i + 1 >= 3:
                runs.append((i, j, sum((path[k] for k in range(i, j + 1)), Vector()) / (j - i + 1)))
            i = j + 1
        else:
            i += 1
    out = []
    locked = 0
    for i in range(n):
        best_w, anchor = 0.0, None
        for a, b, spot in runs:
            dist = 0 if a <= i <= b else (a - i if i < a else i - b)
            if dist > blend:
                continue
            x = 1.0 - dist / (blend + 1)
            w = x * x * (3 - 2 * x)
            if w > best_w:
                best_w, anchor = w, spot
        if anchor is not None and best_w >= 1.0:
            locked += 1
        out.append(path[i].lerp(anchor, best_w) if anchor is not None else path[i].copy())
    kernel = (1, 4, 6, 4, 1)
    smooth = []
    for i in range(n):
        acc, ws = Vector(), 0
        for j, w in enumerate(kernel):
            k = min(max(i + j - 2, 0), n - 1)
            acc += out[k] * w
            ws += w
        smooth.append(acc / ws)
    return smooth, locked


def retarget(context, target, source, action=None, frame_range=None, plant_feet=True, in_place=False, name=None,
             stance_fix=False):
    """Bake source's animation onto the RDR armature target as a new action. Returns (action, report lines).
    stance_fix: the feet's forward / back place taken from the source's stance (ankles from the hips, scaled), not
    from its rest: for sources whose rest pose stands the feet off under the hips (a CoD bind pose: 8 cm behind)."""
    scene = context.scene
    if action is not None:
        source.animation_data_create()
        source.animation_data.action = action
    act = source.animation_data.action if source.animation_data else None
    if act is None:
        raise RuntimeError(f'{source.name} has no animation')
    f0, f1 = frame_range or (int(round(act.frame_range[0])), int(round(act.frame_range[1])))
    mapping = match_bones(target, source)
    if 'root' not in mapping:
        raise RuntimeError(f'No hips bone found in {source.name} (looked for Hips, pelvis ...)')
    tb = target.data.bones
    order = [b.name for b in tb]  # parents come before children in Blender's bone list
    parent = {b.name: (b.parent.name if b.parent else None) for b in tb}
    wt = target.matrix_world
    wt_rot_inv = _rot(wt).inverted()
    ws = source.matrix_world
    ws_rot = _rot(ws)

    # rests in target armature space
    t_rest = {n: _rot(tb[n].matrix_local) for n in order}
    t_head = {n: tb[n].head_local.copy() for n in order}
    s_rest = {}
    s_head = {}
    for t, s in mapping.items():
        sb = source.data.bones[s]
        s_rest[t] = wt_rot_inv @ ws_rot @ _rot(sb.matrix_local)
        s_head[t] = wt.inverted() @ (ws @ sb.head_local)

    # turn each matched RDR bone onto its source bone's rest direction (the RDR rig posed in the source's rest pose)
    align = {}
    for n in order:
        aim = AIM.get(n)
        if n in DELTA_ONLY:
            align[n] = Matrix.Identity(3)
            continue
        if n in mapping and aim in mapping:
            dt = (t_head[aim] - t_head[n])
            ds = (s_head[aim] - s_head[n])
            if dt.length > 1e-6 and ds.length > 1e-6:
                align[n] = dt.normalized().rotation_difference(ds.normalized()).to_matrix()
                continue
        p = parent[n]
        align[n] = align.get(p, Matrix.Identity(3)) if p and n != 'root' else Matrix.Identity(3)

    # sizes: hip heights above each armature's origin
    origin = wt.inverted() @ ws.translation
    t_hip_h = t_head['root'].z
    s_hip_h = (s_head['root'] - origin).z
    ratio = t_hip_h / s_hip_h if s_hip_h > 1e-4 else 1.0

    legs = []
    for s, _S, _x, _c in SIDES:
        bones = (f'hip{s}', f'knee{s}', f'ankle{s}')
        if plant_feet and all(b in mapping for b in bones):
            legs.append(bones)

    # sample the source
    frames = list(range(f0, f1 + 1))
    keep_frame = scene.frame_current
    samples = []
    spb = source.pose.bones
    for f in frames:
        scene.frame_set(f)
        smp = {}
        for t, s in mapping.items():
            m = ws @ spb[s].matrix
            smp[t] = (wt_rot_inv @ _rot(m), wt.inverted() @ m.translation)
        samples.append(smp)
    scene.frame_set(keep_frame)

    # "In place": take away the hips' travel (the line from the first frame's spot to the last's) and centre what
    # is left (the sway) on the rest spot; the feet move with it
    shift = [Vector((0.0, 0.0, 0.0)) for _ in samples]
    if in_place and samples:
        a, b = samples[0]['root'][1], samples[-1]['root'][1]
        n = max(len(samples) - 1, 1)
        rest_xy = s_head['root']
        resid = [smp['root'][1] - a.lerp(b, i / n) for i, smp in enumerate(samples)]
        mean = sum(resid, Vector()) / len(resid)
        for i, smp in enumerate(samples):
            c = smp['root'][1] - (resid[i] - mean + rest_xy)
            shift[i] = Vector((c.x, c.y, 0.0))
    # the hips' path, lightly smoothed (5-frame binomial) when the legs are fitted: the knees bend by the hip-to-ankle
    # distance, so a shaky hip height shows up as twitching knees
    root_path = [(smp['root'][1] - shift[fi] - s_head['root']) * ratio for fi, smp in enumerate(samples)]
    if legs and len(root_path) > 4:
        rp = root_path
        root_path = [sum((rp[min(max(i + j - 2, 0), len(rp) - 1)] * w for j, w in enumerate((1, 4, 6, 4, 1))),
                         Vector()) / 16 for i in range(len(rp))]
    # where each ankle should be every frame: the source's ankle, scaled like the hips; planted stretches locked
    foot_path = {}
    locked = 0
    fwd = Vector((0.0, 0.0, 0.0))
    if stance_fix and 'hip_l' in t_head and 'hip_r' in t_head:
        lat = t_head['hip_l'] - t_head['hip_r']
        fwd = Vector((lat.x, lat.y, 0.0)).cross(Vector((0.0, 0.0, 1.0)))
        fwd = fwd.normalized() if fwd.length > 1e-6 else Vector((0.0, 0.0, 0.0))
    for hip, knee, ankle in legs:
        fix = fwd * fwd.dot((s_head[ankle] - s_head['root']) * ratio - (t_head[ankle] - t_head['root']))
        raw = [t_head[ankle] + fix + (smp[ankle][1] - shift[fi] - s_head[ankle]) * ratio
               for fi, smp in enumerate(samples)]
        foot_path[ankle], n_locked = lock_feet(raw, t_head[ankle].z)
        locked += n_locked
    rot_keys = {n: [[], [], [], []] for n in order}
    loc_keys = [[], [], []]
    prev_q = {}
    for fi, smp in enumerate(samples):
        posed = {}
        for n in order:
            p = parent[n]
            if n in mapping:
                sr, _ = smp[n]
                posed[n] = sr @ s_rest[n].inverted() @ align[n] @ t_rest[n]
            elif p:
                posed[n] = posed[p] @ t_rest[p].inverted() @ t_rest[n]
            else:
                posed[n] = t_rest[n].copy()
        # root position: the source hips' movement, scaled
        root_pos = t_head['root'] + root_path[fi]

        def heads():
            pos = {}
            for n in order:
                p = parent[n]
                if p is None:
                    pos[n] = root_pos if n == 'root' else t_head[n].copy()
                else:
                    off = t_rest[p].inverted() @ (t_head[n] - t_head[p])
                    pos[n] = pos[p] + posed[p] @ off
            return pos

        if legs:
            pos = heads()
            for hip, knee, ankle in legs:
                target_pos = foot_path[ankle][fi]
                h, k, a = pos[hip], pos[knee], pos[ankle]
                k2, a2 = _two_bone_ik(h, k, a, target_pos, (k - h).length, (a - k).length)
                r_up = (k - h).normalized().rotation_difference((k2 - h).normalized()).to_matrix()
                posed[hip] = r_up @ posed[hip]
                k_now = h + r_up @ (k - h)
                a_now = k_now + r_up @ (a - k)
                r_low = (a_now - k_now).normalized().rotation_difference((a2 - k_now).normalized()).to_matrix()
                posed[knee] = r_low @ r_up @ posed[knee]
                # the ankle keeps its own (source) rotation: posed[ankle] is absolute already

        for n in order:
            p = parent[n]
            if p:
                basis = (t_rest[p].inverted() @ t_rest[n]).inverted() @ (posed[p].inverted() @ posed[n])
            else:
                basis = t_rest[n].inverted() @ posed[n]
            q = basis.to_quaternion()
            pq = prev_q.get(n)
            if pq is not None and pq.dot(q) < 0:
                q.negate()
            prev_q[n] = q
            for c in range(4):
                rot_keys[n][c].append(q[c])
        loc = t_rest['root'].inverted() @ (root_pos - t_head['root'])
        for c in range(3):
            loc_keys[c].append(loc[c])

    # write the action
    target.animation_data_create()
    new = bpy.data.actions.new(name or f'{target.name}_{act.name.split("|")[0]}')
    new.use_fake_user = True
    target.animation_data.action = new
    for pb in target.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.keyframe_insert('rotation_quaternion', frame=f0)
    target.pose.bones['root'].keyframe_insert('location', frame=f0)
    xs = [float(f) for f in frames]
    for fc in _fcurves(new, target):
        bone = fc.data_path.split('"')[1]
        if fc.data_path.endswith('location'):
            if bone != 'root':
                continue
            vals = loc_keys[fc.array_index]
        else:
            vals = rot_keys[bone][fc.array_index]
        fc.keyframe_points.clear()
        fc.keyframe_points.add(len(xs))
        fc.keyframe_points.foreach_set('co', [v for pair in zip(xs, vals) for v in pair])
        fc.keyframe_points.foreach_set('interpolation', [1] * len(xs))  # linear: every frame is keyed
        fc.update()
    scene.frame_start, scene.frame_end = f0, f1

    missing = [n for n, _ in CANDIDATES if '{s}' not in n and n not in mapping]
    for pattern, _ in CANDIDATES:
        if '{s}' in pattern:
            missing += [pattern.format(s=s) for s, _S, _x, _c in SIDES if pattern.format(s=s) not in mapping]
    missing = [m for m in missing if m in tb]
    report = [f'{new.name}: {len(mapping)} bones matched, frames {f0}-{f1}, size x{ratio:.2f}'
              + (f', feet planted ({locked} foot-frames locked to the ground)' if legs else '')]
    if missing:
        report.append('Not in the source (they follow their parent): ' + ', '.join(missing))
    return new, report


# ----------------------------------------------------------------------------------------------------------------
# Blender UI

def _poll_source(self, ob):
    return ob.type == 'ARMATURE' and ob != _target(bpy.context)


class RDRRetargetSettings(bpy.types.PropertyGroup):
    source: bpy.props.PointerProperty(name='Source rig', type=bpy.types.Object, poll=_poll_source,
                                      description='The armature that has the animation (an imported FBX, a Mixamo '
                                                  'rig, another RDR character)')
    action: bpy.props.PointerProperty(name='Animation', type=bpy.types.Action,
                                      description='The source animation to copy (empty: the one the source rig is '
                                                  'playing)')
    plant_feet: bpy.props.BoolProperty(name='Keep feet planted', default=True,
                                       description='Bend the legs so the feet follow the source\'s feet (scaled to '
                                                   'this character): no sliding or sinking feet from the two rigs\' '
                                                   'different leg lengths')
    in_place: bpy.props.BoolProperty(name='In place', default=False,
                                     description='Drop the sideways and forward movement of the hips, keep only the '
                                                 'up and down')


def _armature_for(ob):
    """The armature an object belongs to: itself, its armature modifier's, or its parent armature."""
    if ob is None:
        return None
    if ob.type == 'ARMATURE':
        return ob
    for m in getattr(ob, 'modifiers', ()):
        if m.type == 'ARMATURE' and m.object is not None:
            return m.object
    p = ob.parent
    while p is not None:
        if p.type == 'ARMATURE':
            return p
        p = p.parent
    return None


def misbound_meshes(target, scene):
    """Meshes weighted to target's bones (most of their vertex groups are its bone names) whose Armature modifier
    follows an armature that lacks those bones, or that have no Armature modifier: they would not move with it."""
    bones = {b.name for b in target.data.bones}
    out = []
    for ob in scene.objects:
        if ob.type != 'MESH' or not ob.vertex_groups:
            continue
        groups = {g.name for g in ob.vertex_groups}
        if len(groups & bones) < max(10, 0.8 * len(groups)):
            continue
        mods = [m for m in ob.modifiers if m.type == 'ARMATURE']
        if any(m.object == target for m in mods):
            continue
        others = [m.object for m in mods if m.object is not None]
        if any(len(groups & {b.name for b in o.data.bones}) >= 0.5 * len(groups) for o in others if o.type == 'ARMATURE'):
            continue  # bound to another rig with these bones (another character): leave it
        out.append(ob)
    return out


def bind_meshes(target, meshes):
    """Point each mesh's Armature modifier at target (adding one if it has none)."""
    for ob in meshes:
        mods = [m for m in ob.modifiers if m.type == 'ARMATURE']
        if mods:
            mods[0].object = target
        else:
            m = ob.modifiers.new('Armature', 'ARMATURE')
            m.object = target
    return [ob.name for ob in meshes]


def _target(context):
    """The RDR character to animate: the active object's armature (the armature or any of its meshes selected), or
    the scene's only RDR armature when nothing of one is selected."""
    arm = _armature_for(getattr(context, 'object', None))
    if arm is not None and is_rdr_rig(arm):
        return arm
    scene = getattr(context, 'scene', None)
    rigs = [o for o in scene.objects if o.type == 'ARMATURE' and is_rdr_rig(o)] if scene else []
    return rigs[0] if len(rigs) == 1 else None


class OBJECT_OT_rdr_retarget(bpy.types.Operator):
    """Copy the source rig's animation onto this RDR character, as a new action"""
    bl_idname = 'object.rdr_retarget'
    bl_label = 'Put Animation on RDR Character'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        t = _target(context)
        return t is not None and t.rdr_retarget.source is not None

    def execute(self, context):
        t = _target(context)
        s = t.rdr_retarget
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            _, report = retarget(context, t, s.source, s.action, plant_feet=s.plant_feet, in_place=s.in_place)
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        fixed = bind_meshes(t, misbound_meshes(t, context.scene))
        if fixed:
            report.append(f'Attached to {t.name} (they followed another skeleton): ' + ', '.join(fixed))
        for line in report[1:]:
            self.report({'WARNING'}, line)
        self.report({'INFO'}, report[0])
        return {'FINISHED'}


class IMPORT_OT_rdr_anim_fbx(bpy.types.Operator):
    """Import FBX animations and put each on the selected RDR character, as its own action (the FBX's rig is
    removed afterwards)"""
    bl_idname = 'import_anim.rdr_fbx_to_character'
    bl_label = 'Import Animation onto RDR Character'
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    directory: bpy.props.StringProperty(subtype='DIR_PATH')
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement)
    filter_glob: bpy.props.StringProperty(default='*.fbx', options={'HIDDEN'})
    plant_feet: bpy.props.BoolProperty(name='Keep feet planted', default=True,
                                       description='Bend the legs so the feet follow the source\'s feet')
    in_place: bpy.props.BoolProperty(name='In place', default=False,
                                     description='Drop the hips\' sideways and forward movement')
    keep_source: bpy.props.BoolProperty(name='Keep the FBX rig', default=False,
                                        description='Leave the imported FBX armature in the scene')

    @classmethod
    def poll(cls, context):
        t = _target(context)
        return t is not None

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        target = _target(context)
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        done = []
        last = None
        for path in paths:
            before = set(bpy.data.objects)
            try:
                bpy.ops.import_scene.fbx(filepath=path)
            except RuntimeError as e:
                self.report({'WARNING'}, f'{os.path.basename(path)}: {e}')
                continue
            new_obs = [o for o in bpy.data.objects if o not in before]
            arms = [o for o in new_obs if o.type == 'ARMATURE' and o.animation_data and o.animation_data.action]
            if not arms:
                self.report({'WARNING'}, f'{os.path.basename(path)}: no animated armature in it')
            else:
                src = arms[0]
                name = f'{target.name}_{os.path.splitext(os.path.basename(path))[0]}'
                try:
                    last, report = retarget(context, target, src, plant_feet=self.plant_feet,
                                            in_place=self.in_place, name=name)
                    done.append(report[0])
                    for line in report[1:]:
                        self.report({'WARNING'}, line)
                except RuntimeError as e:
                    self.report({'WARNING'}, f'{os.path.basename(path)}: {e}')
            if not self.keep_source:
                src_actions = {o.animation_data.action for o in new_obs if o.animation_data and o.animation_data.action}
                for o in new_obs:
                    data = o.data
                    bpy.data.objects.remove(o)
                    if data is not None and data.users == 0:
                        if isinstance(data, bpy.types.Armature):
                            bpy.data.armatures.remove(data)
                        elif isinstance(data, bpy.types.Mesh):
                            bpy.data.meshes.remove(data)
                for a in src_actions:
                    if a.users <= (1 if a.use_fake_user else 0):
                        bpy.data.actions.remove(a)
            context.view_layer.objects.active = target
            target.select_set(True)
            target.hide_set(False)
        if last is not None:
            target.animation_data.action = last
            fixed = bind_meshes(target, misbound_meshes(target, context.scene))
            if fixed:
                self.report({'WARNING'}, f'Attached to {target.name} (they followed another skeleton): '
                                         + ', '.join(fixed))
        if not done:
            return {'CANCELLED'}
        self.report({'INFO'}, '; '.join(done))
        return {'FINISHED'}


class EXPORT_OT_rdr_anim_fbx(bpy.types.Operator, ExportHelper):
    """Export the playing animation of this RDR character as an FBX for RDR Modding Studio: the character's own bones
    only (no '_end' leaf bones), turned to face the way the Studio's clips do, with its meshes so the file's rest pose
    is the game's"""
    bl_idname = 'export_anim.rdr_fbx_for_studio'
    bl_label = 'Export Animation for RDR Studio'
    bl_options = {'REGISTER'}
    filename_ext = '.fbx'
    filter_glob: bpy.props.StringProperty(default='*.fbx', options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        t = _target(context)
        return t is not None and t.animation_data is not None and t.animation_data.action is not None

    def invoke(self, context, event):
        t = _target(context)
        if not self.filepath:
            act = t.animation_data.action.name
            if act.startswith(t.name + '_'):
                act = act[len(t.name) + 1:]
            self.filepath = bpy.path.clean_name(act) + '.fbx'
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        t = _target(context)
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        act = t.animation_data.action
        meshes = [o for o in context.scene.objects if o.type == 'MESH'
                  and any(m.type == 'ARMATURE' and m.object == t for m in o.modifiers)]
        if not meshes:
            self.report({'ERROR'}, f'No mesh is attached to {t.name}: the FBX needs one for its rest pose to be the '
                                   'game\'s (an armature alone is written in whatever pose it is in)')
            return {'CANCELLED'}
        moved = [p for p in act.fcurves if not p.data_path.startswith('pose.bones')] if hasattr(act, 'fcurves') else []
        if moved:
            self.report({'WARNING'}, f'{act.name} also keys the armature object itself ({moved[0].data_path}): '
                                     'that part is exported as it is, not turned for the Studio')
        sc = context.scene
        keep_mw = {o: o.matrix_world.copy() for o in [t] + meshes}
        keep = (sc.frame_start, sc.frame_end, sc.frame_current,
                [o for o in context.selected_objects], context.view_layer.objects.active,
                {o: o.hide_get() for o in [t] + meshes})
        try:
            sc.frame_start, sc.frame_end = int(round(act.frame_range[0])), int(round(act.frame_range[1]))
            for o in context.selected_objects:
                o.select_set(False)
            for o in [t] + meshes:
                o.hide_set(False)
                o.select_set(True)
            context.view_layer.objects.active = t
            # turn the character half round (and stand it on the world origin) for the file: this add-on builds RDR
            # characters facing -Y, the Studio's clips face +Y -- the Studio recognises the file's rest as the game's
            # only when the two line up (else it guesses, and the motion comes out wrong)
            # how far round: whatever the character's own turn in the scene, its left hip ends up on -X (facing +Y)
            mw = t.matrix_world
            lr = (mw @ t.data.bones['hip_l'].head_local) - (mw @ t.data.bones['hip_r'].head_local)
            ang = math.pi - math.atan2(lr.y, lr.x)
            spin = Matrix.Rotation(ang, 4, 'Z') @ Matrix.Translation((-mw.translation.x, -mw.translation.y, 0.0))
            for o in [t] + meshes:
                if o.parent not in keep_mw:
                    o.matrix_world = spin @ keep_mw[o]
            bpy.ops.export_scene.fbx(
                filepath=self.filepath, use_selection=True, object_types={'ARMATURE', 'MESH'},
                add_leaf_bones=False,                  # no head_end, finger_13_l_end ...: the game's bones only
                bake_anim=True, bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False,
                bake_anim_force_startend_keying=True, bake_anim_simplify_factor=0.0,
                armature_nodetype='NULL', use_armature_deform_only=False, apply_unit_scale=True)
        finally:
            for o in [t] + meshes:
                if o.parent not in keep_mw:
                    o.matrix_world = keep_mw[o]
            sc.frame_start, sc.frame_end = keep[0], keep[1]
            sc.frame_set(keep[2])
            for o in context.selected_objects:
                o.select_set(False)
            for o in keep[3]:
                o.select_set(True)
            context.view_layer.objects.active = keep[4]
            for o, h in keep[5].items():
                o.hide_set(h)
        self.report({'INFO'}, f'{os.path.basename(self.filepath)}: {act.name}, {len(t.data.bones)} bones '
                              f'(as {t.name} has), frames {int(act.frame_range[0])}-'
                              f'{int(act.frame_range[1])}')
        return {'FINISHED'}


def draw_panel(lay, context):
    t = _target(context)
    if t is None:
        col = lay.column(align=True)
        col.label(text='Select an RDR character', icon='INFO')
        col.label(text='(its armature or any of its meshes)')
        return
    s = t.rdr_retarget
    lay.label(text=f'Character: {t.name}', icon='ARMATURE_DATA')
    loose = misbound_meshes(t, context.scene)
    if loose:
        box = lay.box()
        box.alert = True
        box.label(text=f'{len(loose)} mesh(es) not attached to {t.name}:', icon='ERROR')
        box.label(text=', '.join(o.name for o in loose[:4]) + (' ...' if len(loose) > 4 else ''))
        box.label(text='They stay still while the skeleton moves')
        box.operator(OBJECT_OT_rdr_bind_meshes.bl_idname, icon='LINKED')
    lay.operator(IMPORT_OT_rdr_anim_fbx.bl_idname, icon='IMPORT', text='Import FBX Animations onto This')
    lay.operator('import_anim.rdr_seanim_to_character', icon='IMPORT', text='Import CoD Animations (.seanim) onto This')
    box = lay.box()
    box.label(text='From a rig already in the scene:')
    box.prop(s, 'source')
    if s.source is not None:
        box.prop(s, 'action')
        if s.source.type == 'ARMATURE':
            n = len(match_bones(t, s.source))
            box.label(text=f'{n} bones matched', icon='CHECKMARK' if n >= 20 else 'ERROR')
    row = box.row()
    row.prop(s, 'plant_feet')
    row.prop(s, 'in_place')
    box.operator(OBJECT_OT_rdr_retarget.bl_idname, icon='ARMATURE_DATA')
    if t.animation_data and t.animation_data.action:
        lay.label(text=f'Playing: {t.animation_data.action.name}', icon='ACTION')
    row = lay.row()
    row.enabled = bool(t.animation_data and t.animation_data.action)
    row.operator(EXPORT_OT_rdr_anim_fbx.bl_idname, icon='EXPORT', text='Export Animation for RDR Studio (.fbx)')
    lay.label(text='Each animation is kept as an action', icon='INFO')
    lay.label(text='(Dope Sheet > Action Editor to switch)')


class OBJECT_OT_rdr_bind_meshes(bpy.types.Operator):
    """Attach the character's meshes to this skeleton (their Armature modifier follows another skeleton, which does
    not have the bones they are weighted to, so they stay still while this skeleton moves)"""
    bl_idname = 'object.rdr_bind_meshes'
    bl_label = 'Attach Meshes to This Skeleton'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _target(context) is not None

    def execute(self, context):
        t = _target(context)
        fixed = bind_meshes(t, misbound_meshes(t, context.scene))
        if not fixed:
            self.report({'INFO'}, 'Nothing to attach')
            return {'CANCELLED'}
        self.report({'INFO'}, f'Attached to {t.name}: ' + ', '.join(fixed))
        return {'FINISHED'}


class OBJECT_PT_rdr_retarget(bpy.types.Panel):
    """Object properties tab"""
    bl_label = 'RDR Animation'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'

    @classmethod
    def poll(cls, context):
        return _target(context) is not None

    def draw(self, context):
        draw_panel(self.layout, context)


class VIEW3D_PT_rdr_retarget(bpy.types.Panel):
    """3D Viewport sidebar (N), RDR tab"""
    bl_label = 'RDR Animation'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'RDR'

    def draw(self, context):
        draw_panel(self.layout, context)


def menu_import(self, context):
    self.layout.operator(IMPORT_OT_rdr_anim_fbx.bl_idname, text='Animation onto RDR character (.fbx)')


def menu_export(self, context):
    self.layout.operator(EXPORT_OT_rdr_anim_fbx.bl_idname, text='RDR character animation for RDR Studio (.fbx)')


CLASSES = (RDRRetargetSettings, OBJECT_OT_rdr_retarget, IMPORT_OT_rdr_anim_fbx, OBJECT_OT_rdr_bind_meshes,
           EXPORT_OT_rdr_anim_fbx,
           OBJECT_PT_rdr_retarget,
           VIEW3D_PT_rdr_retarget)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.rdr_retarget = bpy.props.PointerProperty(type=RDRRetargetSettings)
    bpy.types.TOPBAR_MT_file_import.append(menu_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)
    del bpy.types.Object.rdr_retarget
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
