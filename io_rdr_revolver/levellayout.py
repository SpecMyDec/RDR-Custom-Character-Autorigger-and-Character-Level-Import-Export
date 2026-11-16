"""A level's layout in Blender: spawn points (.spwn), AI spawn points (.aisp), lines and paths (.lnes) and boxes /
volumes (.bxes), each file a collection under "RDR Layout", each node an object:

    .spwn    arrow empties, one collection per player-count set (NumSpawnPoints1..4), Heading as their facing
    .aisp    arrow empties, a collection per group (Main, SecondRightSide, ...); "Tile <name>" rows keep the tile
    .lnes    curves (a poly spline through the node's Vertices), placed by the node's matrix
    .bxes    cube empties sized width x height x depth, placed by the node's matrix

Attributes become custom properties named "attr: <Name>" (BOOL, INT, FLOAT, STRING, VECTOR3 as bool, int, float,
text, 3 floats): edit, add or delete them in Object > Custom Properties. A node left as imported is written back
exactly as it was; changed, new and deleted ones change the file. A new collection under RDR Layout named like a
layout file (lvl_tomb_mine.bxes) is a new file, added to the .lvl's Lines or Boxes list.

Game (x, y, z) is Blender (-x, z, y). A heading h (radians in .spwn, degrees in .aisp) faces game (sin h, 0, cos h).
"""
from __future__ import annotations

import math
import os
import re

import bpy
from mathutils import Matrix, Vector

ROOT = 'RDR Layout'
C = Matrix(((-1, 0, 0), (0, 0, 1), (0, 1, 0)))  # game <-> Blender, its own inverse
EXTS = ('.spwn', '.aisp', '.lnes', '.bxes')


# ---------------------------------------------------------------------------------------------------------------
# matrices and headings

def game_to_blender(rows) -> Matrix:
    """A node's game matrix (4 rows: x, y, z axes, position) as a Blender world matrix."""
    g = Matrix((rows[0], rows[1], rows[2])).transposed()  # axes as columns
    m = (C @ g @ C).to_4x4()
    m.translation = C @ Vector(rows[3])
    return m


def blender_to_game(m: Matrix, keep_scale=False):
    """(3 axis rows, position) of a Blender matrix (without its scale, unless keep_scale)."""
    r = m.to_3x3() if keep_scale else m.to_3x3().normalized()
    g = C @ r @ C
    cols = g.transposed()
    return [tuple(cols[i]) for i in range(3)], tuple(C @ m.translation)


def heading_matrix(pos, h: float) -> Matrix:
    """An arrow empty facing game (sin h, 0, cos h) at a game position."""
    m = Matrix.Rotation(h, 4, 'Z') @ Matrix.Rotation(-math.pi / 2, 4, 'X')
    m.translation = C @ Vector(pos)
    return m


def heading_of(ob) -> float:
    d = ob.matrix_world.to_3x3() @ Vector((0, 0, 1))
    return math.atan2(-d.x, d.y)


def f6(v: float) -> str:
    return f'{v:.6f}'


# ---------------------------------------------------------------------------------------------------------------
# attributes

def parse_attrs(block: str) -> list:
    out = []
    for line in block.splitlines():
        p = line.split()
        if len(p) >= 3:
            out.append((p[0], p[1], p[2:]))
    return out


def set_attrs(ob, attrs):
    order = []
    for typ, name, vals in attrs:
        key = 'attr: ' + name
        try:
            if typ == 'BOOL':
                ob[key] = vals[0] == 'true'
            elif typ == 'INT':
                ob[key] = int(vals[0])
            elif typ == 'FLOAT':
                ob[key] = float(vals[0])
            elif typ == 'VECTOR3':
                ob[key] = [float(v) for v in vals[:3]]
            else:
                ob[key] = ' '.join(vals)
        except ValueError:
            ob[key] = ' '.join(vals)
            typ = 'STRING'
        order.append(f'{typ} {name}')
    ob['_rdr_attr_order'] = ';'.join(order)


