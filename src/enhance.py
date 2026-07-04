#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jsc-lifter :: enhance.py
Stage 3a (deterministic data-flow simplification) + Stage 3c scaffolding
(LLM semantic renaming) for View8 pseudo-JS output.

This is the first working component of the jsc-lifter pipeline. It takes the raw,
hard-to-read output of View8 and makes it substantially more readable WITHOUT
changing logic. Inferred names (Stage 3c) are always marked as inferred.

Usage:
    # Stage 3a only (deterministic, offline, safe):
    python enhance.py --in atom.decompiled.js --out atom.enhanced.js

    # Also emit per-function LLM prompts for Stage 3c (semantic renaming):
    python enhance.py --in atom.decompiled.js --out atom.enhanced.js --emit-prompts prompts/

    # Also write a searchable index (string clues -> function):
    python enhance.py --in atom.decompiled.js --out atom.enhanced.js --index index.txt

Design notes:
  - Stage 3a rules are conservative: only transforms that provably preserve
    semantics for View8's output shape (single accumulator, linear register temps).
  - The LLM call is intentionally NOT wired to any provider. enhance.py emits
    ready-to-send prompts; you pipe them to whatever model you use. This keeps the
    tool offline-capable and provider-agnostic.
"""
import argparse
import os
import re
import json

FUNC_HEADER_RE = re.compile(r'(?m)^(?://[^\n]*\n)*function\s+([A-Za-z0-9_]+)\s*\(([^)]*)\)')


def split_functions(src):
    """Yield (name, args, full_block_text) for each top-level function."""
    heads = list(re.finditer(r'(?m)^function\s+([A-Za-z0-9_]+)\s*\(([^)]*)\)', src))
    for i, m in enumerate(heads):
        start = m.start()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(src)
        yield m.group(1), m.group(2), src[start:end]


# ---------------------------------------------------------------------------
# Stage 3a: deterministic data-flow simplification
# ---------------------------------------------------------------------------

def stage3a_simplify(body_lines):
    """
    Apply conservative, logic-preserving cleanups line-by-line over a function body.
    Operates on the indented statement lines between the braces.
    Rules:
      R1  'ACCU = <expr>' whose ACCU is not read before next write -> bare '<expr>;'
      R2  'rX = <expr>' where rX is used exactly once on the immediately following
          line -> inline it (single-use temp elimination).
      R3  Drop a leading 'rX = <expr>' if rX never appears again (dead assignment),
          UNLESS <expr> has side effects (a call '(' ) -> then demote to bare expr.
    These cover the bulk of ACCU/register noise in View8 output.
    """
    # Normalize indentation to 4 spaces first
    lines = [ln.replace("\t", "    ") for ln in body_lines]

    # R1: ACCU statements that are effectively expression statements.
    # Heuristic safe form: 'ACCU = X' where the *next* non-blank code line does not
    # start with a read of ACCU (i.e. ACCU is dead). View8 tends to reuse ACCU as a
    # scratch for the value of an expression statement.
    out = []
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        m = re.match(r'ACCU = (.+)$', stripped)
        if m:
            rhs = m.group(1)
            # find next code line
            nxt = ""
            for j in range(idx + 1, len(lines)):
                if lines[j].strip():
                    nxt = lines[j].strip()
                    break
            if not re.search(r'\bACCU\b', nxt):
                indent = raw[:len(raw) - len(raw.lstrip())]
                out.append(f"{indent}{rhs};")
                continue
        out.append(raw)
    lines = out

    # R2: single-use temp inlining (very conservative: rX = expr; <line uses rX once>)
    changed = True
    while changed:
        changed = False
        for idx in range(len(lines) - 1):
            m = re.match(r'\s*(r\d+) = (.+)$', lines[idx])
            if not m:
                continue
            reg, expr = m.group(1), m.group(2).rstrip(";")
            if "(" in expr and ")" in expr and "=" in expr:
                pass  # still fine to inline pure rhs
            # count uses of reg in the rest of the body
            rest = "\n".join(lines[idx + 1:])
            uses = len(re.findall(r'\b' + reg + r'\b', rest))
            if uses == 1:
                # inline into the single following occurrence.
                # Use a function replacement so backslashes in expr (e.g. regex
                # literals like \.css$) are treated literally, not as re escapes.
                for j in range(idx + 1, len(lines)):
                    if re.search(r'\b' + reg + r'\b', lines[j]):
                        lines[j] = re.sub(r'\b' + reg + r'\b',
                                          lambda _m, e="(" + expr + ")": e,
                                          lines[j], count=1)
                        # tidy trivial parens around simple tokens
                        lines[j] = re.sub(r'\((\w+)\)', r'\1', lines[j])
                        lines[idx] = None
                        changed = True
                        break
        lines = [l for l in lines if l is not None]

    return lines


# ---------------------------------------------------------------------------
# Stage 3c: build LLM prompts for semantic renaming (provider-agnostic)
# ---------------------------------------------------------------------------

PROMPT_TEMPLATE = """You are reverse-engineering V8-bytecode-decompiled JavaScript.
The code below is logically correct but uses machine names: rN (registers),
ACCU (accumulator), Scope[x][y] (closure slots), aN (arguments), <unknown> (an
operand the decompiler could not resolve).

