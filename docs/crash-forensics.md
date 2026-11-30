# Crash findings — SFM MCP bridge live testing

## Triage tool

`tools/analyze_mdmp.py` (Python 3) extracts exception facts, faulting
module + RVA, registers, an EBP-chain walk, a raw stack scan, and
assert-thread / assertion-text triage from any SFM crash dump:

```sh
python tools/analyze_mdmp.py <path-to-dump.mdmp>
```

**Status: analysis paused at the user's request.** Facts below are fully
verified. Two crashes have now occurred during live probing; both fit a
pattern (see "Working theory").

## Crash #2 — 2026-11-29 09:15:52, SetTimelineMode → Valve Assert

- **Trigger (single call, isolated):** `sfmApp.SetTimelineMode(2)`
  (switch Clip Editor → Motion Editor), executed from the bridge's
  main-thread QTimer pump.
- **Dump:** `game\sfm_assert_20261129091552_1.mdmp` — note the
  **`sfm_assert_`** prefix: a Valve `Assert()` fired, not an access
  violation. No exception record exists in the dump (assert dumps have
  no SEH context).
- **Assert thread 1796**, full stack triage:
  - blocked in a `KERNELBASE` wait at the top — the assert handler
    waiting on dialog/response
  - frames: `tier0.dll+0x119c0` (x4, wait loop), `+0x1014e`, `+0x10127`,
    `+0x10ad1`, `+0x10a82`, `+0x11ac2`, entered from
    **`vstdlib.dll+0xae33`**
  - the captured stack window is only ~2.2 KB — it holds the assert
    machinery, **not** the `ifm.dll` origin frames of the caller
  - no assert text string recoverable from the dump (checked raw
    ASCII/UTF-16 scans + the tier0 data pointers on the stack —
    all point into code, not strings)
- **Outcome:** process terminated (no sfm.exe afterwards).

**Interpretation:** an assertion in the timeline-mode-switch path —
most plausibly a context/reentrancy guard, since the same call is a
normal UI action. This materially strengthens the call-context theory:
SFM tool code asserts assumptions about its own dispatch context, and
the bridge's QTimer pump violates them. Crash #1 (null-deref in ifm.dll
on selection queries) fits the same pattern as the non-assert variant
of the same class of bug.

## Crash #3 — 2026-11-29 09:36:57, unguarded DME write → undo-system assert

- **Trigger (single call, isolated):** `tc.valuePosition = vs.Vector(0, 0, 10)`
  — a direct DME attribute write from the bridge's pump context, with
  **no undo scope object in existence**.
- **User-visible:** error dialog — *"error in the undo system"* — then
  minidump + process death.
- **Dump:** `game\sfm_assert_20261129093657_1.mdmp` (assert-style; thread
  triage shows tier0/vstdlib references; the dialog text is the
  authoritative context).
- **Root cause (documented by Valve itself):** every DME mutation from
  Python must occur while an undo scope object exists. From
  `vsUtils.noUndo()`'s docstring: *"the undo functionality in datamodel
  is determined by the existence of undo scope objects... you need to
  assign the return object to a variable. undo is only disabled while
  this object exists."* Valve's own mutation script
  (`global\Scripts\cleanEmptyControls.py`) wraps its edits in
  `vs.CDisableUndoScopeGuard()`.
- **Fix path (v0.2):** wrap all bridge mutations in a scope guard —
  `vs.CDisableUndoScopeGuard()` for bulk/no-undo operations, or
  `vs.CUndoScopeGuard("description")` for undoable ones (user can
  Ctrl+Z). Both are SWIG-exposed in `vs` with `Release()`/`Abort()`.
- **Open question for next session:** whether a guarded write works
  from the pump context (Valve's scripts run it from the Script Editor
  console; our pump is also main-thread, so the guard may be
  sufficient — needs one live test).

## Crash #4 — 2026-11-29 10:49:28, channel creation onto a rig-driven bone

