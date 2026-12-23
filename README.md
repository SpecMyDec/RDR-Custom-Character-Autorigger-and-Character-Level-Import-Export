# RDR Custom Character Autorigger, and Character and Level import/export

A Blender add-on (`io_rdr_revolver`) for **Red Dead Revolver**, PS2 and Xbox (the Xbox version as played through the
RDR-XBERecomp PC port):

- **Characters**: import a character's model, skeleton and textures; export your own as a bundle the game loads
  (`<code>_lods.rsc` / `.rnt` for the PS2, `.xrsc` / `.xrnt` for the Xbox), or as a new character slot copied from one
  of the game's.
- **Custom character autorigger**: *Make RDR Skeleton for Model* fits a game skeleton to your own model and weights
  it; *Update RDR Weights to Skeleton* redoes the weights after you move joints.
- **Levels**: import a level's bundle (meshes, textures, collision, spawn points, paths, boxes), edit it, and export
  it back for either platform.
- **Animations**: put FBX animations from other rigs (Unity humanoid, Mixamo, Biped, another RDR character) and
  Call of Duty clips (`.seanim`, as Greyhound exports them) onto an RDR character, with feet kept planted, and export a character's animation as an FBX that RDR Modding Studio
  imports into the game.
- **Models and textures**: `.mod` / `.xmod` (versions 2.00 / 2.10 / 2.12, byte-exact on every shipped model it reads),
  `.tex` / `.xtex`, `.skel`.

Tested in Blender 4.5 (works from 3.6). Custom characters made with it have been played in the game on both PCSX2 and
the Xbox recomp.

**Download:** the add-on zip is on this repository's [Releases](../../releases) page.

