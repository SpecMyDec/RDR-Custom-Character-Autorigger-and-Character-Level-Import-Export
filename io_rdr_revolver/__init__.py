"""Red Dead Revolver models in Blender: import and export .mod (PS2) and .xmod (Xbox), binary versions 2.00, 2.10 and
2.12, with the character's .skel as an armature.

The format code (rdrformats) runs without Blender and is checked against every shipped model: reading and writing
again gives each file back byte for byte, and rebuilt models draw the same triangles inside the packet limits the
original exporter kept. Coordinates follow Dummiesman's Angel Studios add-on (game x, y, z -> Blender -x, z, y; v -> 1-v),
so its imports and these line up.
"""
bl_info = {
    "name": "Red Dead Revolver models (.mod / .xmod)",
    "author": "RDR-ModTools",
    "version": (0, 32, 0),
    "blender": (3, 6, 0),
    "location": "File > Import / Export > Red Dead Revolver",
    "description": "Import and export Red Dead Revolver .mod / .xmod models (2.00, 2.10, 2.12) with their .skel",
    "category": "Import-Export",
}

import os
import re
import struct

import bpy
import mathutils
from bpy.props import CollectionProperty, BoolProperty, EnumProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .rdrformats import builder, mod, rsc, rscwrite, skel, tex

VERSION_ITEMS = [('2.12', '2.12', 'Red Dead Revolver retail (PS2 and Xbox)'),
                 ('2.10', '2.10', 'Older binary, wide indices'),
                 ('2.00', '2.00', 'Oldest binary, no material parameters')]
MODE_ITEMS = [('AUTO', 'From the extension', '.mod (PS2) relative to its bones, .xmod (Xbox) in model space'),
              ('RELATIVE', 'Relative to bones', 'Positions stored relative to their bone (PS2 characters)'),
              ('MODEL', 'Model space', 'Positions stored in model space (Xbox, props)')]


# game <-> Blender: the same swap both ways. Swapping y and z mirrors and negating x mirrors back, so this is a
# rotation: triangles keep their corner order (front counter clockwise) both ways.
def to_blender(v):
    return (-v[0], v[2], v[1])


def to_game(v):
    return (-v[0], v[2], v[1])


def uv_flip(uv):
    return (uv[0], 1.0 - uv[1])


def bone_relative(mode, path):
    if mode == 'AUTO':
        return path.lower().endswith('.mod')
    return mode == 'RELATIVE'


def safe_name(s):
    """Names in the format end at a space."""
    s = re.sub(r'\s+', '_', s.strip())
    return s or 'unnamed'


# skeleton lookup, as vollkorn2's mod2blender does: the .cr naming the model, else <code>.skel
def model_code(stem):
    code = re.split(r'_lod', stem)[0]
    if code.startswith('hat_'):
        code = code[4:]
    return code.replace('_face', '')


def character_dir():
    """The folder of character files (.skel, .cr) set in the add-on's preferences."""
    try:
        prefs = bpy.context.preferences.addons[__package__].preferences
        return bpy.path.abspath(prefs.character_dir) if prefs.character_dir else ''
    except (KeyError, AttributeError):
        return ''


class RDRPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    character_dir: StringProperty(
        name='Character files', subtype='DIR_PATH',
        description='A folder with the game\'s character .skel and .cr files: imports look here for a model\'s '
                    'skeleton when there is none beside it')

    xbox_reference: StringProperty(
        name='Unedited Xbox game', subtype='FILE_PATH',
        description='The unedited Xbox game: its extracted folder (with lvls_sng, swat.dat ...) or its disc image '
                    '(.xiso / .iso). A level written as .xrsc from a PS2 import is built over the Xbox level read '
                    'from here')
    ps2_reference: StringProperty(
        name='Unedited PS2 game', subtype='FILE_PATH',
        description='The unedited PS2 game: its disc image (.iso) or its extracted folder. A level written as .rsc '
                    'from an Xbox import is built over the PS2 level read from here')

    def draw(self, context):
        self.layout.prop(self, 'character_dir')
        self.layout.label(text='Unedited games (to write a level for the platform it was not imported from):')
        self.layout.prop(self, 'xbox_reference')
        self.layout.prop(self, 'ps2_reference')


def addon_prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def reference_level(stem: str, ps2: bool) -> str:
    """The unedited game's level (lvl_<name>.rsc or .xrsc, with its .lvl and zone files) copied out of the reference
    set in the preferences into a folder of its own: the bundle's path, or '' when there is no reference or it has
    no such level."""
    import tempfile
    from .rdrformats import disc
    prefs = addon_prefs()
    ref_path = bpy.path.abspath(getattr(prefs, 'ps2_reference' if ps2 else 'xbox_reference', '') or '')
    ref_path = ref_path.rstrip('\\/') if ref_path else ''
    if not ref_path or not os.path.exists(ref_path):
        return ''
    key = (ref_path.lower(), stem.lower(), bool(ps2))
    got = _REFERENCE_LEVELS.get(key)
    if got is not None and (got == '' or os.path.isfile(got)):
        return got                                  # copied out already (or the game has no such level)
    _arch, files = disc.level_files(disc.open_reference(ref_path), stem, ps2)
    if not files:
        _REFERENCE_LEVELS[key] = ''
        return ''
    out = os.path.join(tempfile.gettempdir(), 'rdr_reference', 'ps2' if ps2 else 'xbox', stem)
    os.makedirs(out, exist_ok=True)
    for name, data in files.items():
        with open(os.path.join(out, name), 'wb') as f:
            f.write(data)
    bundle = [n for n in files if n.lower() == stem.lower() + ('.rsc' if ps2 else '.xrsc')]
    _REFERENCE_LEVELS[key] = os.path.join(out, bundle[0]) if bundle else ''
    return _REFERENCE_LEVELS[key]


_REFERENCE_LEVELS = {}  # (reference, level, ps2) -> its copied-out bundle ('' none): each looked up once a session


def find_skeleton(model_path, extra_dirs=()):
    folder = os.path.dirname(model_path)
    extra_dirs = list(extra_dirs) + [character_dir()]
    code = model_code(os.path.splitext(os.path.basename(model_path))[0])
    dirs = [folder] + [d for d in extra_dirs if d]
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith('.cr'):
                continue
            try:
                text = open(os.path.join(d, name), errors='ignore').read()
            except OSError:
                continue
            render = re.search(r'FileNameRender\s+(\S+)', text)
            skl = re.search(r'FileNameSkel\s+(\S+)', text)
            if skl and (name[:-3] == code or (render and render.group(1) == code)):
                for d2 in dirs:
                    p = os.path.join(d2, skl.group(1) + '.skel')
                    if os.path.isfile(p):
                        return p
    for d in dirs:
        for alt in (code, code[1:], code.split('_')[0], code.rstrip('0123456789')):
            p = os.path.join(d, alt + '.skel')
            if alt and os.path.isfile(p):
                return p
    return ''


# ----------------------------------------------------------------------------------------------------------------
# import