- **Trigger:** v0.3 dag-path move on `heavy_bone 6 (bip_head)` — inside
  a proper `CUndoScopeGuard`: created `DmeChannel` + `DmeVector3Log`,
  wired `SetOutput(boneDag.transform, "position")`, registered in the
  anim set's channels clip, then `SetKey`.
- **User-visible:** same dialog as crash #3 — *"error in the undo
  system"* — but the guard **was** held this time, so the violated
  invariant is different: not a missing undo scope, almost certainly a
  **dual-driver conflict** (the rig's own operators already drive bone
  transforms; attaching a channel as a second writer breaks DME's
  attribute-driver tracking).
- **Dump:** `game\sfm_assert_20261129104928_1.mdmp`; assert thread 9176
  sits in vstdlib's `+0x32f88/+0x32f98` region (distinct from the
  tier0 wait-loop of crashes #2/#3 — plausibly the driver-tracking
  code path).
- **Adjacent proof:** the SAME guarded `SetKey` on an EXISTING channel
  (camera position) is fully safe and visibly moves the render
  (canary, 2026-11-29 ~10:45). Keying existing logs is fine; creating
  channels that drive rig-controlled attributes is fatal.
- **v0.3.1 response:** dag-channel creation removed from the bridge.
  `move`/`rotate` key EXISTING channels only, with a clean error
  otherwise.
