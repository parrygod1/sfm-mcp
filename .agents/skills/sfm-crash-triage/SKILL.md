---
name: sfm-crash-triage
description: Step-by-step response when the SFM bridge drops or SFM crashes (dump analysis, no-replay rule, approved relaunch)
---

# SFM Crash Triage

A failed bridge call may leave SFM dead. Never replay uncertain work.
Detailed dumps and the safety-class table live in `docs/crash-forensics.md`
(paths relative to the repo root).

## Triage steps

1. **Confirm** with exactly one `ping`.
2. **Check the process**: `Get-Process -Name sfm`. No output means SFM
   is gone.
3. **List recent `*.mdmp` files** under the SFM game directory
   (`D:\Games\Steam\steamapps\common\SourceFilmmaker\game`), newest first.
4. **Triage with the analyzer**:
   `python tools/analyze_mdmp.py "<dump.mdmp>"` (run from the repo root).
   Note: crash vs assert dumps (`sfm_crash_` = access violation /
   DEP, `sfm_assert_` = Valve assert, no exception record). File names may
   contain a literal space — copy them exactly.
5. **Do not replay** the failing call or uncertain analysis, and do not
   restart and immediately repeat the same call.
6. **Ask the user for approval** to relaunch SFM with the last opened
   session. `launch_sfm` may fail with `WinError 740`; relaunch with an
   elevated `Start-Process -FilePath <SFM_EXE> -Verb RunAs -ArgumentList
'-sfm_loadsession','<session .dmx>'`.
7. After relaunch: wait, then `ping` + `scene_snapshot()` and re-verify state
   (`list_*` / read-backs). The saved pre-change session is the rollback
   point — anything not saved is gone.
8. Only restart SFM after a targeted reload fails to take effect, and
   never repeat a call class marked FATAL in `docs/crash-forensics.md`.

## Known-fatal call classes (do not retry)

- Any DME mutation or element-creating **probe** without an active
  `vs.CUndoScopeGuard` (asserts the undo system).
- `log.RemoveKeys(t0, t1)`, `SetTimelineMode`, direct
  `QItemSelectionModel` mutation, `sfm.FindDag()` argument probes,
  `DmeTransformControl.GetDag()` experiments.
- `mat_reloadtextures` / `mat_reloadallmaterials`.
- Wrong-typed DME attributes on override materials, `IMaterial.Refresh()` /
  `ColorModulate` mixed with typed overrides, runtime shader-combo writes
  (e.g. `$cloakpassenabled`) on materials whose VMT lacks the key, many
  channels fanning out of one control.
- Selection queries combined with `GetPosition` on raw bone dags.

## Proven-safe material animation path

`sfmUtils.CreateControlledValue` + `sfmUtils.CreateConnection`
(`DmeConnectionOperator.AddOutput` per override material), guarded, with
`sfmApp.SetHeadTimeInFrames(GetHeadTimeInFrames())` re-evaluation — wrapped
by `tools/material_anim.py` (see the sfm-material-animation skill).
