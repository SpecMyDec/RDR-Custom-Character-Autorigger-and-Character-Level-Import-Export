# Blender (background): the made skeleton through the export. srd's bare body gets a skeleton from aka's, is exported as
# a new character "zzs" copying aka's files: its zzs.skel must be the made skeleton (not aka's), and the bundle's
# vertices must be what the game gets back from it. Then Update RDR Weights after moving a bone, and Export Skeleton.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import mathutils  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import autorig  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, skel  # noqa: E402
X = os.environ.get('RDR_SAMPLES', 'samples') + '/@All xbox character model files/'
OUT = sys.argv[sys.argv.index('--') + 1]
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=X + 'srd_lods.xrsc')
model = autorig.evaluated_copy(bpy.context, bpy.data.objects['srd_lod_01'])
model.name = 'model'
model.vertex_groups.clear()
for o in list(bpy.data.objects):
    if o is not model:
        bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.import_scene.rdr_bundle(filepath=X + 'aka_lods.xrsc')
ref = bpy.data.objects['aka_lod_01']
bpy.ops.object.select_all(action='DESELECT')
model.select_set(True)
ref.select_set(True)
bpy.context.view_layer.objects.active = ref
print('== make', bpy.ops.object.rdr_make_skeleton())
arm = model.find_armature()
made = addon.skeleton_from_armature(arm)
bpy.ops.object.select_all(action='DESELECT')
model.select_set(True)
bpy.context.view_layer.objects.active = model
import shutil  # noqa: E402
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
print('== export', bpy.ops.export_scene.rdr_folder(directory=OUT, platform='XBOX', bundle_type='CHARACTER', bundle='zzs',
                                                   copy_from='aka', textures=False))
D = os.path.join(OUT, 'zzs')
print('== files', sorted(os.listdir(D)))
written = skel.load(os.path.join(D, 'zzs.skel'))
aka = skel.load(X + 'aka.skel')
diff = max(max(abs(a.position[k] - b.position[k]) for k in range(3)) for a, b in zip(written.bones, made.bones))
moved = max(max(abs(a.position[k] - b.position[k]) for k in range(3)) for a, b in zip(written.bones, aka.bones))
print(f'== zzs.skel vs made skeleton: {diff*1000:.3f} mm at most; vs aka.skel {moved*100:.1f} cm at most; '
      f'channels same as aka: {[b.channels for b in written.bones] == [b.channels for b in aka.bones]}')
# the bundle's body against the model as it stands in Blender (bind pose)
ch = rsc.read_chunks(open(os.path.join(D, 'zzs_lods.xrsc'), 'rb').read())
names = {n: k for t, k, n in rsc.read_names(open(os.path.join(D, 'zzs_lods.xrnt'), 'rb').read())}
mesh = rsc.read_mod0(ch[names['zzs_lod_01'] - 1].data)
if True:
    pts = np.array([v.position for v in mesh.vertices])
    ours = np.array([addon.to_game(v) for v in autorig.world_coords(model)])
    lo = np.array([np.min(np.linalg.norm(ours - p, axis=1)) for p in pts[::7]])
    print(f'== bundle vertices on the model: mean {lo.mean()*1000:.2f} mm, max {lo.max()*1000:.2f} mm')
# move the left elbow 3 cm out by hand, then update the weights
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = arm.data.edit_bones['elbow_l']
eb.head += mathutils.Vector((0.03, 0, 0))
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.object.select_all(action='DESELECT')
model.select_set(True)
ref.select_set(True)
bpy.context.view_layer.objects.active = ref
print('== update', bpy.ops.object.rdr_update_weights())
print('== elbow_l now', [round(v, 3) for v in addon.skeleton_from_armature(arm).bones[aka.index('elbow_l')].position])
bpy.ops.object.select_all(action='DESELECT')
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
p = os.path.join(OUT, 'made.skel')
print('== skel export', bpy.ops.export_scene.rdr_skel(filepath=p), len(skel.load(p).bones), 'bones')
print('DONE')
