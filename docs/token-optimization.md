# SFM MCP: token-cost analysis and optimization plan

Status: **implemented in v0.3.0** (P0-1/2/3, P1-1..5, P2-1..4, P4-1/2, plus
the redundancy trim below). The client tool allowlist (P3-1) was intentionally
deferred. All numbers below were measured from the pre-change checkout
(2026-12-02) with the conservative heuristic `chars / 3.8`. Treat them as
relative estimates, not billing figures.

### What landed

- `INSTRUCTIONS` reduced from 3,947 to ~460 chars; full docs moved to
  `help(topic)` via the `_tool` decorator and `TOOL_HELP` in
  `sfm_mcp_server.py`.
- All responses are compact JSON; tracebacks go to `logs/tool_errors.log`
  (set `SFM_MCP_DEBUG=1` to include them); per-call char counts go to
  `logs/usage.log`.
- `list_dags` defaults to 50 entries and supports `filter`, `kinds`,
  `count_only`; `audit_anim` is compact by default with `full=true` for the
  old payload; `execute_python` spills large reprs to `logs/`.
- New `batch_call(ops)` (read-only ops, one round trip) and `scene_snapshot()`
  (health + session + sets + counts + filtered dags) on both sides of the
  bridge. The MCP server now keeps one TCP connection and caches structural
  reads for 45 s, invalidated by any write.
- `animate` / `animate_batch` accept `verify=true`, which samples logged
  values at the anchor frames inside the same call.
- **Redundancy trim (v0.3):** 46 → 35 advertised tools (34 after the later
  screenshot tool was removed). Removed
  `animate_rot` / `animate_pos` / `animate_value` and `key_rot` / `key_pos` /
  `key_value` (all replaced by `animate(op="rot"|"pos"|"value",
  anchors=...)`; a single anchor is a single-frame key),
  `session_info` / `list_animation_sets` (both in `scene_snapshot()`), and
  `list_models` / `list_lights` / `list_cameras` plus their `remove_*`
  counterparts (replaced by `list_elements(kind=...)` and
  `remove_element(kind, name)`). The underlying bridge functions remain for
  `scene_snapshot`, `batch_call` and internal dispatch, so no capability was
  lost. Tool-description total fell from 2,372 to ~1,850 chars.
- `AGENTS.md` and the animation/model/light/camera/rig skills now lead with
  the one-call workflows. `tests/test_token_opt.py` covers the host-side
  behavior, including the exact trimmed tool inventory.
- Upgrade procedure: restart the MCP server process, then re-run
  `execfile(r"<MCP_HOME>\sfm_bridge.py")` in SFM. The bridge now clears its
  cached `tools/*.py` namespaces on every exec so helper signature changes
  (e.g. `audit_anim`, `read_value`) take effect immediately.
- Reload gotcha: the bridge reads `sfmmcp/bridge_config.json` relative to
  SFM's current working directory. If you reload from a deferred
  `execute_python` callback and the cwd is not the game folder, it falls
  back to the default port 7250. Use the Script Editor, or `os.chdir()` to
  the game folder around the `execfile` call.

---

## 1. What this MCP is

### 1.1 Architecture

```
agent (OpenCode / any MCP client)
  │  MCP stdio, JSON-RPC, 34 tool definitions + server INSTRUCTIONS
sfm_mcp_server.py        Python 3.10+, mcp>=2 SDK
  │  JSON-over-TCP, one long-lived socket (v0.2), 127.0.0.1:<port>
sfm_bridge.py            Python 2.7 INSIDE SFM; QTimer pump runs every tool
  │  sfm / sfmApp / vs / PySide
tools/*.py               on-demand helper modules (animate, material_ops,
                         camera/light/model spawn, native bootstrap, ...)
```

The Python-3 server is intentionally thin: every tool is a one-line wrapper
around `_call_str(tool, **args)` (`sfm_mcp_server.py:153-192`). The bridge
owns all behavior through `TOOL_TABLE` (`sfm_bridge.py:1759-1801`) and
`_execute()` (`:1807`). `_Handler.handle()` (`:1872`) already keeps a
connection open and reads multiple newline-delimited requests; the client
does not use that capability today.

### 1.2 Original tool inventory (46 tools, before the trim)

This section describes the pre-optimization surface for context. The current
34-tool surface is summarized in "What landed" above.

