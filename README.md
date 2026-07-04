<h1 align="center">jsc-lifter</h1>

<p align="center">
  <b>Reconstruct readable JavaScript from V8 bytecode (<code>.jsc</code> / bytenode) files.</b><br>
  A four-stage readability pipeline + an AI-agent skill, on top of View8 / jsc2js.
</p>

<p align="center">
  <a href="#english">English</a> ·
  <a href="#中文">中文</a> ·
  <a href="docs/PIPELINE.md">Pipeline</a> ·
  <a href="docs/PROFILES.md">Profiles</a> ·
  <a href="docs/PITFALLS.md">Pitfalls</a>
</p>

---

<a name="english"></a>

## What it is

Many Electron / Node apps ship their JavaScript as **compiled V8 bytecode**
(`.jsc` files produced by [bytenode](https://github.com/bytenode/bytenode)) instead
of source. `jsc-lifter` turns those `.jsc` files back into **readable JavaScript**.

It does not reinvent the decompiler — it wraps the excellent
[View8](https://github.com/suleram/View8) /
[jsc2js](https://github.com/xqy2006/jsc2js) projects for the raw decompilation, then
adds what they lack: a **four-stage readability enhancement** that turns the raw
`ACCU` / `rN` / `Scope[x][y]` / `<unknown>` soup into something a human can actually
read — with data-flow cleanup, AI-assisted naming, and **runtime verification**.

It also ships as a **Claude Code skill** (`.claude/skills/jsc-lift/`), so an AI agent
can drive the entire workflow for you.

## What it is NOT — read this first

Decompiling `.jsc` is **lossy and irreversible**. Variable names, comments, and
formatting are **destroyed at compile time and cannot be recovered by any tool** —
the exact same ceiling as IDA/Ghidra's F5 on a stripped C binary.

What you *can* get is **semantically-equivalent, readable pseudo-JS**: logic you can
read, analyze, and navigate. Names produced by the AI stage are **inferred**
(plausible reconstructions), **not** the author's originals. jsc-lifter always marks
inferred names as inferred, and marks what it could not resolve honestly (never
fabricates).

> **"Recovery" vs "reconstruction":** logic is *recovered*; names are *reconstructed*.

### Ethics & scope

For **legitimate** reverse engineering only: understanding software architecture,
interoperability, malware analysis, analyzing your own code, CTF, and education.
**Not** for defeating license/DRM checks or bypassing paywalls of commercial
software. Please respect the license of whatever you analyze.

## Why it exists

Raw V8 decompiler output is technically correct but nearly unreadable. In our test
case (Typora, ~800 functions), the raw output had 2600+ `<unknown>` holes, 4600+
`Scope[x][y]` closure slots, and register/accumulator noise on every line. We found
that **~70% of that unreadability is fixable post-processing, and only ~30% is
permanent information loss.** jsc-lifter automates the fixable 70%.

## The pipeline

```
.jsc ──①disassemble──▶ bytecode text ──②View8──▶ raw pseudo-JS ──③enhance──▶ readable JS
       (version-matched d8)                                    (4 stages below)
```

| Stage | What it does | Confidence | Script |
|-------|-------------|-----------|--------|
| **3a** data-flow | kill `ACCU`, fold register copies, inline temps, drop dead code | **100% deterministic** | `enhance.py` |
| **3b** unknowns | resolve `<unknown>` method names by pattern; mark the tail with `/*?*/` | high-confidence subset exact | `refine.py` |
| **3c** naming | AI infers function/local names + comments; closure slots named from usage | logic 100%, names inferred | `enhance.py` + `refine.py` |
| **3d** runtime | CDP evaluation confirms/corrects inferences against the **live app** | confirmed | `cdp_probe.py` |

See **[examples/WALKTHROUGH.md](examples/WALKTHROUGH.md)** for one function taken
through all four stages: 16 unreadable lines → clean annotated code, logic unchanged.

## Requirements

- **Python 3.9+**
- A **version-matched patched `d8`** from [jsc2js releases](https://github.com/xqy2006/jsc2js/releases) (must match your target's exact V8 version, e.g. `13.4.114.21`)
- The **View8** Python decompiler (bundled in jsc2js)
- `pip install parse websocket-client`  (`parse` for View8; `websocket-client` for Stage 3d)

## How to use

### 0. Identify the exact V8 version (most important step)

```bash
# For an Electron app, run its own binary as Node:
ELECTRON_RUN_AS_NODE=1 /path/to/App.exe -e "console.log(process.versions.v8)"
# Confirm raw bytenode: first 4 bytes of the .jsc are 87 06 de c0 (magic 0xc0de0687)
```

### 1–2. Disassemble & decompile

```bash
# Download the d8 matching YOUR version, then:
./d8 -e "loadjsc('/abs/path/target.jsc')" > disasm.txt
# (Windows PowerShell 5.1 writes UTF-16 — transcode to UTF-8, see docs/PITFALLS.md)
python view8.py --disassembled disasm.txt out.raw.js
```

### 3. Enhance readability

```bash
# 3a + generate AI-renaming prompts + a searchable index
python src/enhance.py --in out.raw.js --out out.enhanced.js \
    --emit-prompts prompts/ --index index.txt

# 3c: send prompts/*.prompt.txt to your LLM, apply the returned JSON → out.named.js

# 3b + closure naming (profile carries all app-specific knowledge)
python src/refine.py --in out.named.js --out out.refined.js \
    --profile profiles/typora.json --report report.json

# finalize: safe cleanups + runtime-confirmed backfills + honesty legend
python src/finalize.py --in out.refined.js --out out.final.js \
    --profile profiles/typora.json
```

### 3d (optional, Electron only). Verify against the live app

```bash
# Launch with BOTH flags (see docs/PITFALLS.md for why):
App.exe --remote-debugging-port=9222 --remote-allow-origins=*
# Find the page target's ws URL at http://127.0.0.1:9222/json  (use 127.0.0.1, not localhost)
python src/cdp_probe.py --ws ws://127.0.0.1:9222/devtools/page/<ID> --probe probes.json
```

### Targeting a different app

The engine is **app-agnostic**. All target knowledge lives in a profile JSON.
Write `profiles/<yourapp>.json` with `"extends": "base"`, add your app's closure
signatures, and pass `--profile`. **No code changes.** See
[docs/PROFILES.md](docs/PROFILES.md).

## Use it as a Claude Code skill

Open this repo in [Claude Code](https://claude.ai/code) and just ask, e.g.
*"help me turn this .jsc into readable JS"* — the `jsc-lift` skill under
`.claude/skills/` is auto-discovered and drives the whole pipeline, handling the
pitfalls for you.

## Credits

Built on [View8](https://github.com/suleram/View8) (Suleman) and
[jsc2js](https://github.com/xqy2006/jsc2js). jsc-lifter adds the readability
pipeline, the profile system, the runtime-verification stage, and the agent skill.

## License

MIT.

---

<a name="中文"></a>

## 这是什么

许多 Electron / Node 应用不发布源码,而是把 JavaScript 编译成 **V8 字节码**
(用 [bytenode](https://github.com/bytenode/bytenode) 生成的 `.jsc` 文件)。
`jsc-lifter` 把这些 `.jsc` **还原成可读的 JavaScript**。

它不重复造反编译器——底层用的是优秀的
[View8](https://github.com/suleram/View8) /
[jsc2js](https://github.com/xqy2006/jsc2js) 做原始反编译,然后补上它们所缺的:
一套**四阶段可读性增强**,把满屏的 `ACCU` / `rN` / `Scope[x][y]` / `<unknown>`
变成人能读懂的代码——包含数据流清理、AI 辅助命名,以及**运行时验证**。

它同时是一个 **Claude Code skill**(`.claude/skills/jsc-lift/`),AI 智能体可以
直接按流程替你跑完整个工作流。

## 它不是什么 —— 请先读这段

反编译 `.jsc` 是**有损且不可逆的**。变量名、注释、代码格式在**编译时就被永久
销毁,任何工具都无法恢复**——这和 IDA/Ghidra 的 F5 反编译一个去符号的 C 程序
是完全相同的物理上限。

你**能**得到的是**语义等价、可读的伪 JS**:逻辑读得懂、能分析、能定位。AI 阶段
产生的名字是**推断的**(合理的重建),**不是**原作者的原始命名。jsc-lifter 始终
把推断的名字标注为"推断",并诚实标记无法确定的部分(绝不编造)。

> **"恢复" vs "重建":** 逻辑是被*恢复*的;名字是被*重建*的。

### 伦理与适用范围

仅用于**正当的**逆向工程:理解软件架构、互操作、恶意样本分析、分析自己的代码、
CTF、教学研究。**不得**用于绕过授权/DRM 校验或规避商业软件付费墙。请尊重你所
分析对象的许可协议。

## 为什么做这个

原始 V8 反编译产物在技术上是对的,但几乎不可读。在我们的测试用例(Typora,约
800 个函数)中,原始产物有 2600+ 处 `<unknown>` 黑洞、4600+ 个 `Scope[x][y]`
闭包槽,每行都是寄存器/累加器噪音。我们发现:**这种不可读大约 70% 是可通过后处理
修复的,只有约 30% 是永久性的信息丢失。** jsc-lifter 把可修的那 70% 自动化了。

## 处理流程

```
.jsc ──①反汇编──▶ 字节码文本 ──②View8──▶ 原始伪码 ──③增强──▶ 可读 JS
       (版本匹配的 d8)                            (下述四阶段)
```

| 阶段 | 做什么 | 可信度 | 脚本 |
|------|--------|--------|------|
| **3a** 数据流 | 消 `ACCU`、折叠寄存器、内联临时变量、删死码 | **100% 确定性** | `enhance.py` |
| **3b** unknown | 按模式消解 `<unknown>` 方法名;长尾用 `/*?*/` 标记 | 高置信子集精确 | `refine.py` |
| **3c** 命名 | AI 推断函数/局部变量名+注释;闭包槽按用法命名 | 逻辑 100%,名字为推断 | `enhance.py` + `refine.py` |
| **3d** 运行时 | 用 CDP 连**运行中的 App** 验证/修正推断 | 确认 | `cdp_probe.py` |

一个函数走完四阶段的完整对比见
**[examples/WALKTHROUGH.md](examples/WALKTHROUGH.md)**:16 行天书 → 干净带注释的
代码,逻辑不变。

## 环境要求

- **Python 3.9+**
- 一个**版本精确匹配的补丁版 `d8`**(从 [jsc2js releases](https://github.com/xqy2006/jsc2js/releases) 下载,必须匹配目标的确切 V8 版本,如 `13.4.114.21`)
- **View8** Python 反编译器(jsc2js 里自带)
- `pip install parse websocket-client`(`parse` 给 View8 用;`websocket-client` 给 3d 用)

## 怎么用

### 0. 确定确切的 V8 版本(最关键的一步)

```bash
# Electron 应用可以用它自带的二进制当 Node 跑:
ELECTRON_RUN_AS_NODE=1 /path/to/App.exe -e "console.log(process.versions.v8)"
# 确认是裸 bytenode:.jsc 文件头前 4 字节应为 87 06 de c0(魔数 0xc0de0687)
```

### 1–2. 反汇编 & 反编译

```bash
# 下载与你版本匹配的 d8,然后:
./d8 -e "loadjsc('/绝对路径/target.jsc')" > disasm.txt
# (Windows PowerShell 5.1 会写成 UTF-16 —— 需转 UTF-8,见 docs/PITFALLS.md)
python view8.py --disassembled disasm.txt out.raw.js
```

### 3. 增强可读性

```bash
# 3a + 生成 AI 命名 prompt + 可搜索索引
python src/enhance.py --in out.raw.js --out out.enhanced.js \
    --emit-prompts prompts/ --index index.txt

# 3c:把 prompts/*.prompt.txt 喂给你的 LLM,把返回的 JSON 回填 → out.named.js

# 3b + 闭包命名(profile 承载所有 App 专有知识)
python src/refine.py --in out.named.js --out out.refined.js \
    --profile profiles/typora.json --report report.json

# 收尾:安全清理 + 运行时确认名回填 + 诚实标签
python src/finalize.py --in out.refined.js --out out.final.js \
    --profile profiles/typora.json
```

### 3d(可选,仅 Electron)。对运行中的 App 做验证

```bash
# 启动时两个 flag 都要(原因见 docs/PITFALLS.md):
App.exe --remote-debugging-port=9222 --remote-allow-origins=*
# 在 http://127.0.0.1:9222/json 找到 page 目标的 ws 地址(用 127.0.0.1,别用 localhost)
python src/cdp_probe.py --ws ws://127.0.0.1:9222/devtools/page/<ID> --probe probes.json
```

### 分析其它 App

引擎是**与 App 无关的**。所有目标专有知识都放在 profile JSON 里。写一个
`profiles/<你的app>.json`,设 `"extends": "base"`,补上该 App 的闭包对象特征,
用 `--profile` 传入即可。**无需改代码。** 见 [docs/PROFILES.md](docs/PROFILES.md)。

## 作为 Claude Code skill 使用

在 [Claude Code](https://claude.ai/code) 里打开本仓库,直接说,比如
*"帮我把这个 .jsc 变成可读的 js"*——`.claude/skills/` 下的 `jsc-lift` skill 会被
自动识别并驱动整条流程,替你处理那些坑。

## 致谢

基于 [View8](https://github.com/suleram/View8)(Suleman)与
[jsc2js](https://github.com/xqy2006/jsc2js) 构建。jsc-lifter 增加了可读性流程、
profile 系统、运行时验证阶段,以及 AI 智能体 skill。

## 许可证

MIT。
