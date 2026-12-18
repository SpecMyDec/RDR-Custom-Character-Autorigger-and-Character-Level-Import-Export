"""Moving parts in a level export: a mesh that spins, swings, slides or plays its own Blender animation in the game,
looping, and -- when Solid -- carries its collision with it (players ride it: a lift, a turning platform).

How the game does it (found 2026-12-13, tried in the game): a zone whose name holds "anim" plays the animation
(SAN0) and skeleton (SKE0) chunks that come RIGHT AFTER its mesh in the level bundle, looping at 30 frames a second.
The mesh stays in world space, posed as it rests; the skeleton is one bone at the part's pivot (its origin). A zone
named zone_platform_..._anim_01 with a <zone>.plat file moves the bound the .plat names with that bone every frame --
the bound's faces are around the pivot (bone space), its node ActivePhysics. rdrformats/zoneanim.py has the formats.

Game (x, y, z) is Blender (-x, z, y).
"""
import math

import bpy
from mathutils import Matrix, Vector

from .rdrformats import zoneanim as za

FPS = 30
# Blender -> game (a rotation; its own inverse)
A = Matrix(((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)))
# zone name beginnings the game gives other behaviour (doors, cracks, platforms, trains ...): a moving part's own
# name must not start with them
RESERVED = ('gun', 'fade', 'skydome', 'tilemgr', 'trainmgr', 'railveh', 'door', 'cannon', 'crack', 'item', 'glass',
            'clockhand', 'platform', 'gondola', 'trap_', 'burn', 'junk', 'pch', 'shadow', 'explosionbox', 'tombtrain',
            'rain', 'alpha')
MAX_FRAMES = 3000          # the longest shipped clip: 1,000 frames (a bird's flight); 100 s here
KINDS = [('NONE', 'Not moving', 'An ordinary level mesh'),
         ('SPIN', 'Spin', 'Turns round its own axis, again and again (a windmill, a wheel, a carousel)'),
         ('SWING', 'Swing', 'Swings back and forth round its own axis (a sign, a gate, a pendulum)'),
         ('SLIDE', 'Slide', 'Slides to an offset and back (a lift, a drawbridge, a bobbing raft)'),
         ('ANIMATION', 'Blender animation', 'Plays its own keyframes (location and rotation) over the scene\'s frame '
                                            'range, looping')]
AXES = [('X', 'X', 'The object\'s own X axis'), ('Y', 'Y', 'The object\'s own Y axis'),
        ('Z', 'Z', 'The object\'s own Z axis (up when not rotated)')]


class RDRMotionSettings(bpy.types.PropertyGroup):
    kind: bpy.props.EnumProperty(name='Motion', items=KINDS, default='NONE',
                                 description='How this mesh moves in the game (exported as a moving part of the level)')
    axis: bpy.props.EnumProperty(name='Axis', items=AXES, default='Z')
    reverse: bpy.props.BoolProperty(name='Reverse', default=False, description='Turn the other way')
    seconds: bpy.props.FloatProperty(name='Seconds a loop', default=4.0, min=0.2, max=MAX_FRAMES / FPS,
                                     description='How long one turn / swing / slide there and back takes')
    degrees: bpy.props.FloatProperty(name='Degrees', default=30.0, min=0.0, max=180.0,
                                     description='How far it swings each way')
    offset: bpy.props.FloatVectorProperty(name='Offset', default=(0.0, 0.0, 2.0), subtype='TRANSLATION', size=3,
                                          description='Where it slides to (Blender axes), from where it is now')
    solid: bpy.props.BoolProperty(
        name='Solid (players ride it)', default=False,
        description='Its collision moves with it: players stand on it and ride it (a lift, a turning platform). '
                    'Keep its lowest point above the ground: rising out of the ground it goes through the player')


def is_moving(ob) -> bool:
    return ob is not None and ob.type == 'MESH' and getattr(ob, 'rdr_motion', None) is not None and \
        ob.rdr_motion.kind != 'NONE'


def safe_name(name: str) -> str:
    import re
    n = re.sub(r'[^A-Za-z0-9_]+', '_', name).strip('_') or 'part'
    if n.lower().startswith(RESERVED):
        n = 'part_' + n
    return n


def zone_name(name: str, solid: bool, room: int = 40) -> str:
    body = safe_name(name)[:room]
    return f'zone_platform_{body}_anim_01' if solid else f'zone_{body}_anim_01'


def bound_name(zone: str) -> str:
    return 'bound_' + zone[len('zone_'):]


def plat_text(zone: str) -> str:
    """The .plat of a solid moving part: its bound on the skeleton's one bone (as swat.dat's
    zone_platform_anim_01.plat)."""
    return f'NumBounds\t1 \r\n{bound_name(zone)}\troot\r\nNumTargets\t0 \r\n'


def _game(v) -> tuple:
    return tuple(A @ Vector(v))


def _euler(m3, prev):
    rows = tuple(tuple(m3[i][j] for j in range(3)) for i in range(3))
    return za.matrix_to_euler(rows, prev)