| Group | Tools | Count |
|---|---|---|
| Health / session | `ping`, `session_info`, `set_head_time`, `refresh_frame`, `save_session`, `launch_sfm`, `screenshot_window`, `anim_set_select_status` | 8 |
| Discovery / read | `list_animation_sets`, `list_dags`, `find_dag`, `get_selection`, `get_transform`, `get_flex`, `list_lights`, `list_cameras`, `list_models` | 9 |
| Selection | `select` | 1 |
| Pose / key / verify | `move`, `rotate`, `set_flex`, `animate_rot`, `animate_pos`, `animate_value`, `key_rot`, `key_pos`, `key_value`, `read_rot`, `read_pos`, `audit_anim`, `animate_batch` | 13 |
| Scene elements | `spawn_light`, `remove_light`, `list_lights`, `spawn_camera`, `remove_camera`, `list_cameras`, `spawn_model`, `create_model`, `remove_model` | 9 (4 overlap with read) |
| Materials / bodygroups | `material_ops`, `bodygroup_ops` | 2 |
| Rig (GUI, approval) | `apply_native_rig` | 1 |
| Console | `run_console_command` | 1 |
| Escape hatch | `execute_python` | 1 |

Unique total: 43. Only `animate_batch` (writes) is already batched.

### 1.3 Workflows currently encoded for agents

The same procedures appear three times: in the MCP server `INSTRUCTIONS`,
in `AGENTS.md`, and in `.agents/skills/*/SKILL.md`.

1. **Open** — `ping` → `session_info` → note FPS/head time/shot.
2. **Discover** — `list_animation_sets` → `list_dags` → `find_dag` →
   `get_transform` / `get_flex` to resolve exact names.
3. **Pre-change save** — `save_session(path)` before the first mutation.
4. **Mutate** — `move` / `rotate` / `set_flex` / `animate_*` / `animate_batch`.
5. **Verify** — `get_transform`, `read_pos` / `read_rot` at sample frames,
   `audit_anim` after *every* write, `ping` after changes.
6. **Build scene** — bootstrap a light in empty sessions, then
   `create_model` / `spawn_camera` with native eye-icon refresh; rig via
   `apply_native_rig` (mouse approval).
7. **Materials** — `material_ops` list → identify skin → set override;
   `execute_python` + `tools/material_anim.py` only for animated params.

These workflows are safety-driven and should be preserved. The token problem
is that each step is a separate round trip with a full, pretty-printed result
that stays in context for the rest of the session.

### 1.4 Capabilities and deliberate limits

Good: full scene/control discovery, local-space pose reads, durable undoable
keys, sparse Bezier animation, flexes, bodygroups, material/skin overrides,
native model/camera/light creation, native rig menu, console commands, raw
Python.

Limits that matter for optimization: no world-space reads, no script-based
Animation Set Editor selection, selection-based engine queries can crash,
some helpers crash SFM if called with the wrong signature. Any optimization
must stay on the safe element-tree path and keep the main-thread/undo rules.

---

## 2. Where the tokens go

### 2.1 Fixed context, paid every session

| Source | Measured size | Est. tokens | Notes |
|---|---:|---:|---|
| MCP `INSTRUCTIONS` (`sfm_mcp_server.py:84-150`) | 3,947 chars | ~1,040 | Confirmed injected into the agent system prompt |
| `AGENTS.md` | 11,830 chars | ~3,110 | Auto-loaded every session by the harness |
| 43 tool docstrings | 8,164 chars | ~2,150 | Becomes tool `description` in `tools/list` |
| 43 tool signatures / params | 2,145 chars | ~560 | Plus JSON-schema wrapper overhead |
| Skills (if all loaded) | 23,778 chars | ~6,260 | Typically 1-3 loaded (~600-1,900 tokens) |

A session therefore starts at roughly **4,200 tokens in Code Mode** (only a
couple of schemas injected) or **7,000-8,500 tokens in normal mode** (all
tool schemas injected), before the first tool call.

The largest avoidable part is **duplication**: `INSTRUCTIONS`, `AGENTS.md`,
and the skills repeat the same workflow tips (ping first, discover before
mutating, pre-change save, sparse keys, audit after writes, ±180° wrap,
eye-icon refresh). Roughly 60-70% of `INSTRUCTIONS` is already in `AGENTS.md`.

### 2.2 Per-call output, paid on every call and retained

`_call_str()` uses `json.dumps(..., indent=2)`. Examples measured here:

| Response | Pretty (`indent=2`) | Compact | With proposed limits |
|---|---:|---:|---:|
| `list_dags` with 150 dag entries | 17,182 chars (~4,520 tok) | 12,062 (~3,170 tok) | `limit=50, filter` → ~700 tok |
| `list_dags` with 250 entries (current default) | 28,582 chars (~7,520 tok) | — | same as above |
| `audit_anim` with 600 keys (returns every key frame twice: keys + bookmarks) | 16,009 chars (~4,210 tok) | 5,101 (~1,340 tok) | summary + capped sample → ~200 tok |

