# Blender (background): every level's layout files (the PS2 builder cache's extracted archives) read into Blender and
# written again from Blender alone; reports the files that do not say the same.
#   blender -b --factory-startup --python tests/blender_layout_survey.py -- <folder of extracted archives>
import os, sys, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bpy  # noqa: E402
import io_rdr_revolver as addon  # noqa: E402
from io_rdr_revolver import levellayout as L  # noqa: E402
ROOTDIR = sys.argv[sys.argv.index('--') + 1]
addon.register()
total = good = 0
bad = []
for arch in sorted(os.listdir(ROOTDIR)):
    folder = os.path.join(ROOTDIR, arch)
    if not os.path.isdir(folder) or not arch.startswith('lvls_'):
        continue
    stems = sorted({m[1] for f in os.listdir(folder) for m in [re.match(r'(lvl_[a-z0-9]+)\.lvl$', f.lower())] if m})
    for stem in stems:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            L.import_layout(bpy.context, folder, stem)
        except Exception as e:  # noqa: BLE001
            bad.append(f'{arch}/{stem}: import failed: {e}')
            continue
        root = bpy.data.collections.get(L.ROOT)
        for col in (root.children if root else []):
            f = col['_rdr_layout_file']
            ext = os.path.splitext(f)[1].lower()
            for o in col.all_objects:
                for k in ('_rdr_text', '_rdr_vals'):
                    if k in o:
                        del o[k]
            try:
                text = L.write_spwn(col) if ext == '.spwn' else L.write_aisp(col) if ext == '.aisp' else \
                    L.write_nodes(col, ext)
            except Exception as e:  # noqa: BLE001
                bad.append(f'{arch}/{f}: write failed: {e}')
                continue
            orig = open(os.path.join(folder, f), errors='ignore', newline='').read()
            total += 1
            if L._same(text, orig, ext):
                good += 1
            else:
                a, b = text.splitlines(), orig.splitlines()
                diff = next((f'line {i}: {x!r} vs {y!r}' for i, (x, y) in enumerate(zip(a, b)) if x != y),
                            f'{len(a)} vs {len(b)} lines')
                bad.append(f'{arch}/{f}: {diff[:160]}')
print(f'== {good} of {total} layout files the same from Blender alone')
for b in bad[:15]:
    print('   ', b)
print('DONE')
