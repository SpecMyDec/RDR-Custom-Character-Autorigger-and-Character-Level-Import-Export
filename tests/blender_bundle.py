# In Blender (background): import aka's two meshes, export the folder with a character bundle, and decode the bundle
# against the shipped aka_lods.  blender -b --factory-startup --python tests/blender_bundle.py -- <out dir>
import os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import rsc  # noqa: E402

OUT = sys.argv[sys.argv.index('--') + 1]
D = os.environ.get('RDR_SAMPLES', 'samples') + '/'
XMODS, XTEX = D + '@xmod/', D + '@xtex/'
SKEL = D + '@All PS2 character model files/aka.skel'
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)
obs = [addon.import_model(bpy.context, XMODS + n + '.xmod', SKEL, 'AUTO', 'head', XTEX, True)
       for n in ('aka_lod_01', 'hat_aka_lod_01')]
import shutil  # noqa: E402
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
OD = os.path.join(OUT, 'aka')  # the export's own folder, named for the character
bpy.ops.object.select_all(action='DESELECT')
for ob in obs:
    ob.select_set(True)
bpy.context.view_layer.objects.active = obs[0]
print('== export', bpy.ops.export_scene.rdr_folder(directory=OUT, platform='XBOX', join=False, bundle_type='CHARACTER', bundle='aka'))
print('== files', sorted(os.listdir(OD)))
ours = rsc.read_chunks(open(os.path.join(OD, 'aka_lods.xrsc'), 'rb').read())
names = rsc.read_names(open(os.path.join(OD, 'aka_lods.xrnt'), 'rb').read())
ship = rsc.read_chunks(open(D + '@All xbox character model files/aka_lods.xrsc', 'rb').read())
snames = {n: k for t, k, n in rsc.read_names(open(D + '@All xbox character model files/aka_lods.xrnt', 'rb').read())}
print('== chunks', [c.tag for c in ours], names)
for t, k, n in names:
    a, b = rsc.read_mod0(ship[snames[n] - 1].data), rsc.read_mod0(ours[k - 1].data)
    print(f'   {n}: format {a.format:#x}/{b.format:#x} bone byte {ship[snames[n]-1].data[1]}/{ours[k-1].data[1]} '
          f'vertices {len(a.vertices)}/{len(b.vertices)} indices {len(a.indices)}/{len(b.indices)} '
          f'texture {a.materials[0][0]}/{b.materials[0][0]} packets {sum(map(len, a.batches))}/{sum(map(len, b.batches))}')


def shares(mesh):
    # position -> {bone: weight}, from the compiled vertices and their packets' bone lists
    out = {}
    for b in mesh.batches:
        for pk in b:
            for v in mesh.vertices[pk.first_vertex:pk.first_vertex + pk.vertices]:
                d = {}
                if mesh.format == 0x111A:
                    for slot, w in zip((v.slots[1], v.slots[2], v.slots[0]), v.weights):
                        if w > 1e-4:
                            d[pk.bones[slot]] = round(d.get(pk.bones[slot], 0) + w, 2)
                out[tuple(round(x, 3) for x in v.position)] = d
    return out


for t, k, n in names:
    if n != 'aka_lod_01':
        continue
    a, b = shares(rsc.read_mod0(ship[snames[n] - 1].data)), shares(rsc.read_mod0(ours[k - 1].data))
    same = sum(a[p] == b.get(p) for p in a)
    close = sum(all(abs(a[p].get(j, 0) - b.get(p, {}).get(j, 0)) < 0.02 for j in set(a[p]) | set(b.get(p, {})))
                for p in a)
    print(f'   {n} weights by position: same {same}/{len(a)}, within 0.02 {close}/{len(a)}')
print('DONE')
