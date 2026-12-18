"""Moving parts in levels: the SAN0 (animation) and SKE0 (skeleton) chunks.

A level zone whose name contains "anim" (zone_windmillBlade_anim_01,
zone_gondola_wheel_anim_01 ...) gets a lvlZoneAnimation (Xbox 0x82950). Its
mesh is an ordinary level MOD0 in WORLD space; the animation is the two chunks
RIGHT AFTER that MOD0 in the level bundle: SAN0 at mesh+1, SKE0 at mesh+2
(0x82A70 looks them up by the zone's resource index + 1 / + 2). The bytes are
the same on the PS2 and the Xbox (only the chunk padding differs).

Default play mode (0x82EB0 mode 1): phase += speed / frames * dt * 30, wrapped
to 0..1 -- the clip LOOPS forever at 30 frames a second.

SKE0, one bone "root" at the pivot (237 of 261 shipped 1-bone skeletons are
this exact template; only the two copies of the position differ):
    +0x5C f32[3] position, +0x98 f32[3] position again.

SAN0 (read by the sampler at 0xDCA80):
    +0x00 u32 name offset (0x1C)
    +0x04 u16 frames, +0x06 u16 channels (6 a bone), +0x08 u16 1, +0x0A u16 10000
    +0x14 u32 offset of the track block, +0x18 u32 offset of the frame data (0x90)
    +0x1C name "lvl_<level>_<zone minus zone_ and _01>", NUL, padded to 4
    track block: u32 1, u32 scales off, u32 bases off, u32 map off, u32 words a frame
    scales f32[channels], bases f32[channels], map u8[channels]
    frame data: frames x words u32.
Channels come in triples (position x y z, then rotation x y z per bone, game
axes, radians). map[triple] = which word of the frame holds the triple, 0xFF =
constant (its bases). A word packs the triple as 11 / 10 / 11 bits
(bits 0-10, 11-20, 21-31); value = base + step * scale (steps unsigned).
The rotation is applied as Ry . Rz . Rx (X first) -- the bone convention.
"""

import math
import struct

BITS = (11, 10, 11)
SHIFT = (0, 11, 21)
TINY = (2.0 ** -22, 2.0 ** -21, 2.0 ** -22)   # what shipped clips carry for a still channel

SKE0_TEMPLATE = bytes.fromhex(
    "01030300983a03000c000000726f6f74006c7400" + "cd" * 56 +
    "8ee30800" + "00" * 12 + "00" * 12 + "00" * 18 + "cdcd" +
    "ff030303" + "db0f49c0" * 3 + "db0f4940" * 3 + "00" * 12)
SKE0_SIZE = 0xC0                 # as shipped (PS2 chunk); zeros past +0xA4


def ske0(pivot) -> bytes:
    """A one-bone skeleton with its bone at `pivot` (game x, y, z)."""
    b = bytearray(SKE0_TEMPLATE.ljust(SKE0_SIZE, b'\0'))
    p = struct.pack('<3f', *pivot)
    b[0x5C:0x68] = p
    b[0x98:0xA4] = p
    return bytes(b)


def read_ske0(b: bytes) -> dict:
    return {'bones': b[0], 'pivot': struct.unpack_from('<3f', b, 0x5C)}