Other contributors:

- No pagination, `fields`, or `filter` on any list tool; `list_dags` default
  limit is 250 and cannot filter by name/kind.
- Errors include a full Python traceback (`sfm_bridge.py:1820-1831`,
  `_call_str` prefix `ERROR:`), which gets re-sent on every retry.
- `execute_python` returns unbounded `repr(result)`.
- `material_ops` has 10 parameters and a 980-char docstring, most of it an
  operation table paid even for a one-line `list_skins` call.
- `move` / `rotate` accept `space` and `ref_object` that are explicitly
  ignored — parameters in the schema and in every call for zero benefit.

### 2.3 Round-trip multiplier — the real cost

A single "pose a control, then verify" task follows the mandated sequence
`ping → session_info → list_animation_sets → list_dags → get_transform →
save_session → move → get_transform → audit_anim → ping`. Measured result
payloads alone: **~25,700 chars ≈ 6,800 tokens**, plus 10 tool invocations
(each echoing name + arguments) and 10 responses in the transcript. This is
roughly 10x the cost of the actual mutation it performs.

Root causes: no combined discovery/read call, no read-side batching (only
`animate_batch` exists for writes), verification split into 2-3 separate
calls, and a new TCP connection per call.

### 2.4 Surface ambiguity

Near-duplicate tools force the model to choose and sometimes retry:
`rotate` vs `key_rot` vs `animate_rot`; `set_flex` vs `key_value` vs
`animate_value`; `spawn_model` vs `create_model`; `move` local-write vs the
ignored `space` argument. Wrong choices produce error+retry pairs (each with
traceback) — token waste beyond the nominal schema cost.

---

## 3. Ranked optimization backlog

| ID | Change | Files | Est. saving | Risk | Effort |
|---|---|---|---|---|---|
| P0-1 | Slim server `INSTRUCTIONS` to a routing pointer | `sfm_mcp_server.py:84` | ~800-900 tok/session | Low | 10 min |
| P0-2 | One-line tool descriptions + `help(topic)` tool | `sfm_mcp_server.py` | ~1,500-2,500 tok/session (schema) | Low-medium | 1-2 h |
| P0-3 | Drop ignored `space` / `ref_object` params | `sfm_mcp_server.py:360-380` | ~100 tok + fewer wrong calls | Low | 10 min |
| P1-1 | Compact JSON by default (`indent=2` → separators) | `sfm_mcp_server.py:187` | 20-40% of every response | Low | 5 min |
| P1-2 | `list_dags`: `limit=50`, `filter`, `kinds`, `count_only` | both server + bridge, `sfm_bridge.py:409` | up to ~6,800 tok per discovery call | Low | 30 min |
| P1-3 | `audit_anim`: summary + capped frame samples | `tools/animate.py:509` | ~4,000 tok per audit on dense logs | Low | 30 min |
| P1-4 | Traceback only on `debug=True`; log full text to `logs/` | `sfm_mcp_server.py:153`, `sfm_bridge.py:1807` | ~200-1,000 tok per error/retry | Low | 15 min |
| P1-5 | Cap `execute_python` result; spill to file | `sfm_bridge.py:737` | unbounded → bounded | Low | 15 min |
| P2-1 | `batch_call(ops)` — N bridge ops in one MCP call | both files, `TOOL_TABLE` | removes N-1 round trips | Low-medium | 1-2 h |
| P2-2 | `scene_snapshot()` — ping + session + sets + counts in one call | both files | removes 3-4 opening calls | Low | 1 h |
| P2-3 | `verify` flag on `animate_*` / `animate_batch` | `tools/animate.py` | removes 2-3 verification calls per write | Medium | 1-2 h |
| P2-4 | Persistent TCP connection + conservative result cache | `sfm_mcp_server.py:153` | latency + fewer repeated reads | Medium | 2 h |
| P3-1 | Client-side tool allowlist (hide rarely used tools) | `opencode.jsonc` / `.mcp.json` | up to ~2,000 tok in normal mode | Low | 15 min |
| P3-2 | Consolidate `key_*` / `animate_*` behind one `keys(op=...)` family | both files | ~400 tok + less ambiguity | Medium-high | 2-3 h |
| P4-1 | Rewrite AGENTS.md workflow section around the new batch tools | `AGENTS.md` | ~1,000-2,000 tok | Low | 30 min |
| P4-2 | Char/token telemetry per tool call | `sfm_mcp_server.py`, `logs/` | enables measurement | Low | 20 min |

