# PITFALLS.md — traps that cost hours

Three failure modes that produce silent or misleading results.

## 1. The `--print-bytecode` dead end (conceptual)

**Symptom:** You try `node --print-bytecode` on a loader that requires the `.jsc`
and see either nothing from your code, or only unrelated internal functions.

**Cause:** `--print-bytecode` fires inside V8's *BytecodeGenerator* — i.e. only
when source is **compiled**. A `.jsc` is **deserialized** cached bytecode; V8 loads
it straight into memory and never recompiles it, so it never passes through the
generator. You also can't force recompilation, because you don't have the source.

**Fix:** Use a patched d8 whose builtin walks the deserialized object graph and
prints every SharedFunctionInfo (jsc2js's `loadjsc()`). That is fundamentally
different from `--print-bytecode`.

## 2. UTF-16 redirection (Windows, silent 0-function parse)

**Symptom:** View8 prints `Decompiling 0 functions.` and exits 0. Output file is
tiny/empty. No error.

**Cause:** PowerShell 5.1's `>` and `Out-File` default to **UTF-16 LE with BOM**.
The disassembly text becomes `S\x00t\x00a\x00r\x00t...`. View8's parser tries
several encodings and falls back to `latin-1` (which never raises), so every line
is mangled and `"Start SharedFunctionInfo"` never matches — but nothing errors.

**Detect:**
```powershell
[System.IO.File]::ReadAllBytes("disasm.txt")[0..3]   # FF FE ... == UTF-16 LE BOM
```
**Fix:** Transcode to UTF-8 (see PIPELINE Step 1.5), or use pwsh 7+.

## 3. Version mismatch (garbage, but plausible-looking)

**Symptom:** Disassembly runs and View8 produces output, but it's nonsense —
wrong opcodes, misaligned operands, absurd control flow.

**Cause:** V8's bytecode opcode table and serialization layout change between
versions. A d8 that's even a minor version off will misinterpret the byte stream.

**Fix:** Match the V8 version **exactly** (all four components, e.g.
`13.4.114.21`, not just `13.4`). Verify against `process.versions.v8` of the app
that produced the `.jsc`. The version hash is also encoded in the file header —
jsc2js's `VersionDetector.exe` can read it.

## Bonus: GitHub blocked but PyPI/CDN open

On locked-down networks, `codeload.github.com` / `raw.githubusercontent.com` may
time out while `pypi.org` and `cdn.jsdelivr.net` work. Pull repo files via jsDelivr
(`https://cdn.jsdelivr.net/gh/<user>/<repo>@<ref>/<path>`) and release assets via
`github.com/.../releases/download/...` (served from objects.githubusercontent.com).

## 4. CDP handshake 403 (Stage 3d)

**Symptom:** WebSocket connect to `ws://127.0.0.1:9222/devtools/page/...` fails
with `Handshake status 403 Forbidden` and a message about the origin.

**Cause:** Modern Chromium/Electron rejects DevTools WS connections whose origin
isn't allowlisted, to stop malicious pages from driving the debugger.

**Fix:** Launch with **both** flags:
`--remote-debugging-port=9222 --remote-allow-origins=*`
(the port flag alone is not enough on current Electron).

## 5. `localhost` resolves to IPv6 and the CDP port "won't connect"

**Symptom:** The port is listening (`Get-NetTCPConnection -LocalPort 9222` shows
it) but `http://localhost:9222/json` times out.

**Cause:** Electron binds the debug port on `127.0.0.1` (IPv4 only). `localhost`
may resolve to `::1` (IPv6) first, which nothing is listening on.

**Fix:** Always use `127.0.0.1` explicitly, not `localhost`.

## 6. Electron flags go to the FIRST instance only

**Symptom:** You pass `--remote-debugging-port` but nothing listens.

**Cause:** If an instance of the app is already running, the OS may hand your
launch to the existing process (single-instance lock), ignoring your flags.

**Fix:** Fully quit all instances first (`Get-Process <App> | Stop-Process
-Force`), then launch with the flags. Give it a few seconds to bind the port.
