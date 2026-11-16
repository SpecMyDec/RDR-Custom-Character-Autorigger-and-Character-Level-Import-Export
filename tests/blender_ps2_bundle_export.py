# Blender (background): PS2 aka bundle imported, exported again as a PS2 character bundle (aka_lods.rsc/.rnt),
# imported again and compared with the first import (vertices, faces, strongest bones, texture).
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import numpy as np  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import autorig  # noqa: E402
from io_rdr_revolver.rdrformats import rsc, ps2rsc  # noqa: E402
OUT = sys.argv[sys.argv.index('--') + 1]
P = os.environ.get('RDR_SAMPLES', 'samples') + '/@All PS2 character model files/'
addon.register()


def top(ob):
    names = {g.index: g.name for g in ob.vertex_groups}
    return [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else '' for v in ob.data.vertices]


def snap(objs):
    return {o.name: (autorig.world_coords(o), top(o), len(o.data.polygons)) for o in objs}


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=P + 'aka_lods.rsc', skeleton=P + 'aka.skel')
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
first = snap(meshes)
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
bpy.ops.object.select_all(action='DESELECT')
for o in meshes:
    o.select_set(True)
bpy.context.view_layer.objects.active = meshes[0]
r = bpy.ops.export_scene.rdr_folder(directory=OUT, platform='PS2', join=False, bundle_type='CHARACTER', bundle='aka',
                                    textures=False)
D = os.path.join(OUT, 'aka')
print('== export', r, sorted(os.listdir(D)))
ch = rsc.read_chunks(open(os.path.join(D, 'aka_lods.rsc'), 'rb').read())
print('== chunks', [c.tag for c in ch], rsc.read_names(open(os.path.join(D, 'aka_lods.rnt'), 'rb').read()))
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.rdr_bundle(filepath=os.path.join(D, 'aka_lods.rsc'), skeleton=P + 'aka.skel')
second = snap([o for o in bpy.data.objects if o.type == 'MESH'])
for name, (co, tb, nf) in first.items():
    if name not in second:
        print('== missing', name)
        continue
    co2, tb2, nf2 = second[name]
    d = np.array([np.min(np.linalg.norm(co2 - p, axis=1)) for p in co])
    near = [int(np.argmin(np.linalg.norm(co2 - p, axis=1))) for p in co]
    same = sum(tb[i] == tb2[j] for i, j in enumerate(near))
    print(f'== {name}: vertices {len(co)}->{len(co2)}, faces {nf}->{nf2}, nearest mean {d.mean()*1000:.3f} mm max '
          f'{d.max()*1000:.3f} mm, strongest bone same {same}/{len(co)}')
img = [i for i in bpy.data.images]
print('== images', [(i.name, tuple(i.size)) for i in img])
