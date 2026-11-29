"""
analyze_mdmp.py - Windows minidump triage for SFM (32-bit x86) crashes.

Usage:
    python tools/analyze_mdmp.py <dump.mdmp> [--modules]

Parses only; never executes the dumped process. Prints:
  * exception code/address (AV target interpreted) + faulting module+RVA
  * faulting thread registers (from the x86 CONTEXT)
  * EBP-chain stack walk mapped to module+RVA
  * raw stack scan of module-range values
  * [--modules] full module inventory
"""

import struct
import sys

from minidump.minidumpfile import MinidumpFile

EXCEPTION_NAMES = {
    0x80000003: "BREAKPOINT",
    0x80000004: "SINGLE_STEP",
    0xC0000005: "ACCESS_VIOLATION",
    0xC000001D: "ILLEGAL_INSTRUCTION",
    0xC0000025: "NONCONTINUABLE_EXCEPTION",
    0xC0000094: "INT_DIVIDE_BY_ZERO",
    0xC0000095: "INT_OVERFLOW",
    0xC00000FD: "STACK_OVERFLOW",
    0xC0000374: "HEAP_CORRUPTION",
    0xC0000409: "STACK_BUFFER_OVERRUN / FAIL_FAST",
    0xC000041D: "FATAL_CALLBACK_EXCEPTION",
    0xC0000420: "ASSERTION_FAILURE",
}

X86_CTX = {
    "edi": 0x9C, "esi": 0xA0, "ebx": 0xA4, "edx": 0xA8, "ecx": 0xAC,
    "eax": 0xB0, "ebp": 0xB4, "eip": 0xB8, "esp": 0xC4,
}


def read_at(path, rva, size):
    with open(path, "rb") as f:
        f.seek(rva)
        return f.read(size)


def module_for(modules, addr):
    for m in modules:
        size = getattr(m, "size", None) or getattr(m, "SizeOfImage", 0)
        if m.baseaddress <= addr < m.baseaddress + (size or 0):
            try:
                short = m.name.replace("/", "\\").split("\\")[-1]
            except Exception:
                short = str(m.name)
            return short, addr - m.baseaddress
    return None


def scan_assert_dump(path, md, modules):
    """Assert-style dumps have no exception record: triage by scanning
    every thread's stack for module references and the raw file for
    assertion text (ASCII + UTF-16LE)."""
    print("== assert-style dump: thread triage ==")
    scored = []
    for t in md.threads.threads:
        try:
            st = t.Stack
            start = st.StartOfMemoryRange
            rva = getattr(st, "Rva", None)
            size = getattr(st, "DataSize", None)
            if rva is None and hasattr(st, "Memory"):
                rva, size = st.Memory.Rva, st.Memory.DataSize
            if rva is None:
                continue
            raw = read_at(path, rva, size)
        except Exception:
            continue
        counts = {}
        hits = []
        for off in range(0, len(raw) - 3, 4):
            val = struct.unpack_from("<I", raw, off)[0]
            m = module_for(modules, val)
            if m:
                counts[m[0]] = counts.get(m[0], 0) + 1
                if m[0] in ("tier0.dll", "vstdlib.dll", "vstdlib_s.dll",
                            "ifm.dll", "crashhandler.dll"):
                    hits.append((off, val, m))
        if hits:
            scored.append((t.ThreadId, counts, hits))

    scored.sort(key=lambda x: -len(x[2]))
    for tid, counts, hits in scored[:4]:
        print("  thread %s: module refs %s" % (tid, dict(sorted(
            counts.items(), key=lambda kv: -kv[1])[:6])))
        for off, val, m in hits[:10]:
            print("    [esp+0x%03x] 0x%08x  %s+0x%x" % (off, val, m[0], m[1]))
    if not scored:
        print("  (no assert-path frames found in any thread stack)")

    print("== assertion text scan ==")
    pats = [b"Assertion Failed", b"ASSERT FAILED", b"Assert Failed"]
    pats += [p.decode("ascii").encode("utf-16-le") for p in pats]
    found = {}
    chunk = 4 * 1024 * 1024
    overlap = 512
    with open(path, "rb") as f:
        pos = 0
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            for p in pats:
                start_at = 0
                while True:
                    i = buf.find(p, start_at)
                    if i < 0:
                        break
                    lo = max(0, i - 40)
                    hi = min(len(buf), i + 260)
                    snippet = buf[lo:hi]
                    # decode best-effort
                    try:
                        text = snippet.decode("utf-16-le", "ignore")
                    except Exception:
                        text = ""
                    try:
                        text2 = snippet.decode("ascii", "ignore")
                    except Exception:
                        text2 = ""
                    key = (text or text2)[:80]
                    if key and key not in found:
                        found[key] = (pos + i, text2 if not text else text)
                    start_at = i + 1
            pos += len(buf)
            f.seek(pos - overlap)
    if found:
        for key, (off, text) in list(found.items())[:12]:
            print("  @0x%x: %r" % (off, text[:240]))
    else:
        print("  (no assertion-like strings found in dump file)")


