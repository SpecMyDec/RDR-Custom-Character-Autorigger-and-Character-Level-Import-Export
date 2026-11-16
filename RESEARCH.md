# Red Dead Revolver Modding: How the Game Works and How the Tools Were Made

This document records how Red Dead Revolver (Rockstar San Diego / Angel Studios, 2004) was taken apart to build a set
of modding tools, for both the **Xbox version, played through the PC recomp**, and the **PS2 version, played in
PCSX2**. It teaches three things:

1. how the game stores characters, levels, textures and archives, and how the Xbox and PS2 versions differ;
2. how each fact was found, so you can repeat or extend the work;
3. what each tool in this folder does and how to use it.

Setup steps for every tool are in `README.txt` beside this file. This document explains the *why*.

All addresses are for the **USA release** (Xbox XBE SHA-1 `6e4f5a20...`, PS2 `SLUS_205.00`). Other regions have
the same code at different addresses.

---

## Contents

1. [The toolkit at a glance](#1-the-toolkit-at-a-glance)
2. [The game's files](#2-the-games-files)
3. [Archives: the Dave format](#3-archives-the-dave-format)
4. [Models: .mod and .xmod](#4-models-mod-and-xmod)
5. [Skeletons and characters](#5-skeletons-and-characters)
6. [Compiled bundles: .xrsc / .rsc](#6-compiled-bundles-xrsc--rsc)
7. [The Xbox MOD0 mesh](#7-the-xbox-mod0-mesh)
8. [The PS2 MOD0 mesh and the VU1 microcode](#8-the-ps2-mod0-mesh-and-the-vu1-microcode)
9. [Textures on both platforms](#9-textures-on-both-platforms)
10. [Levels](#10-levels)
11. [Xbox vs PS2: the differences in one table](#11-xbox-vs-ps2-the-differences-in-one-table)
12. [Disassembling the Xbox recomp](#12-disassembling-the-xbox-recomp)
13. [The recomp additions: mods folder, trainer, error reporting](#13-the-recomp-additions-mods-folder-trainer-error-reporting)
14. [Disassembling the PS2 version](#14-disassembling-the-ps2-version)
15. [Using the tools: workflows](#15-using-the-tools-workflows)
16. [Showdown maps and new levels](#16-showdown-maps-and-new-levels)
17. [Text tables (.strtbl)](#17-text-tables-strtbl)
18. [Moving mods between PS2 and Xbox](#18-moving-mods-between-ps2-and-xbox)
19. [Limits, known problems and open questions](#19-limits-known-problems-and-open-questions)
20. [Credits](#20-credits)

---

## 1. The toolkit at a glance

| Folder | Tool | Platform | What it does |
|---|---|---|---|
| `1 Blender Add-on` | **io_rdr_revolver** 0.18.2 | both | Imports and exports models (`.mod`, `.xmod`), skeletons (`.skel`), textures (`.xtex`, `.tex`) and compiled bundles (`.xrsc`, `.rsc`). Also builds new character slots, makes skeletons that fit custom models, and edits levels on both platforms: meshes, textures, collision, spawns, paths and volumes. |
| `2 RDR Data Editor` | **RDR Data Editor.exe** + `ps2build.py`, `modconvert.py` (source in `source\`) | both | Takes loose mod files and rebuilds the game's `.dat` archives, laid out exactly as the game's own: a patched test ISO for PCSX2, or the Xbox recomp's game folder. It also makes new levels and Showdown maps, converts whole mods between PS2 and Xbox, edits HUD text (`.strtbl`), turns PNGs into textures, extracts, packs, imports and exports archives, and keeps saved mod sessions. |
| `3 Xbox Recomp Trainer and Mods Loader` | patched **RDR.exe** + source | Xbox (recomp) | A *mods* folder that overrides any game file, a TRAINER tab (noclip, free cam, freeze, invincibility, unlocks, level pick, character swap including your own characters), and readable error messages instead of silent crashes. |
| `4 Research Scripts` | small Python scripts | both | The analysis helpers: VU1 disassembler, Dave archive lister, archive layout checker, text table dump/rebuild, bundle survey, and byte-exact round-trip tests. |

The basic rule behind all of it: **a writer is only trusted after it rebuilds the game's own files exactly** (or, where
exact bytes are impossible, after it rebuilds them so they decode to the same data). Every format below was checked
against thousands of shipped files before anything was tried in game.

---

## 2. The game's files

Red Dead Revolver runs on Angel Studios' **AGE** engine (Angel Game Engine), also used by *Midnight Club* and
*Smuggler's Run*. Its data falls into three kinds:

- **Text files** for anything a designer tunes: `.cr` (character), `.skel` (skeleton), `.lvl` (level), `.csv`
  (tables such as `levelflow.csv`), `.dam`, `.hot`, `.sphs`, `.msd`, `.rep`, `.swt`, `.acc`, `.tail`, and more.
  You can edit these in any text editor.
- **Source assets** in the engine's interchange formats: models `.mod` / `.xmod`, textures `.tex` / `.xtex`.
  The game can load some of these directly (level props, for example).
- **Compiled bundles**, `.rsc` (PS2) / `.xrsc` (Xbox), each with a name list `.rnt` / `.xrnt`. These hold
  platform-ready data: GPU-ready meshes, swizzled textures and palettes. Characters and level geometry are drawn
  from bundles, not from `.mod` files.

The `x` prefix (`.xmod`, `.xtex`, `.xrsc`, `.xznes`) marks the Xbox build of a file. Everything sits inside **Dave
archives** (`.dat`).

| Archive | Holds |
|---|---|
| `swat.dat` | all characters: 181 `.cr` codes (the same list on both platforms), skeletons, bundles, animations, fonts and shared resources. 48 codes starting with `m` are the multiplayer unlockables. |
| `front.dat` | front end (menus) |
| `lvls_sng/<level>.dat`, `lvls_m2/`, `lvls_m4/` | one archive per level: story and 2- and 4-player levels |
| `pupshow.dat` | cutscenes, including face animation |
| `banks.dat`, `streams.dat` | sound banks and streams |

Character codes are three letters (`aka`, `red`, `jck`, `srd`, `gbw`...), and the game builds every file name from the
code: `aka.cr`, `aka.skel`, `aka_lods.xrsc`, `aka_lod_01`, `hat_aka_lod_01`.

---

## 3. Archives: the Dave format

Both platforms use the same archive format, in two variants:

- **`DAVE`**: plain names, usually uncompressed files.
- **`Dave`**: names packed into 6-bit codes with a shared-prefix scheme, files usually zlib-compressed.

Layout:

```
0x000  magic "DAVE" or "Dave", u32 count, u32 entry table size, u32 name table size
0x800  entries, 16 bytes each: u32 name offset, u32 file offset, u32 full size, u32 stored size
0x800 + entry table size   names
...    file data, aligned
```

A packed name is read 6 bits at a time from 24-bit groups. Codes index the character set
`"\0 #$()-./?0123456789_abcdefghijklmnopqrstuvwxyz~\x7F"`. A first code of 0x38 or more means "start with the first
*n* characters of the previous name", which is how long shared paths stay small. Folder entries end in `/`.

What mattered for rebuilding archives the game accepts:

- **Layout: the sector rule.** Every shipped archive, on both platforms, from `swat.dat` (45,881 files on Xbox) to
  each level, lays its file data out the same way: each file 32 bytes after the last, **but a file that would cross
  a 2048-byte sector starts at the next sector**. The rule matched every file of every archive checked (45,880 of
  45,880 in Xbox `swat.dat`, all of tomb, front and ranch2 on both platforms). The archive ends on a whole sector.
- **Layout: load order.** The file data is **not** in name order: it is in the order the game loads it (`swat.strtbl`,
  then the fonts, ...). The name table stays sorted; only the data moves.
- **No directory entries** in any shipped archive.
- **Compression per archive.** `swat.dat`, `front.dat` and the levels are `Dave` with **compressed names and
  compressed files**. With an uncompressed `swat.dat` the game stops at its first load. `banks.dat`, `pupshow.dat`
  and `streams.dat` are `DAVE`, uncompressed. Within an archive a few file types are kept stored (`.xck` on Xbox) and
  the builder keeps each file compressed or stored as the original has it.

What breaks when the layout is ignored:

- **Xbox:** a `swat.dat` packed with every file 32 bytes apart (files crossing sectors) or with directory entries and
  2048-byte alignment crashes the recomp about 5 seconds into boot, while loading fonts and resources (a null read,
  or *Heap overrun* in a 2,243 KB static heap). Laid out by the rule above it boots and plays.
- **PS2:** packed in name order with every file on its own sector, `swat.dat` grew from 304 MB to 362 MB. It no
  longer fitted its place on the disc, went to the end of the ISO, and the disc seeked back and forth during loads:
  levels loaded slower. Laid out by the rule and in the original's order it is 303 MB, goes back in place, and every
  file is where the original had it.

The RDR Data Editor builds an archive with `dave.py` and then re-lays it (`ps2build.py`, `game_layout()`): the
original's data order, the sector rule, the original's per-file compression, whole sectors. A **new** archive (a new
level) has no original, so it takes the order of the archives it was made from: the Showdown map's shared files in
Ranch's order, a story level's place in that level's order (`new_archive_order()`). `4 Research Scripts/dat_layout.py`
checks any archive against the rule.

**How it was found:** EdnessP's `dave.py` already reads and writes the format, so it was used rather than rewritten.
The *settings* each archive needs were found by reading the original archives' headers; the layout rule by sorting
every file by offset and asking where each one could have gone after the one before it. `ps2build.py`'s
`archive_info()` reports names, compression, directories, and alignment (the greatest common divisor of file
offsets). Each setting was then tested in PCSX2. `4 Research Scripts/dave_ls.py` lists any archive and dumps single
files from it without extracting the whole thing.

**Prototype builds** of the game use `.zip` archives instead. The builder's archive tool can write `.zip` for them.

---

## 4. Models: .mod and .xmod

`.mod` (PS2) and `.xmod` (Xbox) share one container per version:

- **1.10**: text. 1,012 shipped `.xmod` files are text. Dummiesman's importer reads text 1.06–1.10.
- **2.00 / 2.10 / 2.12**: binary. 2.12 is the retail version.

A binary model holds materials (names, texture names, colours), then **packets**. A packet is a batch of vertices
with its own short list of bone matrices ("adjuncts"), drawn as triangle strips. Every shipped 2.12 model stays
within **58 adjuncts and 26 matrices per packet**, so the exporter fills packets to exactly those limits.

Facts that decide whether an export looks right:

- **Coordinates.** Game (x, y, z) = Blender (−x, z, y), and v becomes 1 − v. This mapping is a *rotation*, not a
  mirror, so triangle winding is unchanged.
- **PS2 `.mod` vertices are bone-relative.** Each position is stored relative to its bone. Without the `.skel`
  bind pose all body parts pile up at the origin, which was the bug in the older community importer. **Xbox `.xmod`
  positions are in model space.**
- **Hats and faces** (`hat_*`, `*_face`, one matrix) are relative to the `head` bone on *both* platforms.
- **Names cannot contain spaces.** A space ends a name in this format, so the exporter turns spaces into `_`.
- **Strips.** One older importer cut strips into triangles without alternating the winding, which flipped half the
  faces. The add-on alternates correctly and warns when a mesh has mixed facing.

**Verified:** `mod.py` writes every one of 3,454 shipped binary models back **byte for byte** (`roundtrip_mod.py`).
Rebuilt-from-triangles models draw the same triangles inside the limits (`rebuild_mod.py`).

---

## 5. Skeletons and characters

### .skel

A text file, `Version: 101`, holding nested bones with parent-relative offsets. Bone *names* are shared by every
character:

```
root, pelvis, spine_01, spine_02, neck_01, head,
clavicle_l/r, shoulder_l/r, elbow_l/r, wrist_l/r, thumb_*, finger_*,
hip_l/r, knee_l/r, ankle_l/r, toe_l/r
```

The `_l` side is Blender +x. Bone *positions* differ per character. For example, srd's arm is 0.49 long and aka's is
0.59, so each character carries its own `.skel`.

### .cr: the character file

A text file naming the character's parts. The fields that matter for modding:

| Field | Meaning |
|---|---|
| `FileNameRender` | bundle base name: the game loads `<name>_lods.xrsc` / `.rsc` |
| `FileNameSkel` | skeleton |
| `FileNameAnim` | animation set: keep the original so the character still moves |
| `Face` | `1` = the bundle has face-morph data (`MPH0`), `0` = none |
| `NumHeads` | extra heads: `<code>_hd<n>_lod_01` |

The other files beside a character are text as well. `.dam` is damage, `.hot` hot spots, `.sphs` collision spheres,
`.msd`, `.rep` and `.swt` are further per-character tables. `.acc` adds accessory bones: for example bty's hair has
`SkelInsert 6`, `NumBones 10`, and a `RepTable` pointing at a shared `.rep`/`.dam`. `.tail` holds physics for hair
and coat tails. Only some characters have `.acc` or `.tail`.

### How the game finds a character's meshes

Found in `crRenderData` (Xbox `0x273F20`) by following its format strings:

1. bundle `"%s_lods"`: loads `<code>_lods.xrsc` and `<code>_lods.xrnt`;
2. `"%s_lod_01"` is **required**. `"_lod_02"`... are optional, and the search stops at the first one missing;
3. `"hat_%s_lod_01"` is optional;
4. `"%s_hd%d_lod_01"` for each of `NumHeads`;
5. if `Face 1`: an `MPH0` chunk named `<code>` plus a `MOD0` named `<code>_face`.

`_nolods.xrnt` files are on the disc but **never loaded**: the string does not exist in the XBE.

Two crashes taught the rules above:

- *"Can't find any lods for 'gbw'"*: the mesh was named `gbw` instead of `gbw_lod_01`. The add-on now renames a mesh
  named after the code and refuses a bundle without `_lod_01`.
- A crash right after the loading screen when `Face 1` was set on a bundle without face morphs. The game reads a
  null pointer in the face-animation code (`0x1EE230`, via `0x1ED060`, block at `[char+0xC4]`). Custom bundles have
  no `MPH0`, so the add-on writes `Face 0`. (`aka` is `Face 0` in the original game, which is why a custom aka worked
  first time.)

### New character slots

A new code (say `gbw`) needs its own `.cr`, `.skel`, `.dam`, `.hot`, `.msd`, `.rep`, `.sphs` and `.swt`, plus any
`.ars`, `.tail` or `.acc` the source character has. The add-on's character export **"Copy files from"** copies a base
character's set under the new code. It points `FileNameRender` and `FileNameSkel` at the new code, keeps
`FileNameAnim`, and sets `Face 0`.

---

## 6. Compiled bundles: .xrsc / .rsc

Both platforms use the same container. Only the chunk *contents* differ.

```
"RSC0", u32 chunk count, u32 header size (the table rounded up to 0x80; 28 chunks -> 0x100)
table: (u32 tag, u32 END offset) per chunk
chunks...
```

| Tag | Contents |
|---|---|
| `MIP0` | texture pixels (platform format) |
| `PAL0` | palette |
| `TEX0` | texture record: points at its MIP0 and PAL0 chunks, holds a name |
| `MOD0` | one compiled mesh |
| `MPH0` | face morphs |
| `PMT0`, `BND0` | level physics materials, collision bounds |
| `NTG0`, `RSV0`, `SAN0`, `SKE0` | level navigation, visibility and other level data |

The **name list** (`.rnt` / `.xrnt`, magic `RNT0`) names chunks *by index* (aka's `MOD0` chunks 4, 5 and 6, for
example). The game looks names up with a **binary search over all loaded name lists** (`sub_84140`), so names must be
**sorted**. The writer sorts them.

Rules learned the hard way:

- **Chunk numbers are references.** Materials point at `TEX0` by chunk number, and level files point at `MOD0` and
  `BND0` by chunk number. Never renumber chunks in an existing bundle. The level exporter rebuilds *in place* for
  this reason.
- **The bundle and its name list must match.** *"Translate(N) – Expected MOD0, got MIP0"* means a new `.xrsc` was
  loaded with an old `.xrnt`.
- Shipped `TEX0` names are often garbage (such as `"1"`). The game uses chunk numbers. A material texture reference
  with high bits set is a *name hash* looked up globally (`0x83F50`).

---

## 7. The Xbox MOD0 mesh

An Xbox `MOD0` is literally a **memory image from the developers' MSVC debug heap**: you can still see `0xFDFDFDFD`
guard bytes and `0xDDDDDDDD` freed-memory fill. Pointers inside are stored as offsets from the chunk start.

```
header        (0x75303401, 0x2C, 0x80, offset of vertex buffer, ...); byte +1 = skeleton bone count (0 = rigid)
0x84          packet table, 20 bytes a packet:
                u16 flag (0; 1 on ~8% of packets, meaning unknown), u16 vertex format, u16 stride,
                u16 primitive (6 = D3DPT_TRIANGLESTRIP), u16 vertices, u16 indices,
                u16 first vertex, u16 first index, u32 bone list offset (0 for rigid)
...           bone lists, padded to 16 bytes with 0xFD
...           D3DVertexBuffer resource, then vertex data
...           u16 index buffer: every packet's strips joined
```

Vertex formats chosen by the model:

| Format | Stride | Used for | Layout |
|---|---|---|---|
| `0x112` | 32 | one bone (hats, faces) | pos f32×3, normal f32×3, uv f32×2 |
| `0x1116` | 36 | skinned, no blending | + 4 equal bone index bytes |
| `0x111A` | 44 | skinned with blending | pos, 4 bone bytes, 2 weights f32, normal, uv |
| `0x212` | 40 | two UV sets | |
| `0x142` | 24 | level geometry | pos, D3DCOLOR (BGRA baked light), uv; **no normals** |
| `0x242` | 32 | level geometry, second texture | + uv2 |

**Blending ("reskins").** In the `.xmod` source, a blended vertex has extra entries (adjunct, slot, weight, offset).
The offset is the model-space position minus the extra bone's bind position. Weights are **sequential**: with blend
values r1 and r2 the primary bone gets (1−r1)(1−r2), the first extra r1(1−r2), and the second r2. The add-on converts
between this and Blender vertex groups (`builder.weights_to_blend` / `blend_to_weights`), up to 3 bones a vertex.

**How it was found:** by laying shipped `.xmod` files next to the `MOD0` chunks built from them, and lining fields up
until a writer reproduced them. **575 of 582 shipped meshes rebuild byte-exact** from their `.xmod` (`rsc_rebuild.py`).
The first in-game test was **invisible** because the packet record was off by one `u16`. Once that was fixed, the
custom `aka_lods.xrsc` rendered and animated in game.

---

## 8. The PS2 MOD0 mesh and the VU1 microcode

The PS2 has no vertex buffers. Meshes are **VIF packets**: DMA'd command streams that unpack data into VU1 memory, run
a VU1 microprogram that skins and transforms it, and send it to the Graphics Synthesizer (GS).

### Header (a material table)

```
byte 0     material count
byte 1     bone count
u16        1
u32 @0x08  offset of the draw list
@0x10      material offsets -> 8-byte records (u32 TEX0 chunk number, u32 colour block offset)
colour     64 bytes (1,1,1,1 ... 1.0 at +60) + u32 0
draw list  8-byte descriptors per batch: u32 VIF offset, u16 size in qwords, u16 vertex count
```

Each material has its own VIF stream.

### One batch, as VIF commands

```
STCYCL 3,1
V4-32  batch head            (@base)
V4-32  GIF tag               (@base+1)  NLOOP = n | EOP
STROW 2048.0 ... ; V2-16     UV           -> value − 2048 − 8, scaled
STROW 65536  ... ; V3-8      normal       -> value − 65537
STROW 1024.0 ... ; V4-16     position     -> value − 1024 − bias (V3-32 at VU 0x28, e.g. 1028/1027.9375)
                   (big props use V4-32 floats instead)
V3-32  bias @0x28, ITOP base, MSCAL 0
```

The **position's w word** carries two things:

- bit 15 (`0x8000`) = *skip*: don't draw a triangle ending here, which is how strips restart;
- low bits = the bone matrix's VU address: **bone = (w − 210) / 4**.

Each mesh starts with `NOP`, `NOP imm=batch count`, a V4-32 bounding sphere at VU `0x29`, and `MSCAL 2`.

Strips start with a pair of skip vertices. The GS doesn't cull, so a strip's starting winding is arbitrary. The
importer orients each strip by its vertex normals: 60,045 strips agree, 267 don't.

### The batch head problem, and the VU1 microcode

Reading meshes was straightforward. **Writing** them hit a wall: the 4-word batch head had words with no obvious
formula, and a wrong head can hang the console. The answer was to read the program that consumes them, the **VU1
microcode**.

1. **SLUS_205.00 is packed.** Its `.text` is a 0x5D8-byte loader, and the real code is decompressed at run time, so
   the microcode cannot be found in the file on disc.
2. **PCSX2 savestates are zip files.** A `.p2s` contains `vu1MicroMem.bin`, `eeMemory.bin` and the rest of the
   machine's memory, already unpacked. Saving a state mid-level gives the microcode exactly as it runs.
3. **`4 Research Scripts/vudis.py`** disassembles VU micro memory (upper and lower instructions). The program starts
   with a jump table: `MSCAL 0` goes to the batch routine at 95, and `MSCAL 2` to mesh setup at 69.
4. Reading the batch routine showed that **only words 0 and 1 of the head are read**:
   - **word0 = flags**: bit 4 = skinned (bone address taken from position w), bit 2 = draw path. Shipped meshes use
     `6` for skinned and `2` for rigid.
   - **word1 = blend entry count**. A list sits at base+174 (V4-32, 2 qwords each): qword 0 = offset xyz + weight w,
     qword 1 = (vertex address, bone matrix address).
   - **Words 2 and 3 are never read.** The writer still fills them with the formulas seen in shipped data:
     word2 = (n+26)<<16 | `0x1116` or `0x0112`, and rigid word3 high = 36 + ceil(7n/4).
5. **VU1 memory layout**:
   - skinned meshes: bone matrices from 210 (4 qwords each, 52 bones up to 417), then 3 buffers at
     b0 = 210 + 4·bones with a step of (1024 − b0) // 3 (418/620/822 for 52 bones);
   - rigid meshes: buffers at 210/482/755;
   - most vertices per batch: **56 skinned, 70 rigid**, the largest seen in shipped meshes.

With that, the PS2 writer (`ps2rsc.py`) was finished. An aka PS2 import → export → import matches exactly: 928
vertices, 1,827 faces, 0 mm difference, every bone weight the same.

**Not done on PS2:** blending (word1 is written as 0, so each vertex follows one bone) and level bundles.

---

## 9. Textures on both platforms

### Source textures (.xtex / .tex)

A 14-byte header: u16 width, height, type, mip count, then 6 flag bytes (usually `01 00 ...`). Each level's size is
w·h·bpp/8 with no block rounding (so a 1×1 level of a 4-bit texture is 0 bytes). **Rows are stored bottom-first.**
Xbox uses mostly DXT1 (type 22) and DXT5 (type 26). PS2 uses 8-bit palettes (P8).

Types: 1 P8, 6 RGBA4444, 8/11 A8, **14 PA8** (256 colours, each with its own alpha), 15 P4, **16 PA4** (16 colours with
alpha), 17 RGB888, 18 RGBA8888, 22 DXT1, 24 DXT3, 26 DXT5. Palettes are stored BGRA with alpha 0–255 in the files.

**See-through textures** use PA8 or PA4 on both platforms: the menu portraits (`ui_mphoto_*`: the character over a
black background faded out), blood, shadow boxes, and the PS2's dust and smoke (white, the shape in the alpha). Some
effects are drawn differently per platform: PS2 `dustydebris` is a faint white mask (PA4), the Xbox one a speckled
DXT1 picture with 1-bit alpha.

**PNG to texture** (RDR Data Editor, *Convert images...*): a pure-numpy PNG reader (all colour types, 1–16 bit,
palette transparency), resized to power-of-two sides, flipped to bottom-first, encoded as the game would (PS2 P8/PA8,
Xbox DXT1/DXT5) or as chosen, or *like a game texture* (its type, size, mip count and flags). Transparency can come
from the PNG, from a black background (near-black pixels joined to the edges, so dark parts inside stay solid), from
one colour, or from brightness (white, for dust and smoke masks).

### Inside Xbox bundles

- `MIP0` = a Direct3D 8 texture resource. Format `0x08810B29` = P8 256×256, then **Morton-swizzled** 8-bit pixels.
- `PAL0` = D3DPalette + 256 BGRA colours.
- `TEX0` = 128 bytes with the name (e.g. `aka01`).

### Inside PS2 bundles

- `MIP0` header:
  - +0x28 psm: 5 = 8-bit/256 colours, 6 = 4-bit/16;
  - +0x29 extra mip count; +0x2C width; +0x2E height;
  - +0x30 = 1 means swizzled. Pixels are uploaded as CT32, so they must be un-swizzled with the PSMT8 or PSMT4 GS
    block layout. Other values mean linear.
  - Mip offsets are at +0x08. The writer also sets blocks = w·h/256 at 0x2A and 0x48, `01 01 h/2` at 0x30, and
    w/64 at 0x58.
- `PAL0`: header `01000001 01000000 04000000 00000000`, then the colours in **CSM1 order**: the GS stores 256-colour
  palettes with entries 8–15 and 16–23 swapped in every 32. **Alpha 0x80 = opaque** (the GS range is 0–128, not 255).
- `TEX0` = 192 bytes: w,h at +0x88, PAL0 chunk at +0x90, MIP0 chunk at +0x94, name at +0xA0.

A survey of 314 PS2 bundles decoded with no errors. Written textures come back pixel-exact.

### Texture auto-fix

Blender materials often point at images that are missing or have no pixels. The add-on's `texfix` step:

1. reloads or searches for each image by name (next to the .blend, the level, the character, the export folder, two
   folders deep) and packs it;
2. if it is still missing, uses an 8×8 swatch of the material colour and warns;
3. resizes every bundle texture to a power of two (at most 2048; PS2 at most 256).

---

## 10. Levels

A level is `lvl_<name>.lvl` (text), listing its parts:

- **Zones** (`.znes` on PS2, `.xznes` on Xbox): nodes with a name, `numLods`, `resourceIndex` (PS2) and
  `resourceIndexXbox`, each a **MOD0 chunk number** in that platform's bundle, a matrix (identity in tomb, so meshes
  are already in world space), and attributes. Each platform's file fills only its own number (the other is 0), and
  the two platforms number a level's chunks differently (PS2 tomb has 655 chunks, Xbox 625), so a zone file is
  matched across platforms **by node name**.
- **Bounds** (`.bnds`): nodes pointing at `BND0` chunk numbers with `BoundFlag*` attributes (collision). The `.bnds`
  files and the `BND0` bytes are **identical on both platforms**.
- **Lines, Boxes**: further layout data.

The level bundle `lvl_<name>.xrsc` has no `.xrnt` and contains:

- `PMT0` (59 physics materials of 128 bytes, `"default"` ...);
- `BND0`;
- `MIP0`, `PAL0` and `TEX0` (P8, often mipmapped);
- `MOD0` in formats `0x142` / `0x242`, with light baked into vertex colours and no normals.

The separate `_nav` and `_view` bundles hold `NTG0` and `RSV0`; woods also has `SAN0` and `SKE0`.

### How level export works

`levelexport.py` rebuilds from the original bundle **keeping every chunk number**:

- unchanged meshes keep their original bytes. Changes are detected by an md5 signature taken at import;
- edited meshes are recompiled in place;
- deleted meshes become an empty `MOD0`;
- repainted textures are replaced in place;
- **new** meshes and textures are appended, listed in a new `lvl_<name>_custom.xznes`, and added to a copy of the
  `.lvl`.

With no edits, the rebuilt bundle matched the original in all 625 of 625 chunks. In game, a custom textured cube in
`lvl_tomb` renders next to a custom character, on Xbox and on PS2.

**Collision** is written too (`bnd_write.py`): `BND0` = header 0x90 (box padded by 0.0001), vertices, 32-byte faces
(outward normal, an area float whose low byte is the material index, 8 u16 corners), a material list of `PMT0` chunk
numbers, and an octree of 32-byte nodes (a node splits above 15 faces while wider than 0.5 m; leaves padded with
0xCDCD). New collision goes into `lvl_<name>_custom.bnds`. A custom cube is drawn **and solid** in PCSX2.

**PS2 level meshes** (`MOD0` batch): `STCYCL 3,1`, a head `(0, 0, (n+26)<<16 | 0x142, (2n+27)<<16 | (6n+36))`, V2-16
UVs, V4-8 colour (0x80 = 1.0, the baked light), V4-32 float positions, rigid buffers 210/482/755, at most 58
vertices a batch. PS2 chunks are padded to 16 bytes, Xbox ones to 128.

**View data and AI rooms.** A level's `lvl_<name>_view.xrsc` / `.rsc` holds one `RSV0` record per **AIROOM box** of
the box files its `.lvl` lists, in order (true of all 25 shipped levels with view data). When the level loads, the
game pairs record *i* with AI room *i* (`0x1B48E0`, then a quadtree build at `0x1BB710`); with a room deleted the last
record has no room and the Xbox game crashes on a null read (`[room+0x10]+0x80`). An AI room box must never be
deleted; the add-on warns on export and the Data Editor warns on building.

**Layout files** are text: `.spwn` (spawn points, 4 sets), `.aisp` (AI spawn groups), `.lnes` (paths and splines),
`.bxes` (volumes and doors; attributes BOOL / INT / FLOAT / STRING / VECTOR3). The add-on imports them as editable
objects and writes them back. `WALKRUNROOM` boxes in story towns holster the guns and disable jumping.

### Size limits

The game uses **fixed-size bump-allocator heaps**. A level with a 14.5k-vertex prop and six 512 textures (4.7 MB
against the shipped 2.75 MB) failed with `FATAL: Heap overrun`. Shipped levels are 1–3.2 MB, the largest level
`MOD0` is 125 KB, and most level textures are 64–128 px. The exporter therefore defaults new level textures to 256
and warns when a level grows by more than 0.7 MB or a mesh passes 160 KB.

Characters are more forgiving: a 2.1 MB custom character bundle (14.8k vertices, five 512 textures, about 5× the
largest shipped one) loads and plays fine.



---

## 11. Xbox vs PS2: the differences in one table

| | **Xbox** | **PS2** |
|---|---|---|
| Model source | `.xmod`, positions in **model space** | `.mod`, positions **relative to their bone** |
| Bundle | `.xrsc` + `.xrnt` | `.rsc` + `.rnt` |
| Mesh (`MOD0`) | MSVC heap image: D3D vertex buffer + u16 index strips + 20-byte packet table | material table + **VIF/VU1 packets**: compressed vertex data unpacked by microcode |
| Vertex data | float32 positions, normals, UVs | 16-bit fixed positions (offset from 1024.0 and a bias), 8-bit normals, 16-bit UVs |
| Skinning | 4 bone bytes + 2 weights per vertex (up to 3 bones) | bone address in position w; blends as a separate list (word1) |
| Strip restarts | index buffer strips | skip bit 15 in position w |
| Batch limit | 58 adjuncts / 26 matrices per packet | 56 vertices skinned / 70 rigid per batch |
| Textures | D3D resource, Morton-swizzled P8 (bundles); DXT1/DXT5 `.xtex` | GS PSMT8/PSMT4 swizzle, CSM1 palette order, alpha 0–128 |
| Texture size | up to 2048 tested | keep at 256 or below |
| Level zones | `.xznes` (`resourceIndexXbox` filled) | `.znes` (`resourceIndex` filled); chunk numbers differ |
| Executable | XBE, not packed; recompiled to C++ for PC | `SLUS_205.00`, **packed**: read its code from a savestate |
| Loading mods | the recomp's **mods folder** (loose files), or rebuilt `.dat` files in its game folder (RDR Data Editor) | **rebuild the `.dat` and patch the ISO** (RDR Data Editor) |
| Debugging | `rdr.log`: game debug prints, FATAL messages, call stack | PCSX2 debugger, savestates |
| Archives | Dave/DAVE `.dat`, sector rule, load order | the same format and layout (prototype: `.zip`) |
| Text tables | `.strtbl` | identical format (`.strtbl`) |

The *data design* is the same on both: same file names, character list, `.cr`/`.skel`/`.lvl` text, RSC0 container and
bone names. Only the compiled forms differ. A model made once in Blender can therefore be exported for either
platform from the same scene.

---

## 12. Disassembling the Xbox recomp

### What the recomp is

**RDR-XBERecomp** (by TGP482, built with the XboxXBE-Recomp tool) is a *static recompilation* of the Xbox game.
Every x86 function in `default.xbe` is translated to C++ and compiled into a native Windows DLL (`RDR.dll`, built on
first start from your own game files), with the Xbox kernel and Direct3D 8 emulated at a high level. The game code
still works on a 32-bit "guest" memory space: `R32(addr)` reads guest memory, and `ctx.eax` / `ctx.esp` are guest
registers.

### Three facts that make it a reverse-engineering tool

1. **The generated C++ keeps every original x86 instruction as a comment.** After the first start,
   `compiler\work\RDR\x86_recomp.*.cpp` is a full, searchable disassembly of the game. You can grep it for string
   addresses, constants and call targets.
2. **Any function can be replaced by name.** `config/game_us.toml` maps names to addresses (`FileOpen = 0x5C6B0`).
   In C++, `X86_FUNC(sub_FileOpen)` replaces it, and `__imp__sub_FileOpen(ctx, base)` calls the original. `SYM(Name)`
   gives an address and `HAS(Name)` says whether this region's config has it, so a feature greys out instead of
   crashing on a region without the address.
3. **Guest functions can be called from host code:** `CallGuest(ctx, address, {args...})`.

### How the addresses were found

- **Porting from PS2.** A PS2 noclip mod (by another author) patched specific PS2 functions. Each one was found on
  Xbox by matching its *shape*: the virtual call slot it sits in (the character parts vtable `0x3CF548`, slots +0x0C
  and +0x1C), argument patterns (`thiscall`, `ret 4`), and the structure fields it touches. Results:

  | PS2 | Xbox | Function |
  |---|---|---|
  | `0x268628` | `CharacterUpdate 0x8AE60` | per-character update (thiscall parts) |
  | `0x2C3E10` | `MoverUpdate 0xD1D60` | `Mover::Update` |
  | `0x269C08` | `CharacterShift 0x879C0` | world shift (thiscall parts, vec*, ret 4) |
  | `0x3BFBB8` | `SetCamera 0x1818A0`, `SetCameraFast 0x1818F0` | camera matrix to renderer |

  Structure offsets survive the port partly: `MoverData` fields are identical on both platforms, while the parts
  structure is shifted (+0xC→+0x10, +0x4→+0x8). The player: parts = `R32(R32(Player)+0xC)`, mover = parts+0x10,
  `mover+0x34` → world matrix with position at +0x24.

- **Following strings.** Error and format strings lead straight to their functions: `"%s_lods"` and *"Can't find any
  lods"* to `crRenderData`, *"Heap overrun"* to the allocator check at `0x5D831`/`0x5D881`, *"Translate(N) –
  Expected..."* to the bundle loader.
- **Following data.** The unlock system was traced from the profile manager (`Profile 0x6585C0`, list at +0x14:
  name +0, kind +4 where 1 = character) to `Unlock 0x57D30` (thiscall Profile, idx, set, toSave). Hooking
  `IsUnlocked` to return 1 did *not* show unlocks in the menus. Calling `Unlock` for every entry did. Unlock bits are
  shared by all profiles (`ProfileSet 0x6534A8 + 0x24`). Owned weapons are 256 bits at save+0x0C, and items come from
  `InvMasterList` (`0x6589D4`, count `0x6589D8`).
- **The debug output.** The release build still calls a `DebugPrint` routine (`0x191018`, `int 0x2D`) and a fatal
  `Quitf` (`0x175B0`, 470 callers) that in retail silently halts the machine (KeBugCheck). Hooking both turns hours of
  guessing into one readable line in `rdr.log`.

### Address list (USA)

```
FileOpen 0x5C6B0  cdecl(path, read)        MakeStream 0x5C620 cdecl(path, handle, device)
DiskDevice 0x40621C (open, ..., close +0x14) OpenCheck 0x65A5EC
DebugPrint 0x191018 cdecl(text)            Quitf 0x175B0 cdecl(fmt, ...)
CharacterUpdate 0x8AE60   MoverUpdate 0xD1D60   CharacterShift 0x879C0
SetCamera 0x1818A0        SetCameraFast 0x1818F0
Profile 0x6585C0          ProfileSave 0x6585F8 (null until a profile is chosen)
ProfileSet 0x6534A8 (+0x24 unlock bits, +0x60 six profiles of 0xB18: name +0x7BC, save idx +0x7A8)
Unlock 0x57D30  IsUnlocked 0x57C90  AcquireItem 0x65750 stdcall(item)  GiveItem 0x139730
ItemList 0x6589D4  ItemCount 0x6589D8 (u16)
crRenderData 0x273F20   name lookup 0x84140   name-hash lookup 0x83F50
Heap list 0x65A5F8 (+4 next, +8 start, +0xC limit, +0x10 filled, free lists +0x24 by log2 size)
```

---

## 13. The recomp additions: mods folder, trainer, error reporting

The source is in `3 Xbox Recomp Trainer and Mods Loader/source`, and the same changes are in
`trainer-and-mods.patch`.

### Mods folder (`src/game/mods.cpp`)

Every file the game opens by name goes through `FileOpen`, which picks a device (the archive device while an archive
is being read, the plain file device otherwise) and wraps the handle in a stream. The hook works like this:

1. it looks the requested name up in `mods\` beside `RDR.exe`, **by file name only, any case, any subfolder**. With
   two files of one name, the one nearer the top wins;
2. on a match, it opens the mod through the plain disk device instead. The mods are mirrored onto the recomp's
   virtual hard disk (the save partition, `Partition1\RdrMods`, which the game never formats) and a drive `M:` is
   linked to it, so the game reads `M:\<name>` with its own file code;
3. it wraps that handle with the game's own `MakeStream`, so the rest of the game cannot tell the difference.

So `mods\bottle.xmod` replaces `bottle.xmod` in whichever archive holds it, and a file the game doesn't have can be
*added* the same way. Delete the file and the original comes back. **No archives are repacked on Xbox.** An empty
file named `mods\_log_opens` logs every file the game opens in `rdr.log`, which is how to learn what a level loads.

### Trainer (`src/app/trainer.cpp`, `src/game/trainer.cpp`, TRAINER tab in the F10 panel)

| Section | Row | How it works |
|---|---|---|
| LEVELS | any level, by name and sub-level | sets the level the front end starts (needs a profile chosen first) |
| UNLOCK EVERYTHING | per profile | calls `Unlock` for every unlockable and gives every weapon item, saved into the profile (permanent) |
| PLAYER | INVINCIBILITY, HUD | |
| NOCLIP | NOCLIP, FLIGHT SPEED | `MoverUpdate` is skipped for the player and the position is flown by input; ported from the PS2 noclip mod |
| | FREEZE WORLD | skips `CharacterUpdate` for everyone else |
| | CAMERA LOCK, FREE CAM | replaces the matrix passed to `SetCamera` / `SetCameraFast`; the player stays in place |
| CHARACTER | BASE GAME CHARACTER | any of the 181 `.cr` codes replaces the level's character (the hook on the level's character lookup returns your pick) |
| | MODS FOLDER CHARACTER | characters found in `mods\<code>\` folders (a folder with `<code>.cr` or `<code>_lods.xrsc`) |

Controller combos: hold **right stick click** and press **left stick click** (noclip), **Y** (freeze world), **B**
(camera lock) or **X** (free cam). A notice fades in at the top right. Keyboard keys for every trainer action can be
bound on the Keyboard page. **F9 is the recomp's own Toggle HUD key.**

### Error reporting (`src/game/debug_print.cpp`)

- The game's debug prints go to `rdr.log` as `game: ...` lines.
- `Quitf` / FATAL messages are formatted and shown in a message box. The guest call stack is logged, and on *Heap
  overrun* every heap's size and fill is logged. Then the game exits instead of hanging.
- **When a mod crashes, read the `game:` lines in `rdr.log` first.**

---

## 14. Disassembling the PS2 version

- **Files.** Extract the ISO (any ISO tool) to get `SLUS_205.00` and the `.dat` archives. Bundles live *inside* the
  archives.
- **Code.** `SLUS_205.00` is packed: a 0x5D8-byte loader that decompresses the real program. Static disassembly of the
  file on disc shows only the loader. Use **PCSX2 savestates** instead: rename `.p2s` to `.zip` and take
  `eeMemory.bin` (32 MB of EE RAM, the unpacked program and data) and `vu1MicroMem.bin` (VU1 code). PCSX2's own
  debugger (breakpoints, memory view, disassembly) works on the running game.
- **Microcode.** `python vudis.py vu1MicroMem.bin [start] [count]` prints the VU1 program. Start at the jump table at
  0 and follow `MSCAL 0` (batch) and `MSCAL 2` (setup).
- **Meshes.** Every claim about the VIF layout in section 8 was checked by decoding shipped `.rsc` meshes and
  comparing them with the shipped PS2 `.mod` of the same mesh: positions within 0.2 mm, UVs within 0.0003.
- **Testing.** There is no mods folder on PS2, so every test needs rebuilt archives and a patched ISO. The RDR Data
  Editor does this in seconds after the first run.

### How the RDR Data Editor patches an ISO (PS2) or a game folder (Xbox)

1. **Index.** The clean ISO's ISO9660 directory is read (by our own small reader, no extra Python packages needed),
   and each archive's file list is cached (`archives.tsv`, `holders.tsv`, `contents.tsv`).
2. **Extract once.** Each archive that needs a change is extracted into a cache with `dave.py`.
3. **Lay the mods over it.** Hard links stand in for unchanged files so nothing is copied twice. Then the archive
   is built again and laid out as the original (section 3), so it nearly always fits its old place.
4. **Patch.** Each rebuilt archive goes into the test ISO: in its old place if it fits, otherwise appended to the
   end (with 2 MB of padding after it: the game reads ahead past a file, and PCSX2 hangs reading past the image's
   end), with its directory record (and the volume size) updated. **New archives** (new levels) are added as new
   files: their record is inserted into the folder's directory sector and the folder's size grown in its `.` record
   and in its parent's record (about 30 more fit in `LVLS_M2` / `LVLS_M4`).
   **Xbox:** the rebuilt archives are written into the recomp's game folder (its `assets`), over the game's; the
   ones the last build wrote and this one does not are copied back from the unedited game first.
5. **Remember.** A state file records every change, so the next run restores only those from the clean ISO before
   applying new ones. "Restore entire ISO" gives back a **byte-identical** clean image.

Where your files go depends on the folder you put them in, inside `RDRMods\`:

| Put a file in | It goes into |
|---|---|
| `RDRMods\<archive>.dat\` (e.g. `swat.dat\`, `lvls_sng\tomb.dat\`) | that archive only: it replaces the same path, else files of that name, else it is **added** |
| `RDRMods\Master\` | **every level `.dat`, `front.dat` and `swat.dat`**: it replaces a file of its name, else it is added at the archive's top. `banks.dat`, `pupshow.dat` and `streams.dat` are left alone |
| loose in `RDRMods\` | every archive that already has a file of that name (replace only) |

---

## 15. Using the tools: workflows

Installation is in `README.txt`. These are the common jobs, start to finish.

### A. Replace a prop or level model (Xbox)

1. In Blender: **File > Import > Red Dead Revolver (.mod / .xmod)** and open the original (extract it from the
   level's `.dat` with `dave_ls.py --dump` or EdnessP's tools).
2. Edit it. **Join all parts into one object**: models worked right in game only when joined.
3. **File > Export > Red Dead Revolver folder (models + textures)**: writes the `.xmod` and `.xtex`.
4. Copy them into the recomp's `mods\` folder and start the level.

### B. Replace a character (Xbox)

1. **File > Import > Red Dead Revolver bundle (.xrsc / .rsc)**: open e.g. `aka_lods.xrsc`. You get meshes,
   textures, weights and one armature.
2. Import or model your character. Put it in the same rough size and pose.
3. Select your model, then shift-select the imported character mesh so it is active, and run **Object > Make RDR
   Skeleton for Model**. It fits a new `<model>_skel` armature to your model: height, arms, fingers and head. Choose
   *Model's arms* (Find / I / A + angle / T) if your model is in an A or T pose. Fix any joints in Edit Mode, then run
   **Object > Update RDR Weights to Skeleton**.
   (Or use **Object > Copy RDR Weights** to transfer the imported character's weights to your mesh unchanged.)
4. **File > Export > Red Dead Revolver character bundle**:
   - set the *Character bundle* code (e.g. `aka`);
   - set *Model name* `<code>_lod_01` (or the code itself, which is renamed for you);
   - set *Platform* to Xbox.

   It writes `<code>_lods.xrsc` and `.xrnt` into a new `<code>\` folder, plus `<code>.skel` if your skeleton differs
   and a `<code>.cr` with `Face 0` when needed.
5. Copy the folder into `mods\`. Always copy the `.xrsc` and `.xrnt` **together**.

### C. Add a brand-new character slot (Xbox)

As in B, but give a **new** code (e.g. `gbw`) and set **Copy files from** to the base character (e.g. `srd`). The
export writes the full set of character text files under the new code. Put the `gbw\` folder in `mods\`, then in the
trainer choose **MODS FOLDER CHARACTER → gbw** and start a level.

### D. Edit a level (Xbox)

1. Import `lvl_<name>.xrsc` with the bundle importer. With the `.xznes` beside it, the meshes get their names.
2. Edit meshes or textures, or add new meshes. **Only selected new meshes are exported**, and you are warned about
   the others.
3. **File > Export > Red Dead Revolver level bundle (.xrsc)**: give the level name (`lvl_tomb`). It writes the bundle,
   `lvl_<name>_custom.xznes` and the updated `.lvl`.
4. Copy them into `mods\`. Keep new textures at 256 or below and watch the size warnings.

### E. PS2 character

1. Do steps B1–B3 (PS2 `.rsc` bundles import the same way).
2. Export with *Platform* **PS2**: writes `<code>_lods.rsc` and `.rnt` (textures capped at 256).
3. In the **RDR Data Editor**, drop the files into the `swat.dat` folder (or `Master`), then click **Rebuild and
   Run**.

### F. Text edits (levelflow.csv, .cr, ...)

In the RDR Data Editor, use **Add from game...** on the `.dat` folder to copy the original file out, edit it in the
editor under the list (Ctrl+S), then click **Rebuild and Run**. To undo, use **Restore defaults...**.

### G. HUD text

**Edit HUD text...** lists the text tables (`swat.strtbl` is the HUD), copies the one you pick to the Workbench and
opens it: edit a line (Enter for a second line, stacked on screen), **Save and put in swat.dat**, Rebuild and Run.

### H. A new Showdown map

**New .dat...** under the folder tree: give a name (7 letters at most), a menu title, and the level to start from
(a Showdown map, or a story level such as `tomb`). It writes `lvls_m2/<name>2.dat` and `lvls_m4/<name>4.dat`, the
menu row, the unlock and the thumbnail (section 16). Export your own level over it from Blender if you like, then
Rebuild and Run.

### I. Take a mod to the other platform

**Convert Mod...** (top bar) converts this game's mods folder, or a `.rdrmod` file, into the other game's (section
18). Or drop a `.dat` (or a folder of its files) made for the other platform onto a `.dat` folder: it is converted
on the way in.

---

## 16. Showdown maps and new levels

**The map list.** Showdown's map select reads the `LevelTable` in `postermultiview.swui` (in both `swat.dat` and
`front.dat`): rows `<LOOKUPDATA:lvl_x,\tlevelselect_x,\tTitle,\tsubtitle>`, the base name without the player count.
A map is unlocked by its row in `swat.dat`'s `unlockables.csv`: `lvl_x,stage,ugly,1,TIME_PLAYING,1,,,` unlocks it at
once. Its thumbnail is `levelselect_x.tex` (`.xtex` on Xbox). The archives are `lvls_m2/<x>2.dat` and
`lvls_m4/<x>4.dat`: the name without `lvl_`, at most 7 characters, then the player count.

**What a map archive holds.** Every m2 archive shares 661 byte-identical files (m4: 663): the multiplayer scripts,
effects and characters. A new map is those, plus a template map's own files renamed (`lvl_ranch2_*` →
`lvl_<x>2_*`), plus the template's extras. Built from a **story level**, the story level's *place* files (geometry,
collision, paths, volumes, spawns, lights: `.rsc .rnt .znes .bnds .lnes .bxes .spwn .aisp .lgt .shadows .fog
.glows .sneak .fade .tex .lvl` and their Xbox forms) replace the template's, and three fixes are made:

- **Spawns:** Showdown needs 4 sets of 4 player spawn points in `.spwn`; the story level's are filled out.
- **Walk/run rooms:** story towns have `WALKRUNROOM` boxes (no guns, no jumping inside); they are taken out.
- **High Noon:** the duel mode puts duelists on the `.aisp` groups `DuelSpawnpoints` (4 points about 3.5 m round a
  middle, back to back, facing out) and `TwoPDuelSpawnpoints` (its first 2; **m2 maps only**). Story levels have
  neither, and High Noon shows a black screen after loading. The middle is the story level's own duel spot (its
  `PlayerDuel` group), else its first spawn point. (`line_pos_01` is not it: on the shipped maps it lies 10–150 m
  from their duel spots.) With the groups added, High Noon plays on the custom map.

**Story levels** (`lvls_sng/<x>.dat`) can be made from the unused `saloon.dat` the same way.

**Unlocks live in the save, by position.** A save keeps 8 words of unlock bits, one per `unlockables.csv` row in
order (no names). A save made before a new map's row existed has no bit for it, so the map stays locked and hidden
whatever its Default column says (a fresh save does use the Default). The recomp's TRAINER **Unlock Everything**
unlocks every loaded row; and with `unlock_new_maps = true` in the recomp's `settings.toml` (the default) every
map the game does not ship (an `lvl_` row not among its 16) is unlocked automatically once a profile is chosen
(`Unlock` 0x57D30, thiscall(Profile, row, 1, into the save), for the save and the run; the shared bits are at
`ProfileSet` + 0x24).

---

## 17. Text tables (.strtbl)

HUD, menu and subtitle text. The same format on PS2 and Xbox (45 tables each), little endian:

```
u32  languages (10)
u32  per language: its block's offset (several languages can share one block; an empty one points at the end)
u32  512 (hash buckets)
u32  count, then count x (u32 n, n bytes, 0): the string IDs, sorted ignoring case
block: u32 count, then count x
       u32 hash of the ID, u16 1, u32 n + n bytes font name, u32 chars (with the terminating 0) + UTF-16 text,
       f32 scale x, f32 scale y, u16 0
```

The hash is the classic **ELF hash** of the ID as written (it matched all 1,181 IDs of `swat.strtbl`). The game finds
a line by that hash, so a new line needs an ID whose hash no other ID has. Fonts in `swat.strtbl`: `berrylium`,
`damaged`, `regulatorcondensed`; scales mostly 0.8 or 1.0. A line break in the text shows as stacked lines on screen.
Only 4 tables have more than English; in those, languages 2–7 share one block.

**How it was found:** the header's ten offsets were all the file size but one, which made the language table
obvious; the entries' first u32 did not match the IDs' order, so common hashes were tried against all IDs until one
matched all of them. `4 Research Scripts/strtbl_tool.py` dumps a table to text and builds it back; every table of
both games comes back byte for byte.

---

## 18. Moving mods between PS2 and Xbox

`modconvert.py` (RDR Data Editor: *Convert Mod...*, or dropping the other platform's files) turns a mod for one
platform into the same mod for the other. It needs both unedited games. What differs, and what it does:

- **Most files are shared.** In tomb.dat 1,408 of 1,417 files present on both are byte-identical (all the text
  files, `.bnds`, props). A file of the mod that is the same as the source game's own becomes the target game's own
  file of that name (`.rsc`→`.xrsc`, `.tex`→`.xtex`, `.znes`→`.xznes`, `.mod`→`.xmod`, `.shadows`→`.xshadows`, ...).
  A new level's copied files are found under their new names (the level name swapped back).
- **Models:** prop `.mod` and `.xmod` are byte-identical. Skinned ones (characters, weapons, holsters) are bone
  relative on PS2 and model space on Xbox: moved with the character's `.skel` bone positions. One-bone models (hats,
  faces) are head relative on both and stay as they are.
- **Character bundles** (`<code>_lods`): meshes read (PS2 VU1 batches / Xbox vertex buffers), moved between bone
  relative and model space, and built again; textures re-encoded (PS2 at most 256). Converting the game's own
  `aka` and `bfs` bundles gives the other platform's shipped bundles: same meshes, same boxes, textures identical.
- **Level bundles:** built over the **target game's own bundle** of that level. Each changed or new mesh is converted
  and put at the chunk the target's zone files give its node name; new textures, meshes and collision are appended;
  the mod's own zone files are renumbered (`resourceIndex` ↔ `resourceIndexXbox`) and its bound files point at the
  new collision. A modded Tomb (new meshes and a texture) goes Xbox → PS2 → Xbox and comes back to the same chunks and
  shapes.
- **Textures:** decoded and encoded in the format the target game's file of that name has (PS2 has no DXT). Where the
  platforms draw an effect differently (the alpha-shaped white dust of the PS2, the colour-shaped dust of the Xbox),
  the shape is carried across.
- **New levels and Showdown maps** are made again on the target game as New .dat makes them there (its shared
  Showdown files, its template's own files, the story level's place), then only the mod's changed files are
  converted over them. The two games name some shared files differently (the Xbox's fonts are `berryliumx` and
  `damagedx`, it has its own sound banks `.xbd`/`.xhd`, `agestdfx.bin`, `gameover.xtex` ...): a map built from the
  PS2's file list lacked 71 of the Xbox's files and crashed in the font lookup when loading.
- **Text files** are copied; one whose original differs between the platforms gets the mod's changes laid over the
  target game's own (a three-way line merge).

Converting a full PS2 mod folder (3,022 files, two new Showdown maps) took 44 seconds and left no PS2-format file.

---

## 19. Limits, known problems and open questions

- **PS2 blending** isn't written yet: each vertex follows one bone. The blend list format is known (section 8).
- **Face morphs** (`MPH0`) are skipped, so custom characters use `Face 0`.
- **Heap limits**: keep levels near shipped sizes (section 10). On PS2, big meshes are a risk: a 21k-vertex character
  is 415 batches against the shipped 71. Decimate before export.
- **Archives must be laid out as the game's** (section 3). A `swat.dat` rebuilt by a tool that ignores the sector rule
  crashes the Xbox recomp at boot; the RDR Data Editor's builds boot and play.
- **New text lines** (`.strtbl`) are only shown where the game's files ask for their ID; editing existing lines is the
  dependable use.
- **`.stateb`** (binary AI state machines, 5,777 in `swat.dat`) are not decoded yet.
- **New archives on PS2** go at the end of the ISO (the disc has no free room elsewhere).
- The MOD0 packet flag set on about 8% of Xbox packets, and 7 of 582 Xbox meshes that don't rebuild byte-exact, are
  unexplained. Neither affects drawing.
- Whether animations' root height suits much taller or shorter custom skeletons is untested.
- The recomp addresses are verified for **USA only**. EU/JP configs leave the new names out, so those features show
  N/A there.

---

## 20. Credits

- **Rockstar San Diego / Angel Studios**: the game and the AGE engine.
- **TGP482**: RDR-XBERecomp and the XboxXBE-Recomp tool.
- **EdnessP**: `dave.py` and the Angel Game Engine Blender tools (archives). Used, not bundled.
- **vollkorn2**: Png2Tex / Tex2Png, the Mod2Blender importer and the EdnessPBlenderHelper workflow.
- **Dummiesman**: AngelStudiosBlenderAddon (MIT), the original text `.mod` importer and coordinate conventions.
- The author of the PS2 noclip mod, whose patched functions were the starting point for the Xbox trainer's noclip.
- PCSX2, for savestates and the debugger that made the PS2 side readable.