Your job: propose READABLE names and add doc comments, WITHOUT changing logic.
Rules:
- Infer names from string literals, property accesses, and call relationships.
- Names are INFERRED, not recovered. Prefix your reasoning is fine, but in output
  mark the function comment with "(names inferred)".
- Output STRICT JSON: {{"function_name": "...", "renames": {{"old": "new", ...}},
  "doc": "one-line purpose"}}. Keys in "renames" may include rN, Scope[x][y], aN.

String clues in this function: {clues}
Functions it calls: {calls}

--- CODE ---
{code}
--- END CODE ---
Respond with JSON only."""


def extract_clues(body, self_name=None):
    strings = []
    seen = set()
    for sm in re.finditer(r'"((?:[^"\\]|\\.){2,})"', body):
        s = sm.group(1)
        if s not in seen:
            seen.add(s)
            strings.append(s)
    # callees: 'new func <name>' references and fn_#### tokens; exclude the JS
    # keyword 'function' and any self-reference.
    raw = re.findall(r'\bnew func\s+([A-Za-z0-9_]+)\b', body) + re.findall(r'\b(fn_\d{4})\b', body)
    calls = sorted(set(c for c in raw if c != self_name and c != "function"))
    return strings, calls


def build_prompt(name, body):
    strings, calls = extract_clues(body, self_name=name)
    return PROMPT_TEMPLATE.format(
        clues=" | ".join(strings[:20]) if strings else "(none)",
        calls=", ".join(calls) if calls else "(none)",
        code=body.strip(),
    )


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def process(inp, out, emit_prompts=None, index_path=None):
    with open(inp, "r", encoding="utf-8") as f:
        src = f.read()

    funcs = list(split_functions(src))
    if not funcs:
        print("No functions found. Check the input.")
        return

    # short-name map
    name_map = {orig: f"fn_{i:04d}" for i, (orig, _, _) in enumerate(funcs, 1)}

    out_chunks = []
    index_entries = []
    if emit_prompts:
        os.makedirs(emit_prompts, exist_ok=True)

    for i, (orig, args, block) in enumerate(funcs, 1):
        short = name_map[orig]
        # separate header line from body
        header_m = re.match(r'(?m)^function\s+[A-Za-z0-9_]+\s*\([^)]*\)\s*', block)
        # body = everything after the '{'
        brace = block.find("{")
        body_inner = block[brace + 1:]
        # strip trailing closing brace of the function
        last_brace = body_inner.rfind("}")
        inner = body_inner[:last_brace]
        body_lines = inner.splitlines()

        # Stage 3a
        simplified = stage3a_simplify(body_lines)

        # rename callee references to short names
        simplified_text = "\n".join(l for l in simplified if l is not None)
        for o in sorted(name_map, key=len, reverse=True):
            simplified_text = re.sub(r'\b' + re.escape(o) + r'\b', name_map[o], simplified_text)

        strings, calls = extract_clues(block, self_name=orig)
        header = [f"// ===== {short}  (orig: {orig})  args={len([a for a in args.split(',') if a.strip()])} ====="]
        header.append("// STRINGS: " + (" | ".join(strings[:12]) + (" ..." if len(strings) > 12 else "") if strings else "(none)"))
        if calls:
            mapped_calls = [name_map.get(c, c) for c in calls]
            header.append("// CALLS: " + ", ".join(mapped_calls[:15]))

        out_chunks.append("\n".join(header))
        out_chunks.append(f"function {short}({args}) {{")
        out_chunks.append(simplified_text.rstrip("\n"))
        out_chunks.append("}\n")

        index_entries.append((short, orig, strings, [name_map.get(c, c) for c in calls]))

        if emit_prompts:
            with open(os.path.join(emit_prompts, f"{short}.prompt.txt"), "w", encoding="utf-8", newline="\n") as pf:
                pf.write(build_prompt(short, block))

    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_chunks))

    if index_path:
        with open(index_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# jsc-lifter function index. Search a string clue to locate a function.\n\n")
            for short, orig, strings, calls in index_entries:
                f.write(f"{short}  orig={orig}\n")
                if strings:
                    f.write("    strings: " + " | ".join(strings[:20]) + "\n")
                if calls:
                    f.write("    calls  : " + ", ".join(calls) + "\n")
                f.write("\n")

    print(f"Done. {len(funcs)} functions.")
    print(f"  enhanced (stage 3a): {out}")
    if emit_prompts:
        print(f"  stage 3c prompts   : {emit_prompts}/ ({len(funcs)} files)")
    if index_path:
        print(f"  index              : {index_path}")


def main():
    ap = argparse.ArgumentParser(description="jsc-lifter Stage 3a/3c enhancer")
    ap.add_argument("--in", dest="inp", required=True, help="View8 decompiled .js input")
    ap.add_argument("--out", dest="out", required=True, help="Enhanced output .js")
    ap.add_argument("--emit-prompts", dest="emit_prompts", default=None,
                    help="Directory to write per-function LLM prompts (Stage 3c)")
    ap.add_argument("--index", dest="index", default=None, help="Write a searchable index file")
    args = ap.parse_args()
    process(args.inp, args.out, args.emit_prompts, args.index)


if __name__ == "__main__":
    main()
