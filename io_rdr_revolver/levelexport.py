"""Level bundles back out of Blender: the level imported from lvl_<name>.xrsc (Xbox) or lvl_<name>.rsc (PS2), edited,
written again for the same platform.

A level's zone files (.xznes, one per building or area) and bound files (.bnds) name the bundle's chunks by number,
so every chunk keeps its number:
    meshes edited in Blender     compiled again in place
    meshes left as imported      their original bytes, untouched
    meshes deleted               an empty mesh in their place (the zone files still name them)
    textures repainted           their picture rewritten in place
    new meshes and textures      added after the last chunk; the new meshes get a zone file of their own
                                 (lvl_<name>_custom.xznes) and the level's .lvl lists it, when the .lvl is found
    collision                    the level's own as it was; new meshes get solid collision of their own (one
                                 BND0 added, placed by lvl_<name>_custom.bnds, which the .lvl's Bounds list
                                 gets); meshes named *_col or col_* are collision only (not drawn)
    physics materials, everything else: as it was
Level meshes are in world space (every shipped zone places its meshes with the identity) and lit by their vertex
colors: the color attribute is their baked light.
"""
from __future__ import annotations

import hashlib
import os
import tempfile

import bpy
import numpy as np

from .rdrformats import bnd, rsc, rscwrite


def mesh_signature(ob) -> str:
    """What the level export compares to tell an edited mesh: its points, faces, uvs, colors, materials and place."""
    me = ob.data
    h = hashlib.md5()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    h.update(np.round(co, 5).tobytes())
    loops = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get('vertex_index', loops)
    h.update(loops.tobytes())
    for layer in me.uv_layers:
        uv = np.empty(len(me.loops) * 2, np.float32)
        layer.data.foreach_get('uv', uv)
        h.update(np.round(uv, 5).tobytes())
    for attr in me.color_attributes:
        c = np.empty(len(attr.data) * 4, np.float32)
        attr.data.foreach_get('color', c)
        h.update(np.round(c, 3).tobytes())
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('material_index', mi)
    h.update(mi.tobytes())
    h.update(';'.join(m.name if m else '' for m in me.materials).encode())
    h.update(np.round(np.array(ob.matrix_world), 5).tobytes())
    h.update(str([md.type for md in ob.modifiers if md.show_viewport]).encode())
    return h.hexdigest()


def image_signature(image) -> str:
    if image is None or not image.has_data and image.size[0] == 0:
        return ''
    px = np.empty(image.size[0] * image.size[1] * 4, np.float32)
    image.pixels.foreach_get(px)
    return hashlib.md5(np.round(px, 3).tobytes() + bytes(str(tuple(image.size)), 'ascii')).hexdigest()


def same_path(a, b) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def zone_names(folder: str, ps2: bool = False, stem: str = '') -> dict:
    """{chunk number: node name} from the zone files in a folder (Xbox .xznes: resourceIndexXbox; PS2 .znes:
    resourceIndex), for naming a level's meshes. stem: only the files of that level (lvl_tomb_*), as one PS2
    archive holds several levels."""
    import re
    out = {}
    if not folder or not os.path.isdir(folder):
        return out
    ext = '.znes' if ps2 else '.xznes'
    for f in os.listdir(folder):
        low = f.lower()
        if not low.endswith(ext) or (ps2 and low.endswith('.xznes')):
            continue
        if stem and not (low.startswith(stem.lower() + '_') or low.startswith(stem.lower() + '.')):
            continue
        try:
            text = open(os.path.join(folder, f), errors='ignore').read()
        except OSError:
            continue
        for m in re.finditer(r'node\s+(\S+)\s*\{\s*(?:numLods\s+(\d+)\s*)?resourceIndex\s+(-?\d+)\s*'
                             r'resourceIndexXbox\s+(-?\d+)', text):
            num = int(m[3] if ps2 else m[4])
            if num <= 0:
                continue
            for k in range(int(m[2] or 1)):
                out.setdefault(num + k, m[1] if k == 0 else f'{m[1]}_lod{k + 1}')
    return out


def is_collision_only(ob) -> bool:
    if ob.type == 'MESH' and hasattr(ob, 'rdr_collision') and ob.rdr_collision.is_collision:
        return True
    n = ob.name.lower()
    return n.endswith('_col') or n.startswith('col_') or bool(ob.get('rdr_collision_only'))


def collision_polygons(context, obs) -> tuple:
    """(vertices in game space, polygons) of the objects as shown (modifiers applied), in world space: game (x, y, z)
    is Blender (-x, z, y), a rotation, so the polygons keep their facing."""
    deps = context.evaluated_depsgraph_get()
    verts, polys, index = [], [], {}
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
            flip = mw.determinant() < 0  # a mirrored object turns its faces inside out
            for poly in me.polygons:
                ids = [local[i] for i in poly.vertices]
                polys.append(ids[::-1] if flip else ids)
        finally:
            ev.to_mesh_clear()
    return verts, polys


def find_lvl(base_path: str, code: str, extra_dirs=()):
    for d in [os.path.dirname(base_path)] + [d for d in extra_dirs if d]:
        p = os.path.join(d, code + '.lvl')
        if os.path.isfile(p):
            return p
    return ''


def tex_names_of(chunks: list, ps2: bool) -> dict:
    """{texture name (lower case): TEX0 chunk number} of a bundle (the name at +0xA0 on the PS2, +0x24 on the Xbox)."""
    out = {}
    at = 0xA0 if ps2 else 0x24
    for i, c in enumerate(chunks, 1):
        if c.tag == 'TEX0' and len(c.data) > at:
            raw = c.data[at:]
            name = raw[:raw.index(b'\0')].decode('latin-1') if b'\0' in raw else ''
            if name:
                out.setdefault(name.lower(), i)
    return out


def other_bundle(base_path: str, ps2: bool, extra=()) -> str:
    """The same level's bundle for the other platform: lvl_<name>.rsc (PS2) or .xrsc (Xbox), beside the given one or
    in the extra folders."""
    stem = os.path.splitext(os.path.basename(base_path))[0]
    name = stem + ('.rsc' if ps2 else '.xrsc')
    for d in [os.path.dirname(base_path)] + [d for d in extra if d]:
        if os.path.isfile(d):
            d = os.path.dirname(d)
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ''


EMPTY_LVL = ('Bounds \r\n{ \r\n} \r\nZones \r\n{ \r\n} \r\nProps \r\n{ \r\n} \r\nLines \r\n{ \r\n} \r\n'
             'Boxes \r\n{ \r\n} \r\n')
# the shipped levels whose physics materials a new level takes (every level bundle starts with the same table)
PMT_LEVELS = ('lvl_tomb', 'lvl_ranch', 'lvl_ranch2', 'lvl_bridge', 'lvl_sher70')


def fresh_base(stem: str, ps2: bool, pmt_chunks: list) -> str:
    """A brand-new level to export into, from no level: a bundle holding only the game's physics materials (PMT0:
    the surfaces collision names by number -- wood, dirt, metal ...) and an empty .lvl, in a folder of its own. The
    export then adds every mesh, texture and collision bound as new, with a zone file and a bounds file the .lvl
    lists. -> the bundle's path."""
    folder = os.path.join(tempfile.mkdtemp(prefix='rdr_fresh_'), stem)
    os.makedirs(folder, exist_ok=True)
    from .rdrformats import ps2rsc
    data = rscwrite.write_bundle(pmt_chunks, ps2rsc.PS2_ALIGN if ps2 else rscwrite.ALIGN)
    path = os.path.join(folder, stem + ('.rsc' if ps2 else '.xrsc'))
    with open(path, 'wb') as f:
        f.write(data)
    with open(os.path.join(folder, stem + '.lvl'), 'w', newline='') as f:
        f.write(EMPTY_LVL)
    return path