def _frames(seconds) -> int:
    return max(2, min(MAX_FRAMES, int(round(seconds * FPS))))


def motion_frames(context, ob):
    """The part's clip: (pivot in game space, [(px, py, pz, rx, ry, rz)] a frame at 30 a second). The mesh is
    exported as it is now (the rest pose); the clip moves it from there."""
    s = ob.rdr_motion
    m0 = ob.matrix_world.copy()
    pivot = _game(m0.translation)
    rot0 = m0.to_3x3().normalized()
    out, prev = [], None
    if s.kind in ('SPIN', 'SWING'):
        axis_b = (rot0 @ Vector({'X': (1, 0, 0), 'Y': (0, 1, 0), 'Z': (0, 0, 1)}[s.axis])).normalized()
        axis_g = A @ axis_b
        n = _frames(s.seconds)
        sign = -1.0 if s.reverse else 1.0
        for f in range(n):
            if s.kind == 'SPIN':
                ang = sign * 2 * math.pi * f / n
            else:
                ang = sign * math.radians(s.degrees) * math.sin(2 * math.pi * f / n)
            e = _euler(Matrix.Rotation(ang, 3, axis_g), prev)
            prev = e
            out.append(pivot + e)
    elif s.kind == 'SLIDE':
        n = _frames(s.seconds)
        off = A @ Vector(s.offset)
        for f in range(n):
            k = 0.5 - 0.5 * math.cos(2 * math.pi * f / n)
            out.append(tuple(pivot[i] + off[i] * k for i in range(3)) + (0.0, 0.0, 0.0))
    elif s.kind == 'ANIMATION':
        sc = context.scene
        fps = sc.render.fps / (sc.render.fps_base or 1.0)
        start, end = sc.frame_start, sc.frame_end
        n = _frames((end - start + 1) / fps)
        keep = (sc.frame_current, sc.frame_subframe)
        inv0 = rot0.inverted()
        try:
            for f in range(n):
                t = start + f * fps / FPS
                sc.frame_set(int(math.floor(t)), subframe=t - math.floor(t))
                m = ob.matrix_world
                rel = A @ (m.to_3x3().normalized() @ inv0) @ A
                e = _euler(rel, prev)
                prev = e
                out.append(_game(m.translation) + e)
        finally:
            sc.frame_set(keep[0], subframe=keep[1])
    return pivot, out


def clip_chunks(level_code: str, zone: str, pivot, frames) -> list:
    """[('SAN0', bytes), ('SKE0', bytes)]: the two chunks that go right after the part's mesh."""
    return [('SAN0', za.san0(za.anim_name(level_code, zone), frames)), ('SKE0', za.ske0(pivot))]


def local_bound(context, ob, pivot, pmt_by_name):
    """The part's collision (BND0) around its pivot, as the platform's bone carries it; None without faces."""
    from . import levelcollision as lc
    from .rdrformats import bnd_write
    verts, faces = lc.shell_faces(context, [ob], {})
    if not faces:
        return None
    local = [(x - pivot[0], y - pivot[1], z - pivot[2]) for x, y, z in verts]
    surfaces, out = [], []
    for cs, surf in faces:
        num = pmt_by_name.get((surf or '').lower(), pmt_by_name.get('default', 1))
        if num not in surfaces:
            surfaces.append(num)
        out += bnd_write.faces_from_polygons(local, [cs], surfaces.index(num))
    if not out:
        return None
    if len(local) > 65535 or len(out) > 65535:
        raise ValueError(f'{ob.name}: too much collision for one moving part (65,535 at most): use a simpler mesh')
    return bnd_write.write(local, out, surfaces or [1])


def lowest_point_note(ob, frames, pivot) -> str:
    """A warning when a solid part's lowest point dips under where it starts (it may sink into the ground there)."""
    if not frames:
        return ''
    low = min(f[1] for f in frames)
    if low < pivot[1] - 0.05 and ob.rdr_motion.kind == 'SLIDE':
        return (f'{ob.name}: it slides {pivot[1] - low:.2f} m lower than it is now -- a solid part rising out of '
                f'the ground goes through the player standing there')
    return ''


# ------------------------------------------------------------------------------------------------ the panel

class OBJECT_PT_rdr_motion(bpy.types.Panel):
    bl_label = 'RDR Moving Part'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'MESH'

    def draw(self, context):
        ob = context.object
        s = ob.rdr_motion
        lay = self.layout
        if _armature_of(ob):
            box = lay.box()
            box.label(text='Bent by an armature: the game moves whole pieces, not bending ones', icon='ARMATURE_DATA')
            box.operator('object.rdr_split_by_bones', icon='MOD_EXPLODE')
        lay.prop(s, 'kind')
        if s.kind == 'NONE':
            lay.label(text='A level export can make this mesh move in the game')
            return
        if s.kind in ('SPIN', 'SWING'):
            row = lay.row(align=True)
            row.prop(s, 'axis', expand=True)
            row.prop(s, 'reverse', toggle=True)
            if s.kind == 'SWING':
                lay.prop(s, 'degrees')
        if s.kind == 'SLIDE':
            lay.prop(s, 'offset')
        if s.kind == 'ANIMATION':
            sc = context.scene
            fps = sc.render.fps / (sc.render.fps_base or 1.0)
            lay.label(text=f'Frames {sc.frame_start}-{sc.frame_end} at {fps:g} fps = '
                           f'{(sc.frame_end - sc.frame_start + 1) / fps:.1f} s a loop')
            lay.label(text='Keyframes, a Follow Path constraint on a curve (a track) or a parent bone: '
                           'whatever moves it in Blender', icon='INFO')
        else:
            lay.prop(s, 'seconds')
        lay.prop(s, 'solid')
        col = lay.column(align=True)
        col.label(text='Pivot: the object\'s origin. Exported posed as it is now', icon='INFO')
        col.label(text='Zone: ' + zone_name(ob.name, s.solid))


