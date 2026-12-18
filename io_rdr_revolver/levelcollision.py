"""A level's collision in Blender: its shells (BND0, placed by the level's .bnds files) imported as meshes in an
"RDR Collision" collection, edited, and written back; new collision from the scene's meshes, grouped by flags.

Every collision object has Object > RDR Collision settings (Properties panel, Object tab):
    Collision      the object is collision (imported shells and *_col / col_* meshes are)
    flags          the 12 BoundFlags of the .bnds node (Mover, Camera, Target, Shoot, Sneak, Enemy, Horse, Player,
                   Door, CamClip, Water, Plummet): who and what stops on it
    Surface        the physics material (PMT0: default, wood, rock, sand ...) of faces without one of their own
An imported shell's faces keep their own surfaces as material slots named "surface: <name>".

Game (x, y, z) is Blender (-x, z, y) (a rotation: faces keep their facing).
"""
from __future__ import annotations

import hashlib
import os
import re

import bpy

from .rdrformats import bnd

FLAGS = ('BoundFlagMover', 'BoundFlagCamera', 'BoundFlagTarget', 'BoundFlagShoot', 'BoundFlagSneak', 'BoundFlagEnemy',
         'BoundFlagHorse', 'BoundFlagPlayer', 'BoundFlagDoor', 'BoundFlagCamClip', 'BoundFlagWater', 'BoundFlagPlummet')
# the order the shipped group names spell them in (bound_grp_tttttttfffff); the shipped fully solid set:
SOLID = 'tttttttfffff'
COLLECTION = 'RDR Collision'
SURFACE_PREFIX = 'surface: '


def flags_text(flags: dict) -> str:
    return ''.join('t' if flags.get(f) else 'f' for f in FLAGS)


def flags_of(text: str) -> dict:
    return {f: c == 't' for f, c in zip(FLAGS, text)}


def pmt_names(chunks: list) -> dict:
    """{PMT0 chunk number: physics material name} of a level bundle."""
    out = {}
    for i, c in enumerate(chunks, 1):
        if c.tag == 'PMT0' and len(c.data) > 8:
            raw = c.data[8:40]
            out[i] = raw[:raw.index(b'\0')].decode('latin-1') if b'\0' in raw else raw.decode('latin-1')
    return out


NODE_RE = re.compile(r'node\s+(\S+)\s*\{\s*resourceIndex\s+(-?\d+)\s*resourceIndexXbox\s+(-?\d+)(.*?)\n\}', re.S)


def bound_nodes(folder: str, stem: str, ps2: bool) -> list:
    """The level's bound nodes: [{file, name, chunk, flags: {flag: bool}, text}] from its .bnds files."""
    out = []
    if not folder or not os.path.isdir(folder):
        return out
    for f in sorted(os.listdir(folder)):
        low = f.lower()
        if not low.endswith('.bnds') or not low.startswith(stem.lower() + '_'):
            continue
        text = open(os.path.join(folder, f), errors='ignore', newline='').read()
        for m in NODE_RE.finditer(text):
            num = int(m[2] if ps2 else m[3])
            flags = {k: v == 'true' for k, v in re.findall(r'BOOL\s+(BoundFlag\w+)\s+(true|false)', m[4])}
            out.append({'file': f, 'name': m[1], 'chunk': num, 'flags': flags, 'text': m[0]})
    return out


def _collection(context):
    col = bpy.data.collections.get(COLLECTION)
    if col is None:
        col = bpy.data.collections.new(COLLECTION)
    if col.name not in context.scene.collection.children:
        context.scene.collection.children.link(col)
    return col


def surface_material(name: str):
    """A Blender material standing for a physics material (its colour picked from the name)."""
    full = SURFACE_PREFIX + name
    mat = bpy.data.materials.get(full)
    if mat is None:
        mat = bpy.data.materials.new(full)
        h = hashlib.md5(name.encode()).digest()
        mat.diffuse_color = (0.25 + h[0] / 400, 0.25 + h[1] / 400, 0.25 + h[2] / 400, 1.0)
        mat['rdr_surface'] = name
    return mat