def read_san0(b: bytes) -> dict:
    """Decode a SAN0 into {'name', 'frames', 'channels', 'scales', 'bases',
    'map', 'words', 'steps' (frames x channels ints, None = constant),
    'values' (frames x channels floats), 'extra' (+0x08..+0x14)}."""
    no = struct.unpack_from('<I', b, 0)[0]
    name = b[no:b.index(b'\0', no)].decode('latin-1')
    frames, nch = struct.unpack_from('<HH', b, 4)
    tb, data = struct.unpack_from('<II', b, 0x14)
    one, so, bo, mo, words = struct.unpack_from('<5I', b, tb)
    scales = list(struct.unpack_from('<%df' % nch, b, so))
    bases = list(struct.unpack_from('<%df' % nch, b, bo))
    cmap = list(b[mo:mo + nch])
    steps, values = [], []
    for f in range(frames):
        row = struct.unpack_from('<%dI' % words, b, data + 4 * words * f) if words else ()
        st, va = [], []
        for c in range(nch):
            w = cmap[c - c % 3]
            if w == 0xFF:
                st.append(None)
                va.append(bases[c])
                continue
            k = c % 3
            q = (row[w] >> SHIFT[k]) & ((1 << BITS[k]) - 1)
            st.append(q)
            va.append(bases[c] + q * scales[c])
        steps.append(st)
        values.append(va)
    return {'name': name, 'frames': frames, 'channels': nch, 'scales': scales,
            'bases': bases, 'map': cmap, 'words': words, 'steps': steps,
            'values': values, 'extra': b[8:0x14], 'one': one}


def pack_san0(name: str, frames: int, nch: int, scales, bases, cmap, words,
              steps, extra=None) -> bytes:
    """Write a SAN0 from already quantised steps (the shipped layout)."""
    nm = name.encode('latin-1') + b'\0'
    tb = (0x1C + len(nm) + 3) & ~3
    so = tb + 20
    bo = so + 4 * nch
    mo = bo + 4 * nch
    data = (mo + nch + 15) & ~15
    out = bytearray(data + 4 * words * frames)
    struct.pack_into('<IHH', out, 0, 0x1C, frames, nch)
    out[8:0x14] = extra if extra is not None else struct.pack('<HH8x', 1, 10000)
    struct.pack_into('<II', out, 0x14, tb, data)
    out[0x1C:0x1C + len(nm)] = nm
    struct.pack_into('<5I', out, tb, 1, so, bo, mo, words)
    struct.pack_into('<%df' % nch, out, so, *scales)
    struct.pack_into('<%df' % nch, out, bo, *bases)
    out[mo:mo + nch] = bytes(cmap)
    for f in range(frames):
        row = [0] * words
        for c in range(nch):
            w = cmap[c - c % 3]
            if w == 0xFF or steps[f][c] is None:
                continue
            row[w] |= (steps[f][c] & ((1 << BITS[c % 3]) - 1)) << SHIFT[c % 3]
        struct.pack_into('<%dI' % words, out, data + 4 * words * f, *row)
    return bytes(out)


def san0(name: str, values) -> bytes:
    """A one-bone clip from per-frame (px, py, pz, rx, ry, rz) in game space.

    Position = the bone's WORLD position, rotation = Ry . Rz . Rx radians
    relative to the rest pose. Each triple that never changes is stored as a
    constant, except the position, which every shipped clip keeps in word 0.
    """
    values = [list(map(float, v)) for v in values]
    if not values:
        raise ValueError('a moving part needs at least one frame')
    frames, nch = len(values), 6
    scales, bases, steps_t = [0.0] * nch, [0.0] * nch, []
    cmap = [0xFF] * nch
    words = 0
    for t in range(0, nch, 3):
        moving = any(abs(values[f][c] - values[0][c]) > 1e-6
                     for f in range(frames) for c in range(t, t + 3))
        if moving or t == 0:
            cmap[t:t + 3] = [words] * 3
            words += 1
    for c in range(nch):
        col = [v[c] for v in values]
        lo, hi = min(col), max(col)
        k = c % 3
        top = (1 << BITS[k]) - 1
        bases[c] = lo
        scales[c] = (hi - lo) / top if hi - lo > 1e-9 else TINY[k]
    steps = []
    for v in values:
        row = []
        for c in range(nch):
            if cmap[c - c % 3] == 0xFF:
                row.append(None)
                continue
            top = (1 << BITS[c % 3]) - 1
            q = int(round((v[c] - bases[c]) / scales[c])) if scales[c] > TINY[c % 3] else 0
            row.append(max(0, min(top, q)))
        steps.append(row)
    return pack_san0(name, frames, nch, scales, bases, cmap, words, steps)


