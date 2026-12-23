# Changelog

## 0.32.0

- **Call of Duty animations onto RDR characters.** File > Import > **CoD animation onto RDR character (.seanim)**
  puts clips exported by Greyhound (`.seanim`) on the selected RDR character, one action each, through the same
  retarget as the FBX import (Keep feet planted, In place). A `.seanim` keeps mostly bone turns, so the clip needs the
  skeleton of the model it was made for: its `.semodel`, exported from Greyhound with SEModel ticked. Leave **CoD
  model** empty to have it found beside the clips (Greyhound's xmodels folder, a body model first); it is remembered
  for the next import. Clips are placed from their `tag_origin` on the first frame, so walks start on the floor facing
  forward and crawlers lie prone. **Stand it up** turns a clip that comes in lying along another axis.
  The retarget now knows Call of Duty's bone names (`j_mainroot`, `j_hip_le`, `j_elbow_ri` ...) and evens out a
  CoD rig's bind pose (feet behind the hips) before matching the legs.
- **Hats hang where the game hangs them.** The importer reads the character's `.swt` (`HatBone`) instead of putting
  every hat on the head: np3, twg, tw7 and mtwg wear theirs slung on the back (`spine_02`), ani on `hat01`, own07
  carries it (`wrist_r`). The bone is kept on the hat (`rdr_attach_bone`), and both exporters hang it on the same bone
  when their attach bone is left at `head`, so the hat goes back into the game where it came from.
- **Sev's heads** (`sev_hd1` .. `sev_hd7`) are hung on the head bone like hats and faces. They used to come in at
  the character's feet, and exported as if they were.
- **No more glossy characters in Solid view.** Solid view draws a material's Viewport Display, not its shader, and
  Blender's defaults there (roughness 0.4, specular 0.5) made every imported character look shiny. Imported materials
  are now matte there too, with a shine only where the game gives the material one. The shader and the export are
  unchanged.
- tests/blender_seanim.py.

## 0.31.5

- **Animations from other rigs onto RDR characters.** Select an RDR character (its armature, or any of its meshes) and
  use **Import FBX Animations onto This** in the 3D view's sidebar (N) > **RDR** tab, in Object properties >
  **RDR Animation**, or File > Import > **Animation onto RDR character (.fbx)**. Pick one or many FBX files (Unity
  humanoid, Mixamo, Biped bone names, or another RDR character); each becomes its own action on the character, and
  the FBX's rig is removed afterwards. A rig already in the scene can be used too (*From a rig already in the scene*).
- How it works: each RDR bone is matched to a source bone by name; the RDR rig is first posed into the source's rest
  pose bone by bone (a T-pose's arms onto the game's arms-down pose), then every frame each bone gets the source
  bone's turn from its rest, in world space, so bone axes and rolls do not matter. Bones with no match (pelvis,
  coattail) follow their parent. The collarbones copy only their turn from rest, so the character keeps its own
  sloping shoulders (level T-pose collarbones made a constant shrug).
- **Keep feet planted** (on by default): the hips' movement is scaled by the two rigs' hip heights and the legs are
  bent with two-bone IK so the ankles follow the source's feet; planted stretches are pinned (no sliding or shaking
  feet), and the hips' path is lightly smoothed so the knees do not twitch. **In place** takes away the hips' travel
  and keeps the sway.
- Meshes weighted to the character's bones but following another skeleton are attached to the character
  (**Attach Meshes to This Skeleton** in the panel when it happens): the skeleton moved, the mesh did not.
- **Export Animation for RDR Studio (.fbx)** (the panel, or File > Export > **RDR character animation for RDR Studio**):
  the playing action, the character's own bones only (Blender's FBX export otherwise adds an `_end` leaf bone at
  every chain tip: 59 bones became 78), turned to face the way RDR Modding Studio's skeletons do (this add-on builds
  characters facing -Y), with its meshes so the file's rest pose is the game's. The character is put back as it
  was. Through the Studio's FBX import the motion comes out exact.
- tests/blender_retarget.py.

## 0.30.0