Priority order: P0-1, P1-1, P1-2, P1-3, P0-2, P2-1, P2-2, then the rest.

---

## 4. Detailed plan

### Phase 0 — shrink fixed context (do first; no behavior change)

**0.1 `INSTRUCTIONS`.** Replace lines 84-150 of `sfm_mcp_server.py` with
~6 lines:

```
Source Filmmaker control bridge (43 tools).
Prerequisites: SFM running with a session open and bridge active
(execfile(r"<MCP_HOME>\sfm_bridge.py")).
Call `ping` first. For the full workflow, safety rules, and tool details,
read AGENTS.md and load the relevant skill; call `help(topic)` for a single
tool's full documentation.
```

Keep the one safety-critical hints that are not obvious from tool names
(`get_transform` is local-space; `apply_native_rig` takes the mouse) inside
those tools' short descriptions or `help`. Everything else is already in
`AGENTS.md`.

**0.2 Short descriptions + `help`.** Put the current long docstrings into a
`TOOL_HELP` dict keyed by tool name (and `material_ops` op names), and give
each `@mcp.tool()` a one-line docstring that names the essential argument
format. Example:

```python
@mcp.tool()
def animate_rot(name: str, anchors: str, ease: str = "cosine",
                relative: bool = True, sparse: bool = True,
                anim_set: str = "") -> str:
    """Key rotation. anchors='frame:pitch,yaw,roll; ...' (degrees)."""
    return _call_str("animate_rot", ...)

@mcp.tool()
def help(topic: str = "") -> str:
    """Full docs for one tool/op, e.g. help('material_ops.set_param')."""
    return TOOL_HELP.get(topic, "unknown topic; try 'material_ops'")
```

This keeps the model's tool-selection information while making the verbose
op tables pay-as-you-go. Set `ToolAnnotations(readOnlyHint=...)` on read
tools so the client can present them correctly without prose.

**0.3** Remove `space` and `ref_object` from `move` / `rotate` signatures;
they are documented as ignored. If backward compatibility matters, accept
them in the bridge but not in the advertised schema.

### Phase 1 — shape every response (highest per-call ROI)

**1.1 Compact output.** In `_call_str`:

```python
return json.dumps(_call(tool, **args), separators=(",", ":"))
```

Measured: 28,582 → ~20,000 chars for a 250-dag list, 16,009 → 5,101 for a
dense `audit_anim`. Add `pretty: bool = False` only if a human-facing dump is
needed; agents do not need indentation. Keep ASCII/UTF-8 behavior unchanged.

**1.2 `list_dags` filtering + sane default.** Bridge side (`t_list_dags`):

```python
def t_list_dags(anim_set=None, limit=50, filter="", kinds="", count_only=False):
    ...
    if filter: entries = [e for e in entries if filter.lower() in (e["name"] or "").lower()]
    if kinds:  entries = [e for e in entries if e.get("type") in kinds.split(",")]
    if count_only: return {"animation_set": ..., "total": total, "matched": len(entries)}
    return {"animation_set": ..., "total": total, "returned": min(len(entries), limit),
            "dags": entries[:limit]}
```

Mirror defaults in the MCP tool signature. This collapses the current
`list_dags` → `find_dag` two-call pattern into one filtered call and cuts the
most common large response by ~90%.

**1.3 `audit_anim` summary.** Keep counts and alignment booleans; return at
most `max_frames=12` sample frames for `key_frames` / `bookmark_frames` and
only totals + first 12 for `stale_bookmarks` / `unbookmarked_keys`. Add a
`truncated` flag and `verify=true` sampling entry point later (P2-3). Target
~200 tokens instead of ~4,200 for dense logs.

**1.4 Errors.** Return `{"ok": false, "error": ..., "traceback": ...}` from
the bridge but have the server surface only `error` by default; write the
traceback to `logs/tool_errors.log` with a timestamp and a short id. Add
`debug=True` (or env `SFM_MCP_DEBUG=1`) to include it. This avoids re-sending
20-line tracebacks on each retry.

**1.5 `execute_python` result cap.** `max_chars=8000` default; spill full
result to `logs/execute_python_<ts>.txt` and return the path when truncated.

### Phase 2 — collapse round trips (biggest multiplier)

**2.1 `batch_call`.** One MCP call carries a list of bridge requests; the
server opens one socket, writes N newline-delimited requests, reads N
responses, and returns a compact keyed list. Bridge side is a 15-line entry
in `TOOL_TABLE`:

