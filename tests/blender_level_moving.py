# Blender (background): moving parts in a brand-new level -- a spinning bar, a solid lift (collision riding its bone)
# and a part playing its own keyframes -- exported for the PS2 (.rsc) and the Xbox (.xrsc), read back and checked:
# each moving mesh followed by its SAN0 and SKE0, the clip as asked (frames, pivot, the turn), the zone file's
# numMatrices after the numbers, the solid part's .plat and its bound around the pivot with ActivePhysics.
#   blender -b --factory-startup --python tests/blender_level_moving.py -- <unedited PS2 ISO> <unedited Xbox folder> <out>
import math, os, re, sys, shutil, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, bnd, zoneanim as za  # noqa: E402
PS2_ISO, XBOX_DIR, OUT = sys.argv[sys.argv.index('--') + 1:][:3]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
addon.addon_prefs = lambda: types.SimpleNamespace(ps2_reference=PS2_ISO, xbox_reference=XBOX_DIR)

img = bpy.data.images.new('mv_tex', 64, 64)
img.pixels = [0.5, 0.4, 0.3, 1.0] * (64 * 64)
mat = bpy.data.materials.new('mv_tex')
mat.use_nodes = True
tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
tex.image = img
mat.node_tree.links.new(tex.outputs['Color'], mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'])


def cube(name, loc, scale):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return o


bpy.ops.mesh.primitive_plane_add(size=40)
ground = bpy.context.object
ground.name = 'ground'
ground.data.materials.append(mat)
bar = cube('windmill', (0, 5, 3), (3, 0.3, 0.3))          # spins round its Z (game up) in 3 s
bar.rdr_motion.kind = 'SPIN'
bar.rdr_motion.seconds = 3.0
lift = cube('lift', (4, 0, 0.2), (2, 2, 0.2))             # up 2 m and back in 6 s, solid
lift.rdr_motion.kind = 'SLIDE'
lift.rdr_motion.offset = (0, 0, 2)
lift.rdr_motion.seconds = 6.0
lift.rdr_motion.solid = True
door = cube('platformgate', (-4, 0, 1), (0.2, 2, 2))      # keyframes: 90 deg round Z over frames 1-60 (2 s at 30)
door.rdr_motion.kind = 'ANIMATION'
sc = bpy.context.scene
sc.render.fps = 30
sc.frame_start, sc.frame_end = 1, 60
sc.frame_set(1)
door.rotation_euler = (0, 0, 0)
door.keyframe_insert('rotation_euler', frame=1)
door.rotation_euler = (0, 0, math.radians(90))
door.keyframe_insert('rotation_euler', frame=60)
sc.frame_set(1)

ok = True


def check(cond, what):
    global ok
    if not cond:
        ok = False
        print('FAIL', what)


for plat in ('PS2', 'XBOX'):
    out = os.path.join(OUT, plat)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    bpy.ops.object.select_all(action='DESELECT')
    ground.select_set(True)                                    # the movers are NOT selected: they go anyway
    r = bpy.ops.export_scene.rdr_folder(directory=out, bundle_type='LEVEL', level_platform=plat, level_mode='SINGLE',
                                        level_rename='lvl_mymover')
    sub = os.path.join(out, 'lvl_mymover')
    ext = '.rsc' if plat == 'PS2' else '.xrsc'
    chunks = rsc.read_chunks(open(os.path.join(sub, 'lvl_mymover' + ext), 'rb').read())
    tags = [c.tag for c in chunks]
    zf = open(os.path.join(sub, 'lvl_mymover_custom' + ('.znes' if plat == 'PS2' else '.xznes')), errors='ignore').read()
    nodes = re.findall(r'node (\S+) \{\s*numLods 1\s*resourceIndex (\d+)\s*resourceIndexXbox (\d+)\s*(numMatrices 1)?',
                       zf)
    print(plat, 'zones', nodes)
    movers = {n: int(a if plat == 'PS2' else b) for n, a, b, m in nodes if 'anim' in n}
    check(len(movers) == 3 and all(m for n, a, b, m in nodes if 'anim' in n), f'{plat} three moving zones with numMatrices')
    check('zone_platform_lift_anim_01' in movers, f'{plat} solid lift zone name')
    check('zone_part_platformgate_anim_01' in movers, f'{plat} reserved name guarded')
    for n, num in movers.items():
        check(tags[num - 1] == 'MOD0' and tags[num] == 'SAN0' and tags[num + 1] == 'SKE0', f'{plat} {n} chunk order')
        a = za.read_san0(chunks[num].data)
        piv = za.read_ske0(chunks[num + 1].data)['pivot']
        check(a['name'] == za.anim_name('lvl_mymover', n), f'{plat} {n} clip name {a["name"]}')
        if 'windmill' in n:
            check(a['frames'] == 90, f'{plat} spin frames {a["frames"]}')
            ry = [v[4] for v in a['values']]
            check(abs(ry[45] - ry[0]) > 3.0 and max(abs(v[3]) + abs(v[5]) for v in a['values']) < 1e-3,
                  f'{plat} spin round game y only')
            check(max(abs(piv[i] - (-0.0, 3.0, 5.0)[i]) for i in range(3)) < 1e-4, f'{plat} spin pivot {piv}')
        if 'lift' in n:
            ys = [v[1] for v in a['values']]
            check(a['frames'] == 180 and abs(max(ys) - min(ys) - 2.0) < 0.01, f'{plat} lift slides 2 m ({min(ys)}..{max(ys)})')
        if 'gate' in n:
            ry = [v[4] for v in a['values']]
            check(a['frames'] == 60 and abs(ry[-1] - ry[0]) > 1.4, f'{plat} keyframed turn {ry[0]:.2f}..{ry[-1]:.2f}')
    plat_f = os.path.join(sub, 'zone_platform_lift_anim_01.plat')
    check(os.path.isfile(plat_f) and 'bound_platform_lift_anim_01\troot' in open(plat_f).read(), f'{plat} .plat')
    bf = open(os.path.join(sub, 'lvl_mymover_custom.bnds'), errors='ignore').read()
    m = re.search(r'node bound_platform_lift_anim_01 \{\s*resourceIndex (\d+)', bf)
    check(m and 'ActivePhysics\ttrue' in bf[m.start():m.start() + 400], f'{plat} lift bound node')
    if m:
        b = bnd.read(chunks[int(m.group(1)) - 1].data)
        ys = [v[1] for v in b.vertices]
        xs = [v[0] for v in b.vertices]
        check(abs(min(ys) + 0.1) < 1e-3 and abs(max(ys) - 0.1) < 1e-3 and abs(min(xs) + 1) < 1e-3,
              f'{plat} lift bound around its pivot ({min(xs)}..{max(xs)}, {min(ys)}..{max(ys)})')
    lvl = open(os.path.join(sub, 'lvl_mymover.lvl'), errors='ignore').read()
    check('lvl_mymover_custom.znes' in lvl and 'lvl_mymover_custom.bnds' in lvl, f'{plat} .lvl lists')
print('PASS' if ok else 'FAIL')