**No game files are included.** You need your own copy of the game; extract its files with the RDR Data Editor
(<https://github.com/SpecMyDec/RDR-Data-Editor>) or RDR Modding Studio
(<https://github.com/SpecMyDec/rdr-modding-studio-source>), which also build your exported files back into the game.

## Install and use

```text
1. BLENDER ADD-ON (io_rdr_revolver)
=======================================================================================================================

INSTALL
  1. Blender > Edit > Preferences > Add-ons > (arrow menu) Install from Disk...
  2. Pick the downloaded "io_rdr_revolver-<version>.zip" and tick the add-on to enable it.
  3. Optional: in the add-on's preferences, set "Character files" to a folder holding extracted .skel and .cr
     files. The importer looks there for skeletons it cannot find beside a model.
  It does not clash with Dummiesman's Angel Studios add-on; both can be enabled.

  To update: remove the old version in Preferences, restart Blender, install the new zip.

GETTING GAME FILES TO OPEN
  The game's files are inside .dat archives. Extract them with EdnessP's tools, with the RDR Data Editor's
  "Archive tools" page (Extract), or one file at a time with:
      python "4 Research Scripts\dave_ls.py" swat.dat aka --dump aka_lods.xrsc aka_lods.xrsc

MENUS IT ADDS
  File > Import
    Red Dead Revolver (.mod / .xmod)                  a single model; finds its .skel beside it or through its .cr
    Red Dead Revolver bundle (.xrsc / .rsc)           a compiled character or level bundle (keep its .xrnt/.rnt
                                                      beside it): meshes, textures, weights, one armature
    (.xtex / .tex textures import directly too)
    Animation onto RDR character (.fbx)               FBX animations put on the selected RDR character, one action
                                                      each (needs an RDR character selected)
    CoD animation onto RDR character (.seanim)        Greyhound .seanim clips put on the selected RDR character;
                                                      needs the clips' model (.semodel, Greyhound: tick SEModel)
  File > Export
    Red Dead Revolver (.mod / .xmod)                  a single model, version 2.12 / 2.10 / 2.00
    Red Dead Revolver folder (models + textures)      the selected meshes joined into one model + its textures
    Red Dead Revolver character bundle (.xrsc / .rsc) a character, ready for the game
    Red Dead Revolver level bundle (.xrsc)            an edited level (Xbox)
    Red Dead Revolver skeleton (.skel)                the active armature as a .skel
    RDR character animation for RDR Studio (.fbx)     the selected character's playing action, its own bones only
  Object
    Make RDR Skeleton for Model                        fit an RDR skeleton to your own model and weight it
    Update RDR Weights to Skeleton                     redo the weights after you move joints in Edit Mode
    Copy RDR Weights                                   transfer weights from an imported character to your mesh

MAKING A CHARACTER (summary; RESEARCH.md section 15 has every step)
  1. Import the character you are replacing (or basing a new one on) with the bundle importer.
  2. Bring in your model. Stand it in roughly the same place and pose.
  3. Select your model, then shift-select the imported character's mesh (so it is active).
     Object > Make RDR Skeleton for Model. Set "Model's arms" to A or T if your model is posed that way.
     Fix joints by hand in Edit Mode if needed, then Object > Update RDR Weights to Skeleton.
  4. File > Export > Red Dead Revolver character bundle:
       Character bundle : the code, e.g. aka (replace) or a new one, e.g. gbw
       Model name       : <code>_lod_01
       Copy files from  : (new codes only) the character whose .cr/.skel/... to copy, e.g. srd
       Platform         : Xbox (.xrsc) or PS2 (.rsc)
     It writes everything into a new folder named after the code.
  Tips: join your parts into one object; keep textures at 512 or below (PS2: 256, done for you); always copy the
  .xrsc and .xrnt (or .rsc and .rnt) together.

PUTTING AN ANIMATION ON A CHARACTER
  1. Import the character with the bundle importer and select it (its armature or its mesh).
  2. 3D view sidebar (N) > RDR tab > Import FBX Animations onto This. Pick one or many .fbx files. Each becomes an
     action named <armature>_<file> (switch between them in Dope Sheet > Action Editor). "Keep feet planted" fits
     the legs to the character; "In place" removes the walk-away.
  3. To take one into the game: play that action, then Export Animation for RDR Studio (.fbx), and import that file
     in RDR Modding Studio's Animations tab. Use this export rather than Blender's own FBX export: that one adds
     extra "_end" bones and faces the character the other way.
  Call of Duty clips work the same way through File > Import > CoD animation onto RDR character (.seanim).
  Export the clips from Greyhound with SEModel ticked, and the character model too: the importer needs its
  .semodel (it finds it in Greyhound's xmodels folder by itself, or pick it as "CoD model").

EDITING A LEVEL (Xbox)
  Import lvl_<name>.xrsc (keep lvl_<name>.xznes beside it so meshes get names), edit, select any NEW meshes, then
  File > Export > ... level bundle (.xrsc) with the level name (e.g. lvl_tomb). Put the written files in the recomp
  mods folder. New meshes have no collision yet. Keep new textures at 256 and watch the size warnings: levels much
  bigger than the shipped ones crash with "Heap overrun".


```

## How it works

[RESEARCH.md](RESEARCH.md) records how the game's models, skeletons, bundles, textures and levels are stored on both
platforms, how each fact was found, and how the tools were built.

## Tests

`tests/` holds the checks behind the claims above (round trips through the format library and through Blender). They
read the game's files from your own folders: set `RDR_SAMPLES` to a folder of extracted models laid out as the
scripts expect, and `RDR_ISO` to your disc image. Run a Blender one with
`blender -b --factory-startup --python tests/<name>.py`.

## Credits

Coordinates follow Dummiesman's AngelStudiosBlenderAddon (MIT): game (x, y, z) is Blender (-x, z, y), v becomes
1 - v. Archive work builds on EdnessP's tools. Not affiliated with or endorsed by Take-Two Interactive or Rockstar
Games. Licence: MIT ([LICENSE](LICENSE)).