```python
def t_batch_call(ops, stop_on_error=False):
    out = []
    for op in ops:
        resp = _execute({"tool": op["tool"], "args": op.get("args") or {}})
        out.append({"tool": op["tool"], "ok": resp["ok"],
                    "data": resp.get("data"), "error": resp.get("error")})
        if stop_on_error and not resp["ok"]:
            break
    return out
```

Example first call for any task:

```
batch_call([{"tool":"ping"}, {"tool":"session_info"},
            {"tool":"list_animation_sets"},
            {"tool":"list_dags","args":{"filter":"head","limit":20}}])
```

Safety: batch must reuse `_execute()` unchanged (same main-thread pump, undo
guards, and error wrapping); allowlist read-only tools for batching initially.

**2.2 `scene_snapshot`.** A fixed composite (ping + session + animation sets
+ counts of models/lights/cameras + filtered dag names) that replaces the 3-4
call opening sequence. Return a single compact JSON object; no nested
duplication.

**2.3 Verify inside the write.** Add `verify: bool = False` to
`animate_rot/pos/value` and `animate_batch`; when true, sample `read_rot` /
`read_pos` at the anchor frames inside the same bridge call and return a
small array alongside the existing `_summarize()` output. Keep `audit_anim`
available for deep debugging, not mandatory on every write — update the
skill accordingly. This changes no keying behavior, only what is returned.

**2.4 Persistent connection and cache.** Keep one TCP socket in the MCP
server with reconnect-on-error; the bridge handler already loops on one
connection. Add a short TTL cache for `session_info`, `list_animation_sets`,
and `list_dags` keyed by anim set/filter, invalidated by any non-read tool.
This is a latency and repeat-read optimization; do not cache anything about
the live pose or key logs.

### Phase 3 — tool surface and client config

**3.1** Use the client's tool allowlist if available to hide rarely used
tools (`launch_sfm`, `run_console_command`,
`anim_set_select_status`, `execute_python`) from the default set, reachable
via `help` / explicit call. Verify the exact OpenCode config key before
documenting it; do not assume `.mcp.json`'s `"tools": ["*"]` semantics apply
to `opencode.jsonc`.

**3.2** Consider one `keys(op=...)` family replacing `key_rot`, `key_pos`,
`key_value`, `animate_rot`, `animate_pos`, `animate_value`. Keep thin aliases
for one release. Do this only after P0/P1 land and measurements show the
schema cost still matters.

### Phase 4 — guidance and measurement

**4.1** Update `AGENTS.md` and the skills to open with `scene_snapshot()` or
`batch_call(...)` instead of the four-call sequence, and to treat
"verify=1" as the default verification path. Keep every safety rule intact.

**4.2** Add a per-call char counter in `_call_str` writing
`tool, chars, ok, ms` to `logs/usage.log`. Baseline first, then re-measure
after each phase. Targets:

- fixed context: **-50% to -60%** (P0-1 + P0-2 + dedupe with AGENTS.md)
- per-call response size: **-30% to -50%** (P1-1 + P1-2 + P1-3)
- typical pose task: **~6,800 → ~600-1,200 tokens** of tool traffic
  (P1 + P2 combined; see Section 2.3)
- calls per task: **10 → 3-4**

---

## 5. Safety invariants (must not regress)

- Every `sfm` / `vs` call stays on SFM's main thread via the QTimer pump.
- Every mutation stays undo-guarded (`_with_undo`); no raw DME writes.
- No `log.RemoveKeys`, no `log.GetKeyCurveType`, no `SelectDag` + engine
  position queries, no `QItemSelectionModel` mutation, no bridge-side
  `sfm.FindDag()` argument probing.
- `apply_native_rig` keeps its destructive annotation and approval gate.
- Pre-change save stays; final results are still saved only when asked.
- Batching must not reorder writes or wrap them in a different undo scope;
  read-only batching is the safe first release.
- Response compaction must not truncate semantic information silently —
  truncation always reports totals plus a `truncated` flag.

## 6. Acceptance criteria

1. `help(topic)` returns the exact documentation currently in each docstring;
   no capability or argument is lost.
2. `list_dags` with no args returns at most 50 entries and includes `total`.
3. `audit_anim` on a 600-key log returns under ~300 tokens and reports
   correct misalignment totals.
4. `batch_call` produces results identical to the same calls made separately,
   and a failing op does not abort a successfully completed earlier op unless
   `stop_on_error=True`.
5. `logs/usage.log` shows the before/after deltas from Section 4.2.
6. `ping` still succeeds after all changes; no new crash reproducer.