def shell_signature(ob) -> str:
    """What tells an edited shell: its points, faces, face surfaces, place and collision settings."""
    import numpy as np
    me = ob.data
    h = hashlib.md5()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    h.update(np.round(co, 4).tobytes())
    loops = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get('vertex_index', loops)
    h.update(loops.tobytes())
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('material_index', mi)
    h.update(mi.tobytes())
    h.update(';'.join(m.name if m else '' for m in me.materials).encode())
    h.update(np.round(np.array(ob.matrix_world), 5).tobytes())
    s = ob.rdr_collision
    h.update((flags_text({f: getattr(s, f) for f in FLAGS}) + s.surface).encode())
    return h.hexdigest()


def import_collision(context, chunks: list, bundle_path: str, stem: str, ps2: bool, folders=()) -> list:
    """The level's collision shells as wireframe meshes in the RDR Collision collection. Returns the objects."""
    names = pmt_names(chunks)
    nodes = []
    for d in [os.path.dirname(bundle_path)] + [d for d in folders if d]:
        nodes = bound_nodes(d, stem, ps2)
        if nodes:
            break
    col = _collection(context)
    obs, seen = [], set()
    for node in nodes:
        num = node['chunk']
        if not 0 < num <= len(chunks) or chunks[num - 1].tag != 'BND0' or num in seen:
            continue
        seen.add(num)
        try:
            b = bnd.read(chunks[num - 1].data)
        except (ValueError, IndexError):
            continue
        verts = [(-x, z, y) for x, y, z in b.vertices]
        faces = [cs for cs, _m in b.faces]
        me = bpy.data.meshes.new(node['name'])
        me.from_pydata(verts, [], faces)
        mats = []
        for pmt in b.materials:
            mats.append(surface_material(names.get(pmt, f'pmt{pmt}')))
            me.materials.append(mats[-1])
        for poly, (_cs, m) in zip(me.polygons, b.faces):
            poly.material_index = min(m, len(mats) - 1) if mats else 0
        me.update()
        ob = bpy.data.objects.new(node['name'], me)
        col.objects.link(ob)
        ob.display_type = 'WIRE'
        ob['rdr_bundle'] = bundle_path
        ob['rdr_bound_chunk'] = num
        ob['rdr_bound_file'] = node['file']
        s = ob.rdr_collision
        s.is_collision = True
        for f in FLAGS:
            setattr(s, f, bool(node['flags'].get(f, False)))
        s.surface = names.get(b.materials[0], 'default') if b.materials else 'default'
        ob['rdr_sig'] = shell_signature(ob)
        obs.append(ob)
    context.scene['rdr_collision_of'] = bundle_path
    return obs


def is_collision(ob) -> bool:
    n = ob.name.lower()
    return ob.type == 'MESH' and (ob.rdr_collision.is_collision or n.endswith('_col') or n.startswith('col_'))


def _flat_area(ps):
    """Area of a face's corners (Newell's way: any 3 or more, in order)."""
    x = y = z = 0.0
    for k, a in enumerate(ps):
        b = ps[(k + 1) % len(ps)]
        x += (a[1] - b[1]) * (a[2] + b[2])
        y += (a[2] - b[2]) * (a[0] + b[0])
        z += (a[0] - b[0]) * (a[1] + b[1])
    return 0.5 * (x * x + y * y + z * z) ** 0.5


