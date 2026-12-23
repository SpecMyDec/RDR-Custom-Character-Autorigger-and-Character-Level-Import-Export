"""Call of Duty animations (.seanim, as Greyhound exports them) onto a Red Dead Revolver character.

A .seanim keeps mostly bone turns: where each bone sits comes from the model's skeleton, so the model the clip was
made for is read too (its .semodel, from the same Greyhound export with SEModel ticked). The clip is played on that
skeleton (a temporary armature, CoD bones), then handed to the retarget (retarget.py), which matches the CoD bones
(j_mainroot, j_hip_le, j_elbow_ri ...) to the RDR ones.

What Greyhound writes and how it is read (checked on all 949 BO3 zombie clips of a Der Eisendrache session):
- rotations: each bone's own (local) turn, absolute; bones a clip does not key keep the model's rest
- positions (a "delta" clip, type 3, as every BO3 one is): each j_ bone's offset FROM ITS REST (a walk's j_mainroot
  -7 cm: hips at 87; j_spinelower -1.7 against its rest 8.2); other tags carry world spots and are left out
- tag_origin is the character's own spot on the floor (CoD characters face its X): the clip is placed from its first
  frame, so it starts on the floor facing forward -- walks, runs, attacks, deaths and board tears stand with the feet
  at 1-4 cm, crawlers lie prone, rise / climb-out clips start under the ground. Aligned clips (board tears) carry
  their window node's offset there, which this takes away
- window_*_wack_a_mole_* lie along the wall (through a hole); Stand it up turns such a clip upright
"""
import math
import os
import struct

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import retarget

CM = 0.01  # Greyhound writes centimetres; Blender metres


# ----------------------------------------------------------------------------------------------------------------
# files

def read_seanim(path):
    """{'fps', 'frames', 'type', 'bones': {name: {'loc': [(frame, Vector)], 'rot': [(frame, Quaternion)],
    'type': per-bone type or None}}, 'notes': [(frame, text)]}"""
    d = open(path, 'rb').read()
    if d[:6] != b'SEAnim':
        raise ValueError(f'{os.path.basename(path)} is not a .seanim')
    _ver, hs, atype, _aflags, present, prop = struct.unpack_from('<HHBBBB', d, 6)
    fps, frames, nbones, nmods = struct.unpack_from('<fIIB', d, 16)
    nnotes, = struct.unpack_from('<I', d, 32)
    p = 8 + hs  # headerSize counts from its own field
    names = []
    for _ in range(nbones):
        e = d.index(b'\0', p)
        names.append(d[p:e].decode('utf-8', 'replace'))
        p = e + 1
    bi = '<B' if nbones <= 0xFF else '<H'
    mods = {}
    for _ in range(nmods):
        idx, = struct.unpack_from(bi, d, p)
        p += struct.calcsize(bi)
        mods[names[idx]] = d[p]
        p += 1
    fi = '<B' if frames <= 0xFF else ('<H' if frames <= 0xFFFF else '<I')
    fs = struct.calcsize(fi)
    v = 'd' if prop & 1 else 'f'
    vs = struct.calcsize(v)
    bones = {}
    for n in names:
        p += 1  # bone flags
        b = {'loc': [], 'rot': [], 'type': mods.get(n)}
        for key, cnt, on in (('loc', 3, present & 1), ('rot', 4, present & 2), ('scale', 3, present & 4)):
            if not on:
                continue
            k, = struct.unpack_from(fi, d, p)
            p += fs
            keys = []
            for _ in range(k):
                f, = struct.unpack_from(fi, d, p)
                p += fs
                val = struct.unpack_from('<' + v * cnt, d, p)
                p += vs * cnt
                if key == 'loc':
                    keys.append((f, Vector(val)))
                elif key == 'rot':
                    keys.append((f, Quaternion((val[3], val[0], val[1], val[2])).normalized()))
            if key in b:
                b[key] = keys
        bones[n] = b
    notes = []
    if present & 0x40:
        for _ in range(nnotes):
            f, = struct.unpack_from(fi, d, p)
            p += fs
            e = d.index(b'\0', p)
            notes.append((f, d[p:e].decode('utf-8', 'replace')))
            p = e + 1
    return {'fps': fps, 'frames': frames, 'type': atype, 'bones': bones, 'notes': notes}


