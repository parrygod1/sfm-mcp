# Materials and skins

`material_ops` inspects a model's Source MDL material metadata and applies
session-local texture overrides. It never edits `.mdl`, `.vmt`, `.vtf`, or
other asset files; all changes live in the open SFM session and are undoable.

## Examples

```
material_ops(op="list_skins", anim_set="sniper1")
material_ops(op="get_skin", anim_set="sniper1")
material_ops(op="set_skin", anim_set="sniper1", skin=3)
material_ops(op="list_materials", anim_set="sniper1")
material_ops(op="list_overrides", anim_set="sniper1")
material_ops(op="set_texture", anim_set="sniper1",
             texture="tf/materials/models/props_gameplay/sewer_door01.vmt")
material_ops(op="clear_overrides", anim_set="sniper1")
```

## How it works

- **Skin/material lookup:** reads `studiohdr_t` from the MDL on disk. The
  header's `skinindex` points to an array of material refs (`numskinref` per
  family, `numskinfamilies` families); `textureindex` / `numtextures` name
  the materials. Parsing lives in `tools/material_ops.py`, loaded on demand
  by the bridge.
- **Why file parsing:** much faster and more reliable than cycling skins and
  looking at the viewport. For TF2 player models the first two refs in a
  family are the body and head materials, so their names identify the
  variant.
- **`set_skin`:** guarded by `vs.CUndoScopeGuard` (one Ctrl+Z). If a `skin`
  control/channel exists, the result includes a note because that channel
  may override a direct gameModel write.
- **`set_texture`:** adds a `DmeMaterial` override to
  `gameModel.materials`. It accepts a `.vmt` path, a `.vtf` path, or a bare
  basetexture name. For a `.vmt`, `tools/material_ops.py` reads
  `$basetexture` from the file; the VTF is then verified through SFM's
  mounted filesystem. By default the override targets the current skin's
  body and head materials. Pass `material="all"` to override every slot, or
  a material name/basename to target one slot. Existing overrides for those
  slots are replaced.
- **`list_overrides` / `clear_overrides`:** inspect and remove those entries.
  Texture writes and clearing are undo-guarded.

The MDL and texture VTF must be available as loose files through SFM's
mounted filesystem (`RelativePathToFullPath` is used to resolve them).
Assets only inside a VPK cannot be parsed this way.

## Direct VMT edits

Direct edits to `.vmt` files require user approval; back up the original
first. They change the asset for every model that uses it, unlike a
`material_ops` override. After every VMT change, run:

```
mat_reloadmaterial <relative material path>
```

from the bridge console tool. Do **not** run `mat_reloadtextures` or
`mat_reloadallmaterials`; that reload sequence crashed SFM (see
[crash findings](crash-forensics.md), crash #7). `mat_reloadmaterial` alone
has been used safely for the same VMT. Restart SFM only if the targeted
reload does not take effect.

## Reference

Valve's material-system documentation is a useful reference for VMT keys such as `$basetexture`:

- [Material System](https://developer.valvesoftware.com/wiki/Category:Material_System)
