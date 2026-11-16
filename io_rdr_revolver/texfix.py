"""Textures made fit for export without the user's help:

    an image without a picture (its file moved or renamed, or never loaded): loaded again, else its file looked for
        by name in the folders near the work (the .blend's, the level's or bundle's, the character files', the export
        folder, and the folder the image last pointed to, two folders deep), loaded and packed into the .blend
    still none: a small texture of the material's color, so the export goes on (a warning says which)
    sides not powers of two (a bundle needs them): resized to the nearest powers of two, at most MAX_SIDE
"""
from __future__ import annotations

import os

import bpy
import numpy as np

IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.tga', '.bmp', '.tif', '.tiff', '.dds', '.exr', '.webp')
MAX_SIDE = 2048
SEARCH_DEPTH = 2
FLAT = 8  # a flat color texture's sides


def has_picture(image) -> bool:
    return image is not None and image.size[0] > 0 and image.size[1] > 0


def search_dirs(*extra):
    out = []
    if bpy.data.filepath:
        out.append(os.path.dirname(bpy.data.filepath))
    out += [d for d in extra if d]
    seen, uniq = set(), []
    for d in out:
        d = os.path.normcase(os.path.abspath(d))
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            uniq.append(d)
    return uniq


def find_file(image, dirs):
    """The image's file by its name (or the image's own name with an image extension) in dirs, a few folders deep."""
    wanted = set()
    if image.filepath:
        base = os.path.basename(bpy.path.abspath(image.filepath)).lower()
        if base:
            wanted.add(base)
    stem = os.path.splitext(image.name)[0].lower()
    wanted.update(stem + e for e in IMAGE_EXTS)
    if image.name.lower().endswith(IMAGE_EXTS):
        wanted.add(image.name.lower())
    for top in dirs:
        top_depth = top.rstrip(os.sep).count(os.sep)
        for root, subdirs, files in os.walk(top):
            if root.count(os.sep) - top_depth >= SEARCH_DEPTH:
                subdirs[:] = []
            for f in files:
                if f.lower() in wanted:
                    return os.path.join(root, f)
    return None


def recover(image, dirs):
    """Give the image its picture back if its file can be had. Returns where it came from, or ''."""
    if has_picture(image):
        return 'loaded'
    if image.filepath and os.path.isfile(bpy.path.abspath(image.filepath)):
        try:
            image.reload()
        except RuntimeError:
            pass
        if has_picture(image):
            return bpy.path.abspath(image.filepath)
    own = os.path.dirname(bpy.path.abspath(image.filepath)) if image.filepath else ''
    path = find_file(image, dirs + search_dirs(own, os.path.dirname(own) if own else ''))
    if not path:
        return ''
    image.source = 'FILE'
    image.filepath = path
    try:
        image.reload()
    except RuntimeError:
        return ''
    if not has_picture(image):
        return ''
    try:
        image.pack()  # kept in the .blend from now on
    except RuntimeError:
        pass
    return path


def material_color(bmat):
    """The material's own color: the Base Color (or Color) its shader has when no image feeds it, else its
    viewport color."""
    if bmat is not None and bmat.use_nodes and bmat.node_tree:
        for node in bmat.node_tree.nodes:
            for key in ('Base Color', 'Color'):
                sock = node.inputs.get(key) if hasattr(node, 'inputs') else None
                if sock is not None and hasattr(sock, 'default_value') and len(sock.default_value) >= 3 and \
                        node.type in ('BSDF_PRINCIPLED', 'BSDF_DIFFUSE', 'EMISSION'):
                    return tuple(sock.default_value[:3]) + (1.0,)
    if bmat is not None:
        return tuple(bmat.diffuse_color[:3]) + (1.0,)
    return (0.8, 0.8, 0.8, 1.0)


def flat(color):
    """A small texture of a material color (Blender's linear values, made the display values a texture holds)."""
    lin = np.clip(np.array(color, np.float32), 0, 1)
    rgb = np.where(lin[:3] <= 0.0031308, lin[:3] * 12.92, 1.055 * np.power(lin[:3], 1 / 2.4) - 0.055)
    c = (np.concatenate([rgb, lin[3:4]]) * 255 + 0.5).astype(np.uint8)
    return np.tile(c, (FLAT, FLAT, 1))


def power_of_two(rgba, max_side=MAX_SIDE):
    """rgba (rows, uint8) resized so each side is the nearest power of two (at most max_side), bilinear (a 2x2
    average first for each halving, so a big picture made small keeps its detail evenly)."""
    while max(rgba.shape[0], rgba.shape[1]) > 2 * max_side and rgba.shape[0] % 2 == 0 and rgba.shape[1] % 2 == 0:
        f = rgba.astype(np.float32)
        rgba = ((f[0::2, 0::2] + f[1::2, 0::2] + f[0::2, 1::2] + f[1::2, 1::2]) / 4 + 0.5).astype(np.uint8)
    h, w = rgba.shape[:2]

    def side(n):
        p = 1 << max(0, int(round(np.log2(max(n, 1)))))
        return min(max(p, 1), max_side)
    nw, nh = side(w), side(h)
    if (nw, nh) == (w, h):
        return rgba
    src = rgba.astype(np.float32)
    ys = (np.arange(nh) + 0.5) * h / nh - 0.5
    xs = (np.arange(nw) + 0.5) * w / nw - 0.5
    y0 = np.clip(np.floor(ys).astype(int), 0, h - 1)
    x0 = np.clip(np.floor(xs).astype(int), 0, w - 1)
    y1, x1 = np.clip(y0 + 1, 0, h - 1), np.clip(x0 + 1, 0, w - 1)
    fy = np.clip(ys - y0, 0, 1)[:, None, None]
    fx = np.clip(xs - x0, 0, 1)[None, :, None]
    top = src[y0][:, x0] * (1 - fx) + src[y0][:, x1] * fx
    bot = src[y1][:, x0] * (1 - fx) + src[y1][:, x1] * fx
    return np.clip(top * (1 - fy) + bot * fy + 0.5, 0, 255).astype(np.uint8)


def pixels_for(image, bmat, name, dirs, notes, pixels_of, bundle=True, max_side=MAX_SIDE):
    """The texture's pixels for export, fixing what can be fixed (see the module). pixels_of: image -> rows.
    notes: a list given what was done. bundle: sides made powers of two."""
    if image is not None and not has_picture(image):
        found = recover(image, dirs)
        if found:
            notes.append(f'{name}: its image had no picture: loaded {found} and packed it into the .blend')
    if has_picture(image):
        rows = pixels_of(image)
    else:
        rows = flat(material_color(bmat))
        notes.append(f'{name}: no picture for its image ({image.name if image else "none"}) and no file found by '
                     f'its name: exported as the material\'s flat color. Open the image to use it')
    if bundle:
        h, w = rows.shape[:2]
        fixed = power_of_two(rows, max_side)
        if fixed.shape[:2] != (h, w):
            why = 'the game needs powers of two' if max(w, h) <= max_side else f'at most {max_side} for a level'
            notes.append(f'{name}: {w} x {h} resized to {fixed.shape[1]} x {fixed.shape[0]} ({why})')
        rows = fixed
    return rows