- **Moving parts from a skeleton**: a mesh bent by an armature (a rigged tree, a flag from the RDR Modding Studio's whole-level .glb, which now carries each moving part's skeleton and clip) gets **Split by bone into moving parts** in Object properties > RDR Moving Part: one piece per bone (each face goes with the bone most of its corners follow), parented to its bone, its origin at the bone's head, set to play the Blender animation. The game moves whole pieces of a level, not bending ones. The original is hidden and left out of the export.
- **Tracks**: the Blender animation of a moving part is whatever moves it -- keyframes, a Follow Path constraint on a curve (a platform on a track) or a parent bone -- sampled 30 times a second; the panel says so.

## 0.29.0

- **Moving parts**: Object properties > **RDR Moving Part** -- a mesh that **spins**, **swings** or **slides there and back** round its own axis (seconds a loop, degrees, offset, reverse), or plays **its own Blender animation** (location and rotation keyframes over the scene's frame range), looping in the game at 30 frames a second. Its pivot is the object's origin; it is exported posed as it is now. **Solid (players ride it)**: its collision moves with it -- a lift, a turning platform (keep its lowest point above the ground: rising out of the ground it goes through the player). Marked meshes are exported whether selected or not, each whole (never cut or simplified), for the PS2 and the Xbox.
- How the game does it (found in its code and tried in the game): a zone named *anim* plays the animation (SAN0) and skeleton (SKE0) chunks right after its mesh in the level bundle; a zone_platform_..._anim_01 zone with a <zone>.plat moves its bound (around the pivot, ActivePhysics) with the bone. New format module rdrformats/zoneanim.py (reads and writes both chunks: every shipped clip without event marks and every one-bone skeleton rebuilds byte for byte). Zone files write numMatrices 1 for moving parts, after the resource numbers (the order the game reads them in).
- tests/blender_level_moving.py.

## 0.28.7

- **Auto collision generator** (was "Collision for new meshes"): an on/off switch in the level export. Off: no collision is generated -- only meshes named <name>_col or col_<name> collide -- and a fresh level gets one empty collision file (a bound that stops nothing, far under the level), so the RDR Modding Studio's Collision creator has somewhere to add its blocks, ramps and floor plates. Note an export writes the level's collision anew, replacing collision added in the Studio. Its sub-option is now "Simplify generated collision".

## 0.28.6

- **Last missing ground triangles**: faces are judged from their centre and part way to each corner, not their centre only -- a big upside-down ground triangle took whatever stood over its middle (the mansion yard's grass). Ground turned up when most of it qualifies.
- **Bushes collide as blocks**: see-through pieces near each other (a hedge's leaf cards) that make something bush-sized (0.5 to 3 m tall, 0.4 m or wider) collide as upright blocks at most 1.5 m wide that follow the hedge's shape, as the shipped levels' bushes do; the crossing leaf cards snagged the player. Fences, railings, trees and see-through ground keep their faces.

## 0.28.5

- **Missing wall pieces fixed**: faces are judged a flat patch at a time (a wall's triangles together), not a triangle at a time -- the two halves of a quad came out differently and walls, stairs and doorways had triangles missing. Each side is judged by a fan of rays, so a chair or a panel in front of a wall no longer hides it.
- **Nothing turned round on the drawn meshes**: a face seen only from its back is drawn from both sides (turned round, a wall judged unseen from its room was gone from there); the collision is still turned. On the mantomb test, rays from inside the mansion seeing through a wall: 4.6% -> 0.3%; in town 1.3% -> 0.2%.
- **Bushes**: see-through faces (leaves, railings) are drawn from both sides and no longer block the rays that judge other faces -- a bush's inner leaves showed from one side only.
- The export note no longer counts copies' faces twice.

## 0.28.4

- **No more falling through the town**: 0.28.3 replaced the floors with a grid, and every spot the grid missed became a hole to fall through. The floors and walls now stay as they were, and ramps are laid over steps and curbs on top of them (only where neighbouring floor points rise by 3 cm to 0.45 m); risers lower than a step are still left out. Points with no floor under them on the mantomb test: 1,118 -> 360.
- **Bunting without red corners**: a texture drawn see-through on some faces and solid on others (a bunting strip some of whose triangles had a material copy without its alpha) -- faces of the solid copy joined to see-through faces of the same picture, over a clear part of it, are drawn see-through with that material. Ground under a see-through overlay of its own picture stays solid.
- **Collision merging can't open holes**: after flat faces are merged and cut into triangles, any original face the result no longer covers is put back.
- **No zero-area collision faces**: faces under 1 cm2 (corners on a line) are left out; their direction was undefined.

## 0.28.3

- **Walkable collision, the shipped levels' way**: the floors (faces turned up) become one continuous mesh read on a 0.5 m grid, every storey, with neighbouring points within 0.45 m joined, so stairs, curbs and boardwalk lips are ramps the player walks up instead of edges to catch on. Big flat floors (6 m2 or more) are kept as they are; walls lower than a step are left out (the ramp covers them); taller walls are kept as they stand.
- **Collision budget shared fairly**: when the collision is over the level's budget, the continuous floors are decimated as a whole to at most 55% of it (a smooth surface, so it moves little; folded faces are turned up again), and the walls get the rest. Trimming the smallest faces instead left holes in the ramps. On the mantomb test: points with no floor under them 1,118 -> 734, walls covered 44% -> 46%.

## 0.28.2

- **Faces as they are seen, every face**: each side of a face is seen when it opens to the sky or to a room (nothing within 0.6 m); a side looking down into nothing (under the level) is not. Seen from both sides: drawn from both (a single panel that is the mansion's outer wall and its rooms' wall at once was drawn toward the outside only); from its back only: turned round -- on the collision too (the town's ground cracks).

## 0.28.1

- **Xbox crash loading the level fixed**: the game looks for a file named after every zone (lvl_<level>_<zone>.xalpha); a zone name of 61 letters made that name 81 long, overran the game's and crashed it. Zone names are kept short enough that the name stays within 63 (and unique).

## 0.28.0

- **Missing walls**: the game draws a face from its front only, and models from elsewhere have walls facing into their rooms (a mansion's front wall, a garden wall: missing from outside). Each wall is now turned to face the side it is seen from (rays toward the sky from both sides), or drawn from both sides when open on both (a fence) or neither (a wall between rooms). Collision keeps one face a wall.
- **Transparency on both games**: see-through materials go into meshes of their own in alpha zones (zone_alpha_01_<name>_01, as the shipped levels) -- the game draws a zone's alpha only in those; in a plain zone a bunting's or a sign's see-through parts were drawn solid. Each alpha zone gets an .xalpha (Xbox) as the shipped ones.
- **Invisible floors gone**: faces of mostly see-through materials (leaves, flowers, bunting, decals, overlays) have no collision -- an overlay over the town's ground collided a metre over the street.
- A piece decimated to nothing no longer stops the export.

## 0.27.9

- **Collision that flung the player: the real cause fixed.** Every shipped collision face has four corners, a triangle repeating corner 0 in the fourth slot ([a, b, c, 0]); triangles were written with the fourth slot unused (65535), which the game read as a corner past the end of the points. Concave four-corner faces are now written as two triangles. Reading collision takes [a, b, c, 0] as a triangle (shipped levels' collision imports right).
- **Missing models fixed**: a level mesh holds at most 24 materials, as the shipped ones (25 at most); a mesh with more is cut into pieces by its materials, and a piece no longer carries its source mesh's unused materials (one had 158, 74 of them drawn). The mansion level: 65 meshes, 24 materials at most.
- **Textures that lost their alpha**: a picture drawn see-through by some materials and solid by others is written twice -- with its alpha for the see-through ones, and a solid twin (<name>_s) for the solid ones (it was written solid for all).

## 0.27.8

- **Collision in many bounds**: each object its own bounds (a building, a fence, the ground ...), each cut to at most 2,500 faces and 25 m on its shortest side, as the shipped levels have them (the mansion level: 44 bounds, was 2).

## 0.27.7

- **Floors without collision patched**: flat faces are merged only within 1 degree (at 5 the merged outlines wrapped round holes: 4% of a town's floor had no collision), and a face facing down with open sky over it is turned up as a ground (it was turned up only with nothing under it). The mansion level: 98.8% of the floor collides (was 93.5%).
- An Xbox level exported on its own (Export as .xrsc, Fit the Xbox too off) takes up to 20,000 collision faces (a level for both games keeps 9,000: their collision is one).

## 0.27.6

- **Collision that flung the player away fixed**: walls are no longer written from both sides (back-to-back faces in the same place, which the shipped collision never has), and a bound is cut until its shortest side is at most 25 m -- its skin is 3.5% of that side, and one 136 m tall (a sun plane high above the level) had a 4.8 m skin. The mansion level: 17 bounds, skins up to 0.86 m (one 1.6 m), no back-to-back faces.

## 0.27.5

- **Fit the Xbox too** is off by default again: the Xbox crash put down to the level's size (0.27.4) was the RDR Modding Studio converting the PS2 level over the Xbox one; the Xbox level keeps its full detail.

## 0.27.4

- **Fit the Xbox too** is on by default: the Xbox holds a level about as big as the PS2 does (the largest shipped .xrsc is 4.1 MB). A 9 MB .xrsc loaded only in part and crashed ("datResourceHeader::Translate - Expected BND0": the collision at its end came back empty); fitted (3.9 MB) the same level loads and plays.

## 0.27.3

- A new level takes its base map's boxes and lines again (undoing 0.27.1): every level of the game lists some (99 of 99), and the Xbox crashed loading a level with none. They are no collision.
- The "too big" dialog's three choices are one under another, with their names (side by side they showed blank).

## 0.27.2

- When the new meshes are more than the level holds, the dialog offers **Continue: Decimate to make room**, **Continue without decimating** or **Cancel**, with the room the level has and how far over it is.
- An export for both games writes the **Xbox level first**: when the PS2 one stops to ask, the .xrsc is finished already, and cancelling keeps it (only the PS2 level is not written). A choice to continue writes the PS2 level and merges the two bound files.

## 0.27.1

- A new level takes only its base map's spawns, AI spawn spots, duels, lights, fog and sounds: its boxes (AI avoid / rooms, camera, shadow boxes), lines (paths, fire lines) and shadows are left out with its geometry and collision (they stood over the new level where the base map had its buildings).
- Xbox meshes made from triangle lists (a mesh read from a PS2 bundle) are written as proper strips: read as one strip they drew long spikes.

## 0.27.0

- **Grounds modelled upside down are turned up**: a face facing down with nothing under it (a ground or path from a model made the other way round) is written facing up -- the game draws and collides with a face from its front only, so such grounds were invisible from above and let the player fall through. Faces hidden under a solid floor are left as they are.
- **Walls collide from both sides** (Simplify collision): single-panel buildings no longer let the player walk out through their walls; on the mansion level the collision now covers 93% of the floors and 80% of the walls from the side that counts (was 12% and 58%).
- **Ask before simplifying** (on by default): when the new meshes are more than the level holds, the export stops and shows how much room there is and how far over, then Decimates to make room or exports as it is, as you choose.
- Decimate checks its own damage: a mesh it pulls out of shape (many small parts: railings, chimneys) is simplified less, the rest more.
- **"Xbox only" collections**: objects in a collection named with "Xbox only" are left out of the PS2 level (more detail for the rest there), still solid on both games (one collision for both).
- **Walls from both sides (Xbox)** (off by default): the Xbox level draws walls from both sides, for buildings seen from inside. Much more mesh: try it if insides show black.
- An export for both games now really makes the collision once (it was matched by the temporary copies' names).

## 0.26.0

- **Textures in the right place**: the export takes the UV map Blender draws the textures with (its render UV map), not the first one -- a model from elsewhere often carries several, and the first put every texture in the wrong place.
- **PS2 textures no longer smeared**: the PS2 keeps texture coordinates between -8 and 8; a triangle past them (a texture repeated far) was clamped and streaked. Such triangles are moved by whole repeats into range (same picture).
- **No holes in walls and floors**: a texture is written see-through only when its material uses the picture's alpha (Blender draws the rest solid, and so does the game now); a texture any exported material draws solid is written solid.
- **Simplify collision** (on by default): collision from cleaned-up copies -- seams welded, loose parts under half a metre left out, flat faces merged. When it is still more than a level holds, its **smallest faces** are left out (floors and steps kept first) instead of Decimate, which pulled it apart: on a 78,000 face mansion the collision now covers 96% of the floors and 91% of the walls (was 78% and 36%).
- New collision is about half the bytes (bigger octree leaves, as the shipped bounds have them); faces of more than 4 corners use Blender's own triangles (a concave one was cut wrong).
- **Exports 5x faster** on a big .blend (a 78,000 face level for both games: about 40 s, was over 3 minutes): the unedited game is read once, temporary copies stay out of the scene, the collision is made once for both games, temporary objects are removed at once.
- PS2 level batches written as the shipped levels have them (padded, their real length stated), as the RDR Modding Studio does.

## 0.25.0

- Level export, Export as Xbox / Both: **Fit the Xbox's memory** (off by default) -- the Xbox bundle keeps the meshes at full detail (the Xbox has the memory; simplified copies warped the shapes); the PS2 one is still fitted by Fit the game's memory.
- Collision is made from the meshes as you modelled them (not the simplified copies) and fitted only by the PS2 setting, so Both writes the very same collision for both games.

## 0.24.0

- Level export, the level / map name: lvl_ is added by itself (mymap -> lvl_mymap), and under it the limit -- a Showdown map's level id up to 7 characters (its .dat files add the 2 / 4), a single player level's up to 8 -- shown as a warning with the count when the name is longer; a brand-new level with a name the game cannot find is refused.

## 0.23.0

- Level export: **Fit the game's memory** (on by default) -- off, the new meshes, collision and textures are exported as they are, unsimplified (Decimate at strong ratios warps shapes and smears textures); a level much bigger than the shipped ones may then not load. Meshes too big for one piece and collision too big for one bound are cut up either way.

## 0.22.0

- **A whole level fits the game's memory** (the largest shipped bundle: 4.2 MB): the new meshes together at most about 1.6 MB, the new collision at most 9,000 faces, the new textures at most 1.2 million pixels -- past them, simplified copies (Decimate) and halved textures are exported, again until they fit (a 90,000-face test level: 4.1 MB). The export notes say how far.
- Export as: Both writes into a PS2 and an Xbox folder; the two levels' bound file carries both games' chunk numbers (resourceIndex the PS2's, resourceIndexXbox the Xbox's) in both folders.

## 0.21.0

- **Levels fit the game by themselves**: a new mesh bigger than the game's largest (about 200 KB) is cut into pieces by place, each its own zone node (a mesh too big to write at all is cut first); the new textures are halved, biggest first, until they fit the memory the shipped levels' take (about 1.4 MB of pixels: past it the PS2 fills the screen with noise); new collision is written in as many bounds as it needs, each at most 6,000 faces (one bound holds 65,535 points: a level's whole collision in one was left out, so it had none).
- **Export as: Both** -- the PS2 (.rsc, .znes) and the Xbox (.xrsc, .xznes) bundle into one folder, each built for its own game; the RDR Modding Studio uses each as it is (no conversion). Test: tests/blender_level_budget.py.

## 0.20.0

- **New levels from scratch**: Export > folder, Bundle Level, with no level imported and no Level bundle picked, writes a brand-new level named by "Level name" (lvl_mymap; a Showdown map without the 2 / 4): every mesh, texture and collision bound added as the level's own, a zone file and a bounds file, and a new .lvl listing them. The surface table (PMT0) is read from the unedited game set in the preferences. Its other files come from its kind of shipped level, renamed: a single player level (lvls_sng) from the unused, bare lvl_saloon; a Showdown map's halves (lvls_m2 / lvls_m4) from lvl_ranch2 / lvl_ranch4 -- spawns, AI spots, paths, boxes, lights, shadows, sneak areas, fog, glows, duels, navigation and view, never the base's geometry, collision or enemies. With nothing selected, every mesh of the scene goes in. Test: tests/blender_level_fresh.py.

## 0.19.0

- Re-exporting an existing character with "Copy files from" still set (from when it was made) keeps the character's
  own files instead of stopping with "no <source>.cr found"; a note says so.
- Imported materials take the game's own shininess (0 on almost every shipped material) instead of Blender's default
  Specular 0.5, which made every model look glossy; a material left at Blender's untouched defaults exports with no
  shine, instead of 0.5.

Earlier versions: see RESEARCH.md for what each part does.