def read_semodel_bones(path):
    """The model's skeleton: [{'name', 'parent' (index, -1), 'lpos', 'lrot', 'gpos', 'grot'}], parents first."""
    d = open(path, 'rb').read()
    if d[:7] != b'SEModel':
        raise ValueError(f'{os.path.basename(path)} is not a .semodel')
    _ver, hs, _present, bflags, _mflags, nbones = struct.unpack_from('<HHBBBI', d, 7)
    p = 9 + hs
    names = []
    for _ in range(nbones):
        e = d.index(b'\0', p)
        names.append(d[p:e].decode('utf-8', 'replace'))
        p = e + 1
    out = []
    for n in names:
        p += 1  # bone flags
        par, = struct.unpack_from('<i', d, p)
        p += 4
        b = {'name': n, 'parent': par}
        for key, bit in (('g', 1), ('l', 2)):
            if bflags & bit:
                x, y, z, qx, qy, qz, qw = struct.unpack_from('<7f', d, p)
                p += 28
                b[key + 'pos'] = Vector((x, y, z))
                b[key + 'rot'] = Quaternion((qw, qx, qy, qz)).normalized()
        if bflags & 4:
            p += 12
        out.append(b)
    for b in out:  # whichever the file lacks, from the other
        par = out[b['parent']] if b['parent'] >= 0 else None
        if 'lpos' not in b:
            if par is None:
                b['lpos'], b['lrot'] = b['gpos'].copy(), b['grot'].copy()
            else:
                inv = par['grot'].inverted()
                b['lpos'] = inv @ (b['gpos'] - par['gpos'])
                b['lrot'] = inv @ b['grot']
    for b in out:
        if 'gpos' not in b:
            par = out[b['parent']] if b['parent'] >= 0 else None
            if par is None:
                b['gpos'], b['grot'] = b['lpos'].copy(), b['lrot'].copy()
            else:
                b['gpos'] = par['gpos'] + par['grot'] @ b['lpos']
                b['grot'] = par['grot'] @ b['lrot']
    return out


def has_cod_skeleton(path):
    try:
        return any(b['name'] == 'j_mainroot' for b in read_semodel_bones(path))
    except (OSError, ValueError, struct.error):
        return False


def find_semodel(anim_path):
    """A CoD model with the j_ skeleton near the clip (Greyhound puts xanims and xmodels side by side): a body first,
    the newest first. '' when none."""
    here = os.path.dirname(os.path.abspath(anim_path))
    roots = [here, os.path.dirname(here), os.path.join(os.path.dirname(here), 'xmodels')]
    found = []
    seen = set()
    for r in roots:
        if not os.path.isdir(r):
            continue
        for dirpath, dirnames, files in os.walk(r):
            if dirpath.count(os.sep) - r.count(os.sep) >= 2:
                dirnames[:] = []
            for f in files:
                if f.lower().endswith('.semodel'):
                    full = os.path.normcase(os.path.join(dirpath, f))
                    if full not in seen:
                        seen.add(full)
                        found.append(os.path.join(dirpath, f))
            if len(found) > 300:
                break
    found.sort(key=lambda f: ('body' not in os.path.basename(f).lower(), -os.path.getmtime(f)))
    for f in found:
        if has_cod_skeleton(f):
            return f
    return ''


# ----------------------------------------------------------------------------------------------------------------
# the clip on the CoD skeleton