def export_level(context, folder, base_path, selected, export_model, material_image, material_textures,
                 texture_pixels, remove_deleted=True, lvl_dir='', collision=True, target_path='', source_zones='',
                 layout=True, fresh=False, fit=True, collision_fit=None, collision_simplify=False,
                 two_sided_walls=False, collision_extra=(), ask_fit=False, collision_budget=None,
                 orient_walls=True):
    """Write <folder>/<lvl name>/<lvl name>.xrsc (or .rsc) from the level imported from base_path and the scene.
    target_path: the same level's bundle of the other platform to write instead (the PS2 .rsc for a level imported
    from the Xbox .xrsc, or the other way round): its chunks are numbered its own way, so the scene's meshes are
    matched to its meshes by their zone names and the textures by name. export_model and the material helpers come
    from the add-on. Returns (written files, notes)."""
    global _TWIN_MATS
    _TWIN_MATS = None                                   # pictures and materials read again for this export
    _ALPHA_PX.clear()
    from .rdrformats import bnd_write, ps2rsc
    src_path = base_path
    tgt_path = target_path or base_path
    cross = not same_path(src_path, tgt_path)
    base = rsc.read_chunks(open(tgt_path, 'rb').read())
    code = os.path.splitext(os.path.basename(tgt_path))[0]
    ps2 = tgt_path.lower().endswith('.rsc')
    scene_meshes = [o for o in context.scene.objects if o.type == 'MESH']
    level_obs = [o for o in scene_meshes if same_path(o.get('rdr_bundle', ''), src_path) and o.get('rdr_chunk')]
    notes = []
    if cross:
        src_names = zone_names(os.path.dirname(src_path), src_path.lower().endswith('.rsc'), code) or             zone_names(source_zones, src_path.lower().endswith('.rsc'), code)
        tgt_by_name = {n: k for k, n in zone_names(os.path.dirname(tgt_path), ps2, code).items()}
        if level_obs and (not src_names or not tgt_by_name):
            raise ValueError('To write the level for the other platform its meshes are matched by name: the zone '
                             'files (.xznes beside the .xrsc, .znes beside the .rsc) must be beside both bundles')
        tgt_tex = tex_names_of(base, ps2)

        def target_chunk(o):
            return tgt_by_name.get(src_names.get(int(o['rdr_chunk']), ''))

        def target_tex(chunk, name):
            return tgt_tex.get(name.lower(), 0)
    else:
        def target_chunk(o):
            return int(o['rdr_chunk'])

        def target_tex(chunk, name):
            return chunk
    unmatched = [o for o in level_obs if not target_chunk(o)]
    level_obs = [o for o in level_obs if o not in unmatched]
    # moving parts (Object > RDR Moving Part): written apart, each its mesh then its animation and skeleton chunks; a
    # mesh of the level itself made to move leaves its old place empty
    from . import movingparts as mp
    movers_level = [o for o in level_obs if mp.is_moving(o)]
    level_obs = [o for o in level_obs if o not in movers_level]
    present = {target_chunk(o) for o in level_obs}
    picked = [o for o in selected if o.type == 'MESH' and o not in level_obs and o not in unmatched]
    # collision: the level's shells (imported with it), and new collision objects (selected, or in the RDR
    # Collision collection)
    from . import levelcollision as lc
    shells = [o for o in scene_meshes if o.get('rdr_bound_chunk') and same_path(o.get('rdr_bundle', ''), src_path)]
    in_col = {o for c in bpy.data.collections if c.name.startswith(lc.COLLECTION) for o in c.all_objects}
    new_col = [o for o in scene_meshes if is_collision_only(o) and not o.get('rdr_bound_chunk') and
               (o in picked or o in in_col)]
    picked = [o for o in picked if o not in shells and o not in new_col] + new_col
    col_only = [o for o in picked if is_collision_only(o)]
    # a mesh the other platform has not (the PS2's _2p second passes): left out unless it was edited
    carried = [o for o in unmatched if o.get('rdr_sig') != mesh_signature(o)]
    new_obs = [o for o in picked if o not in col_only] + carried
    # marked as moving parts: exported whether selected or not
    movers = [o for o in new_obs if mp.is_moving(o)] + movers_level + \
        [o for o in scene_meshes if mp.is_moving(o) and o not in picked and o not in movers_level and
         o not in unmatched and not o.get('rdr_bound_chunk') and
         not (o.get('rdr_chunk') and same_path(o.get('rdr_bundle', ''), src_path))]
    new_obs = [o for o in new_obs if not mp.is_moving(o)]
    if unmatched:
        notes.append(f'{len(unmatched)} meshes have no match in {os.path.basename(tgt_path)} (the PS2 _2p second '
                     f'passes): {len(carried)} edited ones added as new meshes, the rest left out')
    edited = [o for o in level_obs if o.get('rdr_sig') != mesh_signature(o)]
    if cross and ps2 and edited:
        twins = [n for o in edited for n in [src_names.get(int(o['rdr_chunk']), '')]
                 if n.endswith('_01') and n[:-3] + '_2p_01' in tgt_by_name]
        if twins:
            notes.append(f'{len(twins)} edited meshes have a PS2 second-pass copy (_2p) left as it was: '
                         + ', '.join(twins[:6]))
    left = [o.name for o in scene_meshes if o not in level_obs and o not in picked and not o.get('rdr_chunk')
            and not mp.is_moving(o)
            and not o.get('rdr_bound_chunk') and not o.get('_rdr_layout') and o.find_armature() is None]
    if left:
        notes.append('Not added (select new meshes to add them to the level): ' + ', '.join(sorted(left)[:12]) +
                     (' ...' if len(left) > 12 else ''))

    # textures: the bundle's own (by the names its materials export), repainted ones, new ones
    numbers, replace_tex, new_tex, seen_new = {}, {}, [], set()
    for o in level_obs + new_obs + movers:
        for slot in o.material_slots:
            bmat = slot.material
            if bmat is None:
                continue
            names = material_textures(bmat)
            chunks = list(bmat.get('rdr_tex_chunks', []))
            image = material_image(bmat)
            from_bundle = same_path(bmat.get('rdr_bundle', ''), src_path)
            for k, name in enumerate(names[:2]):
                if from_bundle and k < len(chunks) and chunks[k] and target_tex(int(chunks[k]), name):
                    numbers[name.lower()] = target_tex(int(chunks[k]), name)
            if not names:
                continue
            name = names[0]
            own = image is not None and image.get('rdr_tex_chunk') and same_path(image.get('rdr_bundle', ''), src_path)
            if own and target_tex(int(image['rdr_tex_chunk']), name):
                num = target_tex(int(image['rdr_tex_chunk']), name)
                numbers.setdefault(name.lower(), num)
                if image.size[0] == 0 or image.size[1] == 0:
                    # the level's own texture without its picture here: the bundle's stays as it was
                    notes.append(f'{name}: its image has no picture in Blender: the level keeps its own texture')
                elif image.get('rdr_sig') != image_signature(image):
                    replace_tex[num] = texture_pixels(image, bmat, name, new=False)
            elif name.lower() not in numbers and name.lower() not in seen_new and image is not None:
                seen_new.add(name.lower())
                new_tex.append((name, texture_pixels(image, bmat, name, new=True)))
            elif name.lower() not in numbers and image is None:
                notes.append(f'{bmat.name}: no image for texture {name}: drawn untextured')

    # the new textures in the memory the shipped levels' take (the PS2 draws a level's textures from 4 MB of video
    # memory: past it the screen fills with noise): the biggest halved until they fit
    total = sum(r.shape[0] * r.shape[1] for _n, r in new_tex)
    if fit and total > TEXTURE_BUDGET:
        halved = 0
        while total > TEXTURE_BUDGET:
            k = max(range(len(new_tex)), key=lambda i: new_tex[i][1].shape[0] * new_tex[i][1].shape[1])
            name, rows = new_tex[k]
            if min(rows.shape[:2]) <= 16:
                break
            new_tex[k] = (name, rows[::2, ::2].copy())
            total -= rows.shape[0] * rows.shape[1] * 3 // 4
            halved += 1
        notes.append(f'The new textures were more than a level holds ({TEXTURE_BUDGET // 1024} KB of pixels, as the '
                     f'shipped levels): {halved} halvings of the biggest to fit. Fewer or smaller textures look better')
    # everything goes into a folder named after the bundle (lvl_tomb), used as it is when already so named
    if os.path.basename(os.path.normpath(folder)).lower() != code.lower():
        folder = os.path.join(folder, code)
    os.makedirs(folder, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='rdr_level_')

    def compile_ob(o):
        path = os.path.join(tmp, 'mesh.xmod')
        m = export_model(context, path, [o], '2.12', 'MODEL', '', '', True, blended=False)
        # only the materials it draws with: a piece cut from a bigger mesh kept all its slots (158 materials, 74 of
        # them drawn) and the empty ones were written too
        used = [mt for mt in m.materials if any(pk.adjuncts for pk in mt.packets)]
        if used and len(used) < len(m.materials):
            m.materials = used
        return m
    replace = {target_chunk(o): compile_ob(o) for o in edited}
    # the moving parts: one mesh each as it is now (never cut or simplified: one zone, one bone), their clips
    mover_models, mover_clips, taken_m = [], [], set()
    room = 63 - (len(code) + 2) - 1 - len('.xalpha') - len('zone_platform_') - len('_anim_01')
    for o in movers:
        mover_models.append(compile_ob(o))
        zname = mp.zone_name(o.name, o.rdr_motion.solid, room)
        k = 2
        while zname.lower() in taken_m:
            zname = mp.zone_name(o.name[:room - 3] + str(k), o.rdr_motion.solid, room)
            k += 1
        taken_m.add(zname.lower())
        pivot, frames = mp.motion_frames(context, o)
        mover_clips.append((zname, pivot, frames))
        if o.rdr_motion.solid:
            low = mp.lowest_point_note(o, frames, pivot)
            if low:
                notes.append(low)
    from .rdrformats import ps2rsc as _p2

    sizes = {}

    def mesh_size(m):
        # measured once a model (it is written to measure it)
        if id(m) not in sizes:
            sizes[id(m)] = (m, len(_p2.mod0(_p2.model_input(m, {}, level=True)[0], 0, level=True)) if ps2 else
                            len(rscwrite.mod0(m, lambda t: 0, level=True, keep_uv2=False)))
        return sizes[id(m)][1]
    temp_obs = []

    def cut_and_compile(objs):
        new_models, pieces_of = [], {}
        work = [(o, o.name) for o in objs]
        split_obs = []
        while work:
            o, origin = work.pop(0)
            if not len(o.data.polygons):
                continue                                        # nothing left of it (a tiny piece decimated away)
            # a mesh far past the size is cut before compiling (too many points to write one model of at all);
            # else compiled, and cut when it came out bigger than the game's largest
            # at most MESH_MATERIALS materials a mesh, as the shipped ones (25 at most): one with more was drawn
            # only in part in the game -- missing models (2026-11-18)
            if len({p.material_index for p in o.data.polygons}) > MESH_MATERIALS:
                parts = split_by_materials(context, o, MESH_MATERIALS)
                if parts:
                    temp_obs.extend(parts)
                    work = [(h, origin) for h in parts] + work
                    pieces_of[origin] = pieces_of.get(origin, 1) + len(parts) - 1
                    continue
            m = None
            if len(o.data.polygons) <= SPLIT_FACES:
                try:
                    m = compile_ob(o)
                except Exception:                               # noqa: BLE001  -- too big to write: cut it
                    m = None
            if (m is None or mesh_size(m) > MESH_LIMIT) and len(o.data.polygons) > 64:
                halves = split_by_place(context, o)
                if halves:
                    temp_obs.extend(halves)
                    work = [(h, origin) for h in halves] + work
                    pieces_of[origin] = pieces_of.get(origin, 1) + 1
                    continue
            if m is None:
                m = compile_ob(o)                               # small and still failing: say why
            split_obs.append(o)
            new_models.append(m)
        return split_obs, new_models, pieces_of

    # faces turned the wrong way (a ground facing down: drawn from below only, and collision from below only --
    # the level had holes to fall through) turned up, on copies
    # collision_extra: objects not drawn in this game that still collide (the PS2's "Xbox only" ones: both games'
    # collision is one, their bound file shared)
    extra = [o for o in collision_extra if o not in new_obs]
    shared_up = SHARED.get('faced_up') if SHARED is not None else None
    if shared_up is None:
        shared_up = faced_up_sets(context, [o for o in new_obs if o not in unmatched] + extra)
        if SHARED is not None:
            SHARED['faced_up'] = shared_up

    def faced(o):
        faces = shared_up.get(o.name)
        if not faces:
            return o, 0
        cp = flipped_copy(context, o, faces)
        temp_obs.append(cp)
        return cp, len(faces)
    originals, flipped = [], 0
    for o in new_obs:
        cp, n = faced(o)
        originals.append(cp)
        flipped += n
    extra = [faced(o)[0] for o in extra]
    if two_sided_walls:
        # walls drawn from both sides (a building of single panels showed nothing from inside: the game draws a
        # face from its front only)
        doubled = 0
        for k, o in enumerate(originals):
            cp, n = walls_both_sides(context, o)
            if cp is not None:
                temp_obs.append(cp)
                originals[k] = cp
                doubled += n
        if doubled:
            notes.append(f'{doubled} wall faces drawn from both sides (Walls from both sides)')
    if flipped:
        notes.append(f'{flipped} faces turned up (faces facing down with nothing under them -- a ground modelled the '
                     f'wrong way round: the game draws and collides with a face from its front only)')
    # a mesh's see-through materials in a mesh of their own: the game draws a zone's mesh with its alpha only when
    # the zone is an alpha one (zone_alpha_01_<name>_01, as the shipped levels have them) -- in a plain zone the
    # see-through parts were drawn solid (a bunting's background, 2026-11-18)
    split_alpha = []
    for k, o in enumerate(originals):
        parts = alpha_parts(context, o)
        if parts:
            temp_obs.extend(p for p in parts if p is not o)
            originals[k] = parts[0]
            split_alpha += parts[1:]
    originals += split_alpha
    # faces as they are seen: turned round on the meshes (collision too), drawn from both sides on the drawn ones
    seen = seen_sets(context, originals) if orient_walls else {}
    if seen:
        nf = sum(len(f) for f, _b in seen.values())     # counted before apply_seen files its copies' too
        nb = sum(len(b_) for _f, b_ in seen.values())
        pre = list(originals)
        originals = apply_seen(context, originals, seen, temp_obs, doubles=False)    # the collision: turned round
        # drawn: never turned round, a face seen from its back only drawn from both sides -- turned, a wall judged
        # unseen from its room (a panel in front of it) was gone from there (2026-11-18)
        drawn = apply_seen(context, pre, {k: ([], list(f) + list(b_)) for k, (f, b_) in seen.items()}, temp_obs,
                           flips=False)
        notes.append(f'Faces as they are seen: {nf + nb} drawn from both sides ({nf} seen from their back only: '
                     f'turned round on the collision), the rest from their front')
    else:
        drawn = list(originals)
    split_obs, new_models, pieces_of = cut_and_compile(drawn)
    # the level as a whole in the memory the game holds one in (the largest shipped: 4.2 MB with its textures):
    # all its new meshes simplified together (Decimate, on copies) when they are more than the budget
    total = first = sum(mesh_size(m) for m in new_models)
    if fit and ask_fit and total > MESH_BUDGET:
        # asked first (the add-on shows how much room there is and how far over): nothing written yet
        faces = sum(len(o.data.polygons) for o in originals)
        remove_temps(temp_obs)
        raise NeedsFit(total, MESH_BUDGET, faces, ps2)
    ratio, tries = 1.0, 0
    weights = [1.0] * len(originals)
    while fit and total > MESH_BUDGET and originals and tries < 5:
        # Decimate does not take off faces in exact proportion to the bytes: again until it fits
        ratio *= MESH_BUDGET / total * 0.95
        lites = decimated_copies(context, originals, [min(1.0, ratio * w) for w in weights])
        temp_obs.extend(lites)
        split_obs, new_models, pieces_of = cut_and_compile(
            oriented_walls(context, lites, temp_obs, []) if orient_walls else lites)
        total = sum(mesh_size(m) for m in new_models)
        tries += 1
        # a mesh Decimate pulled out of shape (one of many small parts: railings, chimneys, spikes) is simplified
        # less, the rest more (on the mansion: one object 1 m out on average, the others 5 cm)
        bad = shape_errors(context, originals, lites)
        grew = False
        for k, b in enumerate(bad):
            if b > WARP_LIMIT and ratio * weights[k] < 1.0:
                weights[k] *= 2.0
                grew = True
        if grew and total <= MESH_BUDGET:
            total = MESH_BUDGET + 1                             # again, with those kept closer to their shape
    if tries:
        kept = [o.name for o, w in zip(originals, weights) if w > 1.0]
        notes.append(f'The new meshes were {first // 1024} KB (a whole level holds about {MESH_BUDGET // 1024} KB '
                     f'of them, as the shipped levels): simplified to about {max(1, int(ratio * 100))}% of their '
                     f'faces to fit (now {total // 1024} KB)' +
                     (f'; kept closer to their shape (Decimate pulled them apart): {", ".join(kept[:6])}' if kept
                      else '') + '. Simpler meshes look better than squeezed ones')
    if pieces_of:
        notes.append('Meshes bigger than the game\'s largest (%d KB) cut into pieces by place: %s'
                     % (MESH_LIMIT // 1024, ', '.join('%s (%d)' % (n, k) for n, k in sorted(pieces_of.items())[:8])))
    new_obs = split_obs
    new_names = [o.name for o in new_obs]                 # kept: the pieces are gone before the zone file
    new_alpha = [bool(o.get('_rdr_alpha')) for o in new_obs]
    removed = set()
    if remove_deleted and cross:
        # only meshes the imported level had (the PS2 has meshes the Xbox has not: its _2p second passes)
        removed = {tgt_by_name[n] for n in set(src_names.values()) if n in tgt_by_name} - present
    elif remove_deleted:
        removed = {i for i, c in enumerate(base, 1) if c.tag == 'MOD0' and i not in present}
    removed |= {target_chunk(o) for o in movers_level}
    if ps2:
        data, added = ps2rsc.build_level(base, replace, new_models + mover_models, new_tex, replace_tex, numbers,
                                         removed)
    else:
        data, added = rscwrite.build_level(base, replace, new_models + mover_models, new_tex, replace_tex, numbers,
                                           removed)
    added = added[:len(new_models)]
    written = []
    # collision. The level's shells: edited ones rewritten in place, deleted ones emptied (when the collision was
    # imported), changed flags written into their .bnds files. New collision (the new meshes when asked, and the
    # collision-only ones): a bound for each set of flags, placed by lvl_<name>_custom.bnds
    chunks = [(c.tag, c.data) for c in rsc.read_chunks(data)]
    pmt = {n.lower(): k for k, n in lc.pmt_names(rsc.read_chunks(data)).items()}
    # each moving part's mesh (the last chunks) followed by its animation (SAN0) and skeleton (SKE0): the game takes
    # them as the mesh's chunk number + 1 and + 2
    mover_nodes = []
    if movers:
        tail = chunks[-len(movers):]
        del chunks[-len(movers):]
        for mesh_chunk, (zname, pivot, frames) in zip(tail, mover_clips):
            chunks.append(mesh_chunk)
            mover_nodes.append((zname, len(chunks), True))
            chunks += mp.clip_chunks(code, zname, pivot, frames)
    tgt_nodes = lc.bound_nodes(os.path.dirname(tgt_path), code, ps2)
    by_bound_name = {n['name']: n for n in tgt_nodes}
    src_nodes = {n['chunk']: n for n in lc.bound_nodes(os.path.dirname(src_path), code,
                                                        src_path.lower().endswith('.rsc'))} if cross else {}
    shell_edits, shell_empty, bnds_edits = 0, 0, {}
    col_faces = 0
    kept = set()
    for o in shells:
        node = src_nodes.get(int(o['rdr_bound_chunk'])) if cross else None
        tnode = by_bound_name.get(node['name']) if node else next(
            (n for n in tgt_nodes if n['chunk'] == int(o['rdr_bound_chunk'])), None)
        if tnode is None or not 0 < tnode['chunk'] <= len(chunks) or chunks[tnode['chunk'] - 1][0] != 'BND0':
            notes.append(f'{o.name}: no such bound in {os.path.basename(tgt_path)}: left as it was')
            continue
        kept.add(tnode['chunk'])
        if o.get('rdr_sig') == lc.shell_signature(o) and not cross:
            continue
        sflags = {f: getattr(o.rdr_collision, f) for f in lc.FLAGS}
        if any(bool(tnode['flags'].get(f, False)) != sflags[f] for f in lc.FLAGS):
            text = bnds_edits.get(tnode['file'])
            if text is None:
                text = open(os.path.join(os.path.dirname(tgt_path), tnode['file']), errors='ignore', newline='').read()
            bnds_edits[tnode['file']] = lc.rewrite_flags(text, tnode['name'], sflags)
        try:
            body = lc.build_bound(context, [o], pmt)
        except ValueError as e:
            notes.append(str(e))
            continue
        chunks[tnode['chunk'] - 1] = ('BND0', body or lc.empty_bound())
        shell_edits += 1
    if context.scene.get('rdr_collision_of') and same_path(context.scene['rdr_collision_of'], src_path):
        # the collision came in with the level: shells no longer in the scene stop colliding
        src_chunks = {n['chunk'] for n in (src_nodes.values() if cross else tgt_nodes)}
        for n in tgt_nodes:
            was_imported = (n['name'] in {x['name'] for x in src_nodes.values()}) if cross else n['chunk'] in src_chunks
            if was_imported and n['chunk'] not in kept and 0 < n['chunk'] <= len(chunks) and \
                    chunks[n['chunk'] - 1][0] == 'BND0':
                chunks[n['chunk'] - 1] = ('BND0', lc.empty_bound())
                kept.add(n['chunk'])
                shell_empty += 1
    groups = {}
    # from the meshes as they are in the scene (not the pieces cut or simplified for this game): the same collision
    # on both games, so an export for both has one bound file
    for o in ([o for o in originals if o not in unmatched] + extra if collision else []) + col_only:
        key = lc.flags_text({f: getattr(o.rdr_collision, f) for f in lc.FLAGS}) if hasattr(o, 'rdr_collision') \
            else lc.SOLID
        groups.setdefault(key, []).append(o)
    new_bounds = []
    # all the new collision in what a level holds (the shipped levels: up to about 17,000 faces): simplified copies
    # when it is more
    # the collision fitted as the PS2's on both games: their bound files are one (the same bounds in both bundles)
    do_fit = fit if collision_fit is None else collision_fit
    share_key = (tuple((k, tuple(sorted(o.get('_rdr_src', o.name) for o in v))) for k, v in sorted(groups.items())),
                 bool(collision_simplify),
                 bool(do_fit), tuple(sorted(pmt.items())))
    shared = SHARED.get('collision') if SHARED is not None else None
    if shared is not None and shared[0] == share_key:
        built, col_notes = shared[1], list(shared[2])         # the other game's export made it a moment ago
    else:
        built, col_notes = _new_collision(context, groups, pmt, collision_simplify, do_fit, temp_obs,
                                          collision_budget or COLLISION_BUDGET)
        if SHARED is not None:
            SHARED['collision'] = (share_key, built, list(col_notes))
    notes += col_notes
    for key, bodies in built:
        for body in bodies:
            chunks.append(('BND0', body))
            nf = bnd.read(body).faces
            col_faces += len(nf)
            new_bounds.append((f'bound_bound_grp_{key}_custom_{len(new_bounds) + 1:02d}', len(chunks),
                               lc.flags_of(key)))
    plats = []
    for o, (zname, pivot, frames) in zip(movers, mover_clips):
        if not o.rdr_motion.solid:
            continue
        try:
            body = mp.local_bound(context, o, pivot, pmt)
        except ValueError as e:
            notes.append(str(e))
            body = None
        if body is None:
            notes.append(f'{o.name}: no collision faces: it moves, but nothing stands on it')
            continue
        chunks.append(('BND0', body))
        # as hng's waterwheel: the bound named for the zone, moved by the physics as the bone goes
        new_bounds.append((mp.bound_name(zname), len(chunks), {'ReferenceInLevel': True, 'ActivePhysics': True}))
        plats.append(zname)
    if fresh and not new_bounds:
        # nothing generated (the auto collision generator off, no <name>_col meshes): one bound that stops
        # nothing, far under the level, so the level still has its .bnds -- the Studio's Collision creator adds
        # its shapes there
        chunks.append(('BND0', lc.empty_bound()))
        new_bounds.append((f'bound_bound_grp_{lc.SOLID}_custom_01', len(chunks), lc.flags_of(lc.SOLID)))
        notes.append('No collision generated (Auto collision generator off): the level has an empty collision file '
                     'to add shapes to with the Studio Collision creator')
    if col_faces > COLLISION_WARN:
        notes.append(f'The new collision has {col_faces} faces (the shipped bounds hold up to ~2,500): a simpler '
                     'collision mesh named <name>_col keeps the level light')
    if shell_edits or shell_empty or new_bounds or movers:
        data = rscwrite.write_bundle(chunks, ps2rsc.PS2_ALIGN if ps2 else rscwrite.ALIGN)
    bound_num = len(new_bounds)
    for fname, text in bnds_edits.items():
        with open(os.path.join(folder, fname), 'w', newline='') as f:
            f.write(text)
        written.append(fname)
    # the game holds a level in a fixed amount of memory: a level grown much past the shipped ones stops it
    # ("FATAL: Heap overrun" as it loads); the shipped level bundles are 1 to 3.2 MB, their meshes 125 KB at most
    grown = len(data) - os.path.getsize(tgt_path)
    if fresh and len(data) > FRESH_WARN:
        notes.append(f'The new level is {len(data) / 1e6:.1f} MB (the shipped levels are 1 to 3.2 MB): the game may '
                     f'run out of memory loading it ("Heap overrun"). Make its meshes lighter (Decimate) and their '
                     f'textures smaller')
    elif not fresh and grown > GROWTH_WARN:
        notes.append(f'The level grew by {grown / 1e6:.1f} MB to {len(data) / 1e6:.1f} MB (the shipped levels are '
                     f'1 to 3.2 MB): the game may run out of memory loading it ("Heap overrun"). Make the added '
                     f'meshes lighter (Decimate) and their textures smaller')
    for o, m in zip(new_obs, new_models):
        size = mesh_size(m)
        if size > MESH_WARN:
            notes.append(f'{o.name}: {size // 1024} KB as a level mesh (the largest shipped one is 125 KB): '
                         'consider a Decimate modifier')
    remove_temps(temp_obs)                                     # the pieces and copies made for the export
    out = os.path.join(folder, code + ('.rsc' if ps2 else '.xrsc'))
    with open(out, 'wb') as f:
        f.write(data)
    written.append(os.path.basename(out))
    lvl_text = None
    lvl = find_lvl(tgt_path, code, [lvl_dir])
    if lvl:
        lvl_text = open(lvl, errors='ignore', newline='').read()
    for zname in plats:
        with open(os.path.join(folder, zname + '.plat'), 'w', newline='') as f:
            f.write(mp.plat_text(zname))
        written.append(zname + '.plat')
    if added or mover_nodes:
        zone = f'{code}_custom'
        # a zone's name names a file the game looks for (lvl_<level>_<zone>.xalpha, for EVERY zone): the whole file
        # name kept to 63 letters -- one of 81 overran the game's name and crashed it loading (2026-11-18); the
        # shipped ones are under 50
        def short(n, room, taken):
            base = rscwrite_safe(n).replace('_solid', '').replace('_alpha', '')
            body, k = base[:room], 2
            while body.lower() in taken:
                tail = str(k)
                body = base[:room - len(tail)] + tail
                k += 1
            taken.add(body.lower())
            return body
        limit = 63 - (len(code) + 2) - 1 - len('.xalpha')     # +2: a Showdown map is renamed lvl_<map>2 / 4 after
        nodes, taken = [], set(taken_m)
        for n, a, num in zip(new_names, new_alpha, added):
            if a:
                nodes.append((f'zone_alpha_01_{short(n, limit - len("zone_alpha_01_") - len("_01"), taken)}_01', num))
            else:
                nodes.append((f'zone_{short(n, limit - len("zone_"), taken)}', num))
        nodes += mover_nodes
        if not ps2:
            # the Xbox's alpha test for each alpha zone (as the shipped levels' <level>_zone_alpha_..xalpha)
            for zname, *_num in nodes:
                if zname.startswith('zone_alpha_'):
                    xa = f'{code}_{zname}.xalpha'
                    with open(os.path.join(folder, xa), 'w', newline='') as f:
                        f.write(XALPHA)
                    written.append(xa)
        zext = '.znes' if ps2 else '.xznes'
        with open(os.path.join(folder, zone + zext), 'w', newline='') as f:
            f.write(rscwrite.zone_file(nodes, ps2=ps2))
        written.append(zone + zext)
        if lvl_text is not None:
            lvl_text = rscwrite.add_zone(lvl_text, zone + '.znes')
        else:
            notes.append(f'{code}.lvl not found beside {os.path.basename(tgt_path)}: add "{zone}.znes" to its Zones '
                         'list yourself, or the new meshes are not drawn')
    if bound_num:
        bname = f'{code}_custom.bnds'
        with open(os.path.join(folder, bname), 'w', newline='') as f:
            f.write(bnd_write.bnds_file(new_bounds))
        written.append(bname)
        if lvl_text is not None:
            lvl_text = bnd_write.add_bounds(lvl_text, bname)
        else:
            notes.append(f'{code}.lvl not found: add "{bname}" to its Bounds list yourself, or the collision is '
                         'not loaded')
    new_layout = []
    if layout:
        from . import levellayout
        lw, new_layout, ln = levellayout.export_layout(context, folder, os.path.dirname(tgt_path), code)
        written += lw
        notes += ln
        lists = levellayout.scene_lists(code)
        if lists is not None and lvl_text is not None:
            # the scene came from another level: the .lvl lists exactly its lines and boxes
            lvl_text = rscwrite.set_list(lvl_text, 'Lines', lists[0])
            lvl_text = rscwrite.set_list(lvl_text, 'Boxes', lists[1])
            new_layout = new_layout or ['(scene)']
            notes.append(f'Scene from another level: {len(lists[0])} line and {len(lists[1])} box files, under {code}')
        else:
            for f in new_layout:
                if lvl_text is not None:
                    lvl_text = rscwrite.add_to_list(lvl_text, 'Lines' if f.lower().endswith('.lnes') else 'Boxes', f)
                else:
                    notes.append(f'{code}.lvl not found: add "{f}" to its Lines / Boxes list yourself')
    if lvl_text is not None and (added or bound_num or new_layout):
        with open(os.path.join(folder, code + '.lvl'), 'w', newline='') as f:
            f.write(lvl_text)
        written.append(code + '.lvl')
    if fresh:
        notes.insert(0, f'New level {code}: {len(new_obs)} meshes, {len(new_tex)} textures' +
                     (f', {len(movers)} moving part(s)' if movers else '') +
                     (f', collision {col_faces} faces in {len(new_bounds)} bound(s)' if col_faces else
                      ', no collision'))
    else:
        notes.insert(0, f'{len(edited)} meshes compiled again, {len(new_obs)} added, {len(removed)} removed, '
                        f'{len(replace_tex)} textures repainted, {len(new_tex)} added' +
                     (f', {len(movers)} moving part(s) ({len(plats)} solid)' if movers else '') +
                     (f', new collision {col_faces} faces in {len(new_bounds)} bound(s)' if col_faces else '') +
                     (f', {shell_edits} collision shells rewritten' if shell_edits else '') +
                     (f', {shell_empty} removed' if shell_empty else ''))
    notes[0] += ' - ' + ('PS2 level: put these in the PS2 Mod Builder .dat folder' if ps2 else
                         'Xbox level: put these in the recomp mods folder (not for PS2)')
    return [os.path.join(os.path.basename(folder), w) for w in written], notes


# a level's own files that make up its place (renamed when it is written as another level); the rest of a level's
# files (enemies .enm, duels .duel, films, flags, HUD, scripts .stateb ...) are its missions', kept from the target
GEOMETRY_EXTS = ('.rsc', '.xrsc', '.rnt', '.xrnt', '.znes', '.xznes', '.bnds', '.lnes', '.bxes', '.spwn', '.aisp',
                 '.lgt', '.shadows', '.fog', '.glows', '.sneak', '.fade', '.tex', '.xtex', '.lvl')
TEXT_EXTS = ('.znes', '.xznes', '.bnds', '.lnes', '.bxes', '.spwn', '.aisp', '.lgt', '.shadows', '.fog', '.glows',
             '.sneak', '.fade', '.lvl')


# the shipped level a brand-new one takes its other files from: a single player level (lvls_sng) the unused, bare
# saloon; a Showdown map's halves (lvls_m2 / lvls_m4) Ranch's
FRESH_BASE_SINGLE = 'lvl_saloon'
FRESH_BASE_SHOWDOWN = {'2': 'lvl_ranch2', '4': 'lvl_ranch4'}
# a base level's files a new level does NOT take: its geometry (the bundle, its zones), its collision (bounds) and
# its missions (enemies)
BASE_SKIP_EXTS = ('.znes', '.xznes', '.bnds', '.enm', '.lvl')
# the base map's files shaped to ITS place, left out of a new level too: boxes (AI avoid / rooms, camera, shadow
# boxes), lines (paths, fire lines) and its shadows (shadow boxes' textures) -- they hung over the new level where
# the base map had walls (2026-11-17). Its spawns, AI spawn spots, duels, lights, fog and sounds stay.
BASE_PLACE_EXTS = ('.bxes', '.lnes', '.shadows')


def fresh_base_stem(stem: str, showdown: bool) -> str:
    return FRESH_BASE_SHOWDOWN.get(stem[-1:], 'lvl_ranch2') if showdown else FRESH_BASE_SINGLE


def add_base_files(dest: str, stem: str, base_dir: str, base_stem: str) -> list:
    """A brand-new level's other files from a shipped one (its spawns, AI spots, lights, sneak areas, fog, glows,
    duels, navigation and view bundles): every file of base_stem in base_dir but its geometry, collision, enemies and
    the files shaped to its place (BASE_PLACE_EXTS), renamed to stem (inside the text files too) and put in dest beside the new
    level's own files, which they never replace; the new .lvl takes the base's Lines, Boxes and Props lists.
    -> the names written."""
    import re
    import shutil
    pat = re.compile(re.escape(base_stem) + r'(?=[_.])', re.I)
    have = {f.lower() for f in os.listdir(dest)}
    out = []
    base_lvl = None
    for f in sorted(os.listdir(base_dir)):
        low = f.lower()
        if not (low.startswith(base_stem.lower() + '_') or low.startswith(base_stem.lower() + '.')):
            continue
        if low == base_stem.lower() + '.lvl':
            base_lvl = os.path.join(base_dir, f)
            continue
        if low in (base_stem.lower() + '.rsc', base_stem.lower() + '.xrsc') or low.endswith(BASE_SKIP_EXTS):
            continue
        name = pat.sub(stem, f)
        if name.lower() in have:
            continue
        src = os.path.join(base_dir, f)
        if low.endswith(TEXT_EXTS) or low.endswith(('.duel', '.flags')):
            text = open(src, 'rb').read().decode('latin-1')
            open(os.path.join(dest, name), 'wb').write(pat.sub(stem, text).encode('latin-1'))
        else:
            shutil.copyfile(src, os.path.join(dest, name))
        out.append(name)
    lvl = os.path.join(dest, stem + '.lvl')
    if base_lvl and os.path.isfile(lvl):
        base_text = pat.sub(stem, open(base_lvl, 'rb').read().decode('latin-1'))
        text = open(lvl, 'rb').read().decode('latin-1')
        for section in ('Props', 'Lines', 'Boxes'):     # every level lists lines and boxes (the Xbox needs them)
            m = re.search(r'(?is)^\s*' + section + r'\s*\{(.*?)\}', base_text, re.M)
            names = [n.strip() for n in m.group(1).splitlines() if n.strip()] if m else []
            text = rscwrite.set_list(text, section, names)
        open(lvl, 'wb').write(text.encode('latin-1'))
    return out


def rename_level(exported_dir: str, source_dirs, old: str, new: str, out_dir: str) -> list:
    """The level old (its exported files, and its other place files from source_dirs) written as the level new
    into out_dir: every file named old_... / old.* renamed, and the name inside the text files (the .lvl's lists,
    shadow textures ...) changed too. Returns the written names."""
    import re
    import shutil
    files = {}
    for d in source_dirs:
        if not d or not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            low = f.lower()
            if (low.startswith(old.lower() + '_') or low.startswith(old.lower() + '.')) and low.endswith(GEOMETRY_EXTS):
                files.setdefault(low, os.path.join(d, f))
    for f in os.listdir(exported_dir):
        files[f.lower()] = os.path.join(exported_dir, f)
    pat = re.compile(re.escape(old) + r'(?=[_.])', re.I)
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for low, path in sorted(files.items()):
        name = pat.sub(new, os.path.basename(path))  # every time (lvl_tomb_lvl_tomb_room_lines.lnes)
        target = os.path.join(out_dir, name)
        if low.endswith(TEXT_EXTS):
            text = open(path, 'rb').read().decode('latin-1')
            open(target, 'wb').write(pat.sub(new, text).encode('latin-1'))
        else:
            shutil.copyfile(path, target)
        out.append(name)
    return out


def spawn_sets(text: str) -> list:
    """A .spwn's sets: [[(x, y, z, heading), ...], ...] in file order (NumSpawnPoints1..4)."""
    import re
    out = []
    for part in re.split(r'NumSpawnPoints\d+[ \t]+\d+', text)[1:]:
        out.append([tuple(map(float, m)) for m in
                    re.findall(r'Position\s+(\S+)\s+(\S+)\s+(\S+)\s+Heading\s+(\S+)', part)])
    return out


def fill_spawns(spwn_text: str, aisp_text: str, sizes: list) -> str:
    """A .spwn with sets of at least the given sizes (a Showdown map has 4 sets of 4): each set keeps its own
    points and is filled from the level's other spawn points and its AI spawn points (World ones), picked to be as
    far apart as possible and each set different. The new points face the middle of the level."""
    import math
    import re
    sets = spawn_sets(spwn_text)
    while len(sets) < len(sizes):
        sets.append([])
    cand = [p[:3] for st in sets for p in st]
    for m in re.finditer(r'^\s*World\s+(\S+)\s+(\S+)\s+(\S+)', aisp_text, re.M):
        cand.append(tuple(map(float, m.groups())))
    uniq = []
    for c in cand:
        if all(math.dist(c, u) > 0.5 for u in uniq):
            uniq.append(c)
    if not uniq:
        return spwn_text
    mid = tuple(sum(c[k] for c in uniq) / len(uniq) for k in range(3))
    used = set()
    out = []
    for k, want in enumerate(sizes):
        st = list(sets[k])
        pts = [p[:3] for p in st]
        while len(st) < want:
            pool = [c for n, c in enumerate(uniq) if n not in used and c not in pts] or \
                [c for c in uniq if c not in pts] or uniq
            ref = pts or [mid]
            best = max(pool, key=lambda c: min(math.dist(c, r) for r in ref))
            used.add(uniq.index(best))
            h = math.atan2(mid[0] - best[0], mid[2] - best[2])
            st.append((best[0], best[1], best[2], h))
            pts.append(best)
        out.append(f'NumSpawnPoints{k + 1}\t{len(st)} ')
        for x, y, z, h in st:
            out += [f'Position\t{x:.6f}\t{y:.6f}\t{z:.6f} ', f'Heading\t{h:.6f} ', '']
    return '\r\n'.join(out) + '\r\n'


# High Noon (Showdown's duels) puts the duelists on the .aisp's DuelSpawnpoints (4) and TwoPDuelSpawnpoints (its first
# 2): four points round a middle, back to back, facing out. Story levels have none (High Noon: black screen). Ranch's
# layout from their middle: (x, z, heading in degrees)
DUEL_LAYOUT = [(0.30329, 3.46699, 8.380890), (3.63498, -0.53665, 97.156600),
               (-3.80925, 0.37093, -82.662086), (-0.69436, -3.38107, -174.271255)]


def add_duel_spawns(folder: str, stem: str) -> bool:
    """A level's .aisp given High Noon's duel groups when it has none, round its own duel spot (the PlayerDuel group
    of a story level) or else its first player spawn point (as ps2build.py's add_duel_spawns)."""
    import re
    path = os.path.join(folder, stem + '.aisp')
    if not os.path.isfile(path):
        return False
    text = open(path, encoding='latin-1', newline='').read()
    if re.search(r'(?m)^\tDuelSpawnpoints\s*$', text):
        return False
    m = re.search(r'(?m)^\tPlayerDuel\s*\{\s*World\s+(\S+)\s+(\S+)\s+(\S+)', text)
    mid = tuple(map(float, m.groups())) if m else None
    if mid is None:
        spwn = os.path.join(folder, stem + '.spwn')
        sets = spawn_sets(open(spwn, errors='ignore').read()) if os.path.isfile(spwn) else []
        mid = sets[0][0][:3] if sets and sets[0] else None
    if mid is None:
        return False
    nl = '\r\n' if '\r\n' in text else '\n'
    rows = [f'\t\tWorld\t{mid[0] + dx:.6f}\t{mid[1]:.6f}\t{mid[2] + dz:.6f} \t{h:.6f} ' for dx, dz, h in DUEL_LAYOUT]
    block = nl.join(['\tDuelSpawnpoints', '\t{'] + rows + ['\t}'] +
             (['\tTwoPDuelSpawnpoints', '\t{'] + rows[:2] + ['\t}'] if stem.endswith('2') else [])) + nl
    end = text.rstrip().rfind('}')
    with open(path, 'w', encoding='latin-1', newline='') as fh:
        fh.write(text[:end] + block + text[end:])
    return True


def strip_walkrun(folder: str, stem: str) -> int:
    """A story level's walk/run rooms taken out of a level written for Showdown: a WALKRUNROOM box holsters the
    player's guns and stops jumping (the towns and interiors of the story); no Showdown map has one. A box file left
    with no box is deleted and taken off the .lvl's Boxes list. Returns the boxes taken out."""
    import re
    taken = 0
    lvl_path = os.path.join(folder, stem + '.lvl')
    lvl = open(lvl_path, encoding='latin-1', newline='').read() if os.path.isfile(lvl_path) else None
    for f in sorted(os.listdir(folder)):
        if not f.lower().endswith('.bxes'):
            continue
        path = os.path.join(folder, f)
        text = open(path, encoding='latin-1', newline='').read()
        if 'WALKRUNROOM' not in text.upper():
            continue
        nl = '\r\n' if '\r\n' in text else '\n'
        boxes = re.findall(r'^Box \S+ \{.*?^\}' + re.escape(nl) + r'?(?:' + re.escape(nl) + r')?', text, re.S | re.M)
        keep = [b for b in boxes if 'WALKRUNROOM' not in b.split('{', 1)[0].upper()]
        taken += len(boxes) - len(keep)
        if keep:
            with open(path, 'w', encoding='latin-1', newline='') as fh:
                fh.write(f'NumBoxes {len(keep)}{nl}{nl}' + ''.join(keep))
        else:
            os.remove(path)
            if lvl is not None:
                lvl = re.sub(r'(?im)^[ \t]*' + re.escape(f) + r'[ \t]*\r?\n', '', lvl)
    if lvl is not None:
        with open(lvl_path, 'w', encoding='latin-1', newline='') as fh:
            fh.write(lvl)
    return taken


GROWTH_WARN = 700_000  # bytes a level may grow before the export warns
FRESH_WARN = 3_300_000  # bytes a new level may have before the export warns (the largest shipped: 3.2 MB)
MESH_LIMIT = 200_000  # bytes of one level mesh before it is cut into pieces (the largest shipped: 240 KB)
SPLIT_FACES = 6000  # faces of a mesh cut before it is compiled at all (one level mesh holds a few thousand)
# a whole level in the memory the game holds one in (the largest shipped bundle: 4.2 MB, textures included):
TEXTURE_BUDGET = 1_200_000  # pixels of a level's new textures
MESH_BUDGET = 1_600_000  # bytes of a level's new meshes together
COLLISION_BUDGET = 9_000  # faces of a level's new collision together (about 150 bytes each)
COLLISION_BUDGET_XBOX = 20_000  # an Xbox level of its own (not fitted): more of the small floor faces (steps) kept


class NeedsFit(Exception):
    """The new meshes are more than the level holds and the export was asked to stop and ask first."""

    def __init__(self, total, budget, faces, ps2):
        super().__init__(f'The new meshes are {total // 1024} KB, the level holds about {budget // 1024} KB')
        self.total, self.budget, self.faces, self.ps2 = total, budget, faces, ps2


SHARED = None  # set to {} by an export to both games: what both exports make the same (the collision) made once


def _new_collision(context, groups, pmt, simplify, do_fit, temp_obs, budget=COLLISION_BUDGET):
    """The new collision's bounds: [(flags key, [BND0 bytes])], and the export notes about it. groups: {flags key:
    [objects]}. simplify: from simple_collision copies; do_fit: Decimate copies when more than a level holds."""
    from . import levelcollision as lc
    notes = []

    def faces_of(objs):
        return len(lc.shell_faces(context, objs, {})[1]) if objs else 0
    raw = sum(faces_of(v) for v in groups.values()) if simplify else 0
    if simplify:
        # cleaned-up copies: seams welded, small loose parts out, flat walls and floors merged (see simple_collision)
        deps = context.evaluated_depsgraph_get()
        for key in groups:
            lites = [c for c in (simple_collision(context, o, deps=deps) for o in groups[key]) if c is not None]
            temp_obs.extend(lites)
            groups[key] = lites
    if simplify:
        # the shipped levels' way: the ground and floors one continuous mesh (ramps over steps and curbs, nothing to
        # catch on walking up), walls as they stand
        for key in list(groups):
            groups[key] = walkable_collision(context, groups[key], temp_obs)
    first = total = sum(faces_of(v) for v in groups.values())
    if simplify:
        notes.append(f'Collision simplified: {raw} faces made {total} (seams welded, parts under {SMALL_PART} m left '
                     f'out, ramps laid over steps and curbs, the risers under them left out)')
    if simplify and do_fit and total > budget:
        # the continuous floors made fewer faces as a whole (a smooth surface: collapsing it moves little), not cut
        # into by the trim below -- that left holes in the ramps or, with floors first, no walls (2026-11-18)
        fl = [o for v in groups.values() for o in v if o.get('_rdr_floor')]
        nfl = sum(len(o.data.polygons) for o in fl)
        cap = int(budget * FLOOR_SHARE)
        if nfl > cap:
            import bmesh
            for o in fl:
                ratio = cap / nfl
                m = o.modifiers.new('rdr_fit', 'DECIMATE')
                m.ratio = ratio
                m.use_collapse_triangulate = True
                linked = o.name not in context.scene.collection.objects
                if linked:
                    context.scene.collection.objects.link(o)      # a modifier is only worked out on a linked one
                deps = context.evaluated_depsgraph_get()
                ev = o.evaluated_get(deps)
                me = bpy.data.meshes.new_from_object(ev)
                o.modifiers.remove(m)
                if linked:
                    context.scene.collection.objects.unlink(o)
                bm = bmesh.new()                                  # a collapse can fold a face over: turned up again
                bm.from_mesh(me)
                bm.normal_update()
                bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.normal.z < 0])
                bm.to_mesh(me)
                bm.free()
                old = o.data
                o.data = me
                if old.users == 0:
                    bpy.data.meshes.remove(old)
            notes.append(f'The ramps over steps were {nfl} faces: decimated as a whole to about {cap} '
                         f'({int(FLOOR_SHARE * 100)}% of the collision), the walls get the rest')
            total = sum(faces_of(v) for v in groups.values())
    if do_fit and total > budget:
        # the smallest faces left out until it fits (trims, ornaments, the facets of round things): the walls and
        # floors stay whole and exact. Decimate instead pulled them apart -- on a 41,000 face mansion cut to 9,000 it
        # kept 69% of the floor and 42% of the walls, this 99.8% and 95% (2026-11-17)
        biggest_faces(groups, budget, temp_obs)
        total = sum(faces_of(v) for v in groups.values())
        notes.append(f'The new collision was {first} faces (the level holds about {budget} of it'
                     f'{"" if budget == COLLISION_BUDGET else ", an Xbox level of its own"}; the shipped ones 17,000 at '
                     f'most): its smallest faces (trims, ornaments; floors and steps kept first) left out, '
                     f'{total} faces kept. A simple collision mesh named <name>_col fits better')
    built = []
    for key, obs_ in sorted(groups.items()):
        try:
            # walls from their front only, as the shipped collision (back-to-back faces flung the player, 2026-11-17)
            built.append((key, lc.build_bounds(context, obs_, pmt)))
        except ValueError as e:
            notes.append(str(e) + ' (left out)')
    return built, notes