def main():
    path = sys.argv[1]
    want_modules = "--modules" in sys.argv

    md = MinidumpFile.parse(path)
    modules = list(md.modules.modules)

    recs = getattr(md.exception, "exception_records", None) or []
    if not recs:
        print("== no exception records (assert-style dump) ==")
        scan_assert_dump(path, md, modules)
        if want_modules:
            print("== all modules ==")
            for m in modules:
                size = getattr(m, "size", None) or getattr(m, "SizeOfImage", 0)
                print("  0x%08x +0x%-8x %s" % (m.baseaddress, size or 0, m.name))
        return
    rec = recs[0]
    tid = rec.ThreadId
    er = rec.ExceptionRecord
    ec = er.ExceptionCode
    code = ec.value & 0xFFFFFFFF
    code_name = getattr(ec, "name", None) or EXCEPTION_NAMES.get(code, "?")
    addr = er.ExceptionAddress
    nparams = er.NumberParameters or 0
    params = list(er.ExceptionInformation or [])[:nparams]

    print("== exception ==")
    print("  thread: %s" % tid)
    print("  code:   0x%08x (%s)" % (code, code_name))
    fm = module_for(modules, addr) if addr else None
    if addr:
        print("  address: 0x%08x  ->  %s" %
              (addr, ("%s+0x%x" % fm) if fm else "unmapped"))
    for i, p in enumerate(params):
        note = ""
        if code == 0xC0000005 and i == 0:
            note = {0: "(read)", 1: "(write)", 8: "(DEP)"}.get(p, "")
        if code == 0xC0000005 and i == 1:
            note = "-> AV target 0x%08x %s" % (p, module_for(modules, p) or "")
        print("    info[%d] = 0x%08x %s" % (i, p, note))

    # faulting thread context
    regs = {}
    ctx_desc = rec.ThreadContext
    try:
        rva = getattr(ctx_desc, "Rva", None)
        size = getattr(ctx_desc, "DataSize", None)
        if rva is None and hasattr(ctx_desc, "Memory"):
            rva = ctx_desc.Memory.Rva
            size = ctx_desc.Memory.DataSize
        if rva is not None:
            ctx_raw = read_at(path, rva, min(size or 0x2D0, 0x2D0))
            for name, off in X86_CTX.items():
                if len(ctx_raw) >= off + 4:
                    regs[name] = struct.unpack_from("<I", ctx_raw, off)[0]
    except Exception as e:
        print("  (context parse failed: %s)" % e)

    print("== faulting thread registers ==")
    if regs:
        print("  " + "  ".join("%s=0x%08x" % (k, regs[k]) for k in regs))
        if "eip" in regs:
            m = module_for(modules, regs["eip"])
            print("  eip module: %s" % (("%s+0x%x" % m) if m else "unmapped"))

    # faulting thread stack
    th = None
    for t in md.threads.threads:
        if t.ThreadId == tid:
            th = t
            break
    if th is None or getattr(th, "Stack", None) is None:
        print("== no stack descriptor for faulting thread ==")
        return

    start = th.Stack.StartOfMemoryRange
    rva = getattr(th.Stack, "Rva", None)
    size = getattr(th.Stack, "DataSize", None)
    if rva is None:
        mem = th.Stack.Memory
        rva, size = mem.Rva, mem.DataSize
    raw = read_at(path, rva, size)
    print("== stack memory: 0x%08x .. 0x%08x (%d bytes) ==" %
          (start, start + len(raw), len(raw)))

    # 1) EBP-chain walk
    frames = []
    if "ebp" in regs:
        ebp = regs["ebp"]
        seen = set()
        while ebp and len(frames) < 40:
            if not (start <= ebp < start + len(raw) - 8) or ebp in seen:
                break
            off = ebp - start
            nxt, ret = struct.unpack_from("<II", raw, off)
            m = module_for(modules, ret)
            frames.append((ebp, ret, m))
            seen.add(ebp)
            if nxt <= ebp:
                break
            ebp = nxt
    if frames:
        print("== EBP-chain walk ==")
        for ebp, ret, m in frames:
            print("  ebp=0x%08x ret=0x%08x  %s" %
                  (ebp, ret, ("%s+0x%x" % m) if m else "unmapped"))
    else:
        print("== EBP-chain walk unusable (FPO build or corrupt ebp) ==")

    # 2) raw scan
    print("== raw stack scan (module-range values) ==")
    hits = 0
    for off in range(0, len(raw) - 3, 4):
        val = struct.unpack_from("<I", raw, off)[0]
        m = module_for(modules, val)
        if m:
            print("  [esp+0x%03x] 0x%08x  %s+0x%x" % (off, val, m[0], m[1]))
            hits += 1
            if hits >= 48:
                print("  ... truncated at 48 hits")
                break
    if not hits:
        print("  (none)")

    if want_modules:
        print("== all modules ==")
        for m in modules:
            size = getattr(m, "size", None) or getattr(m, "SizeOfImage", 0)
            print("  0x%08x +0x%-8x %s" % (m.baseaddress, size or 0, m.name))


if __name__ == "__main__":
    main()