- **Future direction (v0.3.2, needs a careful canary on a saved
  session):** create channels driving the CONTROL's `valuePosition`
  (the exact target SFM's own recording flow writes to) and let the
  rig operators propagate — mirror the record flow instead of
  fighting it.

## Crash #5 — 2026-11-29 17:32:09, log curve-info probe → access violation

- **Trigger:** `log.GetKeyCurveType(i)` / `log.IsUsingCurveTypes()` on a
  `DmeQuaternionLog` from the bridge's pump, during graph-editor keyframe
  debugging.
- **Dump:** `game\sfm_crash_20261129173209_1.mdmp` (`sfm_crash_` prefix —
  a real access violation, not a Valve assert).
- **Triage:** exception `0xc0000005` at `ifm.dll+0x507901`, near-null
  read (AV target `0x0000005c`); EBP chain broken, stack scan shows only
  module base frames.
- **Lesson:** log curve-info internals are not safe to query headlessly.
  Both calls are forbidden in `tools/animate.py` (see
  [animation](animation.md)). Curve types must be managed through the
  Graph Editor UI, not read via script.

## Crash #6 — 2026-11-30 08:05:25, `CDmeLog.RemoveKeys(t0, t1)` → assert

- **Trigger:** `log.RemoveKeys(t_at(0), t_at(6))` on a
  `DmeQuaternionLog` from the bridge, while testing sparse key-range
  replacement. The socket closed and the process exited immediately.
- **Dump:** `game\sfm_assert_20261130080525_1.mdmp` (assert-style dump,
  no exception record; no human-readable assert string in the dump).
- **Triage:** only `tier0.dll` / `vstdlib.dll` assert frames; no useful
  movieobjects frames, consistent with an engine-level log/undo invariant
  rather than a Python-side error. The call was NOT inside an undo guard
  in the probe, but given crash #3 and the immediate termination it is
  classified as forbidden for bridge use.
- **Lesson:** never call `RemoveKeys` from the bridge. Stale keys must be
  cleaned in the Graph Editor or avoided by using a fresh animation set.

## Crash #7 — 2026-11-30 17:27:25, material/texture reload → access violation

- **Trigger sequence:** a direct `.vmt` text edit was verified, then the
  bridge ran `mat_reloadmaterial models/ww2gi/i_c_usa_ww2_gi_jacket_2_c`,
  `mat_reloadtextures`, and `refresh_frame`. SFM died within seconds. The
  plain-text VMT edit itself was verified before any SFM call, so the reload
  command sequence is the suspect; `mat_reloadtextures` is the strongest
  single candidate but is not proven in isolation.
- **Dump:** `game\sfm_crash_20261130172725_1.mdmp` (`sfm_crash_` prefix —
  a real access violation, not a Valve assert).
- **Triage:** exception `0xc0000005`, read of address `0x00000000` at
  `shaderapidx9.dll+0x1d573`; `eax=0`, `edx=0`, `ecx=3`. EBP chain broken;
  raw stack scan is module-base noise from the crash handler. The minidump
  library also warned about PEB parsing, but exception/module facts were
  recovered normally.
- **Interpretation:** a renderer/material-reload path dereferenced a null
  pointer. This is distinct from the DME undo asserts above. No failing call
  was replayed; SFM was restarted cleanly instead.
- **Lesson:** do not run `mat_reloadtextures` or `mat_reloadallmaterials`
  from the bridge. After a `.vmt` edit, always run the targeted
  `mat_reloadmaterial <relative material path>` instead. That command alone
  was later used safely on the same material; the crash sequence also
  included `mat_reloadtextures`, which remains the forbidden step.

## Working theory — call-context safety classes (revised after crash #4)

| Class | Calls | Evidence |
|---|---|---|
| **SAFE from pump** | element-tree reads, attribute reads, `ExecuteGameCommand`, `ProcessEvents`, head time, session queries | many repeated successes |
| **SAFE + VISIBLE** | guarded `log.SetKey` on EXISTING channels (camera canary: position −30z, render moved, undoable) | 2026-11-29 ~10:45 |
| **FATAL — dual-driver** | channel creation wired onto rig-driven attributes (crash #4) | "error in the undo system" despite a held `CUndoScopeGuard` |
| **FATAL — undo invariant** | any DME mutation without an active scope guard (crash #3) | "error in the undo system" |
| **FATAL — UI-mode mutation** | `SetTimelineMode` (crash #2) | assert in timeline switch |
| **FATAL — texture reload** | `mat_reloadtextures` / `mat_reloadallmaterials`; use `mat_reloadmaterial` instead (crash #7) | null read in shaderapidx9.dll |
| **FATAL — selection/query** | selection+`GetPosition` with raw dags / `FindDag` kwargs / `.transform` chain (crash #1) | null-deref in ifm.dll |
| **NO-OP headless** | `sfm.Move`/`Rotate`/`FindDag`/`SelectAll` by name | resolve nothing; returns cleanly, changes nothing |

**Mutation rule for the bridge:** all mutations run inside an undo
scope guard, target only attributes whose single driver is the channel
being keyed (never rig-driven attributes), and are verified one at a
time with ping checkpoints and visual (GDI screenshot) comparison.

## Crash #1 — 2026-11-29 08:57:23, selection/transform probe

- **Dump file:** `D:\Games\Steam\steamapps\common\SourceFilmmaker\game\sfm_crash_20261129085723_1.mdmp` (45 MB)
- **Process:** sfm.exe, 32-bit x86

## Verified facts from the dump

| Fact | Value |
|---|---|
| Dump file | `D:\Games\Steam\steamapps\common\SourceFilmmaker\game\sfm_crash_20261129085723_1.mdmp` |
| Process | sfm.exe, 32-bit x86 |
| Exception | `EXCEPTION_ACCESS_VIOLATION` (0xC0000005) |
| AV type | **read** of address **0x00000000** (null-pointer dereference) |
| Faulting instruction | VA 0x5939BA6F = **ifm.dll+0x74ba6f** |
| ifm.dll on disk | `game\bin\tools\ifm.dll`, loaded base 0x58C50000 |
| ifm.dll SHA-256 | `12504c248047e181d31a8500fb6693d1a2d3c805e841fc2227e41aa4e2d2b47e` |
| Faulting thread | 6788 |
| Registers | `ebx=0`, `ecx=0` (null-this-pointer pattern), `eax=0x032F0D01` (DME-handle-like tagged value), `esi=0x1DE9D52C`, `edi=0x5939B950` (ifm.dll+0x74B950, near EIP), `ebp=0x010FD550`, `esp=0x010FD430` |
| Stack walk | EBP chain unusable (FPO-style build); raw stack scan polluted by the crash handler's own frames (a full module-base table sits on the stack); the faulting EIP itself appears at esp+0x660, consistent with the OS exception-dispatch context |

Registers strongly suggest a **C++ member call on a null object** (`ecx=0`
is the classic `this` register) or a null vtable/callback dereference, with
`eax` holding what looks like a DME element handle — i.e. native code
resolving an element/animation-set relationship through a null pointer.

## What was running when it died

A single `execute_python` probe containing, in order:

1. Attribute walk of the bone dag `heavy_bone 0 (bip_pelvis)` (safe pattern,
   used successfully many times before)
2. `sfm.PushSelection()` → `sfm.SelectDag(<bone dag element>)` →
   `sfm.GetPosition()` → `sfm.GetRotation()` → `sfm.FirstSelectedDag()` →
   `sfm.PopSelection()`
3. `sfm.FindDag(name, animSet=<element>)` and
   `sfm.FindDag(name, animSet='heavy')` (undocumented kwargs)
4. `k0.transform` attribute-chain access

## Suspects (ranked, unconfirmed)

1. **`sfm.GetPosition()`/`sfm.GetRotation()` with a raw `DmeDag` selected and
   no UI-current animation set.** Fits the evidence best: ifm.dll hosts the
   built-in `sfm` module; `GetCurrentAnimationSet()` was `null` throughout
   the session; the register pattern (null `this`/`ecx`, DME handle in
   `eax`) matches an engine-side selection/transform query dereferencing a
   null context. **Note:** the same calls with a *transform control*
   selected did NOT crash earlier — they returned `None` safely.
2. **`sfm.FindDag` with undocumented `animSet=` kwargs** — SWIG keyword
   mismatch handling in the built-in module is untested territory.
3. **`k0.transform` chain** — attr-proxy access into the transform element.
4. `sfm.SelectDag(<bone dag>)` itself — less likely; SelectDag accepted
   both element kinds without error in earlier probes.

## Proven safe in earlier probes (same session)

- `sfm.SelectDag(<transform control>)` + `sfm.GetPosition()` → returned
  `None` harmlessly
- `sfm.PushSelection()` / `sfm.PopSelection()` / `sfm.SelectAll()` /
  `sfm.FirstSelectedDag()` / `sfm.NextSelectedDag()` iteration
- Element-tree attribute walks (`el.controls`, `el.children`,
  `el.gameModel`, `FirstAttribute`/`NextAttribute`)
- `CUtlVectorDag.AddToTail(...)` type failures raise clean SWIG TypeErrors
  (no crash)

## v0.1.1 mitigations (applied)

- `get_transform` now reads **DME attribute data only**
  (`valuePosition`/`valueOrientation`) — no engine/selection queries at all
- `move`/`rotate` marked EXPERIMENTAL, pass element handles resolved from
  the anim-set tree, and are not yet live-verified
- `select` resolves names via the element tree; docstrings steer users to
  transform controls over raw bone dags
- Bridge gained **hot-reload**: after a future crash, restarting SFM is not
  needed to pick up bridge fixes — re-running the `execfile` line replaces
  the running instance

## Resume plan (when analysis continues)

1. REA `open_binary` on `game\bin\tools\ifm.dll` (already verified openable;
   SHA-256 above) and wait for Ghidra analysis
2. Resolve the function containing RVA **0x74ba6f**
   (`resolve_containing_procedure` / `analyze_function` — Ghidra address =
   PE preferred ImageBase + 0x74ba6f)
3. Cross-check via `search_strings`: the built-in `sfm` module embeds the
   guide's docstrings (e.g. "Get dag node position"), which maps wrapper
   functions directly; compare that function's address with 0x74ba6f
4. If it is the `GetPosition` wrapper: confirm the null-context theory and
   design a safe world-space read (e.g. set a UI-current animation set
   first, or find the C++-side accessor that takes the anim set explicitly)

## Analyzer

`tools/analyze_mdmp.py` (project) parses any future SFM `.mdmp` the same
way: exception facts, faulting module+RVA, registers, EBP-chain walk, raw
stack scan. Usage:

```sh
python tools/analyze_mdmp.py <dump.mdmp> [--modules]
```
