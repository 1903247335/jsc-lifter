---
name: jsc-lift
description: Reconstruct readable JavaScript from V8 bytecode (.jsc / bytenode) files. Use when a user wants to decompile, analyze, or improve the readability of compiled V8 bytecode from Electron/Node apps, or asks how to reverse a .jsc file. Covers the full pipeline: version-matched disassembly, View8 decompilation, and a four-stage readability enhancement (data-flow simplification, unknown-operand resolution, AI semantic renaming, runtime verification).
---

# jsc-lift: V8 Bytecode → Readable JavaScript

Reconstruct human-readable JavaScript from V8 bytecode (`.jsc`) files produced by
bytenode (common in Electron/Node apps). This skill encodes a repeatable pipeline
and — critically — an honest model of **what can and cannot be recovered**.

## Scope & ethics (read first)

This skill is for **legitimate reverse engineering**: understanding software
architecture, interoperability, malware analysis, analyzing your own code, CTF,
and education. It is NOT for defeating license/DRM checks or bypassing paywalls of
commercial software. If a request's goal is circumventing authorization, decline
that specific goal — the general decompilation technique itself is fine.

## The core truth (set expectations before starting)

Decompiling `.jsc` is **lossy and irreversible**. Compilation to V8 bytecode
permanently discards:
- **Variable names** → become `r0`, `r1`, `ACCU` (registers/accumulator)
- **Closure variable names** → become `Scope[x][y]` slot indices
- **Comments and formatting** → gone entirely
- **High-level syntax** (`for`, destructuring, `?:`) → lowered to bytecode

What SURVIVES (stored in the constant pool, plaintext):
- **String literals**, **property names**, numeric constants, regexes
- **Control flow** (reconstructable into if/while)
- **Call relationships**

So the realistic goal is **semantically-equivalent, readable pseudo-JS** — logic
you can read and analyze — NOT the original source. This is the same class of
result as IDA/Ghidra's F5 on a stripped binary (`sub_140001A20(int a1)`). Say this
to the user up front so they aren't disappointed.

## Pipeline overview

```
.jsc ──①disassemble──▶ bytecode text ──②View8──▶ raw pseudo-JS ──③enhance──▶ readable JS
```

### Step 0: Identify the exact V8 version

The single most important input. Version mismatch = garbage output.
- If it's an Electron app, run its own binary as node:
  `ELECTRON_RUN_AS_NODE=1 <app> -e "console.log(process.versions.v8)"`
- Confirm the file is raw bytenode: first 4 bytes should be magic `0xc0de0687`
  (little-endian `87 06 de c0`). If not, there may be an extra encryption layer.

### Step 1: Get a version-matched patched d8 and disassemble

Use **jsc2js** (github.com/xqy2006/jsc2js) — a View8 fork shipping patched `d8`
binaries with a `loadjsc()` builtin for 200+ V8 versions.
- Download the release matching your exact version (e.g. `13.4.114.21`).
- `d8.exe -e "loadjsc('path/with/forward/slashes.jsc')" > disasm.txt`
- **DO NOT** try `node --print-bytecode` — that flag only fires at *compile* time;
  `.jsc` is *deserialized*, never recompiled, so it prints nothing for your code.

**Windows encoding trap:** PowerShell 5.1 `>` writes UTF-16 LE. View8 reads it as
single-byte and silently parses **0 functions**. Transcode to UTF-8 first, or use
pwsh 7+. See `docs/PITFALLS.md`.

### Step 2: Run View8 to rebuild pseudo-JS

`python view8.py --disassembled disasm.utf8.txt out.js`
Expect output full of `ACCU`, `rN`, `Scope[x][y]`, `<unknown>`. This is the raw,
hard-to-read baseline. That's normal — readability comes from Step 3.

### Step 3: Four-stage readability enhancement (the value-add)

The raw View8 output's poor readability is ~70% *insufficient post-processing*
(fixable) and ~30% *physical loss* (permanent). Apply these stages in order:

| Stage | What it does | Confidence |
|-------|-------------|------------|
| **3a — Data-flow simplification** | Eliminate `ACCU`, fold register copies (`r1=ACCU; x=r1`→`x=...`), inline single-use temps, drop dead assignments, hoist repeated subexpressions | **100% deterministic** |
| **3b — Unknown-operand resolution** | Resolve `<unknown>` method names via bytecode semantics + call patterns (`x.?(/regex/,fn)`→`.replace`; `arr.?(fn)` no-return→`.forEach`) and by completing View8's translate_table for the target V8 version | ~90%, pattern-based |
| **3c — AI semantic renaming** | Feed each function's pseudo-code + string clues + call graph to an LLM; produce inferred names for functions/vars/closures + doc comments. Backfill new names consistently across all references. **Mark inferred names as inferred** — they are plausible reconstructions, not recovered originals | Logic 100%, names inferred |
| **3d — Runtime verification (CDP)** | Launch the app with `--remote-debugging-port=N --remote-allow-origins=*`; connect over CDP (use `127.0.0.1`, not `localhost`) and evaluate expressions (`typeof obj.method`, `Object.keys(obj)`, `process.type`) to confirm or correct the `/*?*/`-marked holes from 3b/3c | Confirmed |

Do stages independently — each is shippable and independently useful. 3a+3b are
deterministic and safe; 3c is inference (label it); 3d upgrades inference to fact.

## Key principles to communicate

1. **Version match is everything** (Step 0).
2. **`--print-bytecode` is a dead end** for `.jsc` (deserialized, not compiled).
3. **Watch the UTF-16 redirection trap** on Windows.
4. **"Recovery" vs "reconstruction":** logic is recovered; names are reconstructed
   (inferred). Never present inferred names as if they were the originals.
5. **Same physical ceiling as IDA/Ghidra F5** — this is not a jsc-specific weakness.

## Resources in this skill

- `docs/PIPELINE.md` — detailed commands for each step, including Stage 3d CDP
- `docs/PROFILES.md` — the profile system; how to target any app without code changes
- `docs/PITFALLS.md` — encoding trap, version mismatch, print-bytecode myth,
  CDP 403/allow-origins, localhost-IPv6, single-instance flag gotchas
- `profiles/base.json` — generic Node/Electron naming rules (app-agnostic)
- `profiles/<app>.json` — app-specific rules (`"extends": "base"`); the ONLY place
  target knowledge lives. `typora.json` is the reference example.
- `src/enhance.py` — Stage 3a (data-flow) + Stage 3c prompt generation + index
- `src/refine.py --profile P` — Stage 3b (`<unknown>` resolution, `/*?*/` tail) +
  Stage 3c closure-slot naming (profile-driven) + dead-assignment elimination
- `src/finalize.py --profile P` — safe cleanups + runtime-confirmed backfills
- `src/cdp_probe.py` — Stage 3d: connect over CDP and evaluate expressions to
  confirm/correct inferred method names and object shapes against the live app
- `examples/WALKTHROUGH.md` — before/after showing all four stages on one function

## Targeting a new app

The engine is app-agnostic. To analyze a different bytenode app, do NOT edit code —
write a `profiles/<app>.json` (`"extends": "base"`) capturing that app's closure
objects and any Stage-3d-confirmed slots, and pass `--profile`. See `docs/PROFILES.md`.