def _armature_of(ob):
    for m in getattr(ob, 'modifiers', ()):
        if m.type == 'ARMATURE' and m.object is not None and m.object.type == 'ARMATURE':
            return m
    return None


class OBJECT_OT_rdr_split_by_bones(bpy.types.Operator):
    """2026-12-17, the user: import / export map models with their skeletons, to make moving parts or edit the
    swaying ones. A level's moving part is ONE bone moving a whole piece (the game's flags bend with 5, but a level
    mesh made here carries one): so a mesh bent by an armature is cut into a piece for each bone, each parented to
    its bone and set to play the Blender animation. The original is hidden and left out of the export."""
    bl_idname = 'object.rdr_split_by_bones'
    bl_label = 'Split by bone into moving parts'
    bl_description = ('Cut this armature-bent mesh into one piece per bone (each face goes with the bone most of its '
                      'corners follow), each parented to its bone and set to Blender animation, for the game')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'MESH' and _armature_of(context.object)

    def execute(self, context):
        import bmesh
        ob = context.object
        mod = _armature_of(ob)
        arm = mod.object
        bones = {b.name for b in arm.data.bones}
        groups = {g.index: g.name for g in ob.vertex_groups if g.name in bones}
        if not groups:
            self.report({'ERROR'}, 'No vertex group of this mesh is a bone of ' + arm.name)
            return {'CANCELLED'}
        me = ob.data
        weight = [dict() for _ in me.vertices]
        for v in me.vertices:
            for g in v.groups:
                if g.group in groups and g.weight > 0:
                    weight[v.index][groups[g.group]] = g.weight
        owner = {}
        for poly in me.polygons:
            tot = {}
            for vi in poly.vertices:
                for name, w in weight[vi].items():
                    tot[name] = tot.get(name, 0.0) + w
            owner.setdefault(max(tot, key=tot.get) if tot else None, []).append(poly.index)
        keep_pose = arm.data.pose_position
        arm.data.pose_position = 'REST'
        context.view_layer.update()
        made = []
        try:
            rest = ob.matrix_world.copy()
            for bone, polys in sorted(owner.items(), key=lambda kv: (kv[0] is None, kv[0] or '')):
                part = ob.copy()
                part.data = me.copy()
                part.name = f'{ob.name}_{bone or "still"}'
                for c in ob.users_collection:
                    c.objects.link(part)
                for m in list(part.modifiers):
                    if m.type == 'ARMATURE':
                        part.modifiers.remove(m)
                bm = bmesh.new()
                bm.from_mesh(part.data)
                bm.faces.ensure_lookup_table()
                keep = set(polys)
                bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context='FACES')
                bm.to_mesh(part.data)
                bm.free()
                part.vertex_groups.clear()
                if bone:
                    # its origin (the game's pivot) at the bone's head, where it turns
                    head = arm.matrix_world @ arm.data.bones[bone].head_local
                    off = rest.inverted() @ head
                    part.data.transform(Matrix.Translation(-off))
                    part.matrix_world = rest @ Matrix.Translation(off)
                    at = part.matrix_world.copy()
                    part.parent = arm
                    part.parent_type = 'BONE'
                    part.parent_bone = bone
                    context.view_layer.update()
                    part.matrix_world = at
                    part.rdr_motion.kind = 'ANIMATION'
                else:
                    part.rdr_motion.kind = 'NONE'
                made.append(part)
        finally:
            arm.data.pose_position = keep_pose
            context.view_layer.update()
        ob.hide_set(True)
        ob.hide_render = True
        ob.select_set(False)
        ob.rdr_motion.kind = 'NONE'
        for p in made:
            p.select_set(True)
        moving = sum(1 for p in made if p.rdr_motion.kind == 'ANIMATION')
        self.report({'INFO'}, f'{moving} moving part(s) made from {ob.name} (hidden, not exported); '
                              'each follows its bone. Tick Solid on the ones players stand on')
        return {'FINISHED'}


CLASSES = (RDRMotionSettings, OBJECT_OT_rdr_split_by_bones, OBJECT_PT_rdr_motion)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.rdr_motion = bpy.props.PointerProperty(type=RDRMotionSettings)


def unregister():
    del bpy.types.Object.rdr_motion
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
