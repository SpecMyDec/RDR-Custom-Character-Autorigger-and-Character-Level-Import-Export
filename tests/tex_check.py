# Decode shipped textures, re-encode them, and measure what the encoders lose: python tex_check.py <xtex dir> <png out>
import os, struct, sys, zlib
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'io_rdr_revolver'))
from rdrformats import tex  # noqa: E402


def save_png(path, img):
    h, w = img.shape[:2]
    raw = b''.join(b'\0' + img[y].tobytes() for y in range(h))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
                chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def psnr(a, b):
    mse = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean()
    return 99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse)


src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
res = Counter()
scores = {}
shown = Counter()
for f in sorted(os.listdir(src))[:1500]:
    if not f.endswith('.xtex'):
        continue
    data = open(os.path.join(src, f), 'rb').read()
    try:
        t = tex.read(data)
    except Exception as e:
        res[('read error', repr(e)[:60])] += 1
        continue
    res[('read', t.type)] += 1
    img = t.image
    if shown[t.type] < 1:
        save_png(os.path.join(out, f'{t.type}_{f[:-5]}.png'), img)
        shown[t.type] += 1
    if img.shape[0] < 8 or img.shape[1] < 8:
        continue
    for kind, ttype, platform in (('DXT1', tex.DXT1, 'xbox'), ('DXT5', tex.DXT5, 'xbox'), ('P8', tex.PA8, 'ps2')):
        if kind == 'P8' and res[('scored', 'P8')] >= 60:
            continue
        enc = tex.encode(img, ttype, mips=True, platform=platform)
        back = tex.read(enc)
        res[('scored', kind)] += 1
        # sizes must match the layout rule so the game reads every level
        w, h, tt, n = struct.unpack_from('<4H', enc)
        pal = 4 * tex.PALETTE.get(tt, 0)
        want = tex.HEADER + pal + sum(tex.level_size(tt, lw, lh) for lw, lh in tex.level_dims(w, h, n))
        if want != len(enc):
            res[('SIZE MISMATCH', kind)] += 1
        ref = img if kind != 'DXT1' else np.concatenate([img[..., :3], np.full(img.shape[:2] + (1,), 255, np.uint8)], -1)
        scores.setdefault(kind, []).append(psnr(ref, back.image))
for k in sorted(res, key=str):
    print(k, res[k])
for k, v in scores.items():
    v = np.array(v)
    print(f'{k}: PSNR median {np.median(v):.1f} dB, worst {v.min():.1f} dB over {len(v)} textures')