def shell_faces(context, obs, surfaces: dict) -> tuple:
    """(vertices in game space, [(corners, surface name)]) of objects as shown, in world space. A face takes its
    material slot's surface ("surface: <name>"), else its object's Surface setting."""
    deps = context.evaluated_depsgraph_get()
    verts, faces, index = [], [], {}
    for ob in obs:
        ev = ob.evaluated_get(deps)
        me = ev.to_mesh()
        try:
            mw = ob.matrix_world
            local = []
            for v in me.vertices:
                w = mw @ v.co
                key = (round(-w.x, 5), round(w.z, 5), round(w.y, 5))
                if key not in index:
                    index[key] = len(verts)
                    verts.append(key)
                local.append(index[key])
            flip = mw.determinant() < 0
            slots = [m for m in ob.data.materials]
            # a face of more than 4 corners in Blender's own triangles (a fan from its first corner went outside a
            # concave one -- an L-shaped floor -- and left holes)
            tris_of = {}
            if any(p.loop_total > 4 for p in me.polygons):
                me.calc_loop_triangles()
                for t in me.loop_triangles:
                    if me.polygons[t.polygon_index].loop_total > 4:
                        tris_of.setdefault(t.polygon_index, []).append(list(t.vertices))
            for poly in me.polygons:
                mat = slots[poly.material_index] if poly.material_index < len(slots) else None
                surf = mat.get('rdr_surface') if mat is not None and mat.get('rdr_surface') else ob.rdr_collision.surface
                for vs in tris_of.get(poly.index, [list(poly.vertices)]):
                    ids = [local[i] for i in vs]
                    if len(set(ids)) < 3 or _flat_area([verts[i] for i in ids]) < 1e-4:
                        continue                # no area (corners on a line, welded together): no direction to push
                    faces.append((ids[::-1] if flip else ids, surf or 'default'))
        finally:
            ev.to_mesh_clear()
    return verts, faces


def build_bound(context, obs, pmt_by_name: dict) -> bytes:
    """One BND0 from collision objects (their faces flat-checked, n-gons cut). pmt_by_name: {surface name (lower):
    PMT0 chunk number}. None when the objects hold no faces."""
    from .rdrformats import bnd_write
    verts, faces = shell_faces(context, obs, {})
    if not faces:
        return None
    surfaces = []
    polys, mats = [], []
    for cs, surf in faces:
        num = pmt_by_name.get(surf.lower(), pmt_by_name.get('default', 1))
        if num not in surfaces:
            surfaces.append(num)
        polys.append(cs)
        mats.append(surfaces.index(num))
    out = []
    for poly, m in zip(polys, mats):
        out += bnd_write.faces_from_polygons(verts, [poly], m)
    if not out:
        return None
    if len(verts) > 65535 or len(out) > 65535:
        raise ValueError(f'{", ".join(o.name for o in obs)[:60]}: {len(out)} faces / {len(verts)} points is more than a '
                         'bound holds (65,535): use a simpler collision mesh')
    return bnd_write.write(verts, out, surfaces)


BOUND_FACES = 2500  # faces in one bound written for new collision (the shipped ones mostly up to ~2,500; largest 12,751)
MAX_SHORT_SIDE = 25.0  # metres: a bound's shortest side at most (its skin: 3.5% of it, as the shipped ones)


