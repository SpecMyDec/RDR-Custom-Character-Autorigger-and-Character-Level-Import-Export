"""A new character slot from an existing character's files: every file the game reads for a character by its code
(<code>.cr and the rest) copied under the new code, the .cr pointing at the new code's model bundle and skeleton.

    .cr    the character: FileNameRender (the model bundle, <render>_lods.xrsc) and FileNameSkel (<skel>.skel) both
           become the new code; FileNameAnim (the animation set, shared, e.g. red) stays
    .skel  the skeleton, copied as it is (the model was rigged to it)
    .dam .hot .msd .rep .sphs .swt   damage, hit spots, motion, bone sets, collision spheres, movement tuning
    .ars .tail .acc                  weapons, hair and tail physics, accessories, when the source has them
The .cr's Face becomes 0: Face 1 makes the game animate the face from the bundle's face morphs (an MPH0 chunk named
for the character and its <code>_face model; 86 of the 87 shipped characters with Face 1 have them), which an
exported bundle does not have, and the game reads a missing morph set as a null pointer once the level starts.
An accessory file's RepTable names shared files of the game (ctn_skel_hair.rep, ...), left as they are.
"""
from __future__ import annotations

import os
import re

FILES = ('cr', 'skel', 'dam', 'hot', 'msd', 'rep', 'sphs', 'swt', 'ars', 'tail', 'acc')
REQUIRED = ('cr', 'skel')


def find_source(code: str, dirs) -> dict:
    """{extension: path} of a character's files in the first of dirs that has its .cr."""
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        names = {f.lower(): f for f in os.listdir(d)}
        if f'{code}.cr' not in names:
            continue
        return {ext: os.path.join(d, names[f'{code}.{ext}']) for ext in FILES if f'{code}.{ext}' in names}
    return {}


def rewrite_cr(text: str, new: str) -> str:
    for key in ('FileNameRender', 'FileNameSkel'):
        text, n = re.subn(rf'(^\s*{key}\s+)\S+', lambda m: m.group(1) + new, text, count=1, flags=re.M)
        if not n:
            raise ValueError(f'the .cr has no {key} line')
    return no_face(text)


def has_face(text: str) -> bool:
    m = re.search(r'^\s*Face\s+(\S+)', text, flags=re.M)
    return bool(m) and m.group(1) not in ('0', '0.0', '0.000000')


def no_face(text: str) -> str:
    """The .cr with Face 0: no face morphs (an exported bundle has none)."""
    return re.sub(r'(^\s*Face\s+)\S+', lambda m: m.group(1) + '0', text, count=1, flags=re.M)


def replacement_cr(code: str, dirs, folder: str):
    """For a bundle replacing one of the game's characters: when its .cr has Face 1 (face morphs the exported bundle
    lacks), a copy with Face 0 in folder, returning its name; None when it needs none or none is found."""
    path = find_source(code, dirs).get('cr')
    if not path:
        return None
    text = open(path, 'rb').read().decode('latin-1')
    if not has_face(text):
        return None
    with open(os.path.join(folder, f'{code}.cr'), 'wb') as f:
        f.write(no_face(text).encode('latin-1'))
    return f'{code}.cr'


def copy_character(src: str, new: str, dirs, folder: str) -> list:
    """Write new's files into folder from src's. Returns the files written."""
    files = find_source(src, dirs)
    missing = [e for e in REQUIRED if e not in files]
    if missing:
        raise ValueError(f'no {src}.{missing[0]} found in ' + ', '.join(d for d in dirs if d) +
                         ' (set Character files in the add-on preferences to the game\'s character files)')
    written = []
    for ext, path in files.items():
        data = open(path, 'rb').read()
        if ext == 'cr':
            data = rewrite_cr(data.decode('latin-1'), new).encode('latin-1')
        out = os.path.join(folder, f'{new}.{ext}')
        with open(out, 'wb') as f:
            f.write(data)
        written.append(os.path.basename(out))
    return written


def bone_names(path: str) -> list:
    from .rdrformats import skel
    try:
        return [b.name for b in skel.load(path).bones]
    except (OSError, ValueError):
        return []
