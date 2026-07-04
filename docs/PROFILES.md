# PROFILES.md — making jsc-lifter target any app

jsc-lifter's engine is app-agnostic. All target-specific knowledge lives in a
**profile** JSON under `profiles/`. This is what separates "a generic V8 decompiler
enhancer" from "a script hardcoded for one app."

## How it works

- `profiles/base.json` — generic Node.js / Electron rules only (fs, path,
  child_process, electron, os). Ships with the tool. Safe for any target.
- `profiles/<app>.json` — your target's specifics. Sets `"extends": "base"` to
  inherit the generic rules, then adds app-specific ones.

Both `refine.py` and `finalize.py` take `--profile <path>`. With no flag they use
`base.json` (generic-only — never emits app-specific names).

## Profile schema

```jsonc
{
  "name": "myapp",
  "description": "...",
  "extends": "base",              // optional: inherit another profile

  // Closure-slot naming. Each rule: if the slot's observed member set intersects
  // any_of, name it. Child (app) rules are tried before inherited (generic) ones.
  "scope_naming": [
    {
      "name": "app",
      "any_of": ["setting", "execInAll", "curTheme"],  // characteristic members
      "min_members": 1,           // optional: require >= N distinct members
      "comment": "why these identify the app core object"
    }
  ],

  // Which generic <unknown>-resolution patterns to enable (language-level, not
  // app-level). Usually leave as inherited.
  "unknown_resolution": { "enable": ["replace", "forEach", "emit", "exports"] },

  // Literal token -> readable name, for things CONFIRMED via Stage 3d (CDP).
  // finalize.py applies these. Record your evidence.
  "runtime_backfill": [
    {
      "from": "Scope[5][2]",
      "to": "currentThemeName",
      "evidence": "3d: compared to menu labels; holds active theme name",
      "confidence": "runtime-inferred"
    }
  ]
}
```

## Authoring a profile for a new app — workflow

1. Run `refine.py` with `base.json`. Read the `scope_names_inferred` report and the
   output. Generic modules (fs/path/electron) are already named.
2. Find the recurring un-named `Scope[a][b]` slots. Look at what members they
   access (`.setting`, `.someMethod`). Those member names are your `any_of`.
3. Add a `scope_naming` rule per distinct app object. Re-run; iterate.
4. For holes only the running app can resolve, use Stage 3d (`cdp_probe.py`) to
   confirm, then record them as `runtime_backfill` entries.

## Why this matters

The `typora.json` profile is proof the engine is reusable: the ONLY Typora
knowledge in the whole toolchain is those few lines of JSON (`setting`/`execInAll`
= "app", and the one runtime-confirmed slot). Point the same engine at VS Code,
Obsidian, or any bytenode app by writing a new profile — no code changes.