WALKABLE_WEIGHT = 4.0  # a face stood on counts as this much bigger when the smallest are left out (a stair step)
FLOOR_SHARE = 0.25     # of the collision budget at most for the ramps over steps (decimated to it past that)


def biggest_faces(groups, budget, temp_obs, walls_cost=1.0):
    """groups {key: [objects]} replaced by copies keeping only their `budget` biggest faces (by area in the world),
    all groups together. -> the area of the smallest face kept (square metres)."""
    import bmesh
    rows = []
    deps = bpy.context.evaluated_depsgraph_get()
    objs = [(key, k, baked_copy(o, o.name + '_big', deps)) for key in groups for k, o in enumerate(groups[key])]
    temp_obs.extend(o for _key, _k, o in objs)
    for n, (key, k, o) in enumerate(objs):
        m3 = o.matrix_world.to_3x3()
        scale = abs(m3.determinant()) ** (2.0 / 3.0)
        ramp = bool(groups[key][k].get('_rdr_floor'))          # the ramps over steps: kept before anything
        for p in o.data.polygons:
            nz = (m3 @ p.normal).normalized().z
            up = nz > 0.7                                      # stood on (floors, steps): kept before walls' trims
            cost = walls_cost if abs(nz) < 0.3 else 1.0        # a wall is written both sides: two faces
            weight = 1e6 if ramp else (WALKABLE_WEIGHT if up else 1.0)
            rows.append((p.area * scale * weight / cost, n, p.index, cost))
    rows.sort(reverse=True)
    keep, spent, last = {}, 0.0, 0
    for k, (_a, n, i, cost) in enumerate(rows):
        if spent + cost > budget:
            break
        spent += cost
        keep.setdefault(n, set()).add(i)
        last = k
    out = {key: [] for key in groups}
    for n, (key, _k, o) in enumerate(objs):
        if n not in keep:
            continue
        cp = o
        bm = bmesh.new()
        bm.from_mesh(cp.data)
        bm.faces.ensure_lookup_table()
        gone = [f for f in bm.faces if f.index not in keep[n]]
        if gone:
            bmesh.ops.delete(bm, geom=gone, context='FACES_ONLY')
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.to_mesh(cp.data)
        bm.free()
        out[key].append(cp)
    groups.clear()
    groups.update({k: v for k, v in out.items() if v})
    return rows[last][0] if rows else 0.0


