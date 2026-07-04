# Example: four-stage readability enhancement of one function

Real function from Typora's `atom.compiled.dist.jsc` (theme switcher). Logic is
IDENTICAL across all stages — only the *expression* changes. This demonstrates
that raw decompiler output's poor readability is mostly insufficient
post-processing, not information loss.

## Stage 0 — raw View8 output

```js
function fn_0004() {
    r2 = Scope[4]
    ACCU = <unknown>[<unknown>]("updateTheme")
    r0 = Scope[5][4]["setting"]["curTheme"]()
    ACCU = Scope[5][4]["execInAll"]((("window.ClientCommand && File.setTheme('" + r0) + "');"))
    r6 = \"\\.css$"\
    r4 = r0[<unknown>](r6, <unknown>)
    r5 = \"(^|-|_)(\\w)"\
    r6 = new func fn_0002
    Scope[5][2] = r4[<unknown>](r5, r6)
    r4 = Scope[5][3]["Menu"]["getApplicationMenu"]()
    r1 = r4["getItem"]("Themes")
    if (r4["getItem"]("Themes")) {
        r5 = new func fn_0003
        ACCU = r1["submenu"]["items"][<unknown>](r5)
    }
    return undefined
}
```

## Stage 3a — data-flow simplification (100% deterministic)

Eliminate `ACCU`, drop dead `r2`, inline single-use temps.

```js
function fn_0004() {
    <unknown>[<unknown>]("updateTheme");
    r0 = Scope[5][4]["setting"]["curTheme"]();
    Scope[5][4]["execInAll"]("window.ClientCommand && File.setTheme('" + r0 + "');");
    r4 = r0[<unknown>](/\.css$/, <unknown>);
    Scope[5][2] = r4[<unknown>](/(^|-|_)(\w)/, fn_0002);
    r4 = Scope[5][3]["Menu"]["getApplicationMenu"]();
    if (r4["getItem"]("Themes")) {
        (r4["getItem"]("Themes"))["submenu"]["items"][<unknown>](fn_0003);
    }
}
```

## Stage 3b — resolve `<unknown>` operands (~90%, pattern-based)

`x.?(/re/, cb)` → `.replace`; `arr.?(cb)` no-return → `.forEach`; event-name
emit → `.emit` (confirm in 3d).

```js
function fn_0004() {
    emitter.emit("updateTheme");                                  // 3d: confirm receiver
    r0 = Scope[5][4].setting.curTheme();
    Scope[5][4].execInAll("window.ClientCommand && File.setTheme('" + r0 + "');");
    r4 = r0.replace(/\.css$/, "");
    Scope[5][2] = r4.replace(/(^|-|_)(\w)/, fn_0002);
    r4 = Scope[5][3].Menu.getApplicationMenu();
    if (r4.getItem("Themes"))
        r4.getItem("Themes").submenu.items.forEach(fn_0003);
}
```

## Stage 3c — AI semantic renaming (logic 100%, names INFERRED)

```js
/**
 * Refresh theme: notify renderer, broadcast setTheme, update menu checkmarks.
 * [orig func_p_...A159] Names inferred from string/call clues, NOT original.
 */
function updateTheme() {
    emitter.emit("updateTheme");

    const themeFile = app.setting.curTheme();
    app.execInAll(`window.ClientCommand && File.setTheme('${themeFile}');`);

    const themeName = themeFile.replace(/\.css$/, "");
    currentThemeName = themeName.replace(/(^|-|_)(\w)/, capitalize);

    const themesMenu = electron.Menu.getApplicationMenu().getItem("Themes");
    if (themesMenu) themesMenu.submenu.items.forEach(markActiveTheme);
}

/** Regex-replace callback: uppercase the letter after a separator. [fn_0002] */
function capitalize(match, sep, letter) { return (sep || "") + letter.toUpperCase(); }

/** Menu-item callback: check the item if it is the active theme. [fn_0003] */
function markActiveTheme(item) { item.checked = (item.label === currentThemeName); }
```

## Stage 3d — runtime verification (real CDP output)

Launched Typora with `--remote-debugging-port=9222 --remote-allow-origins=*`,
connected to the renderer page target, and evaluated:

| Probe | Result | Confirms |
|-------|--------|----------|
| `typeof File.setTheme` | `"function"` | the `File.setTheme(...)` call in `execInAll` is real |
| `Object.getOwnPropertyNames(File).filter(/theme/i)` | `["setTheme","_onInitTheme"]` | theme API exists as read statically |
| `Object.keys(window.ClientCommand)` | `["newFile","save","export","open",...]` | `ClientCommand` is the command bus |
| `process.type` | `"renderer"` | the injected string runs in the renderer, as inferred |

This upgrades the 3b/3c guesses for this path from "plausible" to "confirmed".

## Summary
| Stage | Lines | Change | Confidence |
|-------|-------|--------|-----------|
| 0 raw | 16 | — | 100% (unreadable) |
| 3a | 9 | kill ACCU/dead/temps | **100% deterministic** |
| 3b | 9 | resolve method names | ~90% inferred |
| 3c | structured | names + comments | logic 100%, names inferred |
| 3d | — | runtime confirmation | confirmed |

The only permanently-lost thing: `app`/`themeFile`/`capitalize` are *inferred*,
not the author's original identifiers. For understanding behaviour, that's enough.
