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


def export_level(context, folder, base_path, selected, export_model, material_image, material_textures,
                 texture_pixels, remove_deleted=True, lvl_dir='', collision=True, target_path='', source_zones='',
                 layout=True):
    """Write <folder>/<lvl name>/<lvl name>.xrsc (or .rsc) from the level imported from base_path and the scene.
    target_path: the same level's bundle of the other platform to write instead (the PS2 .rsc for a level imported
    from the Xbox .xrsc, or the other way round): its chunks are numbered its own way, so the scene's meshes are
    matched to its meshes by their zone names and the textures by name. export_model and the material helpers come
    from the add-on. Returns (written files, notes)."""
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
            and not o.get('rdr_bound_chunk') and not o.get('_rdr_layout') and o.find_armature() is None]
    if left:
        notes.append('Not added (select new meshes to add them to the level): ' + ', '.join(sorted(left)[:12]) +
                     (' ...' if len(left) > 12 else ''))

    # textures: the bundle's own (by the names its materials export), repainted ones, new ones
    numbers, replace_tex, new_tex, seen_new = {}, {}, [], set()
    for o in level_obs + new_obs:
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

    # everything goes into a folder named after the bundle (lvl_tomb), used as it is when already so named
    if os.path.basename(os.path.normpath(folder)).lower() != code.lower():
        folder = os.path.join(folder, code)
    os.makedirs(folder, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='rdr_level_')

    def compile_ob(o):
        path = os.path.join(tmp, 'mesh.xmod')
        return export_model(context, path, [o], '2.12', 'MODEL', '', '', True, blended=False)
    replace = {target_chunk(o): compile_ob(o) for o in edited}
    new_models = [compile_ob(o) for o in new_obs]
    removed = set()
    if remove_deleted and cross:
        # only meshes the imported level had (the PS2 has meshes the Xbox has not: its _2p second passes)
        removed = {tgt_by_name[n] for n in set(src_names.values()) if n in tgt_by_name} - present
    elif remove_deleted:
        removed = {i for i, c in enumerate(base, 1) if c.tag == 'MOD0' and i not in present}
    if ps2:
        data, added = ps2rsc.build_level(base, replace, new_models, new_tex, replace_tex, numbers, removed)
    else:
        data, added = rscwrite.build_level(base, replace, new_models, new_tex, replace_tex, numbers, removed)
    written = []
    # collision. The level's shells: edited ones rewritten in place, deleted ones emptied (when the collision was
    # imported), changed flags written into their .bnds files. New collision (the new meshes when asked, and the
    # collision-only ones): a bound for each set of flags, placed by lvl_<name>_custom.bnds
    chunks = [(c.tag, c.data) for c in rsc.read_chunks(data)]
    pmt = {n.lower(): k for k, n in lc.pmt_names(rsc.read_chunks(data)).items()}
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
    for o in ([o for o in new_obs if o not in unmatched] if collision else []) + col_only:
        key = lc.flags_text({f: getattr(o.rdr_collision, f) for f in lc.FLAGS}) if hasattr(o, 'rdr_collision') \
            else lc.SOLID
        groups.setdefault(key, []).append(o)
    new_bounds = []
    for key, obs_ in sorted(groups.items()):
        try:
            body = lc.build_bound(context, obs_, pmt)
        except ValueError as e:
            notes.append(str(e) + ' (left out)')
            continue
        if body is None:
            continue
        chunks.append(('BND0', body))
        nf = bnd.read(body).faces
        col_faces += len(nf)
        new_bounds.append((f'bound_bound_grp_{key}_custom_{len(new_bounds) + 1:02d}', len(chunks), lc.flags_of(key)))
    if col_faces > COLLISION_WARN:
        notes.append(f'The new collision has {col_faces} faces (the shipped bounds hold up to ~2,500): a simpler '
                     'collision mesh named <name>_col keeps the level light')
    if shell_edits or shell_empty or new_bounds:
        data = rscwrite.write_bundle(chunks, ps2rsc.PS2_ALIGN if ps2 else rscwrite.ALIGN)
    bound_num = len(new_bounds)
    for fname, text in bnds_edits.items():
        with open(os.path.join(folder, fname), 'w', newline='') as f:
            f.write(text)
        written.append(fname)
    # the game holds a level in a fixed amount of memory: a level grown much past the shipped ones stops it
    # ("FATAL: Heap overrun" as it loads); the shipped level bundles are 1 to 3.2 MB, their meshes 125 KB at most
    grown = len(data) - os.path.getsize(tgt_path)
    if grown > GROWTH_WARN:
        notes.append(f'The level grew by {grown / 1e6:.1f} MB to {len(data) / 1e6:.1f} MB (the shipped levels are '
                     f'1 to 3.2 MB): the game may run out of memory loading it ("Heap overrun"). Make the added '
                     f'meshes lighter (Decimate) and their textures smaller')
    for o, m in zip(new_obs, new_models):
        size = len(ps2rsc.mod0(ps2rsc.model_input(m, {}, level=True)[0], 0, level=True)) if ps2 else \
            len(rscwrite.mod0(m, lambda t: 0, level=True, keep_uv2=False))
        if size > MESH_WARN:
            notes.append(f'{o.name}: {size // 1024} KB as a level mesh (the largest shipped one is 125 KB): '
                         'consider a Decimate modifier')
    out = os.path.join(folder, code + ('.rsc' if ps2 else '.xrsc'))
    with open(out, 'wb') as f:
        f.write(data)
    written.append(os.path.basename(out))
    lvl_text = None
    lvl = find_lvl(tgt_path, code, [lvl_dir])
    if lvl:
        lvl_text = open(lvl, errors='ignore', newline='').read()
    if added:
        zone = f'{code}_custom'
        nodes = [(f'zone_{rscwrite_safe(o.name)}', num) for o, num in zip(new_obs, added)]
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
    notes.insert(0, f'{len(edited)} meshes compiled again, {len(new_obs)} added, {len(removed)} removed, '
                    f'{len(replace_tex)} textures repainted, {len(new_tex)} added' +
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
COLLISION_WARN = 4000  # faces of new collision
MESH_WARN = 160_000  # bytes for one new level mesh


def rscwrite_safe(name):
    import re
    return re.sub(r'[^A-Za-z0-9_]+', '_', name).strip('_') or 'mesh'