def build_armature(context, sk, name):
    arm = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, arm)
    context.collection.objects.link(ob)
    context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    edit = []
    for i, b in enumerate(sk.bones):
        eb = arm.edit_bones.new(b.name)
        eb.head = to_blender(b.position)
        kids = sk.children(i)
        if kids:
            tail = [sum(to_blender(sk.bones[k].position)[a] for k in kids) / len(kids) for a in range(3)]
        else:
            tail = list(eb.head)
            tail[2] += 0.05
        if (tail[0] - eb.head[0]) ** 2 + (tail[1] - eb.head[1]) ** 2 + (tail[2] - eb.head[2]) ** 2 < 1e-8:
            tail = list(eb.head)
            tail[2] += 0.05
        eb.tail = tail
        edit.append(eb)
    for i, b in enumerate(sk.bones):
        if b.parent >= 0:
            edit[i].parent = edit[b.parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    for i, b in enumerate(sk.bones):
        arm.bones[b.name]['rdr_index'] = i
    return ob


def find_texture(name, dirs):
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for ext in ('.png', '.dds', '.tga', '.bmp'):
            p = os.path.join(d, name + ext)
            if os.path.isfile(p):
                return p
    return ''


def make_material(src, tex_dirs, images=None):
    mat = bpy.data.materials.new(src.name)
    mat.use_nodes = True
    mat['rdr_textures'] = ';'.join(src.textures)
    mat['rdr_illum'] = src.illum
    mat['rdr_ambient'] = list(src.ambient)
    mat['rdr_diffuse'] = list(src.diffuse)
    mat['rdr_specular'] = list(src.specular)
    mat['rdr_params'] = ';'.join(f'{p.name}={p.value}' for p in src.params)
    nodes = mat.node_tree.nodes
    bsdf = nodes.get('Principled BSDF')
    if bsdf:
        bsdf.inputs['Base Color'].default_value = tuple(src.diffuse[:3]) + (1.0,)
        # The game's shininess (its specular colour; 0 on almost every shipped material) instead of Blender's
        # default Specular 0.5, which made every imported model look glossy. Roughness 0.5 makes shine() read the
        # same value back on export.
        s = max(0.0, min(1.0, max(float(x) for x in tuple(src.specular)[:3]))) if src.specular else 0.0
        for key in ('Specular IOR Level', 'Specular'):  # Blender 4.0 on, before 4.0
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = s
                break
        if 'Roughness' in bsdf.inputs:
            bsdf.inputs['Roughness'].default_value = 0.5
        # Solid view draws with the material's Viewport Display, not the shader: Blender's defaults there (roughness
        # 0.4, specular 0.5) made every character look glossy. Matte like the game, a shine only where it has one.
        mat.metallic = 0.0
        mat.specular_intensity = s
        mat.roughness = 1.0 - 0.5 * s
    if src.textures and bsdf:
        name = src.textures[0]
        image = None
        path = find_texture(name, tex_dirs)
        if images and images.get(name) is not None:
            image = image_from_texture(name, images[name])
        elif path:
            image = bpy.data.images.load(path, check_existing=True)
        else:
            game = find_game_texture(name, tex_dirs)
            if game:
                image = image_from_texture(name, tex.load(game))
        if image:
            img = nodes.new('ShaderNodeTexImage')
            img.image = image
            img.location = (-400, 0)
            mat.node_tree.links.new(img.outputs['Color'], bsdf.inputs['Base Color'])
            if image.depth == 32 or image.alpha_mode != 'NONE':
                mat.node_tree.links.new(img.outputs['Alpha'], bsdf.inputs['Alpha'])
    return mat


def find_game_texture(name, dirs):
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for ext in ('.xtex', '.tex'):
            p = os.path.join(d, name + ext)
            if os.path.isfile(p):
                return p
    return ''


def image_from_texture(name, t):
    """A Blender image of a game texture (a tex.Texture, or its RGBA rows), packed into the .blend. The file's first
    row goes at the image's top, as Tex2Png's PNGs have it, which is what the importers' v -> 1 - v expects."""
    import numpy as np
    pix = getattr(t, 'image', t)
    h, w = pix.shape[:2]
    image = bpy.data.images.get(name)
    if image is None or tuple(image.size) != (w, h):
        image = bpy.data.images.new(name, w, h, alpha=True)
    rows = pix[::-1].astype(np.float32) / 255.0  # Blender's pixels start at the bottom row
    image.pixels.foreach_set(rows.ravel())
    image.pack()
    image['rdr_texture'] = name
    return image


def export_uv_layers(me):
    """(first, second) UV map to export: the first the one Blender draws the textures with (its render UV map: a
    model from elsewhere often carries several, the one shown not the first -- exporting the first put every texture
    in the wrong place), the second UVMap2 (an RDR model's) or the next one."""
    layers = list(me.uv_layers)
    if not layers:
        return None, None
    uv1 = next((l for l in layers if l.active_render), layers[0])
    rest = [l for l in layers if l != uv1]
    uv2 = next((l for l in rest if l.name == 'UVMap2'), rest[0] if rest else None)
    return uv1, uv2


def material_uses_alpha(bmat) -> bool:
    """Whether a material draws its picture see-through in Blender: an image's alpha feeding its shader's Alpha (or
    a Mix / Transparent shader). Without that Blender shows it solid, and so must the game: a picture's alpha
    (left over in textures from elsewhere) cut holes in walls and floors."""
    if bmat is None or not bmat.use_nodes or bmat.node_tree is None:
        return False
    for n in bmat.node_tree.nodes:
        if n.type == 'BSDF_TRANSPARENT':
            return True
        if n.type == 'BSDF_PRINCIPLED':
            a = n.inputs.get('Alpha')
            if a is not None and (a.links or a.default_value < 0.999):
                return True
        if n.type == 'TEX_IMAGE':
            out = n.outputs.get('Alpha')
            if out is not None and out.links:
                return True
    return False


def texture_pixels(image):
    """A Blender image as the game stores it (rows in file order, uint8 RGBA)."""
    import numpy as np
    w, h = image.size
    buf = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(buf)
    rows = (np.clip(buf, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8).reshape(h, w, 4)
    return rows[::-1].copy()


def import_model(context, path, skeleton_path, mode, attach_bone, tex_dir, make_armature, m=None, stem=None,
                 images=None, armature=None, materials=None):
    """m, stem: a model already read (a bundle's mesh) and its name; images: texture name -> RGBA rows; armature: one
    to bind to instead of making one; materials: a dict shared across calls, so meshes with the same material and
    textures share one Blender material."""
    if m is None:
        m = mod.load(path)
    stem = stem or os.path.splitext(os.path.basename(path))[0]
    sk = skel.load(skeleton_path) if skeleton_path and os.path.isfile(skeleton_path) else None
    relative = bone_relative(mode, path)
    bone_pos = None
    nbones = m.header_totals[2] if m.header_totals else 1
    if sk and relative:
        bone_pos = [b.position for b in sk.bones]
    attached_to = ''
    if sk and nbones <= 1 and attach_bone and (relative or is_attachment(stem)):
        # hats and faces: one matrix, relative to the head (Xbox too: aka's hat spans y 0.01 to 0.26), or to the
        # bone the character's .swt hangs its hat from (np3's back)
        hi = sk.index(attach_bone)
        if hi < 0 and attach_bone != 'head':
            attach_bone = 'head'
            hi = sk.index(attach_bone)
        if hi >= 0:
            bone_pos = [sk.bones[hi].position] * max(len(sk.bones), 1)
            attached_to = attach_bone
    tris, mats = builder.triangles_of(m, bone_pos)

    # Blender vertices: one per stored position and bone (a bone relative position means another point per bone)
    verts, vindex = [], {}
    faces, corners = [], []
    for t in tris:
        face = []
        for c in t.corners:  # the axis change is a rotation: the game's order is Blender's
            key = (builder._q(c.position), c.bone)
            if key not in vindex:
                vindex[key] = len(verts)
                verts.append((to_blender(c.position), c.bone, c.blend))
            face.append(vindex[key])
        if len(set(face)) < 3:
            continue
        faces.append(face)
        corners.append((t.material, tuple(t.corners)))

    me = bpy.data.meshes.new(stem)
    me.from_pydata([v[0] for v in verts], [], faces)
    me.update()
    ob = bpy.data.objects.new(stem, me)
    context.collection.objects.link(ob)
    ob['rdr_version'] = m.version
    ob['rdr_source'] = path
    if attached_to:
        ob['rdr_attach_bone'] = attached_to  # the export hangs it on the same bone

    tex_dirs = [tex_dir, os.path.dirname(path), os.path.join(os.path.dirname(path), '..', 'textures')]
    for src in mats:
        key = (src.name, tuple(src.textures), tuple(src.diffuse), tuple(src.specular))
        if materials is not None and key in materials:
            me.materials.append(materials[key])
            continue
        bmat = make_material(src, tex_dirs, images)
        if materials is not None:
            materials[key] = bmat
        me.materials.append(bmat)
    has_uv2 = len(m.uv2s) > 1 or any(c.uv2 not in (None, (0.0, 0.0)) for t in tris for c in t.corners)
    # make every layer first: a new layer moves the others, so a reference taken earlier writes nowhere
    me.uv_layers.new(name='UVMap')
    if has_uv2:
        me.uv_layers.new(name='UVMap2')
    me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
    uv1 = me.uv_layers['UVMap']
    uv2 = me.uv_layers['UVMap2'] if has_uv2 else None
    col = me.color_attributes['Col']
    me.color_attributes.active_color = col
    normals = []
    for poly, (mi, cs) in zip(me.polygons, corners):
        poly.material_index = mi
        poly.use_smooth = True
        for li, c in zip(poly.loop_indices, cs):
            uv1.data[li].uv = uv_flip(c.uv1)
            if uv2:
                uv2.data[li].uv = uv_flip(c.uv2 or (0.0, 0.0))
            col.data[li].color = tuple(c.color)
            normals.append(to_blender(c.normal))
    if hasattr(me, 'use_auto_smooth'):
        me.use_auto_smooth = True  # Blender before 4.1 keeps custom normals only with it
    me.normals_split_custom_set(normals)

    if sk and (make_armature or armature is not None):
        arm = armature
        if arm is None:
            arm = build_armature(context, sk, stem + '_skel')
            arm['rdr_skel_path'] = skeleton_path
        for b in sk.bones:
            ob.vertex_groups.new(name=b.name)
        for vi, (_, bone, blend) in enumerate(verts):
            if nbones > 1:
                shares = builder.blend_to_weights(bone, blend)  # the reskins as weights
            else:
                shares = {max(sk.index(attach_bone), 0): 1.0}
            for target, w in shares.items():
                if 0 <= target < len(sk.bones) and w > 0:
                    ob.vertex_groups[target].add([vi], w, 'REPLACE')
        ob.parent = arm
        mdf = ob.modifiers.new('Armature', 'ARMATURE')
        mdf.object = arm
    return ob


class IMPORT_OT_rdr_model(bpy.types.Operator, ImportHelper):
    """Import a Red Dead Revolver .mod / .xmod model"""
    bl_idname = 'import_scene.rdr_model'
    bl_label = 'Import RDR Model'
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default='*.mod;*.xmod', options={'HIDDEN'})
    skeleton: StringProperty(name='Skeleton (.skel)', description='Empty finds it beside the model or through its .cr',
                             subtype='FILE_PATH')
    skeleton_dir: StringProperty(name='More .skel / .cr', description='Another folder to look in', subtype='DIR_PATH')
    mode: EnumProperty(name='Positions', items=MODE_ITEMS, default='AUTO')
    attach_bone: StringProperty(name='Hats / faces attach to', default='head')
    texture_dir: StringProperty(name='Textures (.png)', subtype='DIR_PATH')
    armature: BoolProperty(name='Armature', default=True)

    def execute(self, context):
        sk = bpy.path.abspath(self.skeleton) if self.skeleton else find_skeleton(
            self.filepath, [bpy.path.abspath(self.skeleton_dir)])
        on = self.attach_bone
        if on == 'head' and os.path.basename(self.filepath).lower().startswith('hat_'):
            on = hat_bone(self.filepath, [bpy.path.abspath(self.skeleton_dir)]) or on  # np3's back, ani's hat01
        try:
            ob = import_model(context, self.filepath, sk, self.mode, on,
                              bpy.path.abspath(self.texture_dir), self.armature)
        except mod.FormatError as e:
            self.report({'ERROR'}, f'{os.path.basename(self.filepath)}: {e}')
            return {'CANCELLED'}
        if not sk:
            self.report({'WARNING'}, 'No skeleton found for ' + ob.name + ': no armature, no weights, and hats sit at the feet. Pick its .skel in the import options, or set Edit > Preferences > Add-ons > Red Dead Revolver > Character files to the folder with the game .skel / .cr files')
        else:
            self.report({'INFO'}, f'Imported {ob.name} with {os.path.basename(sk)}')
        return {'FINISHED'}


def import_bundle(context, path, skeleton_path='', skeleton_dir='', lods='NEAR', make_armature=True, collision=True,
                  layout=True, models=True, scene_path='', scene_files=None):
    """Every mesh of a bundle (Xbox <code>_lods.xrsc with its .xrnt, or PS2 .rsc with its .rnt) with its textures,
    weights and one armature for them all. lods: 'NEAR' leaves out the far meshes (_lod_02 on). Returns (objects,
    skeleton path)."""
    from .rdrformats import ps2rsc
    data = open(path, 'rb').read()
    chunks = rsc.read_chunks(data)
    stem = os.path.splitext(os.path.basename(path))[0]
    code = stem[:-5] if stem.endswith('_lods') else stem
    ps2 = path.lower().endswith('.rsc')
    names_path = os.path.splitext(path)[0] + ('.rnt' if ps2 else '.xrnt')
    if os.path.isfile(names_path):
        entries = rsc.read_names(open(names_path, 'rb').read())
    else:
        entries = [(c.tag, i, f'{code}_mesh_{i}') for i, c in enumerate(chunks, 1) if c.tag == 'MOD0']
    tex_names, images = {}, {}
    level_file = not os.path.isfile(names_path)
    for i, c in enumerate(chunks, 1):
        if c.tag != 'TEX0' or (level_file and not models):
            continue
        name, rgba = ps2rsc.texture_of(chunks, i) if ps2 else rsc.read_texture(chunks, i)
        if not name or name.isdigit() or name in images:
            name = f'{code}_{name or i}'  # shipped names are often cut short ("1" for aka01)
        tex_names[i] = name
        images[name] = rgba
    sk_path = skeleton_path or find_skeleton(os.path.join(os.path.dirname(path), code + ('.rsc' if ps2 else '.xrsc')),
                                             [skeleton_dir])
    sk = skel.load(sk_path) if sk_path and os.path.isfile(sk_path) else None
    arm = None
    if sk and make_armature:
        arm = build_armature(context, sk, code + '_skel')
        arm['rdr_skel_path'] = sk_path
    from . import levelexport
    is_level = not os.path.isfile(names_path)
    zones = levelexport.zone_names(os.path.dirname(path), ps2, stem) if is_level else {}
    if zones:
        entries = [(t, n, zones.get(n, nm)) for t, n, nm in entries]
    # the bone the character's .swt hangs its hat from (np3, twg: spine_02; ani: hat01; own07: wrist_r)
    hat = '' if is_level or not any(n.lower().startswith('hat_') for t, _k, n in entries if t == 'MOD0') \
        else hat_bone(path, [skeleton_dir])
    obs, shared = [], {}
    for tag, num, name in entries:
        if tag != 'MOD0' or not 0 < num <= len(chunks):
            continue  # MPH0: face morphs, not read yet
        if is_level and not models:
            continue
        if lods == 'NEAR' and re.search(r'_lod_0*([2-9]|1\d)$', name):
            continue
        if ps2:
            # PS2: a bone a vertex, positions relative to it (as the PS2 .mod files have them)
            pmesh = ps2rsc.read_mod0(chunks[num - 1].data)
            offsets = [b.position for b in sk.bones] if sk else None
            m = ps2rsc.to_model(pmesh, tex_names, offsets)
            mode = 'RELATIVE' if pmesh.bones or is_attachment(name) else 'MODEL'
        else:
            mesh = rsc.read_mod0(chunks[num - 1].data)
            m = rsc.mod0_to_model(mesh, tex_names)
            if mesh.format != 0x112 and mesh.flags:
                m.header_totals = m.header_totals[:2] + (mesh.flags,) + m.header_totals[3:]  # the skeleton's bones
            mode = 'MODEL'
        on = hat if hat and name.lower().startswith('hat_') else 'head'
        ob = import_model(context, path, sk_path if sk else '', mode, on, '', False, m=m, stem=name,
                          images=images, armature=arm, materials=shared)
        ob['rdr_bundle'] = path
        ob['rdr_chunk'] = num
        obs.append(ob)
    # what the level export needs to tell edits from what came in
    chunk_of = {n.lower(): k for k, n in tex_names.items()}
    for name, k in chunk_of.items():
        image = bpy.data.images.get(tex_names[k])
        if image is not None:
            image['rdr_tex_chunk'] = k
            image['rdr_bundle'] = path
            image['rdr_sig'] = levelexport.image_signature(image)
    for bmat in set(shared.values()):
        names = [t for t in str(bmat.get('rdr_textures', '')).split(';') if t]
        bmat['rdr_tex_chunks'] = [chunk_of.get(t.lower(), 0) for t in names]
        bmat['rdr_bundle'] = path
    for ob in obs:
        ob['rdr_sig'] = levelexport.mesh_signature(ob)
    if is_level and collision:
        # the level's collision shells, and its physics materials for the RDR Collision panel's Surface list
        from . import levelcollision
        context.scene['rdr_surfaces'] = sorted(set(levelcollision.pmt_names(chunks).values()))
        obs += levelcollision.import_collision(context, chunks, path, stem, ps2)
    if is_level and layout:
        # the scene (spawns, paths, volumes): this level's, or another level's (scene_path), only the chosen files
        from . import levellayout
        sp = scene_path or path
        levellayout.import_layout(context, os.path.dirname(sp), os.path.splitext(os.path.basename(sp))[0],
                                  scene_files)
    return obs, sk_path


class RDRSceneItem(bpy.types.PropertyGroup):
    name: StringProperty()
    use: BoolProperty(default=True)


class IMPORT_OT_rdr_bundle(bpy.types.Operator, ImportHelper):
    """Import a Red Dead Revolver bundle (Xbox .xrsc or PS2 .rsc): its meshes with their textures, bone weights and
    skeleton"""
    bl_idname = 'import_scene.rdr_bundle'
    bl_label = 'Import RDR Bundle'
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default='*.xrsc;*.rsc', options={'HIDDEN'})
    # found by themselves (beside the bundle, through its .cr, or the Character files folder of the preferences)
    skeleton: StringProperty(options={'HIDDEN'})
    skeleton_dir: StringProperty(options={'HIDDEN'})
    lods: EnumProperty(name='Meshes', items=[('NEAR', 'Near only', 'The close up mesh, hat and face; not _lod_02'),
                                             ('ALL', 'All', 'Every mesh, the far ones too')], default='NEAR')
    armature: BoolProperty(name='Armature', default=True)
    collision: BoolProperty(name='Collision (levels)', default=True,
                            description='A level\'s collision shells, as wireframe meshes in an "RDR Collision" collection '
                                        '(edit, delete or add to them; each has Object > RDR Collision settings)')
    import_scene: BoolProperty(name='Scene (levels)', default=True,
                         description='Spawn points (.spwn), AI spawn points (.aisp), lines and paths (.lnes) and boxes / '
                                     'volumes (.bxes), in an "RDR Layout" collection')
    models: BoolProperty(name='Models', default=True, description='The level\'s meshes and textures')
    scene_items: CollectionProperty(type=RDRSceneItem)
    scene_listed: StringProperty(options={'HIDDEN'})

    def scene_source(self):
        return self.filepath if self.filepath and os.path.isfile(self.filepath) else ''

    def check(self, context):
        # the checklist follows the scene source (the file browser calls this on every change)
        src = self.scene_source()
        if src == self.scene_listed:
            return False
        self.scene_listed = src
        self.scene_items.clear()
        if src:
            from . import levellayout
            for f in levellayout.layout_files(os.path.dirname(src), os.path.splitext(os.path.basename(src))[0]):
                it = self.scene_items.add()
                it.name = f
                it.use = True
        return True

    def draw(self, context):
        lay = self.layout
        box = lay.box()
        box.label(text='From ' + (os.path.basename(self.filepath) or 'the selected level') + ':')
        row = box.row()
        row.prop(self, 'models')
        row.prop(self, 'collision', text='Collision')
        box.prop(self, 'import_scene', text='Scene (spawns, paths, volumes)')
        box.label(text='Another level\'s scene: import it again with only Scene ticked', icon='INFO')
        if self.import_scene:
            col = box.column(align=True)
            kinds = {'.spwn': 'Spawns', '.aisp': 'AI spawns', '.lnes': 'Lines', '.bxes': 'Boxes'}
            for it in self.scene_items:
                ext = os.path.splitext(it.name)[1].lower()
                col.prop(it, 'use', text=f'{kinds.get(ext, "")}: {it.name}')
            if not self.scene_items:
                col.label(text='(select a level: its scene files are listed here)')
        lay.prop(self, 'lods')
        lay.prop(self, 'armature')

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            self.check(context)
            chosen = [it.name for it in self.scene_items if it.use] if self.scene_items else None
            obs, sk = import_bundle(context, self.filepath, bpy.path.abspath(self.skeleton),
                                    bpy.path.abspath(self.skeleton_dir), self.lods, self.armature, self.collision,
                                    self.import_scene, self.models, self.scene_source(), chosen)
        except (ValueError, IndexError, struct.error) as e:
            self.report({'ERROR'}, f'{os.path.basename(self.filepath)}: {e}')
            return {'CANCELLED'}
        names = os.path.splitext(self.filepath)[0] + ('.rnt' if self.filepath.lower().endswith('.rsc') else '.xrnt')
        is_level = not os.path.isfile(names)  # levels have no names file
        if not sk and not is_level:
            self.report({'WARNING'}, 'No skeleton found for ' + os.path.basename(self.filepath) + ': no armature, no weights, and hats sit at the feet. Put its .skel and .cr beside the bundle, or set Edit > Preferences > Add-ons > Red Dead Revolver > Character files to the folder with the game .skel / .cr files')
        else:
            self.report({'INFO'}, f'Imported {", ".join(o.name for o in obs)} with {os.path.basename(sk)}')
        return {'FINISHED'}


