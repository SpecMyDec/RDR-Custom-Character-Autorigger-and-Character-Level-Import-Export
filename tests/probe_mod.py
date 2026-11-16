# Probe the binary .mod/.xmod layout as the Angel Studios importer reads it; report where parsing lands vs EOF.
# python probe_mod.py <file|dir> [--verbose]
import os, struct, sys
from collections import Counter


class R:
    def __init__(self, d):
        self.d, self.p = d, 0

    def u(self, fmt):
        v = struct.unpack_from('<' + fmt, self.d, self.p)
        self.p += struct.calcsize('<' + fmt)
        return v if len(v) > 1 else v[0]

    def cstr(self):
        # the version string ends in a null, names in a space (2.12) or a null
        e = self.p
        while self.d[e] not in (0, 0x20):
            e += 1
        s = self.d[self.p:e].decode('latin-1')
        self.p = e + 1
        return s


def parse(d, verbose=False):
    r = R(d)
    e = d.index(b'\0')
    ver = d[:e].decode()
    r.p = e + 1
    v = ver.split()[-1]
    nv, nn, nc, nt1, nt2, ntan, nmat, nadj, nprim, nmtx = r.u('10I')
    nres = r.u('I') if v != '2.00' else 0
    r.p += nv * 12 + nn * 12 + nc * 16 + nt1 * 8 + nt2 * 8 + ntan * 12
    mats = []
    for _ in range(nmat):
        name = r.cstr()
        packets, prims, ntex, illum = r.u('4I')
        r.p += 48
        texs = [r.cstr() for _ in range(ntex)]
        params = {}
        if v != '2.00':
            for _ in range(r.u('I')):
                ptype = r.u('I')
                pname = r.cstr()
                if ptype == 2:
                    params[pname] = r.u('f')
                else:
                    raise ValueError(f'param type {ptype} at {r.p:#x}')
        mats.append((name, packets, prims, texs, params))
    wide = v in ('2.00', '2.10')
    for name, packets, prims, texs, params in mats:
        for _ in range(packets):
            na, np_, nm, nr = r.u('4I' if wide else '4H')
            r.p += na * (24 if wide else 12)
            for _ in range(nr):
                r.p += (8 if wide else 4) + 16
            num = 'I' if wide else 'B'
            for _ in range(np_):
                t = r.u(num)
                n = 3 if t == 0 else r.u(num)
                r.p += n * struct.calcsize(num)
            r.p += nm * struct.calcsize(num)
    # 2.00/2.10 trailer: " mtxv " then a count per matrix, " mtxn " likewise
    trailer = []
    while r.p < len(d) and d[r.p] == 0x20:
        r.p += 1
        tag = r.cstr()
        counts = [r.u('I') for _ in range(nmtx)]
        trailer.append((tag, counts))
    if verbose:
        print('  trailer', trailer)
        print(ver, dict(v=nv, n=nn, c=nc, t1=nt1, t2=nt2, tan=ntan, mat=nmat, adj=nadj, prim=nprim, mtx=nmtx, res=nres))
        for m in mats: print('  mat', m[0], 'packets', m[1], 'prims', m[2], m[3], m[4])
    return v, r.p, len(d)


def main():
    path = sys.argv[1]
    files = [path] if os.path.isfile(path) else [os.path.join(dp, f) for dp, _, fs in os.walk(path) for f in fs
                                                  if f.endswith(('.mod', '.xmod'))]
    res = Counter()
    bad = []
    for f in files:
        d = open(f, 'rb').read()
        if not d.startswith(b'version: 2'):
            continue
        try:
            v, end, size = parse(d, '--verbose' in sys.argv)
            key = (v, 'exact' if end == size else 'off')
            if end != size and len(bad) < 8: bad.append((f, end, size))
        except Exception as e:
            v = d[9:13].decode()
            key = (v, 'error')
            if len(bad) < 8: bad.append((f, repr(e)[:80]))
        res[key] += 1
    for k, n in sorted(res.items()): print(k, n)
    for b in bad: print(' ', b)


if __name__ == '__main__':
    main()