def _sample(keys, f):
    if not keys:
        return None
    if f <= keys[0][0]:
        return keys[0][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 <= f <= f1:
            t = (f - f0) / (f1 - f0) if f1 > f0 else 0.0
            if isinstance(v0, Quaternion):
                return v0.slerp(v1, t)
            return v0.lerp(v1, t)
    return keys[-1][1]


def _uses_loc(name):
    return name == 'tag_origin' or name.startswith('j_')


DELTA = 3  # SEAnim type: positions are offsets from the rest


def clip_poses(bones, anim):
    """[{bone: (world position, world turn)}] a frame, CoD space, as Greyhound wrote them."""
    out = []
    tracks = anim['bones']
    for f in range(max(anim['frames'], 1)):
        world = {}
        for b in bones:
            tr = tracks.get(b['name'])
            lp, lr = b['lpos'], b['lrot']
            if tr:
                relative = tr.get('type') in (1, 2)  # additive / relative: on top of the rest
                loc_from_rest = relative or (tr.get('type') is None and anim['type'] == DELTA)
                k = _sample(tr['loc'], f) if _uses_loc(b['name']) else None
                if k is not None:
                    lp = lp + k if loc_from_rest else k
                k = _sample(tr['rot'], f)
                if k is not None:
                    lr = lr @ k if relative else k
            if b['parent'] < 0:
                world[b['name']] = (lp.copy(), lr.copy())
            else:
                pp, pr = world[bones[b['parent']]['name']]
                world[b['name']] = (pp + pr @ lp, pr @ lr)
        out.append(world)
    return out


UPS = [Quaternion(), Quaternion((1, 0, 0), math.pi / 2), Quaternion((1, 0, 0), -math.pi / 2),
       Quaternion((0, 1, 0), math.pi / 2), Quaternion((0, 1, 0), -math.pi / 2), Quaternion((1, 0, 0), math.pi)]


def _first(d, names):
    return next((d[n] for n in names if n in d), None)


def settle(bones, frames, stand_up=False):
    """Place the clip from its tag_origin's first frame (the character's spot on the floor: it starts there, facing
    forward): (frames moved, notes). stand_up: turn a clip that lies along another axis upright (the up turn that
    puts the head over the feet most), then stand its first frame on the floor."""
    notes = []
    if 'tag_origin' in frames[0]:
        tp, tr = frames[0]['tag_origin']
        inv = tr.inverted()
        frames = [{n: (inv @ (p - tp), inv @ r) for n, (p, r) in w.items()} for w in frames]
    if stand_up:
        top = ('j_head', 'j_neck', 'j_spine4', 'j_spineupper')
        feet = ('j_ankle_le', 'j_ankle_ri', 'j_ball_le', 'j_ball_ri', 'j_knee_le', 'j_knee_ri')

        def stand_score(q, w):
            t = _first(w, top)
            fs = [w[n][0] for n in feet if n in w]
            if t is None or not fs:
                return 0.0
            up = q @ (t[0] - sum(fs, Vector()) / len(fs))
            return up.normalized().z if up.length > 1e-6 else 0.0

        probe = frames[::max(1, len(frames) // 8)]
        up = max(UPS, key=lambda q: sum(stand_score(q, w) for w in probe))
        if up.angle > 1e-3:
            notes.append('stood up (it lay along another axis)')
            frames = [{n: (up @ p, up @ r) for n, (p, r) in w.items()} for w in frames]
            rest = {b['name']: b['gpos'] for b in bones}
            body = [n for n in frames[0] if n.startswith('j_') and n in rest]
            shift = Vector((0.0, 0.0, min(rest[n].z for n in body) - min(frames[0][n][0].z for n in body)))
            frames = [{n: (p + shift, r) for n, (p, r) in w.items()} for w in frames]
    return frames, notes


# Blender bones point along their Y, CoD bones along their X
BONE_AXES = Matrix(((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))


def _bone_matrix(pos, rot):
    m = (rot.to_matrix() @ BONE_AXES).to_4x4()
    m.translation = pos * CM
    return m


def build_source(context, bones, frames, name):
    """An armature of the CoD skeleton playing the frames (keyed at 1..N): the retarget's source."""
    arm = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, arm)
    context.collection.objects.link(ob)
    keep_active = context.view_layer.objects.active
    context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    kids = {}
    for b in bones:
        if b['parent'] >= 0:
            kids.setdefault(b['parent'], []).append(b)
    edit = []
    for i, b in enumerate(bones):
        eb = arm.edit_bones.new(b['name'])
        xa = b['grot'] @ Vector((1, 0, 0))
        along = [(k['gpos'] - b['gpos']).dot(xa) for k in kids.get(i, ())]
        length = max([a for a in along if a > 0.5], default=0.0) or 4.0
        eb.head = (0.0, 0.0, 0.0)
        eb.tail = (0.0, length * CM, 0.0)
        eb.matrix = _bone_matrix(b['gpos'], b['grot'])
        edit.append(eb)
    for i, b in enumerate(bones):
        if b['parent'] >= 0:
            edit[i].parent = edit[b['parent']]
            edit[i].use_connect = False
    bpy.ops.object.mode_set(mode='OBJECT')
    context.view_layer.objects.active = keep_active

    rest = {b.name: b.matrix_local.copy() for b in arm.bones}
    parent = {b.name: (b.parent.name if b.parent else None) for b in arm.bones}
    n = len(frames)
    rot_keys = {b['name']: [[] for _ in range(4)] for b in bones}
    loc_keys = {b['name']: [[] for _ in range(3)] for b in bones}
    for w in frames:
        posed = {nm: _bone_matrix(p, r) for nm, (p, r) in w.items()}
        for b in bones:
            nm = b['name']
            pa = parent[nm]
            if pa:
                basis = (rest[pa].inverted() @ rest[nm]).inverted() @ (posed[pa].inverted() @ posed[nm])
            else:
                basis = rest[nm].inverted() @ posed[nm]
            loc, q, _ = basis.decompose()
            prev = rot_keys[nm][0]
            if prev:
                pq = Quaternion([rot_keys[nm][c][-1] for c in range(4)])
                if pq.dot(q) < 0:
                    q.negate()
            for c in range(4):
                rot_keys[nm][c].append(q[c])
            for c in range(3):
                loc_keys[nm][c].append(loc[c])
    ob.animation_data_create()
    act = bpy.data.actions.new(name)
    ob.animation_data.action = act
    for pb in ob.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.keyframe_insert('rotation_quaternion', frame=1)
        pb.keyframe_insert('location', frame=1)
    xs = [float(f + 1) for f in range(n)]
    for fc in retarget._fcurves(act, ob):
        bone = fc.data_path.split('"')[1]
        vals = (loc_keys if fc.data_path.endswith('location') else rot_keys)[bone][fc.array_index]
        fc.keyframe_points.clear()
        fc.keyframe_points.add(n)
        fc.keyframe_points.foreach_set('co', [v for pair in zip(xs, vals) for v in pair])
        fc.keyframe_points.foreach_set('interpolation', [1] * n)
        fc.update()
    return ob


def _facing_angle(arm_ob, left, right):
    mw = arm_ob.matrix_world
    v = (mw @ arm_ob.data.bones[left].head_local) - (mw @ arm_ob.data.bones[right].head_local)
    return math.atan2(v.y, v.x)


def import_clip(context, target, anim_path, model_path, plant_feet=True, in_place=False, keep_source=False,
                stand_up=False):
    """One .seanim onto the RDR armature target as a new action. Returns (action, report lines)."""
    bones = read_semodel_bones(model_path)
    anim = read_seanim(anim_path)
    have = {b['name'] for b in bones}
    used = [n for n, t in anim['bones'].items() if n in have and (t['rot'] or t['loc'])]
    if len(used) < 10:
        raise RuntimeError(f'{os.path.basename(model_path)} and {os.path.basename(anim_path)} share only '
                           f'{len(used)} animated bones: pick the model the clip was made for')
    frames, notes = settle(bones, clip_poses(bones, anim), stand_up)
    stem = os.path.splitext(os.path.basename(anim_path))[0]
    src = build_source(context, bones, frames, stem + '_cod')
    # the CoD rig turned to face the way the RDR character faces, standing where it stands
    turn = _facing_angle(target, 'hip_l', 'hip_r') - _facing_angle(src, 'j_hip_le', 'j_hip_ri') \
        if 'j_hip_le' in have and 'j_hip_ri' in have else 0.0
    src.matrix_world = Matrix.Translation(target.matrix_world.translation) @ Matrix.Rotation(turn, 4, 'Z')
    context.view_layer.update()
    sc = context.scene
    fps = anim['fps'] or 30.0
    if abs(sc.render.fps / sc.render.fps_base - fps) > 0.01:
        sc.render.fps, sc.render.fps_base = int(round(fps)), 1.0
        notes.append(f'scene set to {int(round(fps))} fps (as the clip)')
    try:
        act, report = retarget.retarget(context, target, src, frame_range=(1, len(frames)), plant_feet=plant_feet,
                                        in_place=in_place, name=f'{target.name}_{stem}',
                                        stance_fix=True)
    finally:
        if not keep_source:
            src_act = src.animation_data.action if src.animation_data else None
            data = src.data
            bpy.data.objects.remove(src)
            if data.users == 0:
                bpy.data.armatures.remove(data)
            if src_act is not None and src_act.users == 0:
                bpy.data.actions.remove(src_act)
    for f, text in anim['notes']:  # the game's events (sounds, hits, end): markers in the Action Editor
        m = act.pose_markers.new(text)
        m.frame = f + 1
    report[0] += f' (from {os.path.basename(model_path)}' + (', ' + ', '.join(notes) if notes else '') + ')'
    return act, report


# ----------------------------------------------------------------------------------------------------------------
# Blender UI

class IMPORT_OT_rdr_seanim(bpy.types.Operator):
    """Import Call of Duty animations (.seanim, from Greyhound) and put each on the selected RDR character, as its own
    action. The clip's model (.semodel, exported from Greyhound with SEModel ticked) gives the bone lengths"""
    bl_idname = 'import_anim.rdr_seanim_to_character'
    bl_label = 'Import CoD Animation onto RDR Character'
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    directory: bpy.props.StringProperty(subtype='DIR_PATH')
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement)
    filter_glob: bpy.props.StringProperty(default='*.seanim', options={'HIDDEN'})
    model: bpy.props.StringProperty(
        name='CoD model', subtype='FILE_PATH',
        description='The .semodel of a character the clips were made for (Greyhound: Settings > tick SEModel, export '
                    'the model). Empty: found beside the clips (Greyhound\'s xmodels folder), a body model first')
    plant_feet: bpy.props.BoolProperty(name='Keep feet planted', default=True,
                                       description='Bend the legs so the feet follow the source\'s feet')
    in_place: bpy.props.BoolProperty(name='In place', default=False,
                                     description='Drop the hips\' sideways and forward movement')
    keep_source: bpy.props.BoolProperty(name='Keep the CoD rig', default=False,
                                        description='Leave the CoD skeleton playing the clip in the scene')
    stand_up: bpy.props.BoolProperty(name='Stand it up', default=False,
                                     description='The clip comes in lying along another axis (a standing zombie on '
                                                 'its side): turn it so the head is over the feet. Leave off for '
                                                 'crawlers, deaths and dogs, which lie down as they should')

    @classmethod
    def poll(cls, context):
        return retarget._target(context) is not None

    def invoke(self, context, event):
        if not self.model:
            self.model = context.scene.get('rdr_cod_model', '')
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        lay = self.layout
        lay.prop(self, 'model')
        if not self.model:
            lay.label(text='Empty: looked for beside the clips', icon='INFO')
        lay.prop(self, 'plant_feet')
        lay.prop(self, 'in_place')
        lay.prop(self, 'keep_source')
        lay.prop(self, 'stand_up')

    def execute(self, context):
        target = retarget._target(context)
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        model = bpy.path.abspath(self.model) if self.model else ''
        if model and not os.path.isfile(model):
            self.report({'ERROR'}, f'No file {model}')
            return {'CANCELLED'}
        if not model:
            model = find_semodel(paths[0])
            if not model:
                self.report({'ERROR'}, 'A .seanim needs its model\'s skeleton: in Greyhound tick SEModel (Settings), '
                                       'export the character (a body model), then pick its .semodel as CoD model')
                return {'CANCELLED'}
        context.scene['rdr_cod_model'] = model
        done, last = [], None
        for path in paths:
            try:
                last, report = import_clip(context, target, path, model, self.plant_feet, self.in_place,
                                           self.keep_source, self.stand_up)
            except (RuntimeError, ValueError, OSError, struct.error) as e:
                self.report({'WARNING'}, f'{os.path.basename(path)}: {e}')
                continue
            done.append(report[0])
            for line in report[1:]:
                self.report({'WARNING'}, line)
        context.view_layer.objects.active = target
        target.select_set(True)
        if last is not None:
            target.animation_data.action = last
            fixed = retarget.bind_meshes(target, retarget.misbound_meshes(target, context.scene))
            if fixed:
                self.report({'WARNING'}, f'Attached to {target.name} (they followed another skeleton): '
                                         + ', '.join(fixed))
        if not done:
            return {'CANCELLED'}
        self.report({'INFO'}, '; '.join(done))
        return {'FINISHED'}


def menu_import(self, context):
    self.layout.operator(IMPORT_OT_rdr_seanim.bl_idname, text='CoD animation onto RDR character (.seanim)')


def register():
    bpy.utils.register_class(IMPORT_OT_rdr_seanim)
    bpy.types.TOPBAR_MT_file_import.append(menu_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)
    bpy.utils.unregister_class(IMPORT_OT_rdr_seanim)