def is_wall(verts, cs) -> bool:
    """A face standing up (game y is up): its normal within 17 degrees of level."""
    a, b, c = verts[cs[0]], verts[cs[1]], verts[cs[2]]
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    w = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
    ln = (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5
    return ln > 1e-12 and abs(n[1]) / ln < 0.3


def build_bounds(context, obs, pmt_by_name: dict, max_faces: int = BOUND_FACES, walls_both: bool = False) -> list:
    """build_bound for collision of any size: its faces cut into pieces by place (halved along the longest side
    until each holds at most max_faces) and one BND0 each -- one bound holds 65,535 points at most, and a level's
    whole new collision in one was left out, so the level had none (2026-11-17). walls_both: walls collide from
    both sides (a face collides from its front only: a building of single panels let the player walk out through
    its walls from inside). -> [BND0 bytes]."""
    from .rdrformats import bnd_write
    # each object its own bounds (a building, a fence, the ground ...), as the shipped levels have them: one bound
    # for a whole level's collision was coarse (2026-11-18)
    verts, faces, todo = [], [], []
    for ob in obs:
        v, f = shell_faces(context, [ob], {})
        off = len(verts)
        verts += v
        grp = [([i + off for i in cs], surf) for cs, surf in f]
        if walls_both:
            grp += [(list(cs[::-1]), surf) for cs, surf in grp if len(cs) >= 3 and is_wall(verts, cs)]
        if grp:
            todo.append(grp)
            faces += grp
    if not faces:
        return []
    pieces = []
    while todo:
        part = todo.pop()
        # small enough, and compact: a bound's skin is 3.5% of its shortest side (the shipped ones up to 0.86 m) --
        # one 136 m tall (a sun plane high above the town) had a 4.8 m skin and flung the player away (2026-11-17)
        pv = [verts[i] for cs, _s in part for i in cs]
        short = min(max(v[a] for v in pv) - min(v[a] for v in pv) for a in range(3)) if pv else 0.0
        if len(part) <= max_faces and (short <= MAX_SHORT_SIDE or len(part) < 2):
            pieces.append(part)
            continue
        cents = [[sum(verts[i][a] for i in cs) / len(cs) for a in range(3)] for cs, _s in part]
        axis = max(range(3), key=lambda a: max(c[a] for c in cents) - min(c[a] for c in cents))
        order = sorted(range(len(part)), key=lambda k: cents[k][axis])
        half = len(order) // 2
        todo += [[part[k] for k in order[:half]], [part[k] for k in order[half:]]]
    out = []
    for part in pieces:
        used, local = {}, []
        surfaces, polys, mats = [], [], []
        for cs, surf in part:
            num = pmt_by_name.get(surf.lower(), pmt_by_name.get('default', 1))
            if num not in surfaces:
                surfaces.append(num)
            ids = []
            for i in cs:
                if i not in used:
                    used[i] = len(local)
                    local.append(verts[i])
                ids.append(used[i])
            polys.append(ids)
            mats.append(surfaces.index(num))
        fs = []
        for poly, m in zip(polys, mats):
            fs += bnd_write.faces_from_polygons(local, [poly], m)
        if fs:
            leaf, split = bnd_write.LIGHT_LEAF
            out.append(bnd_write.write(local, fs, surfaces, leaf_faces=leaf, min_split=split))
    return out


def empty_bound() -> bytes:
    """A bound that stops nothing: one triangle of a millimetre, far under the level (stands in for a deleted shell,
    so the .bnds files' chunk numbers stay right)."""
    from .rdrformats import bnd_write
    v = [(0.0, -1000.0, 0.0), (0.001, -1000.0, 0.0), (0.0, -1000.0, 0.001)]
    return bnd_write.write(v, [([0, 2, 1], 0)], (1,))


def rewrite_flags(text: str, node_name: str, flags: dict) -> str:
    """A .bnds file's text with one node's BoundFlag attributes set (other attributes kept)."""
    m = next((m for m in NODE_RE.finditer(text) if m[1] == node_name), None)
    if m is None:
        return text
    block = m[0]
    nl = '\r\n' if '\r\n' in block else '\n'
    keep = [l for l in re.findall(r'[^\r\n]*BOOL\s+\w+\s+\w+[^\r\n]*', block) if 'BoundFlag' not in l]
    lines = keep + [f'\t\tBOOL\t{f}\t{"true" if flags[f] else "false"}' for f in FLAGS]
    head = block[:block.index('attributes')]
    new = head + f'attributes {len(lines)} {{' + nl + nl.join(lines) + nl + '\t}' + nl + '}'
    return text[:m.start()] + new + text[m.end():]


# ---------------------------------------------------------------------------------------------------------------
# the Object panel

COMMON_SURFACES = ('default', 'wood', 'rock', 'sand', 'dirt', 'grass', 'gravel', 'metal', 'glass', 'water', 'mud',
                   'snow', 'straw', 'rubble', 'bone', 'ash', 'cloth', 'none')


_ITEMS = []  # Blender needs the dropdown's strings kept alive while it shows them


def _surface_items(self, context):
    names = list(context.scene.get('rdr_surfaces', [])) or list(COMMON_SURFACES)
    if self.surface and self.surface not in names:
        names.append(self.surface)
    _ITEMS[:] = [(n, n, '') for n in names]
    return _ITEMS


def _flag_prop(name):
    label = name.replace('BoundFlag', '')
    tips = {'Mover': 'Characters and moving things stop on it', 'Camera': 'The camera stops on it',
            'Target': 'It can be targeted', 'Shoot': 'Bullets stop on it', 'Sneak': 'The player can sneak against it',
            'Enemy': 'Enemies stop on it', 'Horse': 'Horses stop on it', 'Player': 'Only the player stops on it',
            'Door': 'It is a door', 'CamClip': 'The camera clips through it', 'Water': 'It is water',
            'Plummet': 'Falling into it kills'}
    return bpy.props.BoolProperty(name=label, description=tips.get(label, ''), default=name in
                                  [f for f, c in zip(FLAGS, SOLID) if c == 't'])


class RDRCollisionSettings(bpy.types.PropertyGroup):
    is_collision: bpy.props.BoolProperty(
        name='Collision only', default=False,
        description='This mesh is collision, not drawn (imported shells are; so are meshes named *_col or col_*)')
    surface: bpy.props.StringProperty(name='Surface', default='default',
                                      description='The physics material of its faces (wood, rock, sand ...)')
    surface_pick: bpy.props.EnumProperty(name='Surface', items=_surface_items,
                                         update=lambda s, c: setattr(s, 'surface', s.surface_pick))


for _f in FLAGS:
    RDRCollisionSettings.__annotations__[_f] = _flag_prop(_f)


class OBJECT_PT_rdr_collision(bpy.types.Panel):
    bl_label = 'RDR Collision'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'MESH'

    def draw(self, context):
        ob = context.object
        s = ob.rdr_collision
        lay = self.layout
        lay.prop(s, 'is_collision')
        if ob.get('rdr_bound_chunk'):
            lay.label(text=f'Level shell: BND0 {ob["rdr_bound_chunk"]} ({ob.get("rdr_bound_file", "")})')
        elif not is_collision(ob):
            lay.label(text='New meshes of a level export get this collision (Collision for new meshes)')
        row = lay.row(align=True)
        row.prop(s, 'surface')
        row.prop(s, 'surface_pick', text='', icon='DOWNARROW_HLT', icon_only=True)
        grid = lay.grid_flow(columns=3, even_columns=True)
        for f in FLAGS:
            grid.prop(s, f)
        row = lay.row(align=True)
        op = row.operator('object.rdr_collision_preset', text='Solid')
        op.preset = SOLID
        op = row.operator('object.rdr_collision_preset', text='Player only')
        op.preset = 'ffffffftffff'
        op = row.operator('object.rdr_collision_preset', text='Camera only')
        op.preset = 'ftffffffffff'


class OBJECT_OT_rdr_collision_preset(bpy.types.Operator):
    """Set the selected objects' collision flags to a preset"""
    bl_idname = 'object.rdr_collision_preset'
    bl_label = 'RDR Collision Preset'
    bl_options = {'REGISTER', 'UNDO'}
    preset: bpy.props.StringProperty()

    def execute(self, context):
        for ob in context.selected_objects or [context.object]:
            if ob is not None and ob.type == 'MESH':
                for f, c in zip(FLAGS, self.preset):
                    setattr(ob.rdr_collision, f, c == 't')
        return {'FINISHED'}


CLASSES = (RDRCollisionSettings, OBJECT_PT_rdr_collision, OBJECT_OT_rdr_collision_preset)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.rdr_collision = bpy.props.PointerProperty(type=RDRCollisionSettings)


def unregister():
    del bpy.types.Object.rdr_collision
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
