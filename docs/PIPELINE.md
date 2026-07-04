# PIPELINE.md — jsc-lifter step-by-step

End-to-end commands to turn a `.jsc` into readable JavaScript. Examples use the
Typora case (V8 `13.4.114.21`, Electron 35, Node 22) on Windows/PowerShell.

## Step 0 — Identify the exact V8 version & confirm raw bytenode

```powershell
# If the target is an Electron app, use its own binary as Node:
$env:ELECTRON_RUN_AS_NODE=1
& "C:\Path\To\App.exe" -e "console.log(process.versions.v8)"

# Confirm the .jsc is raw bytenode (magic 0xc0de0687 == bytes 87 06 de c0):
$b = [System.IO.File]::ReadAllBytes("target.jsc")[0..7]
($b | ForEach-Object { $_.ToString("x2") }) -join ' '
```

The uint32 at offset 8 is the original source length (bytenode stores it so V8's
length check passes). File size should equal 32 (header) + payload length at
offset 20.

## Step 1 — Get a version-matched patched d8 (jsc2js) and disassemble

```powershell
# List available versions:
(Invoke-WebRequest "https://cdn.jsdelivr.net/gh/xqy2006/jsc2js@master/public/version.json" -UseBasicParsing).Content

# Download the release matching YOUR version exactly:
$v = "13.4.114.21"
Invoke-WebRequest "https://github.com/xqy2006/jsc2js/releases/download/$v/d8-$v-windows.zip" -OutFile d8.zip
Expand-Archive d8.zip -DestinationPath d8 -Force   # -> d8.exe + snapshot_blob.bin

# Disassemble (forward slashes in the path!):
Push-Location d8
& ".\d8.exe" -e "loadjsc('C:/full/path/target.jsc')" > ..\disasm.txt
Pop-Location
```

> If your version isn't in the release list, you must build a patched V8 yourself
> using the repo's `patch.diff`. That is much more involved.

## Step 1.5 — Fix the encoding (Windows PowerShell 5.1 only)

`>` writes UTF-16 LE; View8 will parse **0 functions** silently. Transcode:

```powershell
$t = [System.IO.File]::ReadAllText("disasm.txt", [Text.Encoding]::Unicode)
[System.IO.File]::WriteAllText("disasm.utf8.txt", $t, (New-Object Text.UTF8Encoding($false)))
```
(pwsh 7+ writes UTF-8 by default — skip this step.)

## Step 2 — View8 decompilation

```powershell
# Get the jsc2js-customized View8 (Python). Then:
pip install parse
python view8.py --disassembled disasm.utf8.txt out.raw.js
# Expect: "Decompiling N functions." If it says 0, revisit Step 1.5.
```

## Step 3 — Readability enhancement

```powershell
# Stage 3a (deterministic) + 3c prompt generation + index:
python src/enhance.py --in out.raw.js --out out.enhanced.js `
    --emit-prompts prompts/ --index index.txt

# Stage 3c: send each prompts/*.prompt.txt to your LLM, apply the returned JSON
#   {function_name, renames, doc} back onto out.enhanced.js -> out.named.js.

# Stage 3b + 3c-closure: resolve <unknown> by pattern, name closure slots
#   (Scope[a][b] -> app/electron/fs/path/... inferred from global usage),
#   and drop dead assignments:
python src/refine.py --in out.named.js --out out.refined.js --report refine_report.json
```

The `refine.py` report tells you how much was resolved deterministically vs.
annotated with `/*?*/` for a runtime pass. The `/*?*/` markers are the work-list
for Stage 3d.

## Step 3d — Runtime verification over CDP (Electron apps)

Static analysis can say "this calls *some* method"; only the running app can say
*which*. Attach to the live process and confirm.

```powershell
# 1. Launch with BOTH flags. --remote-allow-origins is mandatory on modern
#    Chromium or the WebSocket handshake returns 403 (see PITFALLS).
Start-Process "C:\Path\To\App.exe" -ArgumentList `
    "--remote-debugging-port=9222","--remote-allow-origins=*"

# 2. Discover targets. Use 127.0.0.1, NOT localhost (IPv6 ::1 fails).
(Invoke-RestMethod "http://127.0.0.1:9222/json") |
    Where-Object type -eq 'page' |
    ForEach-Object { $_.title + " => " + $_.webSocketDebuggerUrl }

# 3. Probe: confirm object identities / method existence behind inferred names.
python src/cdp_probe.py --ws ws://127.0.0.1:9222/devtools/page/<ID> --probe probes.json
```

`probes.json` is `{label: js_expression}`. Useful expressions:
`typeof obj.method` (does the inferred method exist?),
`Object.keys(obj).slice(0,25)` (real member list to fill a `.prop_/*?*/`),
`process.type` (main vs renderer — tells you where a code path actually runs).
Feed confirmed names back into `out.refined.js`, replacing `.method_/*?*/`.


## Locating a feature

Search `index.txt` for a known string, get the `fn_####`, read it in the enhanced
output. The 5000+ plaintext string literals are your primary navigation aid.
