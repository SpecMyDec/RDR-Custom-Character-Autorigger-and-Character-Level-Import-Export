# In Blender (background): two meshes like a modded character's, combined into one bottle.xmod. Their materials are
# Diffuse BSDFs with the color image on Color and other image nodes made first (a normal map, a leftover with no
# file), one mesh with two slots, a plain one and a shiny .001 copy (Principled). The export must name each
# material's color image, write those textures, keep the two materials apart and keep the meshes where they are.
#   blender -b --factory-startup --python tests/blender_materials.py -- <out dir>
import os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver.rdrformats import mod, tex  # noqa: E402

OUT = sys.argv[sys.argv.index('--') + 1]
os.makedirs(OUT, exist_ok=True)
addon.register()
bpy.ops.wm.read_factory_settings(use_empty=True)


def image(name, color):
    img = bpy.data.images.new(name, 8, 8, alpha=False)
    img.pixels.foreach_set(list(color) * 64)
    img.pack()
    return img


def diffuse(name, color_img, extras=()):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.remove(nt.nodes['Principled BSDF'])
    made = []
    for extra in extras:  # made first: a leftover with no file, a normal map image
        e = nt.nodes.new('ShaderNodeTexImage')
        e.image = extra
        made.append(e)
    d = nt.nodes.new('ShaderNodeBsdfDiffuse')
    nt.links.new(d.outputs['BSDF'], nt.nodes['Material Output'].inputs['Surface'])
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = color_img
    nt.links.new(t.outputs['Color'], d.inputs['Color'])
    if made:
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nt.links.new(made[-1].outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], d.inputs['Normal'])
    return m


def shiny(name, color_img):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = color_img
    bsdf = nt.nodes['Principled BSDF']
    nt.links.new(t.outputs['Color'], bsdf.inputs['Base Color'])
    key = 'Specular IOR Level' if 'Specular IOR Level' in bsdf.inputs else 'Specular'
    bsdf.inputs[key].default_value = 1.0
    bsdf.inputs['Roughness'].default_value = 0.2
    return m


leftover = bpy.data.images.new('givemechecker', 4, 4)
leftover.source = 'FILE'
leftover.filepath = '//does_not_exist.png'
normal = image('pants_normal', (0.5, 0.5, 1.0, 1.0))

bpy.ops.mesh.primitive_cube_add(location=(0.0, 0.0, 0.5), size=1.0)
pants = bpy.context.active_object
pants.name = 'lowr'
pants.data.materials.append(diffuse('lowr_diff_003_a_whi', image('Pants', (0.2, 0.3, 0.8, 1.0)),
                                    extras=(leftover, normal)))
pants.data.materials.append(shiny('lowr_diff_003_a_whi.001', image('PantsShiny', (0.9, 0.9, 0.9, 1.0))))
for i, poly in enumerate(pants.data.polygons):
    poly.material_index = i % 2

bpy.ops.mesh.primitive_uv_sphere_add(location=(0.0, 0.0, 1.7), radius=0.2)
head = bpy.context.active_object
head.name = 'head'
head.data.materials.append(diffuse('head_diff_002_a_bal', image('Head', (0.6, 0.4, 0.3, 1.0)),
                                   extras=(leftover,)))

for f in os.listdir(OUT):
    os.remove(os.path.join(OUT, f))
bpy.ops.object.select_all(action='DESELECT')
pants.select_set(True)
head.select_set(True)
bpy.context.view_layer.objects.active = pants
before = (len(bpy.data.objects), len(bpy.data.meshes))
print('RESULT', bpy.ops.export_scene.rdr_folder(directory=OUT, platform='XBOX', combine_as='bottle'))
print('SCENE objects/meshes before', before, 'after', (len(bpy.data.objects), len(bpy.data.meshes)))
print('FILES', sorted(os.listdir(OUT)))
m = mod.load(os.path.join(OUT, 'bottle.xmod'))
for x in m.materials:
    print(f'MAT {x.name}: textures {x.textures}, specular {round(x.specular[0], 2)}')
ys = [p[1] for p in m.positions]  # game y is up
print(f'HEIGHT game y {min(ys):.2f} .. {max(ys):.2f} (from the pants origin: cube -0.5..0.5, head to 1.4)')
for f in sorted(os.listdir(OUT)):
    if f.endswith('.xtex'):
        print(f'TEX {f}: pixel {tuple(tex.load(os.path.join(OUT, f)).image[4, 4])}')
print('MISSING', addon.textures_without_images([pants, head]))