FLOOR_CELL = 0.5    # metres: the grid the walkable surfaces are read on
STEP = 0.45         # metres: a rise the player walks up (a step, a curb): made a ramp, its riser no wall
FLOOR_LAYERS = 8    # floors one over another (storeys, a balcony over a porch) read at each point
RAMP_MIN = 0.03     # metres: a rise under this is the floor's own slope, no ramp laid
BIG_FLOOR = 6.0     # square metres: a flat floor face this big is kept as it is (a street, a yard, a room's floor)
FLOOR_MAX_CELLS = 250_000  # grid points read at most (the cell grows past it)


def walkable_collision(context, objs, temp_obs):
    """Collision objects with ramps laid over their steps: the floors (faces turned up) are read on a FLOOR_CELL grid,
    every storey (rays down through all of them); where neighbouring points rise by more than RAMP_MIN and at most
    STEP (a stair, a curb, a boardwalk's lip) a ramp is laid over it, so nothing catches walking up. The floors and
    walls stay as they are underneath -- 0.28.3 replaced the floors by the grid and every spot it missed was a hole to
    fall through (2026-11-18) -- but walls lower than STEP (the risers the ramps cover). -> [the objects without their
    low walls, ramp object] (temporary, world space), or objs unchanged when they hold no floor."""
    import bmesh
    import math
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    fv, ff, walls, big = [], [], [], []
    for o in objs:
        mw = o.matrix_world
        me = o.data
        base = len(fv)
        fv += [mw @ v.co for v in me.vertices]
        m3 = mw.to_3x3()
        sc = abs(m3.determinant()) ** (2.0 / 3.0)
        for p in me.polygons:
            n = (m3 @ p.normal).normalized()
            if n.z > 0.6:
                ids = [base + i for i in p.vertices]
                ff.append(ids)
                if n.z > 0.995 and p.area * sc >= BIG_FLOOR:
                    big.append(ids)                     # a big flat floor: kept as it is, nothing to ramp over
            else:
                walls.append((o, p.index))
    if not ff:
        return objs
    floors = BVHTree.FromPolygons(fv, ff)
    top = max(v.z for v in fv) + 2.0
    down = Vector((0.0, 0.0, -1.0))
    x0, y0 = min(v.x for v in fv), min(v.y for v in fv)
    # the grid read only round the small and sloped floors (stairs, boardwalks, curbs, rooms): reading the whole
    # level every half metre took minutes and gigabytes
    bigset = {tuple(f) for f in big}
    small = [f for f in ff if tuple(f) not in bigset]
    cell = FLOOR_CELL
    while True:
        cells = set()
        for f in small:
            px = [fv[i].x for i in f]
            py = [fv[i].y for i in f]
            for i in range(int((min(px) - x0) / cell) - 1, int((max(px) - x0) / cell) + 3):
                for j in range(int((min(py) - y0) / cell) - 1, int((max(py) - y0) / cell) + 3):
                    cells.add((i, j))
        if len(cells) <= FLOOR_MAX_CELLS:
            break
        cell *= 1.5
    layers = {}
    for (i, j) in cells:
        x = x0 + i * cell
        y = y0 + j * cell
        if True:
            z, got = top, []
            for _k in range(FLOOR_LAYERS):
                h = floors.ray_cast(Vector((x, y, z)), down)
                if h[0] is None:
                    break
                if h[1].z > 0:
                    got.append(h[0].z)
                z = h[0].z - 0.05
            if got:
                layers[(i, j)] = got
    bm = bmesh.new()
    vid = {}

    def vert(i, j, h):
        key = (i, j, round(h, 3))
        if key not in vid:
            vid[key] = bm.verts.new((x0 + i * cell, y0 + j * cell, h))
        return vid[key]

    def near(cell, h):
        best = None
        for g in layers.get(cell, ()):
            if abs(g - h) <= STEP and (best is None or abs(g - h) < abs(best - h)):
                best = g
        return best
    for (i, j), hs in layers.items():
        for h in hs:
            b = near((i + 1, j), h)
            c = near((i + 1, j + 1), h)
            d = near((i, j + 1), h)
            if b is None or c is None or d is None:
                continue
            rise = max(h, b, c, d) - min(h, b, c, d)
            if rise > STEP * 1.5 or rise < RAMP_MIN:
                continue                                # too steep to walk, or flat: the floor itself is there
            va, vb, vc, vd = vert(i, j, h), vert(i + 1, j, b), vert(i + 1, j + 1, c), vert(i, j + 1, d)
            try:
                bm.faces.new((va, vb, vc))
                bm.faces.new((va, vc, vd))
            except ValueError:
                pass
    if not bm.faces:
        bm.free()
        return objs
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(1.0), use_dissolve_boundaries=False, verts=bm.verts,
                             edges=bm.edges, delimit=set())
    big = [f for f in bm.faces if len(f.verts) > 4]
    if big:
        bmesh.ops.triangulate(bm, faces=big, quad_method='BEAUTY', ngon_method='BEAUTY')
    me = bpy.data.meshes.new('rdr_ramps')
    bm.to_mesh(me)
    bm.free()
    floor = bpy.data.objects.new(objs[0].name + '_ramps', me)
    floor['_rdr_floor'] = True
    for f in ('surface',):
        try:
            setattr(floor.rdr_collision, f, getattr(objs[0].rdr_collision, f))
        except (AttributeError, TypeError):
            pass
    temp_obs.append(floor)
    # the floors and walls as they stand, but the walls lower than a step (the ramps cover them)
    wb = bmesh.new()
    for o in objs:
        mw = o.matrix_world
        keep = {i for oo, i in walls if oo is o}
        tmp = bmesh.new()
        tmp.from_mesh(o.data)
        tmp.transform(mw)
        tmp.faces.ensure_lookup_table()
        gone = [f for f in tmp.faces if f.index in keep and
                (max(v.co.z for v in f.verts) - min(v.co.z for v in f.verts)) < STEP]
        bmesh.ops.delete(tmp, geom=gone, context='FACES')
        me2 = bpy.data.meshes.new('rdr_walls_part')
        tmp.to_mesh(me2)
        tmp.free()
        wb.from_mesh(me2)
        bpy.data.meshes.remove(me2)
    me3 = bpy.data.meshes.new('rdr_walls')
    wb.to_mesh(me3)
    wb.free()
    wallo = bpy.data.objects.new(objs[0].name + '_rest', me3)
    temp_obs.append(wallo)
    return [floor, wallo] if len(me3.polygons) else [floor]


