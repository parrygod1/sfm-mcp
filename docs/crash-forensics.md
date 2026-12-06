# Crash findings — SFM MCP bridge live testing

## Fatal patterns (read before mutating)

This is the preventive summary. The incident log below is evidence, not a
procedure; do not reproduce the probes.

| Pattern | Fatal because | Safe alternative |
| --- | --- | --- |
| Bare DME write (`SetValue`, `CreateElement`, `AddAttribute`, control write) | asserts the undo system (#3, #10, #12, #14) | use a dedicated tool, or hold one `vs.CUndoScopeGuard` around the whole mutation |
| Channel creation onto a rig-driven attribute | dual-driver assert (#4) | key existing channels (`move`/`rotate`/`animate`) |
| `log.RemoveKeys(t0, t1)` | assert (#6) | edit keys in the Graph Editor |
| `sfmApp.SetTimelineMode(...)` | assert (#2) | change editor mode in the UI |
| `mat_reloadtextures` / `mat_reloadallmaterials` | renderer access violation (#7) | `mat_reloadmaterial <relative path>` |
| Typed overrides + `IMaterial.Refresh`/`ColorModulate`; runtime combo keys; many channels from one control | renderer AV/DEP (#8, #9, #11, #15) | `material_ops` / `tools/material_anim.py` patterns |
| Selection + `GetPosition` on raw bone dags; `FindDag`/`GetDag` probes | ifm.dll access violation (#1) | `get_transform` (attribute reads) and the element tree |

**Map load is a DME write.** `mapname` set without a guard is the same
fatal class as #3/#10/#12. Use `attach_map` (guarded `mapname` + `map`
command), then wait: a first-time map load can take tens of seconds before
`session.map` is populated. Do not issue other mutations while it loads.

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
- **User-visible:** error dialog — _"error in the undo system"_ — then
  minidump + process death.
- **Dump:** `game\sfm_assert_20261129093657_1.mdmp` (assert-style; thread
  triage shows tier0/vstdlib references; the dialog text is the
  authoritative context).
- **Root cause (documented by Valve itself):** every DME mutation from
  Python must occur while an undo scope object exists. From
  `vsUtils.noUndo()`'s docstring: _"the undo functionality in datamodel
  is determined by the existence of undo scope objects... you need to
  assign the return object to a variable. undo is only disabled while
  this object exists."_ Valve's own mutation script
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
- **User-visible:** same dialog as crash #3 — _"error in the undo
  system"_ — but the guard **was** held this time, so the violated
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

## Crash #8 — 2026-12-01 06:25:45 / 06:30:17, typed override attributes + live material writes → shaderapidx9 AV

- **Trigger sequence:** after a session restart, typed DME attributes
  (bool/float/color) were created on _newly created, unnamed_ `DmeMaterial`
  override elements, then `IMaterial.ColorModulate(5,5,5)` + `Refresh()`
  were called on the live shirt materials. SFM died on the next evaluated
  frame (two dumps in this window, identical fault).
- **Dumps:** `sfm_crash_202612 1062544_1.mdmp`, `sfm_crash_202612 1063017_1.mdmp`.
- **Triage:** `0xc0000005` read at `shaderapidx9.dll+0x2f3ac`, target
  `0x000001ce` / `0x000001e7` (near-null + offset).
- **Interpretation:** the renderer choked on material state that mixed
  typed override attributes with direct material-var writes. Never replayed.
- **Lesson:** do not mix `IMaterial` runtime writes (`ColorModulate`,
  `SetValueAutodetectType`) with typed override attributes, and do not call
  `IMaterial.Refresh()` from the bridge.

## Crash #9 — 2026-12-01 06:43:00, wrong-typed attribute → DEP jump

- **Trigger:** an `AT_VECTOR3` `$color2` attribute was added to a freshly
  created, _unnamed_ `DmeMaterial` element (no `name` attribute), then a
  frame was rendered.
- **Dump:** `sfm_crash_202612 1064259_1.mdmp`.
- **Triage:** `0xc0000005`/DEP, `eip=0x00000067` (unmapped) — a call
  through a garbage function pointer.
- **Interpretation:** the wrong DME type for a material var corrupts the
  material's var table. Both the type and the element's `name` attribute
  matter: typed attributes are only proven safe on the _existing named_
  override elements SFM's _Add Override Materials_ UI creates.
- **Lesson:** never create new override elements with typed attributes from
  the bridge; add typed attributes to existing named elements only.

## Crash #10 — 2026-12-01 06:56:29, unguarded probe → undo-system assert

- **Trigger:** `vs.CreateElement('DmeMaterial', ...)` + `AddAttribute` +
  `SetValue(color24)` on a throwaway element — **outside any
  `CUndoScopeGuard`** — merely to inspect types.
- **Dump:** `sfm_assert_202612 1065628_1.mdmp` (assert-style, tier0/vstdlib).
- **Lesson:** even read-only-looking probes that create elements assert the
  undo system. Every element write needs a guard (extends crash #3).

## Crash #11 — 2026-12-01 07:08:33, many channels on one control → shaderapidx9 AV

- **Trigger:** 22 `DmeChannel`s all taking input from one control and
  writing one material each; the user moved the slider and SFM died within
  a second ("it worked for a split second").
- **Dump:** `sfm_crash_202612 1070832_1.mdmp`.
- **Triage:** `0xc0000005` read at `shaderapidx9.dll+0x2f3ac` (same RVA as
  crash #8).
- **Interpretation:** either the default channel mode or 22 channels
  writing material vars per frame is unsupported. Note that SFM channels
  are one-in/one-out; fan-out belongs in a `DmeConnectionOperator`.
- **Lesson:** one control → one channel → one output, or a connection
  operator. The channel-mode-3 rebuild alone was _not_ proven safe either
  (see crash #12 window).

## Crash #12 — 2026-12-01 07:17:36, unguarded control write → undo-system assert

- **Trigger:** `ctrl.SetValue('value', 1.0)` on a `DmElement` control with
  no undo scope guard.
- **Dump:** `sfm_assert_202612 1071736_1.mdmp`.
- **Lesson:** control values are DME attributes; the undo-guard rule is
  absolute (same class as crashes #3/#10).

## Crash #13 — 2026-12-01 07:24:43, per-material cloak controls → unmapped eip

- **Trigger:** after a rebuild with 22 per-material controls/channels
  (mode 3), SFM died while the user interacted with the controls.
- **Dump:** `sfm_crash_202612 1072442_1.mdmp`.
- **Triage:** `0xc0000005`, `eip` unmapped. Trigger not isolated; not
  replayed. Superseded by the connection-operator setup (below).

## Crash #14 — 2026-12-01 07:28:34, unguarded CreateElement probe → assert

- **Trigger:** `vs.CreateElement('DmeConnectionOperator', ...)` used as a
  method-list probe outside an undo guard.
- **Dump:** `sfm_assert_202612 1072833_1.mdmp`.
- **Lesson:** same undo-invariant class as #10/#12.

## Crash #15 — 2026-12-01 07:33:59, runtime `$cloakpassenabled` writes → shaderapidx9 AV

- **Trigger:** `IMaterialVar.SetValueAutodetectType('1')` on
  `$cloakpassenabled` for all 22 override materials (many of whose VMTs do
  not define the key), combined with the working cloak control/connection.
- **Dump:** `sfm_crash_202612 1073358_1.mdmp`.
- **Triage:** `0xc0000005` at `shaderapidx9.dll+0x3415d`.
- **Interpretation:** toggling a shader-combo key at runtime on materials
  whose VMT lacks it destabilizes the renderer. Without the runtime writes
  (retry on the user's request) the same setup ran stable and survived
  saves, tests and frame refreshes.
- **Lesson:** do not write `$cloakpassenabled`/combo keys at runtime. The
  key must come from the VMT; visuals will only cloak for VMT-enabled
  materials unless the user approves asset edits.

## Proven-safe counter-example — cloak via connection operator (2026-12-01 ~07:36)

Guarded sequence that ran clean end to end: typed override params
(`$cloakfactor` float, `$cloakcolortint` color, `$detailframe` int,
`$detailblendfactor` float, `$colortint_tmp` vector3), one `cloak` control
(`sfmUtils.CreateControlledValue`), one `DmeConnectionOperator`
(`sfmUtils.CreateConnection`) with 22 `AddOutput`s, control added via
`FindOrAddControlGroup('Cloak').AddControl`, guarded value test + timeline
re-evaluation, session save. Wrapped in `tools/material_anim.py`.

## Working theory — call-context safety classes (revised after crash #15)

| Class                                 | Calls                                                                                                                                                                                                               | Evidence                                                    |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| **SAFE from pump**                    | element-tree reads, attribute reads, `ExecuteGameCommand`, `ProcessEvents`, head time, session queries                                                                                                              | many repeated successes                                     |
| **SAFE + VISIBLE**                    | guarded `log.SetKey` on EXISTING channels (camera canary: position −30z, render moved, undoable)                                                                                                                    | 2026-11-29 ~10:45                                           |
| **SAFE + VISIBLE (materials)**        | guarded `CreateControlledValue` + `CreateConnection` (`DmeConnectionOperator.AddOutput` to override materials) + guarded control-value write + timeline re-eval; slider renders, session-saveable                   | 2026-12-01 cloak setup                                      |
| **FATAL — dual-driver**               | channel creation wired onto rig-driven attributes (crash #4)                                                                                                                                                        | "error in the undo system" despite a held `CUndoScopeGuard` |
| **FATAL — undo invariant**            | any DME mutation without an active scope guard, incl. element-creating probes (crashes #3, #10, #12, #14)                                                                                                           | tier0/vstdlib assert dumps                                  |
| **FATAL — UI-mode mutation**          | `SetTimelineMode` (crash #2)                                                                                                                                                                                        | assert in timeline switch                                   |
| **FATAL — texture reload**            | `mat_reloadtextures` / `mat_reloadallmaterials`; use `mat_reloadmaterial` instead (crash #7)                                                                                                                        | null read in shaderapidx9.dll                               |
| **FATAL — material shader tampering** | `IMaterial.Refresh()`/`ColorModulate` mixed with typed overrides (crashes #8/#9); runtime combo-key writes like `$cloakpassenabled` on VMTs lacking it (crash #15); many channels writing material vars (crash #11) | AVs in shaderapidx9.dll / DEP jump                          |
| **FATAL — selection/query**           | selection+`GetPosition` with raw dags / `FindDag` kwargs / `.transform` chain (crash #1)                                                                                                                            | null-deref in ifm.dll                                       |
| **NO-OP headless**                    | `sfm.Move`/`Rotate`/`FindDag`/`SelectAll`/`CreateAnimationSet` by name                                                                                                                                              | resolve nothing; returns cleanly, changes nothing           |

**Mutation rule for the bridge:** all mutations run inside an undo
scope guard, target only attributes whose single driver is the channel
being keyed (never rig-driven attributes), and are verified one at a
time with ping.

## Crash #1 — 2026-11-29 08:57:23, selection/transform probe

- **Dump file:** `D:\Games\Steam\steamapps\common\SourceFilmmaker\game\sfm_crash_20261129085723_1.mdmp` (45 MB)
- **Process:** sfm.exe, 32-bit x86

## Verified facts from the dump

| Fact                 | Value                                                                                                                                                                                                                                         |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Dump file            | `D:\Games\Steam\steamapps\common\SourceFilmmaker\game\sfm_crash_20261129085723_1.mdmp`                                                                                                                                                        |
| Process              | sfm.exe, 32-bit x86                                                                                                                                                                                                                           |
| Exception            | `EXCEPTION_ACCESS_VIOLATION` (0xC0000005)                                                                                                                                                                                                     |
| AV type              | **read** of address **0x00000000** (null-pointer dereference)                                                                                                                                                                                 |
| Faulting instruction | VA 0x5939BA6F = **ifm.dll+0x74ba6f**                                                                                                                                                                                                          |
| ifm.dll on disk      | `game\bin\tools\ifm.dll`, loaded base 0x58C50000                                                                                                                                                                                              |
| ifm.dll SHA-256      | `12504c248047e181d31a8500fb6693d1a2d3c805e841fc2227e41aa4e2d2b47e`                                                                                                                                                                            |
| Faulting thread      | 6788                                                                                                                                                                                                                                          |
| Registers            | `ebx=0`, `ecx=0` (null-this-pointer pattern), `eax=0x032F0D01` (DME-handle-like tagged value), `esi=0x1DE9D52C`, `edi=0x5939B950` (ifm.dll+0x74B950, near EIP), `ebp=0x010FD550`, `esp=0x010FD430`                                            |
| Stack walk           | EBP chain unusable (FPO-style build); raw stack scan polluted by the crash handler's own frames (a full module-base table sits on the stack); the faulting EIP itself appears at esp+0x660, consistent with the OS exception-dispatch context |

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
   null context. **Note:** the same calls with a _transform control_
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
