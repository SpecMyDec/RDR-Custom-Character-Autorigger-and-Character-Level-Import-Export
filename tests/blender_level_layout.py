# Blender (background): a level's layout (spawns, AI spawns, lines, boxes) imported; exported unchanged (no layout
# file written); every file regenerated from Blender alone (the stored text ignored) and compared number by number;
# then edits (a spawn moved, a box resized, an attribute changed, a new box file) exported and checked.
#   blender -b --factory-startup --python tests/blender_level_layout.py -- <folder with lvl_tomb.rsc ...> <out>
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import levellayout as L  # noqa: E402
SRC, OUT = sys.argv[sys.argv.index('--') + 1:][:2]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
src = os.path.join(SRC, 'lvl_tomb.rsc')
print('== import', bpy.ops.import_scene.rdr_bundle(filepath=src, collision=False))
root = bpy.data.collections[L.ROOT]
print('   files:', len(root.children), [c.name for c in root.children][:6], '...')
print('   objects:', sum(len(c.all_objects) for c in root.children))

# 1. everything regenerated from Blender (stored node text ignored) says the same as the files
bad = []
for col in root.children:
    f = col['_rdr_layout_file']
    ext = os.path.splitext(f)[1].lower()
    for o in col.all_objects:
        for k in ('_rdr_text', '_rdr_vals'):
            if k in o:
                o[k + '_keep'] = o[k]
                del o[k]
    text = L.write_spwn(col) if ext == '.spwn' else L.write_aisp(col) if ext == '.aisp' else L.write_nodes(col, ext)
    orig = open(os.path.join(SRC, f), errors='ignore', newline='').read()
    if not L._same(text, orig, ext):
        bad.append(f)
        if len(bad) == 1:
            a, b = text.splitlines(), orig.splitlines()
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    print('   first difference in', f, 'line', i, repr(x), 'vs', repr(y))
                    break
            print('   lines', len(a), 'vs', len(b))
    for o in col.all_objects:
        for k in ('_rdr_text', '_rdr_vals'):
            if k + '_keep' in o:
                o[k] = o[k + '_keep']
                del o[k + '_keep']
print(f'== regenerated from Blender: {len(root.children) - len(bad)} of {len(root.children)} files the same', bad[:5])


def export(out, sel=()):
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform='PS2')
    sub = os.path.join(out, 'lvl_tomb')
    return r, sub, sorted(os.listdir(sub))


r, sub, files = export(os.path.join(OUT, 'same'))
print('== unchanged export', r, files)

spawn = next(o for o in bpy.data.objects if o.name.startswith('spawn1_01'))
spawn.location.x += 2.0
box_col = next(c for c in root.children if c.name.endswith('walkroom.bxes'))
box = box_col.objects[0]
box.scale.z *= 1.5
attr_col = next(c for c in root.children if any(k.startswith('attr: ') for o in c.objects for k in o.keys()))
attr_ob = next(o for o in attr_col.objects if any(k.startswith('attr: ') for k in o.keys()))
key = next(k for k in attr_ob.keys() if k.startswith('attr: '))
old = attr_ob[key]
attr_ob[key] = (not old) if isinstance(old, bool) else old
new_col = bpy.data.collections.new('lvl_tomb_mine.bxes')
root.children.link(new_col)
nb = bpy.data.objects.new('box_my_volume_01', None)
nb.empty_display_type = 'CUBE'
nb.matrix_world = Matrix.Translation((0, -15, 1)) @ Matrix.Diagonal((3, 2, 1, 1))
nb['attr: RoomGrp'] = 'MyRoom'
new_col.objects.link(nb)
r, sub, files = export(os.path.join(OUT, 'edit'))
print('== edited export', r, files)
t = open(os.path.join(sub, 'lvl_tomb.spwn'), newline='').read()
print('   spwn first spawn:', t.splitlines()[1])
print('   new box file:', open(os.path.join(sub, 'lvl_tomb_mine.bxes')).read().splitlines()[2:6])
print('   attribute file written:', attr_col['_rdr_layout_file'] in files, key, old, '->', attr_ob[key])
print('   .lvl lists the new box file:', 'lvl_tomb_mine.bxes' in open(os.path.join(sub, 'lvl_tomb.lvl')).read())
wb = open(os.path.join(sub, box_col['_rdr_layout_file'])).read()
print('   walkroom height now:', [l.strip() for l in wb.splitlines() if 'height' in l])
print('DONE')