def baked_copy(ob, name, deps=None):
    """A temporary copy of an object, not in any scene (nothing of the scene is evaluated again for it -- linking
    each copy made Blender re-evaluate the whole scene: minutes on a big .blend): its mesh as shown (modifiers
    applied), no modifiers, no parent, in its world place."""
    cp = ob.copy()
    if deps is not None and ob.modifiers:
        cp.data = bpy.data.meshes.new_from_object(ob.evaluated_get(deps))
    else:
        cp.data = ob.data.copy()
    cp.modifiers.clear()
    cp['_rdr_src'] = ob.get('_rdr_src', ob.name)              # the scene object it stands for
    mw = ob.matrix_world.copy()
    cp.parent = None
    cp.matrix_world = mw
    cp.name = name
    for k in list(cp.keys()):
        if k.startswith('rdr_'):
            del cp[k]
    return cp


WARP_LIMIT = 0.10  # share of a mesh's surface more than WARP_DIST from it after Decimate: simplified less
WARP_DIST = 0.25   # metres
DOWN_GAP = 0.3     # metres: a face facing down with nothing under it, or only this near (a ground on a ground)


def _face_points(mw, me, p):
    """Where a face is judged from (world): its centre and part way to each of its corners (4 at most) -- judged
    from its centre only, a big ground triangle took whatever stood over its middle (a mansion yard's grass, a
    triangle missing, 2026-11-18)."""
    c = mw @ p.center
    vs = list(p.vertices)
    if len(vs) > 4:
        vs = [vs[k * len(vs) // 4] for k in range(4)]
    return [c] + [c.lerp(mw @ me.vertices[i].co, 0.6) for i in vs]


def faced_up_sets(context, obs):
    """{object name: [face indices]} of faces facing down (world) with nothing under them (or only another surface
    closer than DOWN_GAP): grounds modelled the wrong way round. A ceiling, the underside of a roof or a table has
    a floor under it and stays."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from . import material_uses_alpha
    deps = context.evaluated_depsgraph_get()
    V, F, solid = [], [], []
    meshes = []
    for o in obs:
        ev = o.evaluated_get(deps)
        me = ev.to_mesh()
        mw = o.matrix_world
        base = len(V)
        V += [mw @ v.co for v in me.vertices]
        F += [[base + i for i in p.vertices] for p in me.polygons]
        mats = [not material_uses_alpha(s.material) if s.material else True for s in o.material_slots] or [True]
        solid += [mats[min(p.material_index, len(mats) - 1)] for p in me.polygons]
        m3 = mw.to_3x3()
        meshes.append((o, [(p.index, _face_points(mw, me, p), (m3 @ p.normal).normalized()) for p in me.polygons
                           if (m3 @ p.normal).normalized().z <= -0.7]))
        ev.to_mesh_clear()
    if not F:
        return {}
    tree = BVHTree.FromPolygons(V, F)
    down = Vector((0.0, 0.0, -1.0))

    def ground(c):
        hit = tree.ray_cast(c + down * 0.01, down)
        # nothing under it (or only a ground just under), or open sky over it: a ground seen from above (a
        # ceiling or the underside of a roof has its floor / roof over it)
        sky = tree.ray_cast(c - down * 0.01, -down)[0] is None
        if hit[0] is None or hit[3] < DOWN_GAP or sky:
            # not one right under a solid surface (a bottom under its own floor: hidden, and turned up it would
            # flicker against that floor); under a see-through one (a path decal) it must show
            cover = tree.ray_cast(c - down * 0.002, -down, 0.05)
            return cover[0] is None or not solid[cover[2]]
        return False
    out = {}
    for o, faces in meshes:
        flip = []
        for i, pts, n in faces:
            if sum(1 for c in pts if ground(c)) * 2 > len(pts):      # most of it
                flip.append(i)
        if flip:
            out[o.name] = flip
    return out


def walls_both_sides(context, ob):
    """A temporary copy of a mesh with each wall (a face standing up) also facing the other way: (copy, walls) or
    (None, 0) when it has none."""
    import bmesh
    mw3 = ob.matrix_world.to_3x3()
    walls = [p.index for p in ob.data.polygons if abs((mw3 @ p.normal).normalized().z) < 0.3] if not ob.modifiers \
        else None
    if walls is not None and not walls:
        return None, 0
    deps = context.evaluated_depsgraph_get()
    cp = baked_copy(ob, ob.name, deps)
    bm = bmesh.new()
    bm.from_mesh(cp.data)
    m3 = cp.matrix_world.to_3x3()
    pick = [f for f in bm.faces if abs((m3 @ f.normal).normalized().z) < 0.3]
    if not pick:
        bm.free()
        _remove_temp(cp)
        return None, 0
    dup = bmesh.ops.duplicate(bm, geom=pick)
    new_faces = [g for g in dup['geom'] if isinstance(g, bmesh.types.BMFace)]
    bmesh.ops.reverse_faces(bm, faces=new_faces)
    bm.to_mesh(cp.data)
    bm.free()
    return cp, len(new_faces)


def flipped_copy(context, ob, faces):
    """A temporary copy of a mesh with these faces turned round."""
    import bmesh
    deps = context.evaluated_depsgraph_get()
    cp = baked_copy(ob, ob.name, deps)
    bm = bmesh.new()
    bm.from_mesh(cp.data)
    bm.faces.ensure_lookup_table()
    pick = set(faces)
    bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.index in pick])
    bm.to_mesh(cp.data)
    bm.free()
    return cp


def shape_errors(context, originals, lites):
    """For each simplified copy: the share of its original's surface (face centres, up to 3000) more than WARP_DIST
    from it."""
    import random
    from mathutils.bvhtree import BVHTree
    out = []
    for o, d in zip(originals, lites):
        if len(d.data.polygons) == 0 or len(o.data.polygons) == 0:
            out.append(0.0)
            continue
        V = [d.matrix_world @ v.co for v in d.data.vertices]
        tree = BVHTree.FromPolygons(V, [list(p.vertices) for p in d.data.polygons])
        polys = list(o.data.polygons)
        if len(polys) > 3000:
            polys = random.Random(1).sample(polys, 3000)
        mw = o.matrix_world
        far = 0
        for p in polys:
            c = mw @ p.center
            hit = tree.find_nearest(c)
            if hit[0] is None or hit[3] > WARP_DIST:
                far += 1
        out.append(far / len(polys))
    return out


def decimated_copies(context, obs, ratio):
    """Temporary copies of meshes with fewer faces (Blender's Decimate, collapse, kept to `ratio` of them -- one
    for all, or a list, one each), their materials, UVs and colours kept as Decimate keeps them: all evaluated at
    once in a scene of their own."""
    deps = context.evaluated_depsgraph_get()
    scn = bpy.data.scenes.new('rdr_fit_tmp')
    copies = []
    ratios = list(ratio) if isinstance(ratio, (list, tuple)) else [ratio] * len(obs)
    try:
        for ob, r in zip(obs, ratios):
            cp = baked_copy(ob, ob.name + '_fit', deps)
            md = cp.modifiers.new('rdr_fit', 'DECIMATE')
            md.ratio = max(0.02, min(1.0, r))
            scn.collection.objects.link(cp)
            copies.append(cp)
        with context.temp_override(scene=scn, view_layer=scn.view_layers[0]):
            tdeps = bpy.context.evaluated_depsgraph_get()   # made for that small scene only
        olds = []
        for cp in copies:
            if len(cp.data.polygons) > 3:
                me = bpy.data.meshes.new_from_object(cp.evaluated_get(tdeps))
                olds.append(cp.data)
                cp.data = me
            cp.modifiers.clear()
        gone = [m for m in olds if m.users == 0]
        if gone:
            bpy.data.batch_remove(gone)                     # at once: each removal searches the whole .blend
    finally:
        for cp in copies:
            scn.collection.objects.unlink(cp)
        bpy.data.scenes.remove(scn)
    return copies


def decimated_copy(context, ob, ratio):
    """A temporary copy of a mesh with fewer faces (Blender's Decimate, collapse, kept to `ratio` of them), its
    materials, UVs and colours kept as Decimate keeps them, linked to the scene for the export."""
    cp = ob.copy()
    cp.data = ob.data.copy()
    cp.name = ob.name + '_fit'
    for k in list(cp.keys()):
        if k.startswith('rdr_'):
            del cp[k]
    context.scene.collection.objects.link(cp)
    md = cp.modifiers.new('rdr_fit', 'DECIMATE')
    md.ratio = max(0.02, min(1.0, ratio))
    deps = context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(cp.evaluated_get(deps))
    cp.modifiers.remove(md)
    old = cp.data
    cp.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    return cp


SMALL_PART = 0.5  # metres: loose parts of a mesh smaller than this get no collision (simple_collision)
FLAT_ANGLE = 1.0  # degrees: faces this near flat are merged into one (simple_collision; at 5 the merged outlines
                  # wrapped round holes and 4% of a town's floor had no collision, 2026-11-18)


LEAF_MIN_HEIGHT = 0.5  # metres: (lower: a see-through ground, kept as it is)
LEAF_MAX_HEIGHT = 3.0  # metres: a see-through piece (all of it) no taller than this, and
LEAF_CELL = 1.5        # metres: blocks no wider than this, each round the leaves in it (they follow a hedge's shape)
LEAF_MAX_AREA = 80.0   # square metres of ground a block covers at most (more: not one bush, faces kept)
LEAF_MIN_SIDE = 0.4    # no thinner than this either way, collides as a block (a bush, a hedge); thinner (a fence, a
                       # railing) or taller (a tree, a gazebo's lattice) keeps its faces


def _near_groups(point_sets, gap):
    """Groups (index lists) of point sets whose boxes come within `gap` of each other (joined through others too)."""
    boxes = [([min(c[a] for c in cs) - gap for a in range(3)], [max(c[a] for c in cs) + gap for a in range(3)])
             for cs in point_sets]
    parent = list(range(len(boxes)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    cell = {}
    for i, (lo, hi) in enumerate(boxes):                # a 2 m grid, so not every pair is compared
        for gx in range(int(lo[0] // 2), int(hi[0] // 2) + 1):
            for gy in range(int(lo[1] // 2), int(hi[1] // 2) + 1):
                cell.setdefault((gx, gy), []).append(i)
    for ids in cell.values():
        for x in range(len(ids)):
            a = ids[x]
            for b in ids[x + 1:]:
                la, ha = boxes[a]
                lb, hb = boxes[b]
                if all(la[k] <= hb[k] and lb[k] <= ha[k] for k in range(3)):
                    ra, rb = root(a), root(b)
                    if ra != rb:
                        parent[ra] = rb
    out = {}
    for i in range(len(boxes)):
        out.setdefault(root(i), []).append(i)
    return list(out.values())


def _leaf_box(cs):
    """The 8 corners (world) of the smallest box standing upright round points (turned to fit, 2 degree steps), or
    None when it is not bush-like (see LEAF_*). Bottom 4 counter-clockwise seen from above, then the top 4."""
    import math
    z0, z1 = min(c.z for c in cs), max(c.z for c in cs)
    if not LEAF_MIN_HEIGHT <= z1 - z0 <= LEAF_MAX_HEIGHT:
        return None                                     # a see-through ground (a trail, a grass edge) or a tree
    best = None
    for k in range(45):
        t = math.radians(k * 2.0)
        ca, sa = math.cos(t), math.sin(t)
        us = [c.x * ca + c.y * sa for c in cs]
        ws = [-c.x * sa + c.y * ca for c in cs]
        a = (max(us) - min(us)) * (max(ws) - min(ws))
        if best is None or a < best[0]:
            best = (a, ca, sa, min(us), max(us), min(ws), max(ws))
    _a, ca, sa, u0, u1, w0, w1 = best
    if u1 - u0 < LEAF_MIN_SIDE or w1 - w0 < LEAF_MIN_SIDE or (u1 - u0) * (w1 - w0) > LEAF_MAX_AREA:
        return None
    from mathutils import Vector
    # blocks a LEAF_CELL square at most, each round the leaves in it: one box round an L-shaped or curved hedge
    # filled its inside corner (a path through it blocked)
    cells = {}
    for c in cs:
        u, w = c.x * ca + c.y * sa, -c.x * sa + c.y * ca
        cells.setdefault((int((u - u0) // LEAF_CELL), int((w - w0) // LEAF_CELL)), []).append((u, w, c.z))
    out = []
    for pts in cells.values():
        a0, a1 = min(p[0] for p in pts), max(p[0] for p in pts)
        b0, b1 = min(p[1] for p in pts), max(p[1] for p in pts)
        h0, h1 = min(p[2] for p in pts), max(p[2] for p in pts)
        if a1 - a0 < 0.05 or b1 - b0 < 0.05 or h1 - h0 < 0.05:
            continue
        xy = [(u * ca - w * sa, u * sa + w * ca) for u, w in ((a0, b0), (a1, b0), (a1, b1), (a0, b1))]
        out.append([Vector((x, y, h0)) for x, y in xy] + [Vector((x, y, h1)) for x, y in xy])
    return out or None


def _cover_lost(bm, before, gap=0.05):
    """Faces of `before` [(centre, normal, corners)] the merged mesh no longer covers put back as they were: a big
    merged face wrapping round on itself came out of the triangulation with parts missing -- 30 by 80 metres of
    ground fell through in one export and not the next (2026-11-18)."""
    from mathutils.bvhtree import BVHTree
    if not bm.faces or not before:
        return 0
    bm.faces.ensure_lookup_table()
    tree = BVHTree.FromBMesh(bm)
    lost = []
    for c, n, cs in before:
        if n.length < 0.5:
            continue
        hit = tree.ray_cast(c + n * gap, -n, gap * 2)
        if hit[0] is None:
            hit = tree.find_nearest(c, gap)
        if hit[0] is None:
            lost.append(cs)
    for cs in lost:
        try:
            bm.faces.new([bm.verts.new(v) for v in cs])
        except ValueError:
            pass
    return len(lost)


def simple_collision(context, ob, weld=0.02, small=SMALL_PART, angle=FLAT_ANGLE, deps=None):
    """A temporary world-space copy of a mesh as light collision: its points within `weld` metres joined (models
    from elsewhere come cut at every texture seam: Decimate tore such meshes apart, and the level was left with
    holes to fall through), loose parts smaller than `small` metres left out (trims, ornaments, leaves: nothing to
    stand on), and faces within `angle` degrees of flat merged (a wall of a hundred triangles: one face), cut into
    triangles where they are not 4-cornered and convex. None when nothing is left."""
    import bmesh
    import math
    deps = deps or context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(deps))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.normal_update()
    # see-through faces collide with nothing (leaves, flowers, bunting, decals, curtains, water): solid ones did,
    # an invisible floor or wall a metre over the street (2026-11-18)
    see = {i for i, m in enumerate(me.materials) if m is not None and mostly_see_through(m)}
    from . import material_uses_alpha
    leafy = {i for i, m in enumerate(me.materials) if m is not None and material_uses_alpha(m)} - see
    if see:
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in see], context='FACES')
    bm.transform(ob.matrix_world)
    if ob.matrix_world.determinant() < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    # loose parts by connected faces
    bm.faces.ensure_lookup_table()
    seen, gone, boxes, leafparts = set(), [], [], []
    for f in bm.faces:
        if f.index in seen:
            continue
        part, todo = [], [f]
        seen.add(f.index)
        while todo:
            g = todo.pop()
            part.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        todo.append(h)
        cs = [v.co for g in part for v in g.verts]
        diag = math.dist([min(c[a] for c in cs) for a in range(3)], [max(c[a] for c in cs) for a in range(3)])
        if diag < small:
            gone += part
        elif leafy and all(g.material_index in leafy for g in part) and                 max(c.z for c in cs) - min(c.z for c in cs) >= 0.2:   # not a flat one (a trail, a decal)
            leafparts.append((part, cs))
    # see-through pieces near each other (a hedge is a crowd of leaf cards) as one; bush-like ones a block
    for group in _near_groups([cs for _p, cs in leafparts], 0.2):
        cs = [c for k in group for c in leafparts[k][1]]
        box = _leaf_box(cs)
        if box is not None:
            boxes.extend(box)
            for k in group:
                gone += leafparts[k][0]
    if gone:
        bmesh.ops.delete(bm, geom=gone, context='FACES_ONLY')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    for corners in boxes:                               # a bush: one block, as the shipped levels' bushes
        vs = [bm.verts.new(c) for c in corners]
        for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            try:
                bm.faces.new([vs[i] for i in f])
            except ValueError:
                pass
    before = [(f.calc_center_median(), f.normal.copy(), [v.co.copy() for v in f.verts]) for f in bm.faces]
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(angle), use_dissolve_boundaries=False,
                             verts=bm.verts, edges=bm.edges, delimit=set())
    big = [f for f in bm.faces if len(f.verts) > 4]
    if big:
        bmesh.ops.triangulate(bm, faces=big, quad_method='BEAUTY', ngon_method='BEAUTY')
    _cover_lost(bm, before)
    if not bm.faces:
        bm.free()
        bpy.data.meshes.remove(me)
        return None
    bm.to_mesh(me)
    bm.free()
    cp = bpy.data.objects.new(ob.name + '_colfit', me)
    if hasattr(ob, 'rdr_collision') and hasattr(cp, 'rdr_collision'):
        from . import levelcollision as _lc
        for f in ('surface',) + tuple(_lc.FLAGS):
            try:
                setattr(cp.rdr_collision, f, getattr(ob.rdr_collision, f))
            except (AttributeError, TypeError):
                pass
    return cp                                               # not linked: nothing of the scene evaluated again


MESH_MATERIALS = 24  # materials in one level mesh at most (the shipped meshes: 25 at most)
XALPHA = 'type: a\nXBOXAlpha {\n  AlphaRef 160 \n  AlphaBlend 1 \n  OneBitAlphaRef 205 \n}\n'  # as the shipped ones


_SEE_SHARE = {}


def mostly_see_through(bmat, share=0.5):
    """Whether a material draws see-through (its image's alpha used) with at least `share` of its picture clear --
    a leaf, a flower, a bunting, a decal: no collision. A wall picture with a few window holes (also see-through)
    keeps its collision (left out too, the walls of the town's buildings went, 2026-11-18)."""
    from . import material_uses_alpha, material_image
    if bmat is None or not material_uses_alpha(bmat):
        return False
    img = material_image(bmat)
    if img is None or not img.size[0] or not img.size[1]:
        return False
    key = img.name
    if key not in _SEE_SHARE:
        import numpy as np
        px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
        img.pixels.foreach_get(px)
        _SEE_SHARE[key] = float((px[3::4] < 0.5).mean())
    return _SEE_SHARE[key] >= share


OPEN_RAYS = ((0.0, 15.0), (0.0, 40.0), (0.0, 70.0), (-35.0, 30.0), (35.0, 30.0))  # (turn, up) degrees


ROOM_GAP = 0.6  # metres: a side of a face with nothing nearer is a room (or the open), where it is seen from


PATCH_ANGLE = 0.996  # cosine (5 degrees): neighbouring faces this flat to each other are one patch, judged together


def _flat_patches(me, normals, centres):
    """Patches of a mesh: faces joined edge to edge lying in one plane (within 5 degrees and 2 cm) -- a wall's
    triangles, a floor's quads. -> [patch number per face]."""
    parent = list(range(len(me.polygons)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    by_edge = {}
    for p in me.polygons:
        for ek in p.edge_keys:
            by_edge.setdefault(ek, []).append(p.index)
    for fs in by_edge.values():
        for i in range(len(fs) - 1):
            a, b = fs[i], fs[i + 1]
            na, nb = normals[a], normals[b]
            if na.dot(nb) > PATCH_ANGLE and abs(na.dot(centres[b] - centres[a])) < 0.02:
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[ra] = rb
    return [root(i) for i in range(len(parent))]


def seen_sets(context, obs):
    """{object name: (faces to turn round, faces to draw from both sides)}: the game draws a face from its front only,
    and models from elsewhere have faces turned any way (a mansion's walls facing into its rooms, a single panel that
    is the outside wall and the room's wall at once). A side of a face is seen when it opens to the sky (rays toward
    it) or to a room (nothing within ROOM_GAP); a side looking down into nothing (under the level) is not. Seen
    from both sides: drawn from both; from its back only: turned round.
    Judged a flat patch at a time (a side seen anywhere on a wall is seen for the whole wall): judged a triangle at a
    time, the two halves of a wall's quad came out differently -- a door frame or a chair within reach of one -- and
    the mansion's walls had triangles missing (2026-11-18). See-through faces (leaves, railings) block no ray and are
    drawn from both sides: a bush's inner leaves were seen from one side only."""
    import math
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    deps = context.evaluated_depsgraph_get()
    V, F, meshes = [], [], []
    for o in obs:
        ev = o.evaluated_get(deps)
        me = ev.to_mesh()
        mw = o.matrix_world
        m3 = mw.to_3x3()
        cents = [mw @ p.center for p in me.polygons]
        norms = [(m3 @ p.normal).normalized() for p in me.polygons]
        pts = [_face_points(mw, me, p) for p in me.polygons]
        if not o.get('_rdr_alpha'):
            base = len(V)
            V += [mw @ v.co for v in me.vertices]
            F += [[base + i for i in p.vertices] for p in me.polygons]
        patches = _flat_patches(me, norms, cents) if not o.get('_rdr_alpha') else None
        meshes.append((list(zip(range(len(cents)), pts, norms)), patches))
        ev.to_mesh_clear()
    if not F:
        return {}
    tree = BVHTree.FromPolygons(V, F)
    up = Vector((0.0, 0.0, 1.0))

    def fan(n):
        # straight out and 8 ways tilted 45 degrees round it: one chair or table in front of a wall hid it
        a = n.orthogonal().normalized()
        b = n.cross(a)
        out = [n]
        for k in range(8):
            t = k * math.pi / 4.0
            out.append((n + (a * math.cos(t) + b * math.sin(t))).normalized())
        return out

    def seen(c, n):
        start = c + n * 0.02
        if n.z < -0.5:                                   # looking down: a room under it, or nothing (not seen)
            for d in fan(n):
                hit = tree.ray_cast(start, d)
                if hit[0] is not None and hit[3] > ROOM_GAP:
                    return True
            return False
        for d in fan(n):
            hit = tree.ray_cast(start, d)
            if hit[0] is None or hit[3] > ROOM_GAP:
                return True
        h = Vector((n.x, n.y, 0.0))
        if h.length < 1e-6:
            return False
        h.normalize()
        side = h.cross(up)
        for turn, rise in OPEN_RAYS:
            t, r = math.radians(turn), math.radians(rise)
            d = (h * math.cos(t) + side * math.sin(t)) * math.cos(r) + up * math.sin(r)
            if tree.ray_cast(start, d)[0] is None:
                return True
        return False
    out = {}
    for o, (faces, patches) in zip(obs, meshes):
        if patches is None:                             # see-through: both sides, always
            if faces:
                out[o.name] = ([], [i for i, _c, _n in faces])
            continue
        fr, bk = {}, {}
        for i, ps, n in faces:
            k = patches[i]
            if not fr.get(k):
                fr[k] = any(seen(c, n) for c in ps)
            if not bk.get(k):
                bk[k] = any(seen(c, -n) for c in ps)
        flip, both = [], []
        for i, _c, _n in faces:
            k = patches[i]
            if fr[k] and bk[k]:
                both.append(i)
            elif bk[k]:
                flip.append(i)
        if flip or both:
            out[o.name] = (flip, both)
    return out


def apply_seen(context, obs, sets, temp_obs, flips=True, doubles=True):
    """The objects with seen_sets' changes made on copies (flips: faces turned round; doubles: faces drawn from both
    sides). -> the objects (copies where something changed)."""
    import bmesh
    deps = context.evaluated_depsgraph_get()
    out = []
    for o in obs:
        flip, both = sets.get(o.name, ((), ()))
        flip, both = (flip if flips else ()), (both if doubles else ())
        if not flip and not both:
            out.append(o)
            continue
        cp = baked_copy(o, o.name, deps if o.modifiers else None)
        if o.get('_rdr_alpha'):
            cp['_rdr_alpha'] = True
        bm = bmesh.new()
        bm.from_mesh(cp.data)
        bm.faces.ensure_lookup_table()
        fl = set(flip)
        if fl:
            bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.index in fl])
        if both:
            pick = [bm.faces[i] for i in both if i < len(bm.faces)]
            dup = bmesh.ops.duplicate(bm, geom=pick)
            bmesh.ops.reverse_faces(bm, faces=[g for g in dup['geom'] if isinstance(g, bmesh.types.BMFace)])
        bm.to_mesh(cp.data)
        bm.free()
        sets_new = sets.setdefault(cp.name, sets.get(o.name, ((), ())))   # its faces keep their numbers
        temp_obs.append(cp)
        out.append(cp)
    return out


def oriented_walls(context, obs, temp_obs, notes):
    """seen_sets on drawn copies (simplified ones): faces seen from both sides or their back only drawn from both."""
    sets = seen_sets(context, obs)
    return apply_seen(context, obs, {k: ([], list(f) + list(b_)) for k, (f, b_) in sets.items()}, temp_obs,
                      flips=False)


CLEAR_FACE = 0.2  # of a face's own part of its picture clear: drawn see-through when the picture is elsewhere
_ALPHA_PX = {}


def _picture_alpha(img):
    import numpy as np
    if img.name not in _ALPHA_PX:
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
        _ALPHA_PX[img.name] = px[3::4].reshape(h, w)
    return _ALPHA_PX[img.name]


def _see_through_twins(ob):
    """{slot: see-through material} for ob's solid materials whose picture this level draws see-through elsewhere
    (the same texture, another material with its alpha used): the town's bunting had one scallop on a material copy
    without its alpha, drawn with its red background corners (2026-11-18)."""
    import re
    import sys
    from . import material_uses_alpha, material_textures
    pkg = sys.modules[__package__]
    twins = getattr(pkg, '_SOLID_TWINS', set())
    if not twins:
        return {}
    global _TWIN_MATS
    if _TWIN_MATS is None:
        _TWIN_MATS = {}
        for m in bpy.data.materials:
            if m.users and material_uses_alpha(m):
                t = material_textures(m)[:1]
                if t and t[0].lower() in twins:
                    _TWIN_MATS.setdefault(t[0].lower(), m)
    out = {}
    for i, sl in enumerate(ob.material_slots):
        m = sl.material
        if m is None or material_uses_alpha(m):
            continue
        t = material_textures(m)[:1]
        if not t:
            continue
        key = re.sub(r'_s(\.[^.]+)?$', r'\1', t[0].lower())
        if key in _TWIN_MATS:
            out[i] = _TWIN_MATS[key]
    return out


_TWIN_MATS = None


def _clear_faces(ob, twin):
    """Indices of ob's faces on the slots of `twin` {slot: see-through material} that are joined (edge to edge) to
    faces drawn see-through with the same picture -- one piece, a bunting strip some of whose triangles lost their
    material's alpha -- and whose own part of the picture is at least CLEAR_FACE clear. Ground under a see-through
    overlay of its picture is a piece of its own and stays solid (it went see-through and lost its collision with
    the first try, 2026-11-18)."""
    from . import material_image, material_uses_alpha
    me = ob.data
    uv = me.uv_layers.active
    if uv is None:
        return set()
    slots = set(twin)
    pics = {i: material_image(m) for i, m in twin.items()}
    see_pic = {}
    for i, sl in enumerate(ob.material_slots):
        m = sl.material
        if m is not None and material_uses_alpha(m):
            see_pic[i] = material_image(m)
    # pieces: faces joined by edges
    parent = list(range(len(me.polygons)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    by_edge = {}
    for p in me.polygons:
        for ek in p.edge_keys:
            q = by_edge.setdefault(ek, p.index)
            if q != p.index:
                ra, rb = root(q), root(p.index)
                if ra != rb:
                    parent[ra] = rb
    def same(a, b):                                 # one picture (copies of it are named <name>.001 ...)
        return a is not None and b is not None and a.name.split('.')[0].lower() == b.name.split('.')[0].lower()
    mixed = set()
    want = {}
    for p in me.polygons:
        if p.material_index in see_pic:
            want.setdefault(root(p.index), []).append(see_pic[p.material_index])
    for p in me.polygons:
        if p.material_index in slots:
            r = root(p.index)
            if any(same(pics[p.material_index], im) for im in want.get(r, ())):
                mixed.add(p.index)
    if not mixed:
        return set()
    grid = [(a / 4.0, b / 4.0) for a in range(5) for b in range(5 - a)]
    out = set()
    for p in me.polygons:
        if p.index not in mixed:
            continue
        img = material_image(ob.material_slots[p.material_index].material)
        if img is None or not img.size[0]:
            continue
        al = _picture_alpha(img)
        h, w = al.shape
        uvs = [uv.data[l].uv for l in p.loop_indices]
        clear = n = 0
        for k in range(1, len(uvs) - 1):
            a, b, c = uvs[0], uvs[k], uvs[k + 1]
            for s_, t_ in grid:
                u = a.x + (b.x - a.x) * s_ + (c.x - a.x) * t_
                v = a.y + (b.y - a.y) * s_ + (c.y - a.y) * t_
                x = int((u % 1.0) * w) % w
                y = int((v % 1.0) * h) % h
                clear += al[y, x] < 0.5
                n += 1
        if n and clear / n >= CLEAR_FACE:
            out.add(p.index)
    return out


def alpha_parts(context, ob):
    """[mesh] with its see-through faces split off into a copy marked _rdr_alpha: [solid part, see-through part],
    [see-through copy] when every face is see-through, or [] when none is (the object is used as it is). Faces on a
    solid copy of a picture drawn see-through elsewhere, over a clear part of it, go see-through with that material."""
    from . import material_uses_alpha
    slots = ob.material_slots
    see = {i for i, sl in enumerate(slots) if sl.material is not None and material_uses_alpha(sl.material)}
    twin = _see_through_twins(ob)
    moved = _clear_faces(ob, twin) if twin else set()
    if not see and not moved:
        return []
    used = {p.material_index for p in ob.data.polygons}
    if not (used & see) and not moved:
        return []
    deps = context.evaluated_depsgraph_get() if ob.modifiers else None
    if moved:
        import bmesh
        out = []
        for name, keep_see in (('_solid', False), ('_alpha', True)):
            cp = baked_copy(ob, ob.name + name, deps)
            extra = {}
            if keep_see:
                for i, m in twin.items():
                    cp.data.materials.append(m)
                    extra[i] = len(cp.data.materials) - 1
            bm = bmesh.new()
            bm.from_mesh(cp.data)
            bm.faces.ensure_lookup_table()
            is_see = [(f.material_index in see) or (f.index in moved) for f in bm.faces]
            for f, sv in zip(bm.faces, is_see):
                if keep_see and f.index in moved:
                    f.material_index = extra[f.material_index]
            gone = [f for f, sv in zip(bm.faces, is_see) if sv != keep_see]
            if gone:
                bmesh.ops.delete(bm, geom=gone, context='FACES')
            bm.to_mesh(cp.data)
            bm.free()
            if not len(cp.data.polygons):
                _remove_temp(cp)
                continue
            if keep_see:
                cp['_rdr_alpha'] = True
            out.append(cp)
        return out
    if used <= see:
        cp = baked_copy(ob, ob.name + '_alpha', deps)
        cp['_rdr_alpha'] = True
        return [cp]
    import bmesh
    out = []
    for name, keep_see in (('_solid', False), ('_alpha', True)):
        cp = baked_copy(ob, ob.name + name, deps)
        bm = bmesh.new()
        bm.from_mesh(cp.data)
        gone = [f for f in bm.faces if (f.material_index in see) != keep_see]
        if gone:
            bmesh.ops.delete(bm, geom=gone, context='FACES')
        bm.to_mesh(cp.data)
        bm.free()
        if keep_see:
            cp['_rdr_alpha'] = True
        out.append(cp)
    return out


def split_by_materials(context, ob, limit):
    """A mesh using more than `limit` materials cut into pieces of at most `limit` each, the materials grouped by
    where their faces are (each piece stays together in place). -> [pieces] (temporary copies) or []."""
    import bmesh
    from mathutils import Vector
    deps = context.evaluated_depsgraph_get() if ob.modifiers else None
    whole = baked_copy(ob, ob.name + '_mats', deps)
    mw = whole.matrix_world
    by = {}
    for p in whole.data.polygons:
        by.setdefault(p.material_index, []).append(mw @ p.center)
    if len(by) <= limit:
        _remove_temp(whole)
        return []
    cents = {k: sum(v, Vector()) / len(v) for k, v in by.items()}
    axis = max(range(3), key=lambda a: max(c[a] for c in cents.values()) - min(c[a] for c in cents.values()))
    order = sorted(by, key=lambda k: cents[k][axis])
    groups = [order[i:i + limit] for i in range(0, len(order), limit)]
    out = []
    for gi, grp in enumerate(groups):
        keep = set(grp)
        cp = baked_copy(whole, '%s_m%d' % (ob.name, gi + 1))
        bm = bmesh.new()
        bm.from_mesh(cp.data)
        gone = [f for f in bm.faces if f.material_index not in keep]
        if gone:
            bmesh.ops.delete(bm, geom=gone, context='FACES')
        bm.to_mesh(cp.data)
        bm.free()
        out.append(cp)
    _remove_temp(whole)
    return out


def split_by_place(context, ob):
    """A mesh cut in two by place: its faces halved along its longest side (by their centres), each half a temporary
    copy (materials, UVs, colours kept) linked to the scene for the export. -> [half, half] or [] when it will not cut."""
    import bmesh
    deps = context.evaluated_depsgraph_get() if ob.modifiers else None
    whole = baked_copy(ob, ob.name + '_cut', deps)
    mw = whole.matrix_world
    cents = [mw @ p.center for p in whole.data.polygons]
    if len(cents) < 2:
        _remove_temp(whole)
        return []
    axis = max(range(3), key=lambda a: max(c[a] for c in cents) - min(c[a] for c in cents))
    order = sorted(range(len(cents)), key=lambda k: cents[k][axis])
    keep_a = set(order[:len(order) // 2])
    out = []
    for side in (True, False):
        cp = baked_copy(whole, ob.name + ('_a' if side else '_b'))
        bm = bmesh.new()
        bm.from_mesh(cp.data)
        bm.faces.ensure_lookup_table()
        gone = [f for f in bm.faces if (f.index in keep_a) != side]
        bmesh.ops.delete(bm, geom=gone, context='FACES')
        bm.to_mesh(cp.data)
        bm.free()
        out.append(cp)
    _remove_temp(whole)
    return out


_PENDING = []  # temporary objects to remove with the export's others (remove_temps)


def _remove_temp(t):
    _PENDING.append(t)


def remove_temps(objs):
    """Remove temporary objects and their meshes, all at once: one at a time each removal searched the whole .blend
    for users (seconds each on a big one)."""
    objs = [o for o in list(objs) + _PENDING if o is not None]
    _PENDING.clear()
    seen, uniq = set(), []
    for o in objs:
        try:
            k = o.as_pointer()
        except ReferenceError:
            continue
        if k not in seen:
            seen.add(k)
            uniq.append(o)
    meshes = {o.data.as_pointer(): o.data for o in uniq if o.data is not None}
    if uniq:
        bpy.data.batch_remove(uniq)
    gone = [m for m in meshes.values() if m.users == 0]
    if gone:
        bpy.data.batch_remove(gone)
COLLISION_WARN = 4000  # faces of new collision
MESH_WARN = 160_000  # bytes for one new level mesh


def rscwrite_safe(name):
    import re
    return re.sub(r'[^A-Za-z0-9_]+', '_', name).strip('_') or 'mesh'


def merge_bnds(ps2_root: str, xbox_root: str) -> int:
    """After an export for both games (Export as: Both): each level's new bound file (lvl_<name>_custom.bnds) made
    one that carries both games' chunk numbers -- resourceIndex the PS2 bundle's, resourceIndexXbox the Xbox one's
    (the two bundles can number their chunks differently: their meshes are cut by each game's size) -- and written
    into both folders, so whichever is imported last into the .dat the file is right for both. -> files merged."""
    import re
    merged = 0
    if not (os.path.isdir(ps2_root) and os.path.isdir(xbox_root)):
        return 0
    node_re = re.compile(r'node\s+(\S+)\s*\{.*?resourceIndex\s+(-?\d+).*?resourceIndexXbox\s+(-?\d+)', re.S)
    for lvl in os.listdir(ps2_root):
        pd, xd = os.path.join(ps2_root, lvl), os.path.join(xbox_root, lvl)
        if not (os.path.isdir(pd) and os.path.isdir(xd)):
            continue
        for f in os.listdir(pd):
            if not f.lower().endswith('_custom.bnds') or not os.path.isfile(os.path.join(xd, f)):
                continue
            ptext = open(os.path.join(pd, f), 'rb').read().decode('latin-1')
            xtext = open(os.path.join(xd, f), 'rb').read().decode('latin-1')
            xnum = {m.group(1): m.group(2) for m in node_re.finditer(xtext)}

            def fix(m):
                block = m.group(0)
                x = xnum.get(m.group(1))
                if x is None:
                    return block
                return re.sub(r'(resourceIndexXbox\s+)-?\d+', lambda q: q.group(1) + x, block, count=1)
            out = node_re.sub(fix, ptext)
            # nodes only the Xbox bundle has (a bound more): kept, with no PS2 chunk
            extra = [m for m in node_re.finditer(xtext) if m.group(1) not in {k.group(1) for k in node_re.finditer(ptext)}]
            if extra:
                out = out.rstrip('\r\n') + '\r\n'
            for d in (pd, xd):
                open(os.path.join(d, f), 'wb').write(out.encode('latin-1'))
            merged += 1
    return merged
