# Changelog

## 0.19.0

- Re-exporting an existing character with "Copy files from" still set (from when it was made) keeps the character's
  own files instead of stopping with "no <source>.cr found"; a note says so.
- Imported materials take the game's own shininess (0 on almost every shipped material) instead of Blender's default
  Specular 0.5, which made every model look glossy; a material left at Blender's untouched defaults exports with no
  shine, instead of 0.5.

Earlier versions: see RESEARCH.md for what each part does.