class OBJECT_OT_rdr_copy_weights(bpy.types.Operator):
    """Give the selected meshes the active mesh's bone weights (from the nearest point of its surface), then bind them
    to its armature: weight a new model by an imported character instead of painting it"""
    bl_idname = 'object.rdr_copy_weights'
    bl_label = 'Copy RDR Weights'
    bl_options = {'REGISTER', 'UNDO'}

    most: bpy.props.IntProperty(name='Bones a vertex', default=3, min=1, max=3,
                                description='The game blends three at most')

    @classmethod
    def poll(cls, context):
        src = context.active_object
        return (src is not None and src.type == 'MESH' and len(src.vertex_groups) > 0 and
                any(o is not src and o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        src = context.active_object
        targets = [o for o in context.selected_objects if o is not src and o.type == 'MESH']
        arm = src.find_armature()
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        with context.temp_override(active_object=src, object=src, selected_objects=[src] + targets,
                                   selected_editable_objects=[src] + targets):
            bpy.ops.object.data_transfer(use_reverse_transfer=False, data_type='VGROUP_WEIGHTS', use_create=True,
                                         vert_mapping='POLYINTERP_NEAREST', layers_select_src='ALL',
                                         layers_select_dst='NAME', mix_mode='REPLACE')
        for ob in targets:
            with context.temp_override(active_object=ob, object=ob, selected_objects=[ob],
                                       selected_editable_objects=[ob]):
                bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=self.most)
                bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL', lock_active=False)
            if arm is not None:
                mw = ob.matrix_world.copy()
                ob.parent = arm
                ob.matrix_world = mw
                mdf = next((md for md in ob.modifiers if md.type == 'ARMATURE'), None)
                if mdf is None:
                    mdf = ob.modifiers.new('Armature', 'ARMATURE')
                mdf.object = arm
        self.report({'INFO'}, f'Weights copied from {src.name} to {", ".join(o.name for o in targets)}' +
                    (f', bound to {arm.name}' if arm else ''))
        return {'FINISHED'}


class OBJECT_OT_rdr_auto_rig(bpy.types.Operator):
    """Rig the selected meshes to the active imported character's skeleton: fit their size, match its arms and legs
    to their pose (I, A or T pose), copy its weights, and put them in the game's rest pose bound to its armature"""
    bl_idname = 'object.rdr_auto_rig'
    bl_label = 'Auto Rig to RDR Skeleton'
    bl_options = {'REGISTER', 'UNDO'}

    fit: BoolProperty(name='Fit to the character', default=True,
                      description='Scale the model to the character\'s height and stand it where the character '
                                  'stands (the game\'s skeleton has fixed bone lengths)')
    most: bpy.props.IntProperty(name='Bones a vertex', default=3, min=1, max=3)
    arm_pose: EnumProperty(
        name="Model's arms", default='DETECT',
        items=[('DETECT', 'Find them', 'Find which way the arms point (their farthest points)'),
               ('I', 'I pose', 'Hanging down, as the game\'s characters'),
               ('A', 'A pose', 'Out to the side by the angle below'),
               ('T', 'T pose', 'Straight out to the side')])
    arm_angle: bpy.props.FloatProperty(name='A pose angle', default=45.0, min=0.0, max=90.0,
                                       description='Degrees from hanging straight down (an A pose is often 30 to 50)')

    def arm_degrees(self):
        return {'DETECT': None, 'I': 0.0, 'A': self.arm_angle, 'T': 90.0}[self.arm_pose]

    @staticmethod
    def arms_report(off):
        bad = [f'{"left" if k == "l" else "right"} arm {v} deg' for k, v in off.items() if v > 12]
        return ('. Not in the I pose after the rig: ' + ', '.join(bad) +
                ": set Model's arms to its pose (A pose and its angle) and run it again") if bad else ''

    @classmethod
    def poll(cls, context):
        src = context.active_object
        return (src is not None and src.type == 'MESH' and src.find_armature() is not None and
                any(o is not src and o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        from . import autorig
        src = context.active_object
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        targets, skipped, why = model_targets(context, src)
        if targets is None:
            self.report({'ERROR'}, why)
            return {'CANCELLED'}
        try:
            scale, turned = autorig.auto_rig(context, src, targets, self.fit, self.most, self.arm_degrees())
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        pose = ', '.join(f'{k} {v} deg' for k, v in turned.items()) or 'already in the rest pose'
        warn = self.arms_report(autorig.arm_check(src, src.find_armature(), targets))
        self.report({'WARNING'} if warn else {'INFO'},
                    f'Rigged {", ".join(o.name for o in targets)} (scaled {scale:.3f}; turned {pose}){warn}')
        return {'FINISHED'}


def model_targets(context, src):
    """The selected meshes to rig to src's character, without the character's own (its face and hat, which its
    import leaves selected), or None with the reason when they do not look like one model."""
    ref_arm = src.find_armature()
    bundle = src.get('rdr_bundle')
    picked, skipped = [], []
    for o in context.selected_objects:
        if o is src or o.type != 'MESH':
            continue
        if (ref_arm is not None and o.find_armature() is ref_arm) or (bundle and o.get('rdr_bundle') == bundle):
            skipped.append(o.name)
            continue
        picked.append(o)
    if not picked:
        return None, skipped, ('Select the model\'s meshes, then the imported character\'s body last (active)' +
                               (f'; left out as the character\'s own: {", ".join(skipped)}' if skipped else ''))
    from . import autorig
    import numpy as np
    co = np.concatenate([autorig.world_coords(o) for o in picked])
    lo, hi = co.min(0), co.max(0)
    height = hi[2] - lo[2]
    wide = max(hi[0] - lo[0], hi[1] - lo[1])
    if height <= 0 or wide > 1.4 * height:  # a T pose is about as wide as it is high
        return None, skipped, (f'The selected meshes span {wide:.2f} across but {height:.2f} high: they do not stand '
                               f'as one model ({", ".join(o.name for o in picked)}). Select only the model\'s parts')
    return picked, skipped, ''


class OBJECT_OT_rdr_make_skeleton(bpy.types.Operator):
    """Make a skeleton of the selected model's own proportions from the active imported character's: rig the model
    to it (as Auto Rig does), move the joints to fit the model (arm lengths, hip height, each joint centred in the
    model), and weight the model to the new skeleton in a new armature, which the export writes as the .skel"""
    bl_idname = 'object.rdr_make_skeleton'
    bl_label = 'Make RDR Skeleton for Model'
    bl_options = {'REGISTER', 'UNDO'}

    keep_size: BoolProperty(name="Keep the model's size", default=True,
                            description="The skeleton is made to the model's own height. Off: the model is scaled "
                                        "to the character's height and the skeleton keeps its height")
    mirror: BoolProperty(name='Symmetric', default=True, description='The left and right joints mirror each other')
    most: bpy.props.IntProperty(name='Bones a vertex', default=3, min=1, max=3)
    name: StringProperty(name='Armature name', description='Empty: <model>_skel')
    arm_pose: EnumProperty(
        name="Model's arms", default='DETECT',
        items=[('DETECT', 'Find them', 'Find which way the arms point (their farthest points)'),
               ('I', 'I pose', 'Hanging down, as the game\'s characters'),
               ('A', 'A pose', 'Out to the side by the angle below'),
               ('T', 'T pose', 'Straight out to the side')])
    arm_angle: bpy.props.FloatProperty(name='A pose angle', default=45.0, min=0.0, max=90.0,
                                       description='Degrees from hanging straight down (an A pose is often 30 to 50)')

    def arm_degrees(self):
        return {'DETECT': None, 'I': 0.0, 'A': self.arm_angle, 'T': 90.0}[self.arm_pose]

    @staticmethod
    def arms_report(off):
        bad = [f'{"left" if k == "l" else "right"} arm {v} deg' for k, v in off.items() if v > 12]
        return ('. Not in the I pose after the rig: ' + ', '.join(bad) +
                ": set Model's arms to its pose (A pose and its angle) and run it again") if bad else ''

    @classmethod
    def poll(cls, context):
        src = context.active_object
        return (src is not None and src.type == 'MESH' and src.find_armature() is not None and
                any(o is not src and o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        from . import skelfit
        src = context.active_object
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        targets, skipped, why = model_targets(context, src)
        if targets is None:
            self.report({'ERROR'}, why)
            return {'CANCELLED'}
        try:
            arm, notes = skelfit.make_skeleton(context, src, targets, self.keep_size, self.mirror, self.most,
                                               safe_name(self.name) if self.name.strip() else '',
                                               self.arm_degrees())
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        except Exception as e:  # stopped part way: say where, the model may be half done (Ctrl+Z)
            import traceback
            traceback.print_exc()
            where = traceback.extract_tb(e.__traceback__)[-1]
            self.report({'ERROR'}, f'Make RDR Skeleton stopped: {type(e).__name__}: {e} (in {where.name}, line '
                                   f'{where.lineno}). Press Ctrl+Z to undo what it did, and send this message')
            return {'CANCELLED'}
        # the new armature selected and active: Pose Mode moves the one the model is bound to, not the
        # character's in the same place
        for o in context.selected_objects:
            o.select_set(False)
        arm.select_set(True)
        arm.show_in_front = True
        context.view_layer.objects.active = arm
        arms =', '.join(f'{k[-1]} arm x{v}' for k, v in notes.items() if k.startswith('arm_'))
        arms += ''.join(f', {k[-1]} hand x{v}' for k, v in notes.items() if k.startswith('hand_'))
        arms += f', head x{notes["head"]}' if 'head' in notes else ''
        turned = ', '.join(f'{k} {v} deg' for k, v in notes['turned'].items()) or 'none'
        warn = self.arms_report(notes.get('arms_off', {}))
        sk_h, md_h = notes.get('skeleton_height', 0.0), notes.get('final_height', 0.0)
        if md_h > 0 and not 0.75 < sk_h / md_h < 1.1:
            warn += (f". The skeleton stands {sk_h:.2f} high (feet to head joint) against the model's {md_h:.2f}: "
                     'check the objects selected and their scale, and send this message')
        self.report({'WARNING'} if warn else {'INFO'},
                    f'{arm.name}: limbs turned to the I pose ({turned}), {arms or "arms kept"}, '
                    f'{notes["joints_measured"]} joints fitted, {notes["moved_cm"]} cm on average from '
                    f'{src.find_armature().name}; model {", ".join(o.name for o in targets)}, '
                    f'{notes.get("model_height", 0):.2f} high (scaled x{notes.get("scaled")} to fit)'
                    f'{"; left out as the character" + chr(39) + "s own: " + ", ".join(skipped) if skipped else ""}'
                    f'{warn or ". Move bones in Edit Mode if needed, then Update RDR Weights to Skeleton"}')
        return {'FINISHED'}


class OBJECT_OT_rdr_update_weights(bpy.types.Operator):
    """Weight the selected meshes to their armature again after its bones were moved: the active imported
    character's body bent to the armature's skeleton, its weights copied"""
    bl_idname = 'object.rdr_update_weights'
    bl_label = 'Update RDR Weights to Skeleton'
    bl_options = {'REGISTER', 'UNDO'}

    most: bpy.props.IntProperty(name='Bones a vertex', default=3, min=1, max=3)

    @classmethod
    def poll(cls, context):
        src = context.active_object
        return (src is not None and src.type == 'MESH' and src.find_armature() is not None and
                any(o is not src and o.type == 'MESH' and o.find_armature() is not None
                    for o in context.selected_objects))

    def execute(self, context):
        from . import skelfit
        src = context.active_object
        targets = [o for o in context.selected_objects if o is not src and o.type == 'MESH' and o.find_armature()]
        arm = targets[0].find_armature()
        if arm is src.find_armature():
            self.report({'ERROR'}, f"{targets[0].name} is bound to {src.name}'s own armature: nothing to update")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            skelfit.reweight(context, src, targets, arm, self.most)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        skelfit.bind(targets, arm)
        self.report({'INFO'}, f'Weights of {", ".join(o.name for o in targets)} updated to {arm.name}')
        return {'FINISHED'}


class EXPORT_OT_rdr_skel(bpy.types.Operator, ExportHelper):
    """Write the active armature (an imported or made RDR skeleton) as a .skel, its bones where they are"""
    bl_idname = 'export_scene.rdr_skel'
    bl_label = 'Export RDR Skeleton'
    filename_ext = '.skel'
    filter_glob: StringProperty(default='*.skel', options={'HIDDEN'})

    def execute(self, context):
        ob = context.active_object
        arm = ob if ob is not None and ob.type == 'ARMATURE' else (ob.find_armature() if ob is not None else None)
        if arm is None:
            self.report({'ERROR'}, 'Select the armature (or a mesh bound to it)')
            return {'CANCELLED'}
        sk = skeleton_from_armature(arm)
        if sk is None:
            self.report({'ERROR'}, f"{arm.name} was not imported from a .skel, so its bones' channels are unknown")
            return {'CANCELLED'}
        with open(self.filepath, 'w', newline='') as f:
            f.write(skel.write(sk))
        self.report({'INFO'}, f'{len(sk.bones)} bones written to {self.filepath}')
        return {'FINISHED'}


# ----------------------------------------------------------------------------------------------------------------
# export

def loop_normals(me):
    if hasattr(me, 'corner_normals'):  # Blender 4.1 on
        return [n.vector[:] for n in me.corner_normals]
    me.calc_normals_split()
    return [lp.normal[:] for lp in me.loops]


def principled(bmat):
    if bmat is None or not bmat.use_nodes:
        return None
    for n in bmat.node_tree.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return n
    return None


def upstream_image(socket, seen=None):
    """The first image texture feeding a node input, through any nodes between (mixes, color ramps, ...)."""
    seen = seen if seen is not None else set()
    for link in socket.links:
        node = link.from_node
        if node.name in seen:
            continue
        seen.add(node.name)
        if node.type == 'TEX_IMAGE' and node.image:
            return node.image
        for inp in node.inputs:
            found = upstream_image(inp, seen)
            if found:
                return found
    return None


COLOR_INPUTS = ('Base Color', 'Color')  # Principled, Diffuse / Emission / most others


def surface_shader(bmat):
    """The shader the material's active output draws."""
    nodes = bmat.node_tree.nodes
    outs = [n for n in nodes if n.type == 'OUTPUT_MATERIAL']
    out = next((n for n in outs if n.is_active_output), outs[0] if outs else None)
    if out is None or not out.inputs['Surface'].links:
        return None
    return out.inputs['Surface'].links[0].from_node


def shader_image(node, seen):
    """The image on a shader's color, looking inside Mix / Add shaders."""
    if node is None or node.name in seen:
        return None
    seen.add(node.name)
    for key in COLOR_INPUTS:
        if key in node.inputs:
            found = upstream_image(node.inputs[key])
            if found:
                return found
    for inp in node.inputs:  # Mix / Add shader: the shaders it mixes
        if inp.type == 'SHADER':
            for link in inp.links:
                found = shader_image(link.from_node, seen)
                if found:
                    return found
    return None


def material_image(bmat):
    """The image a material shows: the one on the color of the shader its output draws (Principled, Diffuse, a Mix
    of them...), else the first image node that has pixels. A material can hold more image nodes (normal, roughness
    or specular maps, leftovers); the game takes one texture, its color."""
    if bmat is None or not bmat.use_nodes:
        return None
    found = shader_image(surface_shader(bmat), set())
    if found:
        return found
    bsdf = principled(bmat)
    if bsdf and 'Base Color' in bsdf.inputs:
        found = upstream_image(bsdf.inputs['Base Color'])
        if found:
            return found
    images = [n.image for n in bmat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
    return next((i for i in images if image_has_pixels(i)), images[0] if images else None)


def image_has_pixels(image):
    if image is None:
        return False
    if image.packed_file or image.source == 'GENERATED':
        return True
    return os.path.isfile(bpy.path.abspath(image.filepath)) or image.has_data


def shine(bmat):
    """The game's shininess, its material's specular color: the shader's specular level, less its roughness.
    Shipped materials have 0 on almost everything and 0.5 to 1 on the shiny ones."""
    bsdf = principled(bmat)
    if bsdf is None:
        return None
    level = None
    for key in ('Specular IOR Level', 'Specular'):  # Blender 4.0 on, before 4.0
        if key in bsdf.inputs:
            level = float(bsdf.inputs[key].default_value)
            break
    if level is None:
        return None
    rough = float(bsdf.inputs['Roughness'].default_value) if 'Roughness' in bsdf.inputs else 0.5
    if abs(level - 0.5) < 1e-6 and abs(rough - 0.5) < 1e-6:
        # Blender's untouched defaults (a new material, or one from another format): nobody asked for a shine,
        # and writing it gave the model a gloss the game's own characters do not have
        return 0.0
    return max(0.0, min(1.0, level * (1.0 - rough) * 2.0))


def material_textures(bmat):
    """The game texture names a material uses: the ones it was imported with, else its image's name."""
    if bmat is None:
        return []
    image = material_image(bmat)
    names = [t for t in str(bmat.get('rdr_textures', '')).split(';') if t]
    if image is not None and (not names or image.get('rdr_texture') not in (None, names[0])):
        # the image shown wins over a name remembered from an import the material no longer shows
        names = [image.get('rdr_texture') or os.path.splitext(image.name)[0]]
    if _SOLID_TWINS and names and names[0].lower() in _SOLID_TWINS and not material_uses_alpha(bmat):
        # a picture this level draws see-through on some meshes and solid on others: the solid ones take a twin of
        # it written without alpha (<name>_s), the see-through ones keep it with its alpha
        stem, ext = os.path.splitext(names[0])
        names = [stem + '_s' + ext] + names[1:]
    return [safe_name(t) for t in names]


_SOLID_TWINS = set()  # set during a level export: texture names its materials use both see-through and solid


def material_of(bmat):
    if bmat is None:
        return mod.Material(name='default')
    out = mod.Material(name=safe_name(re.sub(r'\.\d{3}$', '', bmat.name)), textures=material_textures(bmat))
    out.illum = int(bmat.get('rdr_illum', 1))
    for key, attr in (('rdr_ambient', 'ambient'), ('rdr_diffuse', 'diffuse'), ('rdr_specular', 'specular')):
        if key in bmat:
            setattr(out, attr, tuple(float(x) for x in bmat[key]))
    if 'rdr_specular' not in bmat:
        s = shine(bmat)
        if s is not None:
            out.specular = (s, s, s, 1.0)
    for pair in str(bmat.get('rdr_params', '')).split(';'):
        if '=' in pair:
            k, v = pair.split('=', 1)
            out.params.append(mod.Param(mod.PARAM_FLOAT, safe_name(k), float(v)))
    return out


def skeleton_from_armature(arm):
    """The armature as a .skel: the .skel it was imported from (its bones, their order and channels), each bone at
    the armature's bone head, so bones moved in Edit Mode (or fitted by Make RDR Skeleton) go to the game."""
    path = arm.get('rdr_skel_path', '')
    if not os.path.isfile(path):
        return None
    sk = skel.load(path)
    aw = arm.matrix_world
    for b in sk.bones:
        bb = arm.data.bones.get(b.name)
        if bb is not None:
            b.position = tuple(round(v, 6) for v in to_game(aw @ bb.head_local))
    for b in sk.bones:
        p = sk.bones[b.parent].position if b.parent >= 0 else (0.0, 0.0, 0.0)
        b.offset = tuple(b.position[k] - p[k] for k in range(3))
    return sk


def skeleton_moved(sk, path):
    """How far (game units) sk's bones are from the .skel at path, at most; inf when the bones differ."""
    try:
        ref = skel.load(path)
    except OSError:
        return float('inf')
    if [b.name for b in ref.bones] != [b.name for b in sk.bones]:
        return float('inf')
    return max(max(abs(a.position[k] - b.position[k]) for k in range(3)) for a, b in zip(sk.bones, ref.bones))


def export_skeleton(obs, skeleton_path):
    """The skeleton the export binds to: the given .skel, else the armature's (its bones where they are now)."""
    if skeleton_path and os.path.isfile(skeleton_path):
        return skel.load(skeleton_path)
    for ob in obs:
        arm = ob.find_armature()
        if arm is not None:
            sk = skeleton_from_armature(arm)
            if sk is not None:
                return sk
    return None


def hat_bone(model_path, extra_dirs=()):
    """The bone the game hangs a character's hat from: HatBone in its .swt (SwatCreatureType; HatOffset is 0 0 0 on
    every shipped one). Most say head; np3, twg, tw7 and mtwg sling it on their back (spine_02), ani on hat01, own07
    carries it (wrist_r). '' when no .swt is found. The .swt is looked for under the model's code, then under any
    character whose .cr renders that model."""
    code = model_code(os.path.splitext(os.path.basename(model_path))[0].lower())
    if code.endswith('_lods'):
        code = code[:-5]
    dirs = [os.path.dirname(model_path)] + [d for d in list(extra_dirs) + [character_dir()] if d]
    dirs = [d for d in dict.fromkeys(dirs) if os.path.isdir(d)]

    def read(name):
        for d in dirs:
            p = os.path.join(d, name + '.swt')
            if os.path.isfile(p):
                m = re.search(r'^\s*HatBone\s+(\S+)', open(p, errors='ignore').read(), re.M)
                if m:
                    return m.group(1)
        return ''
    found = read(code)
    if found:
        return found
    for d in dirs:
        for name in sorted(os.listdir(d)):
            if not name.lower().endswith('.cr'):
                continue
            try:
                text = open(os.path.join(d, name), errors='ignore').read()
            except OSError:
                continue
            render = re.search(r'FileNameRender\s+(\S+)', text)
            if render and render.group(1).lower() == code:
                found = read(name[:-3])
                if found:
                    return found
    return ''


def stored_attach_bone(obs, default):
    """The bone an imported hat came in on (its rdr_attach_bone), when the export leaves the attach bone at head."""
    if default != 'head':
        return default
    return next((str(o['rdr_attach_bone']) for o in obs if o.get('rdr_attach_bone')), default)


def is_attachment(path):
    """A rigid part in head-local space, hung on the head bone: a hat, a face, or one of a body's several heads (Sev's
    sev_hd1 .. sev_hd7, which came in at the feet when only hats and faces counted)."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return stem.startswith('hat_') or '_face' in stem or re.search(r'_hd\d+(_|$)', stem) is not None


def export_matrix(ob, keep_location, anchor=None):
    """The object's transform as exported: its rotation and scale, and its place in the scene only when asked (a
    replaced prop or a character is drawn where the game puts it, from its own origin). Meshes combined into one
    model keep their places among themselves: they are measured from the anchor (the active object's origin)."""
    mw = ob.matrix_world.copy()
    if keep_location:
        return mw
    if anchor is not None:
        mw.translation = mw.translation - anchor
    else:
        mw.translation = (0.0, 0.0, 0.0)
    return mw


def export_model(context, path, obs, version, mode, skeleton_path, attach_bone='', keep_location=False,
                 anchor=None, blended=True):
    """attach_bone: a hat or face, one matrix, positions relative to that bone (as the shipped ones are to the head).
    blended: each vertex follows up to three bones by its group weights (the format's reskins); off, only its
    strongest bone."""
    sk = export_skeleton(obs, skeleton_path)
    names = {b.name: i for i, b in enumerate(sk.bones)} if sk else {}
    relative = bone_relative(mode, path)
    if attach_bone and sk and sk.index(attach_bone) < 0:
        raise mod.FormatError(f'the skeleton has no bone {attach_bone}')
    if relative and not sk:
        raise mod.FormatError('a bone relative (.mod) export needs a skeleton: pick a .skel or bind to an imported '
                              'armature')
    triangles, materials, mat_index = [], [], {}
    depsgraph = context.evaluated_depsgraph_get()
    for ob in obs:
        ev = ob.evaluated_get(depsgraph)
        # the export reads the mesh before the armature poses it: bind pose
        arm_mods = [md for md in ob.modifiers if md.type == 'ARMATURE' and md.show_viewport]
        for md in arm_mods:
            md.show_viewport = False
        try:
            depsgraph.update()
            ev = ob.evaluated_get(depsgraph)
            me = ev.to_mesh()
            me.calc_loop_triangles()
            normals = loop_normals(me)
            mw = export_matrix(ob, keep_location, anchor)
            nm = mw.to_3x3().inverted_safe().transposed()
            mirrored = mw.to_3x3().determinant() < 0
            uv1, uv2 = export_uv_layers(me)
            col = me.color_attributes.active_color if hasattr(me.color_attributes, 'active_color') else None
            if col is None and len(me.color_attributes):
                col = me.color_attributes[0]
            group_bone = {g.index: names.get(g.name, -1) for g in ob.vertex_groups}
            vbone, vblend = [], []
            for v in me.vertices:
                # up to three bones a vertex, as the game blends them (weights under 1% dropped)
                ws = {}
                for g in v.groups:
                    b = group_bone.get(g.group, -1)
                    if b >= 0 and g.weight > 0:
                        ws[b] = ws.get(b, 0.0) + g.weight
                best, blend = builder.weights_to_blend(ws) if blended else (
                    max(ws, key=ws.get) if ws else 0, ())
                vbone.append(best)
                vblend.append(blend)
            slots = []
            for slot in ob.material_slots or [None]:
                bmat = slot.material if slot else None
                key = bmat.name if bmat else ''
                if key not in mat_index:
                    mat_index[key] = len(materials)
                    materials.append(material_of(bmat))
                slots.append(mat_index[key])
            for tri in me.loop_triangles:
                cs = []
                # the axis change is a rotation, so Blender's order is the game's; an object whose own transform
                # mirrors (a negative scale) turns its faces over, and reversing turns them back
                order = zip(reversed(tri.loops), reversed(tri.vertices)) if mirrored else zip(tri.loops, tri.vertices)
                for li, vi in order:
                    p = mw @ me.vertices[vi].co
                    n = (nm @ mathutils.Vector(normals[li])).normalized()
                    c = (1.0, 1.0, 1.0, 1.0)
                    if col is not None:
                        c = tuple(col.data[li if col.domain == 'CORNER' else vi].color)
                    cs.append(builder.Corner(
                        position=to_game(p), normal=to_game(n),
                        color=c,
                        uv1=uv_flip(uv1.data[li].uv) if uv1 else (0.0, 0.0),
                        uv2=uv_flip(uv2.data[li].uv) if uv2 else None,
                        bone=vbone[vi], blend=vblend[vi]))
                mi = slots[tri.material_index] if tri.material_index < len(slots) else slots[0]
                triangles.append(builder.Triangle(mi, tuple(cs)))
            ev.to_mesh_clear()
        finally:
            for md in arm_mods:
                md.show_viewport = True
    if not triangles:
        raise mod.FormatError('nothing to export: select mesh objects with faces')
    if attach_bone:
        for t in triangles:
            for c in t.corners:
                c.bone = 0
                c.blend = ()
        anchor = [sk.bones[sk.index(attach_bone)].position] if sk else [(0.0, 0.0, 0.0)]
        opts = builder.BuildOptions(version=version, bone_relative=sk is not None,
                                    bone_positions=anchor, bone_count=1)
    else:
        opts = builder.BuildOptions(version=version, bone_relative=relative,
                                    bone_positions=[b.position for b in sk.bones] if sk else [],
                                    bone_count=len(sk.bones) if sk else None)
    # one name a material: two Blender materials that differ only by .001 would otherwise share a name in the game
    used = {}
    for mat in materials:
        n = used.get(mat.name, 0)
        used[mat.name] = n + 1
        if n:
            mat.name = f'{mat.name}_{n + 1}'
    model = builder.build(triangles, materials, opts)
    mod.save(model, path)
    return model


def textures_without_images(obs):
    """Materials whose texture has no image to make it from: (material, texture). Unless the game has that texture,
    it draws none of their triangles."""
    out = []
    for ob in obs:
        for slot in ob.material_slots:
            bmat = slot.material
            names = material_textures(bmat)
            if names and not image_has_pixels(material_image(bmat)):
                out.append((bmat.name, names[0]))
    return out


def flipped_neighbour_share(model):
    """The share of shared edges whose two faces run it the same way: one of them is turned over, so the game culls
    it. Shipped models have 0%. A mesh brought in with strips cut into triangles without alternating their winding
    has every other strip triangle turned over."""
    from collections import defaultdict
    edges = defaultdict(list)
    for t in builder.triangles_of(model)[0]:
        k = [builder._q(c.position, 5) for c in t.corners]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            edges[frozenset((k[a], k[b]))].append((k[a], k[b]))
    shared = [v for v in edges.values() if len(v) == 2]
    same = sum(1 for (a, _), (c, _) in shared if a == c)
    return same / len(shared) if shared else 0.0


def inward_share(model):
    """The share of triangles that face away from their own normals: the game culls those, so they look missing.
    Over the shipped models it is 2.5%."""
    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    total = inward = 0
    for t in builder.triangles_of(model)[0]:
        p = [c.position for c in t.corners]
        u, v = sub(p[1], p[0]), sub(p[2], p[0])
        fn = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        n = [sum(c.normal[k] for c in t.corners) for k in range(3)]
        total += 1
        inward += fn[0] * n[0] + fn[1] * n[1] + fn[2] * n[2] < 0
    return inward / total if total else 0.0


class EXPORT_OT_rdr_model(bpy.types.Operator, ExportHelper):
    """Export the selected meshes as a Red Dead Revolver .mod / .xmod model"""
    bl_idname = 'export_scene.rdr_model'
    bl_label = 'Export RDR Model'

    filename_ext = '.xmod'
    filter_glob: StringProperty(default='*.mod;*.xmod', options={'HIDDEN'})
    version: EnumProperty(name='Version', items=VERSION_ITEMS, default='2.12')
    mode: EnumProperty(name='Positions', items=MODE_ITEMS, default='AUTO')
    skeleton: StringProperty(name='Skeleton (.skel)', description='Empty uses the armature it was imported with',
                             subtype='FILE_PATH')
    attach: EnumProperty(name='Hat / face', items=[
        ('AUTO', 'From the name', 'hat_* and *_face files: one matrix, relative to the attach bone'),
        ('YES', 'Attached', 'One matrix, relative to the attach bone'),
        ('NO', 'Skinned', 'A matrix for every bone it uses')], default='AUTO')
    attach_bone: StringProperty(name='Attach bone', default='head')
    keep_location: BoolProperty(name='Keep scene position', default=False,
                                description='Off: each object exports from its own origin (rotation and scale still '
                                            'apply), as a replaced prop or character should be')
    selected_only: BoolProperty(name='Selected only', default=True)
    weights: BoolProperty(name='Blend weights', default=True,
                          description='Each vertex follows up to three bones by its vertex group weights, as the '
                                      'game characters bend at the joints. Off: only its strongest bone')

    def check(self, context):
        # keep .mod when the user typed it
        if self.filepath.lower().endswith('.mod'):
            self.filename_ext = '.mod'
        elif self.filepath.lower().endswith('.xmod'):
            self.filename_ext = '.xmod'
        return super().check(context)

    def execute(self, context):
        obs = [o for o in (context.selected_objects if self.selected_only else context.scene.objects)
               if o.type == 'MESH']
        if not obs and context.active_object and context.active_object.type == 'MESH':
            obs = [context.active_object]
        try:
            attached = self.attach == 'YES' or (self.attach == 'AUTO' and is_attachment(self.filepath))
            m = export_model(context, self.filepath, obs, self.version, self.mode, bpy.path.abspath(self.skeleton),
                             stored_attach_bone(obs, self.attach_bone) if attached else '', self.keep_location,
                             blended=self.weights)
        except mod.FormatError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        npk = sum(1 for _ in m.packets())
        lo = [min(p[k] for p in m.positions) for k in range(3)]
        hi = [max(p[k] for p in m.positions) for k in range(3)]
        size = ' x '.join(f'{hi[k] - lo[k]:.2f}' for k in range(3))
        centre = ', '.join(f'{(hi[k] + lo[k]) / 2:.2f}' for k in range(3))
        self.report({'INFO'}, f'Wrote {os.path.basename(self.filepath)}: {len(m.positions)} positions, '
                              f'{m.header_totals[1]} triangles, {npk} packets, version {m.version}, '
                              f'size {size} (game x y z) around {centre}')
        flipped = flipped_neighbour_share(m)
        if flipped > 0.05:
            self.report({'WARNING'}, f'{flipped:.0%} of neighbouring faces point opposite ways, so the game will hide '
                                     'about that many triangles: in Edit Mode select all and Mesh > Normals > '
                                     'Recalculate Outside (Shift+N), then export again')
        lost = textures_without_images(obs)
        if lost:
            self.report({'WARNING'}, 'No image for: ' + ', '.join(f'{t} ({mn})' for mn, t in lost) +
                        '. The game draws nothing where it cannot find a texture: give these materials an image on '
                        'their Base Color, or make sure the game has those textures')
        share = inward_share(m)
        if share > 0.25:
            self.report({'WARNING'}, f'{share:.0%} of the triangles face inward (away from their normals), so the '
                                     'game will hide them: in Edit Mode select all and Mesh > Normals > Recalculate '
                                     'Outside, then export again')
        return {'FINISHED'}


# ----------------------------------------------------------------------------------------------------------------
# folder export: every selected mesh its own model, every texture its materials use beside them

PLATFORMS = {'XBOX': ('.xmod', '.xtex', 'xbox'), 'PS2': ('.mod', '.tex', 'ps2')}
TEXTURE_ITEMS = [('AUTO', 'As the game does', 'Xbox DXT1, DXT5 with alpha; PS2 an 8 bit palette'),
                 ('DXT1', 'DXT1', 'Xbox, no alpha'), ('DXT5', 'DXT5', 'Xbox, with alpha'),
                 ('RGBA8888', 'RGBA 8888', 'Uncompressed'), ('P8', '8 bit palette', 'PS2, 256 colors')]


def model_name(ob):
    """The model's file name from the object's: Blender's .001 copies dropped, spaces made _."""
    return safe_name(re.sub(r'\.\d{3}$', '', ob.name))


def export_textures(obs, folder, platform, kind, mips, write=True, collect=None, notes=None):
    """Each texture the objects' materials use, once, as the platform's texture file (when write). collect: a dict
    given gets each texture's pixels by name (for a bundle: an image without its picture is found again or made the
    material's flat color, and its sides powers of two; see texfix). notes: a list given what was fixed.
    Returns (written, missing)."""
    from . import texfix
    notes = notes if notes is not None else []
    dirs = texfix.search_dirs(folder, character_dir())
    _, ext, plat = PLATFORMS[platform]
    types = {'DXT1': tex.DXT1, 'DXT5': tex.DXT5, 'RGBA8888': tex.RGBA8888, 'P8': None}
    written, missing, seen = [], [], set()
    for ob in obs:
        for slot in ob.material_slots:
            bmat = slot.material
            for name in material_textures(bmat)[:1]:
                if name in seen:
                    continue
                seen.add(name)
                image = material_image(bmat)
                if image is None:
                    missing.append(name)
                    continue
                if collect is None and not texfix.has_picture(image):
                    # loose texture files only: an image found again is written, one that is not is left to the
                    # game's own texture of that name
                    found = texfix.recover(image, dirs)
                    if not found:
                        missing.append(name)
                        continue
                    notes.append(f'{name}: its image had no picture: loaded {found} and packed it into the .blend')
                pixels = texfix.pixels_for(image, bmat, name, dirs, notes, texture_pixels, bundle=collect is not None)
                if collect is not None:
                    collect[name] = pixels
                if not write:
                    continue
                t = types.get(kind)
                if kind == 'P8':
                    t = tex.PA8 if tex.has_alpha(pixels) else tex.P8
                data = tex.encode(pixels, t, mips=mips, platform=plat)
                with open(os.path.join(folder, name + ext), 'wb') as f:
                    f.write(data)
                written.append(name + ext)
    return written, missing


def joined_copy(context, obs, lead):
    """The meshes joined into one object, as Ctrl+J would join them into lead, from copies: the scene keeps its
    objects. Each copy carries its mesh as shown (modifiers applied, the armature's pose left off) and its vertex
    groups; lead's copy keeps lead's place, parent and armature. Remove it with remove_copy."""
    depsgraph = context.evaluated_depsgraph_get()
    copies = []
    made = []  # every mesh made here: the join leaves the others' meshes behind, unused
    for ob in obs:
        arm_mods = [md for md in ob.modifiers if md.type == 'ARMATURE' and md.show_viewport]
        for md in arm_mods:
            md.show_viewport = False
        try:
            depsgraph.update()
            me = bpy.data.meshes.new_from_object(ob.evaluated_get(depsgraph), preserve_all_data_layers=True,
                                                 depsgraph=depsgraph)
        finally:
            for md in arm_mods:
                md.show_viewport = True
        made.append(me.name)
        cp = ob.copy()
        cp.data = me
        for md in list(cp.modifiers):
            if md.type != 'ARMATURE':
                cp.modifiers.remove(md)  # already in the mesh
        context.scene.collection.objects.link(cp)
        copies.append(cp)
    head = copies[obs.index(lead)]
    if len(copies) > 1:
        with context.temp_override(active_object=head, object=head, selected_objects=copies,
                                   selected_editable_objects=copies):
            bpy.ops.object.join()
    head['rdr_made_meshes'] = made
    return head


def remove_copy(ob):
    made = list(ob.get('rdr_made_meshes', []))
    bpy.data.objects.remove(ob, do_unlink=True)
    for name in made:
        me = bpy.data.meshes.get(name)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


class EXPORT_OT_rdr_folder(bpy.types.Operator):
    """Export into a folder: each selected mesh as an .xmod / .mod with its textures, or a character or level bundle
    (.xrsc), as Bundle picks"""
    bl_idname = 'export_scene.rdr_folder'
    bl_label = 'Export RDR Folder'

    directory: StringProperty(subtype='DIR_PATH')
    filter_folder: BoolProperty(default=True, options={'HIDDEN'})
    platform: EnumProperty(name='Platform', items=[('XBOX', 'Xbox (.xmod, .xtex)', ''),
                                                   ('PS2', 'PS2 (.mod, .tex)', '')], default='XBOX')
    version: EnumProperty(name='Version', items=VERSION_ITEMS, default='2.12')
    textures: BoolProperty(name='Textures', default=True)
    texture_kind: EnumProperty(name='Texture format', items=TEXTURE_ITEMS, default='AUTO')
    mips: BoolProperty(name='Mipmaps', default=True)
    skeleton: StringProperty(name='Skeleton (.skel)', description='Empty uses the armature each mesh is bound to',
                             subtype='FILE_PATH')
    attach_bone: StringProperty(name='Hats / faces attach to', default='head')
    keep_location: BoolProperty(name='Keep scene position', default=False)
    weights: BoolProperty(name='Blend weights', default=True,
                          description='Each vertex follows up to three bones by its vertex group weights, as the '
                                      'game characters bend at the joints. Off: only its strongest bone')
    join: BoolProperty(name='Join into one model', default=True,
                       description='Join the selected meshes into one model (as Ctrl+J would, on copies: the scene is '
                                   'left as it is). Off: a model per mesh, each named after its object')
    combine_as: StringProperty(name='Model name',
                               description='The joined model\'s file name, as the game names the model it replaces '
                                           '(bottle, aka_lod_01, ...). Empty: the active object\'s name, or with a '
                                           'character bundle <character>_lod_01')
    bundle_type: EnumProperty(
        name='Bundle', default='NONE',
        items=[('NONE', 'None', 'Only the models and textures'),
               ('CHARACTER', 'Character (.xrsc / .rsc)', 'Also <name>_lods.xrsc and .xrnt (PS2: .rsc and .rnt), the bundle the game loads a '
                                                  'character from'),
               ('LEVEL', 'Level (.xrsc / .rsc)', 'The level these meshes were imported from (Xbox .xrsc or PS2 .rsc: the same platform is written), written again with the edits: '
                                          'edited meshes compiled in place, new meshes and textures added, deleted '
                                          'meshes emptied, the rest kept as it was')])
    bundle: StringProperty(name='Character',
                           description='The character the bundle is for (aka makes aka_lods). The models go in as '
                                       'named: <name>_lod_01 is required, <name>_lod_02 (far) and hat_<name>_lod_01 '
                                       'are optional. Its textures go in as 256 color palettes')
    copy_from: StringProperty(name='Copy files from',
                              description='A new character slot: the existing character (aka, bfl, ...) whose files '
                                          '(.cr, .skel, .dam, .hot, .msd, .rep, .sphs, .swt, and .ars .tail .acc when '
                                          'it has them) are copied under the new name, its .cr loading the new '
                                          'name\'s bundle and skeleton. Pick the one the model is rigged to. Empty: '
                                          'replace the character named above, no files copied')
    level_source: StringProperty(name='Level bundle', subtype='FILE_PATH',
                                 description='The lvl_<name>.xrsc the level was imported from. Empty: the one the '
                                             'scene\'s level meshes came from -- or, when no level was imported, a '
                                             'brand-new level named by "Level name" (from no level bundle)')
    level_texture_size: EnumProperty(
        name='New texture size', default='256',
        description='The largest side of a texture added to a level (the shipped levels use 64 to 256, rarely 512): '
                    'the game holds a level in a fixed amount of memory',
        items=[('128', '128', ''), ('256', '256', ''), ('512', '512', ''), ('1024', '1024', '')])
    level_platform: EnumProperty(
        name='Export as', default='PS2',
        description='The platform the level is written for, whichever it was imported from. For the other platform '
                    'the level is built over that platform\'s own copy of it (their chunks are numbered differently): '
                    'read from the unedited game set below, or the bundle picked under it',
        items=[('PS2', '.rsc (PS2)', 'lvl_<name>.rsc and .znes, for the PS2 Mod Builder'),
               ('XBOX', '.xrsc (Xbox)', 'lvl_<name>.xrsc and .xznes, for the recomp\'s mods folder'),
               ('BOTH', 'Both', 'Both, each into a folder of its own (PS2, Xbox): lvl_<name>.rsc + .znes for the PS2 and '
                                'lvl_<name>.xrsc + .xznes for the Xbox, each built for its own game. Import both into '
                                'the RDR Modding Studio: it uses each as it is, nothing converted')])
    level_target: StringProperty(name='Other platform\'s bundle', subtype='FILE_PATH',
                                 description='Writing the level for the platform it was not imported from: that '
                                             'platform\'s lvl_<name>.rsc / .xrsc, with its zone files beside it. Empty: '
                                             'looked for beside the imported bundle')
    level_mode: EnumProperty(
        name='Export for', default='SINGLE',
        description='Singleplayer: one level. Showdown: two levels from the scene, lvl_<name>2 (lvls_m2, 2 players) and '
                    'lvl_<name>4 (lvls_m4, 3 and 4 players), each in its own folder with Showdown spawns',
        items=[('SINGLE', 'Singleplayer', 'One level, under its own name or the Export as level name'),
               ('SHOWDOWN', 'Showdown', 'Two levels: <name>2 and <name>4 (the 2 and 4 player archives)')])
    level_rename: StringProperty(
        name='Export as level', update=lambda self, context: _level_name_update(self, context),
        description='Write the scene as another level (lvl_ranch2, lvl_bridge2 ...): the level it was imported from, '
                    'with its geometry, collision, paths, volumes, spawns, lights and shadows, renamed to this one, '
                    'into a folder of that name. That level keeps its own missions (enemies, scripts, duels, films). '
                    'Put the folder\'s files into that level\'s .dat folder. Empty: the level keeps its own name')
    level_fit: BoolProperty(name="Fit the game's memory", default=True,
                            description='Keep the level as big as the shipped ones (about 4 MB): new meshes, collision '
                                        'and textures past that are exported simplified (Decimate) and halved, which '
                                        'can warp shapes and smear textures. Off: exported as they are -- a level much '
                                        'bigger than the shipped ones may not load ("Heap overrun"). Meshes too big for '
                                        'one piece and collision too big for one bound are cut up either way')
    level_fit_xbox: BoolProperty(name='Fit the Xbox too', default=False,
                                 description='Off: the Xbox .xrsc keeps every face and full-size texture (the Xbox '
                                             'holds more than the PS2; the largest it ships is 4.1 MB, how far past '
                                             'that it goes is being tested). On: it is fitted as the PS2 one is')
    level_collision: BoolProperty(name='Auto collision generator', default=True,
                                  description='On: collision is generated from the new meshes, so players, enemies, '
                                              'horses, bullets and the camera stop on them (with Simplify: welded, '
                                              'ramps over steps and curbs, bushes as blocks). Off: none is generated '
                                              '-- only meshes named <name>_col or col_<name> collide (collision only, '
                                              'not drawn); make the rest with the Studio Collision creator. An '
                                              'export writes the level collision anew, so collision added in the '
                                              'Studio is replaced by the next export')
    level_fit_ask: BoolProperty(
        name='Ask before simplifying', default=True,
        description='When the new meshes are more than the level holds, stop and show how much room there is and '
                    'how far over, then Decimate them to make room or export them as they are, as you choose')
    level_mesh_fit_off: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    level_merge_xbox: StringProperty(default='', options={'HIDDEN', 'SKIP_SAVE'})
    level_two_sided: BoolProperty(
        name='Walls from both sides (Xbox)', default=False,
        description='The Xbox level draws each wall from both sides: a model made of single panels (a building '
                    'seen only from outside in the game it came from) shows nothing from inside otherwise -- the game '
                    'draws a face from its front only. Much more mesh (a mansion level: 9 MB to 12 MB, untested '
                    'whether the Xbox holds that). Not on the PS2 (it has not the room)')
    level_collision_simplify: BoolProperty(
        name='Simplify generated collision', default=True,
        description='Collision made from cleaned-up copies of the meshes, far lighter on the game: seams welded, '
                    'small loose parts (under half a metre: trims, ornaments, leaves) left out, and flat walls and '
                    'floors merged into a few big faces -- no shape lost where it matters. Decimate only if it is '
                    'still more than a level holds. Off: every face of the meshes collides')
    remove_deleted: BoolProperty(name='Remove deleted meshes', default=True,
                                 description='Meshes of the level no longer in the scene draw nothing in the game')

    def draw(self, context):
        lay = self.layout
        if self.bundle_type != 'LEVEL':
            lay.prop(self, 'platform')
        lay.prop(self, 'bundle_type')
        if self.bundle_type == 'LEVEL':
            lay.label(text='Export as:')
            lay.row().prop(self, 'level_platform', expand=True)
            lay.prop(self, 'level_source')
            lay.row().prop(self, 'level_mode', expand=True)
            imported = any(o.get('rdr_chunk') and os.path.basename(str(o.get('rdr_bundle', ''))).lower()
                           .startswith('lvl_') for o in context.scene.objects)
            if not imported and not self.level_source.strip():
                lay.label(text='New level (from no level bundle)', icon='ADD')
                lay.prop(self, 'level_rename', text='Level name' if self.level_mode == 'SINGLE' else 'Map name (no 2 / 4)')
            else:
                lay.prop(self, 'level_rename', text='Export as level' if self.level_mode == 'SINGLE' else 'Map name (no 2 / 4)')
            problem = level_id_problem(self.level_rename, self.level_mode == 'SHOWDOWN')
            col = lay.column(align=True)
            col.scale_y = 0.8
            if problem:
                col.label(text=problem, icon='ERROR')
            elif self.level_mode == 'SHOWDOWN':
                col.label(text='Showdown map: a level id of up to 7 characters (lvl_ + 7; the 2 / 4 is added)', icon='INFO')
            else:
                col.label(text='Single player level: a level id of up to 8 characters (lvl_ + 8)', icon='INFO')
            prefs = addon_prefs()
            if prefs is not None:
                box = lay.box()
                box.label(text='Unedited game, for the other platform:')
                if self.level_platform == 'BOTH':
                    box.prop(prefs, 'ps2_reference', text='PS2')
                    box.prop(prefs, 'xbox_reference', text='Xbox')
                else:
                    box.prop(prefs, 'ps2_reference' if self.level_platform == 'PS2' else 'xbox_reference', text='')
                box.prop(self, 'level_target', text='or its bundle')
            lay.prop(self, 'level_texture_size')
            lay.prop(self, 'level_fit')
            if self.level_fit:
                row = lay.row()
                row.separator(factor=2.0)
                row.prop(self, 'level_fit_ask')
            if self.level_platform != 'PS2':
                lay.prop(self, 'level_fit_xbox')
            lay.prop(self, 'level_collision')
            if self.level_collision:
                row = lay.row()
                row.separator(factor=2.0)
                row.prop(self, 'level_collision_simplify')
            if self.level_platform != 'PS2':
                lay.prop(self, 'level_two_sided')
            lay.prop(self, 'remove_deleted')
            return
        if self.bundle_type == 'CHARACTER':
            lay.prop(self, 'bundle')
            lay.prop(self, 'copy_from')
        for name in ('version', 'join', 'combine_as', 'weights', 'textures', 'texture_kind', 'mips', 'skeleton',
                     'attach_bone', 'keep_location'):
            lay.prop(self, name)

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        folder = bpy.path.abspath(self.directory)
        if not os.path.isdir(folder):
            self.report({'ERROR'}, f'No folder {folder}')
            return {'CANCELLED'}
        obs = [o for o in context.selected_objects if o.type == 'MESH']
        if not obs and self.bundle_type != 'LEVEL':
            self.report({'ERROR'}, 'Select the meshes to export')
            return {'CANCELLED'}
        model_ext = PLATFORMS[self.platform][0]
        done, problems = [], []
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        ps2 = self.platform == 'PS2'
        if self.bundle_type == 'LEVEL':
            return self.export_level(context, folder, obs)
        lead = context.active_object if context.active_object in obs else obs[0]
        code = ''
        if self.bundle_type == 'CHARACTER':
            code = safe_name(self.bundle.strip().removesuffix('_lods')) if self.bundle.strip() else ''
            if not code:
                self.report({'ERROR'}, 'Type the character the bundle is for (aka, ...)')
                return {'CANCELLED'}
            # everything the character needs in a folder of its own, named for it (the trainer lists the mods
            # folder's characters by these folders); a folder already named for it is used as it is
            if os.path.basename(os.path.normpath(folder)).lower() not in (code, f'{code}_lods'):
                folder = os.path.join(folder, code)
            os.makedirs(folder, exist_ok=True)
        built = []  # (model name, model) for the bundle
        if self.join:
            name = self.combine_as.strip()
            name = safe_name(os.path.splitext(name)[0]) if name else (f'{code}_lod_01' if code else model_name(lead))
            if code and name.lower() in (code, f'{code}_lods'):
                name = f'{code}_lod_01'  # the character's own name: its body, the model the game looks for
            groups = [(name, obs)]
        else:
            groups = [(model_name(ob), [ob]) for ob in obs]
        for name, group in groups:
            path = os.path.join(folder, name + model_ext)
            attach = stored_attach_bone(group, self.attach_bone) if is_attachment(path) else ''
            label = name if self.join else group[0].name
            joined = None
            try:
                if self.join:
                    joined = joined_copy(context, group, lead if lead in group else group[0])
                    group = [joined]
                m = export_model(context, path, group, self.version, 'AUTO', bpy.path.abspath(self.skeleton), attach,
                                 self.keep_location, blended=self.weights)
            except mod.FormatError as e:
                problems.append(f'{label}: {e}')
                continue
            finally:
                if joined is not None:
                    remove_copy(joined)
            done.append(os.path.basename(path))
            built.append((name, m))
            flipped = flipped_neighbour_share(m)
            if flipped > 0.05:
                problems.append(f'{label}: {flipped:.0%} of neighbouring faces point opposite ways '
                                '(Mesh > Normals > Recalculate Outside)')
        written, missing = ([], [])
        pixels = {} if code else None
        if self.textures or code:
            written, missing = export_textures(obs, folder, self.platform, self.texture_kind, self.mips,
                                               write=self.textures, collect=pixels, notes=problems)
        if code and built:
            names = [n for n, _ in built]
            if f'{code}_lod_01' not in names:
                # the game stops at once without it ("crRenderData::Can't find any lods")
                self.report({'ERROR'}, f'No bundle written: it needs a model named {code}_lod_01, the body the game '
                                       f'loads (models: {", ".join(names)}). Clear Model name, or name the body '
                                       f'{code}_lod_01')
                return {'CANCELLED'}
            stray = [n for n in names if n not in (f'{code}_lod_01', f'{code}_lod_02', f'hat_{code}_lod_01')]
            if stray:
                problems.append('The game looks for none of these in the bundle: ' + ', '.join(stray))
            used = []
            for _, m in built:
                for mat in m.materials:
                    t = mat.textures[0] if mat.textures else None
                    if t in pixels and t not in used:
                        used.append(t)
            try:
                if ps2:  # PS2: <code>_lods.rsc and .rnt (VU1 batches, 256 color swizzled textures)
                    from .rdrformats import ps2rsc
                    bundle, names = ps2rsc.build([(t, pixels[t]) for t in used], built)
                else:
                    bundle, names = rscwrite.build([(t, pixels[t]) for t in used], built)
            except ValueError as e:
                self.report({'ERROR'}, f'Bundle: {e}')
                return {'CANCELLED'}
            exts = ('.rsc', '.rnt') if ps2 else ('.xrsc', '.xrnt')
            for ext, data in zip(exts, (bundle, names)):
                with open(os.path.join(folder, f'{code}_lods{ext}'), 'wb') as f:
                    f.write(data)
            done.append(f'{code}_lods{exts[0]}')
            src = safe_name(self.copy_from.strip().lower()) if self.copy_from.strip() else ''
            from . import newchar
            dirs = [character_dir(), os.path.dirname(bpy.path.abspath(self.skeleton)) if self.skeleton else '']
            arm_skel = next((o.find_armature().get('rdr_skel_path', '') for o in obs if o.find_armature()), '')
            dirs.append(os.path.dirname(arm_skel) if arm_skel else '')
            if src and src != code and not newchar.find_source(src, dirs).get('cr') \
                    and newchar.find_source(code, dirs).get('cr'):
                # "Copy character files from" left set from when the character was made: its source's files are
                # not here, but the character has its own -- so it is updated, not made again
                problems.append(f'{src}.cr is not in the character folders, and {code} already has its own '
                                f'character files there: kept them and wrote only its model (and skeleton). Clear '
                                f'"Copy character files from" to stop this note')
                src = ''
            if not src or src == code:
                sk = export_skeleton(obs, bpy.path.abspath(self.skeleton))
                game_skel = newchar.find_source(code, dirs).get('skel')
                if sk is not None and game_skel and skeleton_moved(sk, game_skel) > 0.0001:
                    with open(os.path.join(folder, code + '.skel'), 'w', newline='') as f:
                        f.write(skel.write(sk))
                    done.append(code + '.skel')
                    problems.append(f"The armature's bones differ from the game's {code}.skel: wrote {code}.skel "
                                    'with them (copy it into mods with the bundle)')
                # replacing the game's character: its .cr again with Face 0 when it has face morphs, which the
                # bundle lacks (the game would crash as the level starts)
                cr = newchar.replacement_cr(code, dirs, folder)
                if cr:
                    done.append(cr)
                    problems.append(f'{code} animates its face from face morphs the bundle does not have: wrote '
                                    f'{cr} with Face 0 (copy it into mods with the bundle)')
            if src and src != code:
                try:
                    copied = newchar.copy_character(src, code, dirs, folder)
                except (OSError, ValueError) as e:
                    self.report({'ERROR'}, f'Character files: {e}')
                    return {'CANCELLED'}
                done += copied
                sk = export_skeleton(obs, bpy.path.abspath(self.skeleton))
                path = os.path.join(folder, code + '.skel')
                if sk is not None and os.path.isfile(path) and 0.0001 < skeleton_moved(sk, path) < float('inf'):
                    # a fitted or edited skeleton: the copied .skel with its bones where the armature has them
                    with open(path, 'w', newline='') as f:
                        f.write(skel.write(sk))
                if arm_skel and newchar.bone_names(arm_skel) != newchar.bone_names(os.path.join(folder, code + '.skel')):
                    problems.append(f'The model is rigged to {os.path.basename(arm_skel)}, not {src}.skel: copy the '
                                    'files from the character it is rigged to, or its bones will not line up')
        for p in problems:
            self.report({'WARNING'}, p)
        if missing:
            self.report({'WARNING'}, 'No image to write for: ' + ', '.join(missing) +
                        '. The game draws nothing where it cannot find a texture, so these must already be in the '
                        'game, or give their materials an image on Base Color')
        self.report({'INFO'}, f'{len(done)} models and {len(written)} textures written to {folder}')
        return {'FINISHED'} if done else {'CANCELLED'}


def _finish_rename(rename, dest, want_ps2, notes):
    """A level written as another one (Export as level): its spawn sets filled up to the target's (a Showdown
    map: 4 sets of 4), and its name checked against the game's 8 letter archive names."""
    # the target's own spawn sets (a Showdown map: 4 sets of 4): the renamed level's filled up to them, or the
    # match waits forever for a spawn point
    try:
        ref = reference_level(rename, want_ps2)
    except (OSError, ValueError):
        ref = ''
    own = os.path.join(os.path.dirname(ref), rename + '.spwn') if ref else ''
    spwn = os.path.join(dest, rename + '.spwn')
    # a level new to the game named like a Showdown map (lvl_<name>2 / 4): the Showdown spawn sets, 4 of 4
    showdown_new = not (own and os.path.isfile(own)) and re.fullmatch(r'lvl_[a-z0-9_]+[24]', rename)
    if (own and os.path.isfile(own) or showdown_new) and os.path.isfile(spwn):
        sizes = [4, 4, 4, 4] if showdown_new else \
            [len(st) for st in levelexport.spawn_sets(open(own, errors='ignore').read())]
        have = levelexport.spawn_sets(open(spwn, errors='ignore').read())
        if any(i >= len(have) or len(have[i]) < n for i, n in enumerate(sizes)):
            aisp = os.path.join(dest, rename + '.aisp')
            text = levelexport.fill_spawns(open(spwn, errors='ignore', newline='').read(),
                                           open(aisp, errors='ignore').read() if os.path.isfile(aisp) else '',
                                           [max(n, len(have[i]) if i < len(have) else 0) for i, n in enumerate(sizes)])
            with open(spwn, 'w', newline='') as f:
                f.write(text)
            notes.append(f'{rename} has spawn sets of {sizes}: the spawn points were filled up to them (from the '
                         'level\'s spawn and AI spawn spots); move them in the RDR Layout collection if you like')
    elif not own and not showdown_new:
        notes.append(f'{rename} is new to the game: its spawn sets were left as they are (a Showdown map, named '
                     'lvl_<name>2 or lvl_<name>4, needs 4 sets of 4)')
    # the game finds a level's archive by its name: lvl_ cut off, 7 letters, then the player count or variation
    short = rename[4:]
    if len(short) > 8 or (len(short) == 8 and not short[-1].isdigit()):
        notes.append(f'{rename}: the game names archives with 8 letters at most ({short[:7]}{short[-1]}.dat): keep '
                     'the name to lvl_ + up to 7 letters + the digit, e.g. lvl_mymap2')


def _level_name_update(self, context):
    # "mymap" -> "lvl_mymap", as the game names every level (set once: the update sees lvl_ the second time)
    v = self.level_rename.strip()
    if v and not v.lower().startswith('lvl_'):
        self.level_rename = 'lvl_' + v


def level_id_problem(name, showdown):
    """Why a level name is not one the game can find, or ''. The game finds a level's archive by its name with lvl_
    cut off, at most 8 characters: a Showdown map's id is up to 7 (its .dat files add the 2 / 4: lvls_m2/<id>2.dat),
    a single player level's up to 8 (lvls_sng/<id>.dat)."""
    import re as _re
    v = _re.sub(r'\.(x?rsc)$', '', (name or '').strip(), flags=_re.I).lower()
    if not v:
        return ''
    ident = v[4:] if v.startswith('lvl_') else v
    if showdown:
        ident = _re.sub(r'[24]$', '', ident)
    if not _re.fullmatch(r'[a-z0-9_]+', ident or '-'):
        return 'Letters, digits and _ only (lvl_mymap)'
    limit = 7 if showdown else 8
    if len(ident) > limit:
        return (f'Too long: the level id "{ident}" has {len(ident)} characters, '
                f'{"a Showdown map" if showdown else "a single player level"} up to {limit}')
    return ''


_PENDING_FIT = {}  # the export that stopped to ask (RDR_OT_level_fit_ask): its settings and the sizes


def _export_level(self, context, folder, selected):
    """_export_level_all, stopping to ask when the new meshes are more than the level holds (Ask before simplifying):
    a dialog shows the room and how far over, and runs the export again as chosen."""
    from . import levelexport
    try:
        result = _export_level_all(self, context, folder, selected)
    except levelexport.NeedsFit as e:
        kw = {}
        for p in self.properties.bl_rna.properties:
            if p.identifier == 'rna_type' or p.is_readonly or p.type in ('POINTER', 'COLLECTION'):
                continue
            v = getattr(self, p.identifier)
            kw[p.identifier] = set(v) if isinstance(v, set) else v
        xbox_done = ''
        if self.level_platform == 'BOTH' and e.ps2:
            # an export for both games writes the Xbox level first: it is finished already. Only the PS2 one is
            # asked about (and written again as chosen, its bound file then merged with the Xbox one's)
            xbox_done = os.path.join(folder, 'Xbox')
            kw.update(level_platform='PS2', directory=os.path.join(folder, 'PS2'), level_merge_xbox=xbox_done)
        _PENDING_FIT.clear()
        _PENDING_FIT.update(kwargs=kw, total=e.total, budget=e.budget, faces=e.faces, ps2=e.ps2, xbox_done=xbox_done)
        if xbox_done:
            self.report({'INFO'}, f'The Xbox level is written ({xbox_done}); the PS2 one waits for your choice')
        bpy.ops.rdr.level_fit_ask('INVOKE_DEFAULT')
        return {'CANCELLED'}
    if result == {'FINISHED'} and self.level_merge_xbox and os.path.isdir(self.level_merge_xbox):
        n = levelexport.merge_bnds(folder, self.level_merge_xbox)
        if n:
            self.report({'INFO'}, f'{n} bound file(s) carry both games\' chunk numbers, in both folders')
    return result


class RDR_OT_level_fit_ask(bpy.types.Operator):
    """The level's new meshes are more than the game holds: simplify them to fit, or export them as they are"""
    bl_idname = 'rdr.level_fit_ask'
    bl_label = 'The level is too big for the game'
    bl_options = {'INTERNAL'}
    choice: EnumProperty(name='', default='FIT', items=[
        ('FIT', 'Continue: Decimate to make room', 'Simplified copies of the new meshes (Decimate) are exported, '
                                                   'until they fit'),
        ('ASIS', 'Continue without decimating', 'Every face exported: the level may not load ("Heap overrun")'),
        ('CANCEL', 'Cancel', 'This level is not written (in an export for both games the Xbox level is written '
                             'already and kept)')])

    def invoke(self, context, event):
        if not _PENDING_FIT:
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=560, confirm_text='OK')

    def _cancelled(self):
        done = _PENDING_FIT.get('xbox_done')
        _PENDING_FIT.clear()
        if done:
            self.report({'INFO'}, f'PS2 level not written; the Xbox level is finished in {done}')
        else:
            self.report({'INFO'}, 'Export cancelled: nothing written')
        return {'CANCELLED'}

    def cancel(self, context):
        if _PENDING_FIT:
            self._cancelled()

    def draw(self, context):
        f = _PENDING_FIT
        total, budget = f['total'], f['budget']
        over = total - budget
        game = 'PS2' if f['ps2'] else 'Xbox'
        col = self.layout.column(align=True)
        col.label(text=f'The new meshes come to {total / 1024:,.0f} KB ({f["faces"]:,} faces).', icon='ERROR')
        col.label(text=f'The {game} level holds about {budget / 1024:,.0f} KB of meshes (as the shipped levels).')
        col.label(text=f'Over by {over / 1024:,.0f} KB ({over * 100 // budget}% too much): to fit, they are simplified '
                       f'to about {max(1, int(budget / total * 95))}% of their faces.')
        col.separator()
        col.label(text='Textures and collision are fitted either way.', icon='INFO')
        if f.get('xbox_done'):
            col.label(text='The Xbox level is finished already: this is about the PS2 one.', icon='CHECKMARK')
        # one under another: side by side the three long labels were squeezed to nothing (blank buttons)
        col = self.layout.column(align=True)
        col.separator()
        col.prop(self, 'choice', expand=True)

    def execute(self, context):
        if self.choice == 'CANCEL':
            return self._cancelled()
        kw = dict(_PENDING_FIT.get('kwargs', {}))
        if not kw:
            return {'CANCELLED'}
        kw['level_fit_ask'] = False
        kw['level_mesh_fit_off'] = self.choice != 'FIT'
        if self.choice == 'FIT' and not _PENDING_FIT.get('ps2'):
            kw['level_fit_xbox'] = True
        _PENDING_FIT.clear()
        return bpy.ops.export_scene.rdr_folder(**kw)


def _export_level_all(self, context, folder, selected):
    # a brand-new level (nothing imported, no bundle picked): its .dat takes its name, so the game finds it only by an
    # id that fits (a shipped level keeps its own archive: lvl_traingood is in traingoo.dat)
    imported = any(o.get('rdr_chunk') and os.path.basename(str(o.get('rdr_bundle', ''))).lower().startswith('lvl_')
                   for o in context.scene.objects)
    problem = level_id_problem(self.level_rename, self.level_mode == 'SHOWDOWN')
    if problem and (not imported and not self.level_source.strip() or problem.startswith('Letters')):
        self.report({'ERROR'}, 'Level name: ' + problem)
        return {'CANCELLED'}
    if problem:
        self.report({'WARNING'}, 'Level name: ' + problem + ' (fine only for a level the game has, in its own .dat)')
    if self.level_platform == 'BOTH':
        # each game's bundle built for it, each into a folder of its own (PS2, Xbox): import both into the RDR
        # Modding Studio (each one's lvl_<name> folder goes into the same .dat)
        result = {'CANCELLED'}
        try:
            from . import levelexport as _le_shared
            _le_shared.SHARED = {}              # what both make the same (the collision): made once
            for plat, sub in (('XBOX', 'Xbox'), ('PS2', 'PS2')):      # the Xbox first: done before the PS2 asks
                self.level_platform = plat
                os.makedirs(os.path.join(folder, sub), exist_ok=True)
                result = _export_level_one(self, context, os.path.join(folder, sub), selected)
                if result != {'FINISHED'}:
                    break
        finally:
            self.level_platform = 'BOTH'
            from . import levelexport as _le_shared
            _le_shared.SHARED = None
        if result == {'FINISHED'}:
            from . import levelexport as _le
            n = _le.merge_bnds(os.path.join(folder, 'PS2'), os.path.join(folder, 'Xbox'))
            if n:
                self.report({'INFO'}, f'{n} bound file(s) carry both games\' chunk numbers (resourceIndex PS2, '
                                      'resourceIndexXbox Xbox), in both folders')
        return result
    return _export_level_one(self, context, folder, selected)


def _export_level_one(self, context, folder, selected):
    from . import levelexport
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    found = {o.get('rdr_bundle') for o in context.scene.objects if o.get('rdr_chunk') and o.get('rdr_bundle')}
    found = {f for f in found if os.path.basename(f).lower().startswith('lvl_')}
    base = bpy.path.abspath(self.level_source.strip()) if self.level_source.strip() else ''
    if base and not os.path.isfile(base):
        # a name, not a path (lvl_tomb): the imported level of that name, or the name with .xrsc
        stem = os.path.splitext(os.path.basename(self.level_source.strip()))[0].lower()
        named = [f for f in found if os.path.splitext(os.path.basename(f))[0].lower() == stem]
        if named:
            base = named[0]
        elif os.path.isfile(base + '.xrsc'):
            base += '.xrsc'
        elif os.path.isfile(base + '.rsc'):
            base += '.rsc'
    fresh = False
    if not base and not found:
        # no level imported and none picked: a brand-new level, named by "Level name"
        name = re.sub(r'\.(x?rsc)$', '', self.level_rename.strip(), flags=re.I).lower()
        if name and not name.startswith('lvl_'):
            name = 'lvl_' + name
        if not re.fullmatch(r'lvl_[a-z0-9_]+', name or ''):
            self.report({'ERROR'}, 'A new level: type its name in "Level name" (lvl_mymap; a Showdown map without '
                                   'the 2 / 4). To edit a shipped level instead, import it first or pick its bundle')
            return {'CANCELLED'}
        want_ps2 = self.level_platform == 'PS2'
        from . import levelexport as _le
        from .rdrformats import rsc as _rsc
        pmt = []
        for ref_stem in _le.PMT_LEVELS:
            try:
                ref = reference_level(ref_stem, want_ps2)
            except (OSError, ValueError):
                ref = ''
            if ref:
                pmt = [(c.tag, c.data) for c in _rsc.read_chunks(open(ref, 'rb').read()) if c.tag == 'PMT0']
                if pmt:
                    break
        if not pmt:
            self.report({'ERROR'}, f'A new level takes the game\'s surface types (wood, dirt, metal ...) from the '
                                   f'unedited {"PS2" if want_ps2 else "Xbox"} game: set it in the add-on '
                                   f'preferences (or "Unedited game" here)')
            return {'CANCELLED'}
        stem = re.sub(r'[24]$', '', name) if self.level_mode == 'SHOWDOWN' else name
        base = _le.fresh_base(stem, want_ps2, pmt)
        fresh = True
        if not [o for o in selected if o.type == 'MESH']:
            # nothing selected: every mesh of the scene that is not a character, layout or someone else's
            selected = [o for o in context.scene.objects if o.type == 'MESH' and o.find_armature() is None
                        and not o.get('_rdr_layout') and not o.get('rdr_chunk')]
    if not base:
        if len(found) != 1:
            self.report({'ERROR'}, 'Pick the level bundle it was imported from (Level bundle)' if not found else
                        'The scene holds meshes of more than one level: pick the Level bundle to write')
            return {'CANCELLED'}
        base = found.pop()
    if not os.path.isfile(base):
        self.report({'ERROR'}, f'No level bundle at {base}. Level bundle is the level the scene was imported FROM: '
                               'leave it empty to use that one. To write the scene as another level, type that '
                               'level\'s name in "Export as level" instead' +
                    (f' (imported from: {", ".join(sorted(found))})' if found else ''))
        return {'CANCELLED'}
    target = ''
    imported_ps2 = base.lower().endswith('.rsc')
    want_ps2 = self.level_platform == 'PS2'
    if want_ps2 != imported_ps2:
        from . import levelexport as _le
        pick = bpy.path.abspath(self.level_target.strip()) if self.level_target.strip() else ''
        ext = '.rsc' if want_ps2 else '.xrsc'
        stem = os.path.splitext(os.path.basename(base))[0]
        if pick and os.path.isfile(pick) and pick.lower().endswith(ext):
            target = pick
        else:
            target = _le.other_bundle(base, want_ps2, [pick])
        if not target:
            try:
                target = reference_level(stem, want_ps2)
            except (OSError, ValueError) as e:
                self.report({'ERROR'}, f'Reading the unedited {"PS2" if want_ps2 else "Xbox"} game: {e}')
                return {'CANCELLED'}
        if not target:
            self.report({'ERROR'}, f'Exporting as {ext}: set the unedited {"PS2" if want_ps2 else "Xbox"} game (its '
                                   f'{"ISO" if want_ps2 else "folder or image"}) in the export settings or the '
                                   f'add-on preferences, so its {stem}{ext} can be read')
            return {'CANCELLED'}
    xbox_only = []
    if want_ps2:
        # objects in a collection named "... Xbox only ..." are left out of the PS2 level (it holds far less: the
        # rest keeps more of its detail)
        keep = []
        for o in selected:
            if any('xbox only' in c.name.lower() for c in getattr(o, 'users_collection', ())):
                xbox_only.append(o.name)
            else:
                keep.append(o)
        selected = keep
    source_zones = ''
    if target:
        # the imported level's zone names (to match its meshes): beside it, else from its own unedited game
        from . import levelexport as _le
        stem = os.path.splitext(os.path.basename(base))[0]
        if not _le.zone_names(os.path.dirname(base), imported_ps2, stem):
            try:
                ref = reference_level(stem, imported_ps2)
            except (OSError, ValueError):
                ref = ''
            source_zones = os.path.dirname(ref) if ref else ''
    from . import texfix
    fixed = []
    dirs = texfix.search_dirs(os.path.dirname(base), folder, character_dir())

    def pixels(image, bmat=None, name='', new=True):
        # new textures at most the level size set; a repainted one of the level keeps its own size
        side = int(self.level_texture_size) if new else texfix.MAX_SIDE
        rows = texfix.pixels_for(image, bmat, name or image.name, dirs, fixed, texture_pixels, max_side=side)
        solid_here = bmat is not None and not material_uses_alpha(bmat)
        if solid_here and (rows[..., 3] < 255).any():
            # drawn solid in Blender: solid in the game (the picture's own alpha cut holes in walls and floors)
            rows = rows.copy()
            rows[..., 3] = 255
            opaque.append(name or image.name)
        return rows
    opaque = []
    # a picture drawn see-through by some exported materials and solid by others (the bundle holds one texture a
    # name): the solid ones get a twin without alpha (material_textures: <name>_s) -- written solid for all, the
    # see-through ones lost their alpha (2026-11-18); written see-through for all, it cut holes in walls
    global _SOLID_TWINS
    see, solid = set(), set()
    _SOLID_TWINS = set()
    for o in selected:
        if o.type != 'MESH':
            continue
        for slot in o.material_slots:
            m = slot.material
            if m is not None:
                (see if material_uses_alpha(m) else solid).update(n.lower() for n in material_textures(m)[:1])
    twins = see & solid
    rename = re.sub(r'\.(x?rsc)$', '', self.level_rename.strip(), flags=re.I).lower()
    if rename and not rename.startswith('lvl_'):
        rename = 'lvl_' + rename
    if fresh and self.level_mode != 'SHOWDOWN':
        rename = ''                                     # the new level is made under its own name already
    if rename and not re.fullmatch(r'lvl_[a-z0-9_]+', rename):
        self.report({'ERROR'}, f'Export as level: {self.level_rename} is not a level name (lvl_ranch2, lvl_bridge2 ...)')
        return {'CANCELLED'}
    renames = [rename] if rename else []
    if self.level_mode == 'SHOWDOWN':
        # a Showdown map is two levels: lvl_<name>2 (lvls_m2, 2 players) and lvl_<name>4 (lvls_m4, 3 and 4 players)
        stem = rename or os.path.splitext(os.path.basename(target or base))[0]
        stem = re.sub(r'[24]$', '', stem)
        renames = [stem + '2', stem + '4']
    out_folder = folder
    if renames:
        import tempfile
        folder = tempfile.mkdtemp(prefix='rdr_rename_')
    def fresh_extras(dest, stem):
        # a brand-new level's other files (spawns, lights ...) from its kind of shipped level: lvls_sng the saloon,
        # a Showdown half Ranch's of its player count
        b_stem = levelexport.fresh_base_stem(stem, self.level_mode == 'SHOWDOWN')
        try:
            ref = reference_level(b_stem, want_ps2)
        except (OSError, ValueError):
            ref = ''
        if not ref:
            notes.append(f'{stem}: {b_stem} was not found in the unedited game, so it has no spawns, lights or paths '
                         f'yet: add them in Blender (RDR Layout) or put the folder in a New .dat in the Studio')
            return
        got = levelexport.add_base_files(dest, stem, os.path.dirname(ref), b_stem)
        notes.append(f'{stem}: spawns, AI spawn spots, duels, lights and the rest from {b_stem} ({len(got)} files; its collision left out): '
                     'move them in Blender (RDR Layout) to fit the new level')
    _SOLID_TWINS = twins
    try:
        written, notes = levelexport.export_level(context, folder, base, selected, export_model, material_image,
                                                  material_textures, pixels, self.remove_deleted,
                                                  collision=self.level_collision, target_path=target,
                                                  fit=(self.level_fit if want_ps2 else self.level_fit_xbox) and
                                                  not self.level_mesh_fit_off,
                                                  ask_fit=self.level_fit_ask and not bpy.app.background,
                                                  collision_fit=self.level_fit,
                                                  # an Xbox level of its own (not fitted, not shared with a PS2 one):
                                                  # room for more of the collision's small floor faces (steps)
                                                  collision_budget=(levelexport.COLLISION_BUDGET_XBOX
                                                                    if self.level_platform == 'XBOX' and
                                                                    not self.level_fit_xbox and
                                                                    not self.level_merge_xbox and
                                                                    levelexport.SHARED is None else None),
                                                  collision_simplify=self.level_collision_simplify,
                                                  two_sided_walls=self.level_two_sided and not want_ps2,
                                                  collision_extra=[o for o in context.scene.objects
                                                                   if o.name in set(xbox_only)],
                                                  source_zones=source_zones, fresh=fresh)
    except (ValueError, mod.FormatError) as e:
        self.report({'ERROR'}, str(e))
        return {'CANCELLED'}
    finally:
        _SOLID_TWINS = set()
    if twins:
        notes.append(f'{len(twins)} textures drawn see-through on some meshes and solid on others: the solid ones '
                     f'take a twin written without alpha (<name>_s): ' + ', '.join(sorted(twins)[:6]))
    if renames:
        import shutil
        old = os.path.splitext(os.path.basename(target or base))[0]
        exported = os.path.join(folder, old)
        sources = [os.path.dirname(target or base)]
        if not target:
            try:
                ref = reference_level(old, imported_ps2)
                if ref:
                    sources.append(os.path.dirname(ref))
            except (OSError, ValueError):
                pass
        temp = folder
        all_written = []
        head = notes[0]
        for rename in renames:
            dest = out_folder if os.path.basename(os.path.normpath(out_folder)).lower() == rename else \
                os.path.join(out_folder, rename)
            names = levelexport.rename_level(exported, sources, old, rename, dest)
            if fresh:
                fresh_extras(dest, rename)
            _finish_rename(rename, dest, want_ps2, notes)
            if self.level_mode == 'SHOWDOWN' or re.fullmatch(r'lvl_[a-z0-9_]+[24]', rename):
                gone = levelexport.strip_walkrun(dest, rename)
                if gone:
                    notes.append(f'{rename}: {gone} walk/run room(s) taken out (a story town\'s: no guns, no jumping)')
                if levelexport.add_duel_spawns(dest, rename):
                    notes.append(f'{rename}: High Noon duel spots added (AI spawns DuelSpawnpoints / TwoPDuelSpawnpoints, '
                                 'round its duel spot): move them in the RDR Layout collection if you like')
            all_written += [os.path.join(rename, n) for n in sorted(os.listdir(dest))]
        shutil.rmtree(temp, ignore_errors=True)
        folder = out_folder
        written = all_written
        notes[0] = head + ' - written as ' + ' and '.join(renames) + ': put each folder\'s files in its .dat folder (' + \
            ', '.join(('lvls_m2/' if r.endswith('2') and self.level_mode == 'SHOWDOWN' else
                       'lvls_m4/' if r.endswith('4') and self.level_mode == 'SHOWDOWN' else '') + r[4:] + '.dat'
                      for r in renames) + ')'
    if fresh and not renames:
        stem = os.path.splitext(os.path.basename(base))[0]
        dest = folder if os.path.basename(os.path.normpath(folder)).lower() == stem else os.path.join(folder, stem)
        fresh_extras(dest, stem)
        written = [os.path.join(stem, n) for n in sorted(os.listdir(dest))]
    if xbox_only:
        notes.append(f'{len(xbox_only)} objects in an "Xbox only" collection left out of the PS2 level (still '
                     f'solid there: both games share one collision): ' + ', '.join(xbox_only[:8]))
    if opaque:
        notes.append(f'{len(set(opaque))} textures drawn solid (their pictures have alpha, but their materials do not '
                     f'use it, so Blender shows them solid): written without it. Link the image\'s Alpha to the '
                     f'shader\'s Alpha for a see-through one (leaves, railings)')
    for n in notes[1:] + fixed:
        self.report({'WARNING'}, n)
    self.report({'INFO'}, f'{", ".join(written[:12])}{" ..." if len(written) > 12 else ""} written to {folder}: {notes[0]}')
    return {'FINISHED'}


EXPORT_OT_rdr_folder.export_level = _export_level


def menu_import(self, context):
    self.layout.operator(IMPORT_OT_rdr_model.bl_idname, text='Red Dead Revolver (.mod / .xmod)')
    self.layout.operator(IMPORT_OT_rdr_bundle.bl_idname, text='Red Dead Revolver bundle (.xrsc / .rsc)')


def menu_object(self, context):
    self.layout.operator(OBJECT_OT_rdr_make_skeleton.bl_idname)
    self.layout.operator(OBJECT_OT_rdr_update_weights.bl_idname)
    self.layout.operator(OBJECT_OT_rdr_copy_weights.bl_idname)


def menu_export(self, context):
    self.layout.operator(EXPORT_OT_rdr_model.bl_idname, text='Red Dead Revolver (.mod / .xmod)')
    op = self.layout.operator(EXPORT_OT_rdr_folder.bl_idname, text='Red Dead Revolver folder (models + textures)')
    op.bundle_type = 'NONE'
    op = self.layout.operator(EXPORT_OT_rdr_folder.bl_idname, text='Red Dead Revolver character bundle (.xrsc / .rsc)')
    op.bundle_type = 'CHARACTER'
    op.platform = 'XBOX'
    op = self.layout.operator(EXPORT_OT_rdr_folder.bl_idname, text='Red Dead Revolver level bundle (.xrsc / .rsc)')
    op.bundle_type = 'LEVEL'
    self.layout.operator(EXPORT_OT_rdr_skel.bl_idname, text='Red Dead Revolver skeleton (.skel)')


CLASSES = (RDRPreferences, RDRSceneItem, IMPORT_OT_rdr_model, IMPORT_OT_rdr_bundle, OBJECT_OT_rdr_copy_weights, OBJECT_OT_rdr_auto_rig,
           OBJECT_OT_rdr_make_skeleton, OBJECT_OT_rdr_update_weights, EXPORT_OT_rdr_skel,
           EXPORT_OT_rdr_model,
           EXPORT_OT_rdr_folder, RDR_OT_level_fit_ask)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    from . import codanim, levelcollision, movingparts, retarget
    levelcollision.register()
    movingparts.register()
    retarget.register()
    codanim.register()
    bpy.types.TOPBAR_MT_file_import.append(menu_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)
    bpy.types.VIEW3D_MT_object.append(menu_object)


def unregister():
    bpy.types.VIEW3D_MT_object.remove(menu_object)
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)
    from . import codanim, levelcollision, movingparts, retarget
    codanim.unregister()
    retarget.unregister()
    movingparts.unregister()
    levelcollision.unregister()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