def anim_name(level: str, zone: str) -> str:
    """The name the game gives a zone's clip: 'lvl_hng' + 'gondola_wheel_anim'."""
    z = zone[5:] if zone.lower().startswith('zone_') else zone
    if z.endswith('_01'):
        z = z[:-3]
    lv = level if level.lower().startswith('lvl_') else 'lvl_' + level
    return '%s_%s' % (lv, z)


# --------------------------------------------------------------- rotations
# Game rotation R = Ry(b) . Rz(c) . Rx(a) acting on column vectors.

def euler_to_matrix(a, b, c):
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    rx = ((1, 0, 0), (0, ca, -sa), (0, sa, ca))
    ry = ((cb, 0, sb), (0, 1, 0), (-sb, 0, cb))
    rz = ((cc, -sc, 0), (sc, cc, 0), (0, 0, 1))
    return _mul(ry, _mul(rz, rx))


def matrix_to_euler(m, prev=None):
    """Angles (a, b, c) with Ry(b).Rz(c).Rx(a) == m; `prev` keeps a run of
    frames continuous (no 2 pi jumps between neighbours)."""
    # m = Ry Rz Rx:  m[1][0] = sin c ; m[1][1] = cos c cos a ; m[1][2] = -cos c sin a
    #                m[0][0] = cos b cos c ; m[2][0] = -sin b cos c
    sc = max(-1.0, min(1.0, m[1][0]))
    c = math.asin(sc)
    if abs(sc) < 0.999999:
        a = math.atan2(-m[1][2], m[1][1])
        b = math.atan2(-m[2][0], m[0][0])
    else:                                   # gimbal: pick a = 0
        a = 0.0
        b = math.atan2(m[0][2], m[2][2])
    out = [a, b, c]
    if prev is not None:
        for i in range(3):
            while out[i] - prev[i] > math.pi:
                out[i] -= 2 * math.pi
            while out[i] - prev[i] < -math.pi:
                out[i] += 2 * math.pi
    return tuple(out)


def _mul(p, q):
    return tuple(tuple(sum(p[i][k] * q[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def spin_values(pivot, axis: str, seconds: float, turns: int = 1, fps: int = 30):
    """Frames for a steady spin round a game axis ('x', 'y', 'z'), one loop =
    `seconds`. Angles kept in -pi..pi like the shipped windmill."""
    frames = max(2, int(round(seconds * fps)))
    i = 'xyz'.index(axis.lower()[-1])
    sign = -1.0 if axis.startswith('-') else 1.0
    out = []
    for f in range(frames):
        ang = sign * 2 * math.pi * turns * f / frames
        ang = math.atan2(math.sin(ang), math.cos(ang))
        r = [0.0, 0.0, 0.0]
        r[i] = ang
        out.append(tuple(pivot) + tuple(r))
    return out


def swing_values(pivot, axis: str, degrees: float, seconds: float, fps: int = 30):
    """Frames for a back-and-forth swing (sine) round a game axis."""
    frames = max(2, int(round(seconds * fps)))
    i = 'xyz'.index(axis.lower()[-1])
    amp = math.radians(degrees)
    out = []
    for f in range(frames):
        r = [0.0, 0.0, 0.0]
        r[i] = amp * math.sin(2 * math.pi * f / frames)
        out.append(tuple(pivot) + tuple(r))
    return out


def bob_values(pivot, offset, seconds: float, fps: int = 30):
    """Frames for a there-and-back slide by `offset` (game x, y, z)."""
    frames = max(2, int(round(seconds * fps)))
    out = []
    for f in range(frames):
        s = 0.5 - 0.5 * math.cos(2 * math.pi * f / frames)
        out.append(tuple(pivot[k] + offset[k] * s for k in range(3)) + (0.0, 0.0, 0.0))
    return out