def attr_lines(ob) -> list:
    """The object's attributes as file lines (order kept; new ones after, typed by their value)."""
    out, seen = [], set()
    entries = [e.split(' ', 1) for e in str(ob.get('_rdr_attr_order', '')).split(';') if ' ' in e]
    for k in ob.keys():
        if k.startswith('attr: ') and k[6:] not in {n for _t, n in entries}:
            v = ob[k]
            typ = 'BOOL' if isinstance(v, bool) else 'INT' if isinstance(v, int) else 'FLOAT' if isinstance(v, float) \
                else 'STRING' if isinstance(v, str) else 'VECTOR3'
            entries.append((typ, k[6:]))
    for typ, name in entries:
        key = 'attr: ' + name
        if key not in ob.keys() or name in seen:
            continue
        seen.add(name)
        v = ob[key]
        if typ == 'BOOL':
            val = 'true' if v else 'false'
        elif typ == 'INT':
            val = str(int(v))
        elif typ == 'FLOAT':
            val = f6(float(v))
        elif typ == 'VECTOR3':
            val = '\t'.join(f6(float(x)) for x in list(v)[:3])
        else:
            val = str(v)
        out.append(f'\t\t{typ}\t{name}\t{val}')
    return out


def signature(ob) -> str:
    import hashlib
    h = hashlib.md5()
    h.update(repr([round(x, 5) for row in ob.matrix_world for x in row]).encode())
    h.update(repr(sorted((k, repr(ob[k] if not hasattr(ob[k], 'to_list') else ob[k].to_list()))
                         for k in ob.keys() if k.startswith('attr: '))).encode())
    if ob.type == 'CURVE':
        for sp in ob.data.splines:
            h.update(repr([tuple(round(c, 5) for c in p.co) for p in sp.points]).encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# reading into Blender

def _collection(parent, name):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def _root(context):
    root = bpy.data.collections.get(ROOT)
    if root is None:
        root = bpy.data.collections.new(ROOT)
    if root.name not in context.scene.collection.children:
        context.scene.collection.children.link(root)
    return root


def _arrow(col, name, pos, h, size=0.6):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type = 'SINGLE_ARROW'
    ob.empty_display_size = size
    ob.matrix_world = heading_matrix(pos, h)
    col.objects.link(ob)
    return ob


def import_spwn(col, text):
    sets = re.split(r'NumSpawnPoints(\d+)[ \t]+\d+', text)
    for k in range(1, len(sets), 2):
        sub = _collection(col, f'{col.name}: set {sets[k]}')
        sub['_rdr_spawn_set'] = int(sets[k])
        for i, m in enumerate(re.finditer(r'Position\s+(\S+)\s+(\S+)\s+(\S+)\s+Heading\s+(\S+)', sets[k + 1])):
            ob = _arrow(sub, f'spawn{sets[k]}_{i + 1:02d}', tuple(map(float, m.groups()[:3])), float(m[4]))
            ob['_rdr_order'] = i
            ob['_rdr_vals'] = list(m.groups())
            ob['_rdr_sig'] = signature(ob)


def import_aisp(col, text):
    for gm in re.finditer(r'^\t(\w+)\s*\r?\n\t\{(.*?)\r?\n\t\}', text, re.S | re.M):
        sub = _collection(col, f'{col.name}: {gm[1]}')
        sub['_rdr_aisp_group'] = gm[1]
        for i, line in enumerate(l for l in gm[2].splitlines() if l.strip()):
            p = line.split()
            # World x y z h; Tile <tile> x y z h; or <object> x y z h (a point riding on a moving object)
            if p[0] == 'Tile':
                tile, ref, vals = p[1], '', p[2:6]
            else:
                tile, ref, vals = '', ('' if p[0] == 'World' else p[0]), p[1:5]
            x, y, z, deg = map(float, vals)
            ob = _arrow(sub, f'{gm[1]}_{i + 1:02d}', (x, y, z), math.radians(deg), 0.4)
            ob['_rdr_order'] = i
            if tile:
                ob['_rdr_tile'] = tile
            if ref:
                ob['_rdr_ref'] = ref  # its position is the moving object's own (relative to it)
            ob['_rdr_vals'] = list(vals)
            ob['_rdr_sig'] = signature(ob)


NODE_RE = {'.lnes': re.compile(r'^node (\S+) \{\n(.*?)\n\}$', re.S | re.M),
           '.bxes': re.compile(r'^Box (\S+) \{\n(.*?)\n\}$', re.S | re.M)}


def _matrix_rows(body):
    m = re.search(r'matrix\s*\{(.*?)\}', body, re.S)
    rows = [tuple(map(float, l.split())) for l in m[1].strip().splitlines()]
    return rows


def import_nodes(col, text, ext):
    for i, m in enumerate(NODE_RE[ext].finditer(text.replace('\r\n', '\n'))):
        name, body = m[1], m[2]
        rows = _matrix_rows(body)
        mw = game_to_blender(rows)
        if ext == '.lnes':
            vm = re.search(r'Vertices\s+\d+\s*\{(.*?)\}', body, re.S)
            pts = [C @ Vector(tuple(map(float, l.split()))) for l in vm[1].strip().splitlines()] if vm else []
            cu = bpy.data.curves.new(name, 'CURVE')
            cu.dimensions = '3D'
            sp = cu.splines.new('POLY')
            sp.points.add(max(0, len(pts) - 1))
            for p, v in zip(sp.points, pts):
                p.co = (v.x, v.y, v.z, 1.0)
            ob = bpy.data.objects.new(name, cu)
            ob.matrix_world = mw
        else:
            w, h, d = (float(re.search(rf'{k}\s+(\S+)', body)[1]) for k in ('width', 'height', 'depth'))
            ob = bpy.data.objects.new(name, None)
            ob.empty_display_type = 'CUBE'
            ob.matrix_world = mw @ Matrix.Diagonal((w / 2, d / 2, h / 2, 1.0))
        am = re.search(r'attributes\s+\d+\s*\{(.*?)\n\t\}', body, re.S)
        set_attrs(ob, parse_attrs(am[1]) if am else [])
        ob['_rdr_order'] = i
        ob['_rdr_text'] = m[0]
        col.objects.link(ob)
        ob['_rdr_sig'] = signature(ob)


def layout_files(folder, stem):
    out = []
    if folder and os.path.isdir(folder):
        for f in sorted(os.listdir(folder)):
            low = f.lower()
            if low.endswith(EXTS) and (low.startswith(stem.lower() + '_') or low.startswith(stem.lower() + '.')):
                out.append(f)
    return out


def import_layout(context, folder, stem, only=None) -> int:
    """The level's layout files beside its bundle into Blender (only: the file names to take, any case; None: all).
    Returns the objects made."""
    root = _root(context)
    made = 0
    want = {n.lower() for n in only} if only is not None else None
    for f in layout_files(folder, stem):
        if want is not None and f.lower() not in want:
            continue
        text = open(os.path.join(folder, f), errors='ignore', newline='').read()
        col = _collection(root, f)
        col['_rdr_layout_file'] = f
        col['_rdr_layout_dir'] = folder
        col['_rdr_layout_stem'] = stem
        ext = os.path.splitext(f)[1].lower()
        before = len(bpy.data.objects)
        if ext == '.spwn':
            import_spwn(col, text)
        elif ext == '.aisp':
            import_aisp(col, text)
        else:
            import_nodes(col, text, ext)
        made += len(bpy.data.objects) - before
        for ob in col.all_objects:
            ob['_rdr_layout'] = True
    context.scene['_rdr_layout_of'] = os.path.join(folder, stem)
    return made


# ---------------------------------------------------------------------------------------------------------------
# writing

def _ordered(objs):
    return sorted(objs, key=lambda o: (o.get('_rdr_order', 1 << 30), o.name))


def _vals(o):
    """An untouched point's numbers as the file had them (so it is written back exactly)."""
    if o.get('_rdr_vals') and o.get('_rdr_sig') == signature(o):
        return [str(x) for x in o['_rdr_vals']]
    return None


def write_spwn(col) -> str:
    sets = sorted((c for c in col.children if '_rdr_spawn_set' in c), key=lambda c: c['_rdr_spawn_set'])
    out = []
    for s in sets:
        obs = [o for o in _ordered(s.objects) if o.type == 'EMPTY']
        out.append(f'NumSpawnPoints{s["_rdr_spawn_set"]}\t{len(obs)} ')
        for o in obs:
            v = _vals(o)
            if v is None:
                p = C @ o.matrix_world.translation
                v = [f6(p.x), f6(p.y), f6(p.z), f6(heading_of(o))]
            out += [f'Position\t{v[0]}\t{v[1]}\t{v[2]} ', f'Heading\t{v[3]} ', '']
    return '\r\n'.join(out) + ('\r\n' if out else '')


def write_aisp(col) -> str:
    out = ['SpawnPoints', '{']
    for g in col.children:
        if '_rdr_aisp_group' not in g:
            continue
        out += ['\t' + g['_rdr_aisp_group'], '\t{']
        for o in [o for o in _ordered(g.objects) if o.type == 'EMPTY']:
            v = _vals(o)
            if v is None:
                p = C @ o.matrix_world.translation
                v = [f6(p.x), f6(p.y), f6(p.z), f6(math.degrees(heading_of(o)))]
            lead = f'Tile\t{o["_rdr_tile"]}' if o.get('_rdr_tile') else o.get('_rdr_ref') or 'World'
            out.append(f'\t\t{lead}\t{v[0]}\t{v[1]}\t{v[2]} \t{v[3]} ')
        out.append('\t}')
    out.append('}')
    return '\r\n'.join(out) + '\r\n'


def node_name(o) -> str:
    """The node's name in the file: Blender's own .001 ending (two nodes of one name) taken off."""
    return re.sub(r'\.\d{3}$', '', o.name)


def node_text(o, ext) -> str:
    if o.get('_rdr_text') and o.get('_rdr_sig') == signature(o):
        return o['_rdr_text']
    if ext == '.bxes':
        m = o.matrix_world
        s = m.to_scale()
        axes, pos = blender_to_game(m)
        w, d, h = 2 * s.x, 2 * s.y, 2 * s.z
        lines = [f'Box {node_name(o)} {{', f'\twidth {f6(w)}', f'\theight {f6(h)}', f'\tdepth {f6(d)}']
    else:
        axes, pos = blender_to_game(o.matrix_world, keep_scale=True)  # lines keep a scaled matrix as it is
        lines = [f'node {node_name(o)} {{']
    lines += ['\tmatrix', '\t{'] + ['\t\t' + '\t'.join(f6(v) for v in row) for row in axes] + \
             ['\t\t' + '\t'.join(f6(v) for v in pos), '\t}']
    attrs = attr_lines(o)
    lines += [f'\tattributes {len(attrs)} {{'] + attrs + ['\t}']
    if ext == '.lnes':
        pts = []
        if o.type == 'CURVE':
            for sp in o.data.splines:
                for p in (sp.points if sp.type == 'POLY' else sp.bezier_points):
                    pts.append(C @ Vector(p.co[:3]))
        lines += [f'\tVertices {len(pts)} {{'] + ['\t\t' + '\t'.join(f6(c) for c in v) for v in pts] + ['\t}']
    lines.append('}')
    return '\n'.join(lines)


def write_nodes(col, ext, original='') -> str:
    obs = [o for o in _ordered(col.objects) if (o.type == 'CURVE') == (ext == '.lnes')]
    head = f'NumLineNodes {len(obs)}' if ext == '.lnes' else f'NumBoxes {len(obs)}'
    body = [node_text(o, ext) for o in obs]
    if ext == '.lnes':
        return head + '\n\n' + '\n'.join(body) + '\n'
    return head + '\n\n' + '\n\n'.join(body) + '\n\n'


def export_layout(context, out_folder, src_folder, stem):
    """Write the layout files that differ from the level's own. Returns (written names, new .lnes / .bxes names
    for the .lvl, notes)."""
    root = bpy.data.collections.get(ROOT)
    written, new_files, notes = [], [], []
    if root is None:
        return written, new_files, notes
    for col in root.children:
        f = col.get('_rdr_layout_file') or (col.name if col.name.lower().endswith(EXTS) else '')
        if not f:
            continue
        # a scene taken from another level: written under this level's name, always (it is not this level's own)
        from_stem = col.get('_rdr_layout_stem', stem)
        foreign = from_stem.lower() != stem.lower()
        if foreign:
            f = re.sub(re.escape(from_stem) + r'(?=[_.])', stem, f, flags=re.I)
        ext = os.path.splitext(f)[1].lower()
        orig_path = os.path.join(src_folder, f)
        original = None if foreign else (open(orig_path, errors='ignore', newline='').read()
                                         if os.path.isfile(orig_path) else None)
        if ext == '.spwn':
            text = write_spwn(col)
        elif ext == '.aisp':
            text = write_aisp(col)
        else:
            text = write_nodes(col, ext, original or '')
        if original is not None and _same(text, original, ext):
            continue
        if ext == '.bxes' and original:
            # a level's view data has a record per AI room: one deleted crashes the Xbox game loading the level
            gone = sorted(set(re.findall(r'(?m)^Box\s+(\S*AIROOM_\S*)', original)) -
                          set(re.findall(r'(?m)^Box\s+(\S*AIROOM_\S*)', text)))
            if gone:
                notes.append(f'{f}: AI room box(es) {", ".join(gone)} deleted: the level\'s view data needs every AI room '
                             '(the Xbox game crashes loading it). Undo the delete, or import the level again')
        with open(os.path.join(out_folder, f), 'w', newline='') as fh:
            fh.write(text)
        written.append(f)
        if original is None and ext in ('.lnes', '.bxes'):
            new_files.append(f)
    return written, new_files, notes


def scene_lists(stem):
    """When the scene's layout came from another level: (.lnes names, .bxes names) the .lvl lists, the scene's own
    layout files under this level's name; else None."""
    root = bpy.data.collections.get(ROOT)
    if root is None:
        return None
    cols = [c for c in root.children if c.get('_rdr_layout_file') or c.name.lower().endswith(EXTS)]
    if not any(c.get('_rdr_layout_stem', stem).lower() != stem.lower() for c in cols):
        return None
    lines, boxes = [], []
    for c in cols:
        f = c.get('_rdr_layout_file') or c.name
        f = re.sub(re.escape(c.get('_rdr_layout_stem', stem)) + r'(?=[_.])', stem, f, flags=re.I)
        if f.lower().endswith('.lnes'):
            lines.append(f)
        elif f.lower().endswith('.bxes'):
            boxes.append(f)
    return lines, boxes


def _same(a: str, b: str, ext: str) -> bool:
    """Whether two layout texts say the same (numbers to 5 places: Blender keeps 32 bit floats)."""
    if a == b:
        return True
    ta, tb = re.split(r'(\s+)', a.strip()), re.split(r'(\s+)', b.strip())
    if len(ta) != len(tb):
        return False
    for x, y in zip(ta, tb):
        if x == y or (x.isspace() and y.isspace()):
            continue
        try:
            fx, fy = float(x), float(y)
            if abs(fx - fy) > 2e-5 * max(1.0, abs(fy)):
                # a heading a whole turn round says the same (Blender gives them back within one turn)
                turn = 360.0 if ext == '.aisp' else 2 * math.pi
                if not (ext in ('.aisp', '.spwn') and abs((fx - fy + turn / 2) % turn - turn / 2) < 1e-3):
                    return False
        except ValueError:
            return False
    return True
