---
name: sfm-material-overrides
description: Steps for skins, textures and VMT-style parameter overrides via material_ops — including the DME attribute-type rules and VMT-edit approval gate
---

# SFM Material Overrides

Reference details: `docs/materials.md` (repo root). All changes are
session-local overrides on `gameModel.materials` — nothing edits asset
files unless separately approved.

## Workflow

1. Follow the **Standard workflow** in `AGENTS.md` first (ping →
   save-before-change → discovery).
2. **Read state before writing**: `material_ops(op="list_skins" /
"list_materials" / "get_skin" / "list_overrides", anim_set=...)`.
   Note `current_skin`; writes target the current skin's materials.
3. **Skins**: `set_skin` for variants; if a `skin` control/channel exists,
   the result includes a note that the channel may override the direct
   write — check it.
4. **Textures**: `set_texture` accepts a `.vmt` path, `.vtf` path or bare
   basetexture name. Default targets the current skin's body/head slots;
   pass `material="all"` or a material name/basename for other slots.
   The MDL + texture VTF must exist as loose files through SFM's mounted
   filesystem (VPK-only assets cannot be parsed).
5. **Parameters**: `set_param` writes values as **strings**. That is
   correct for texture/path vars (`$basetexture`, `$bumpmap`,
   `$emissiveblendtexture`) but WRONG for numeric/color vars — e.g.
   `$color2 = "[5 5 5]"` parsed to `(0,0,0)` and turned a shirt black.
   For numeric/color/bool values, write **typed** attributes instead
   (see the type table below / the sfm-material-animation skill).

## Materials info

View `docs/materials.md` for attribute types.

Typed attributes may only be added to **existing named** override
elements (the kind SFM's _Add Override Materials_ UI creates — they have a
`name` attribute). Creating new unnamed elements with typed attributes
crashed SFM (DEP/function-pointer fault). Do not call `IMaterial.Refresh()`.

## Hard limits

- A material override **cannot enable a shader-combo key the VMT does not
  define** (`$emissiveblendenabled`, `$cloakpassenabled`, ...). The var
  exists in `GetParams()` but the compiled shader never uses it. Runtime
  material-var writes are in-memory only and are discarded when SFM
  rebuilds overridden materials at render time.
- Direct `.vmt` edits require user approval, need a backup, affect every
  model using the asset, and must be followed by
  `mat_reloadmaterial <relative material path>` only — **never**
  `mat_reloadtextures` or `mat_reloadallmaterials` (crashed SFM).

## Verification

- Read back with `list_overrides` (and typed read-backs via
  `execute_python` inside a guard for numeric checks).
- `refresh_frame` + `ping`, then have the user eyeball the viewport.
