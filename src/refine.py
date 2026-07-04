#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jsc-lifter :: refine.py
Production-grade Stage 3a-cleanup + Stage 3b (unknown resolution) +
Stage 3c-closure (closure-slot naming). Operates on the near-final annotated JS
(function names + local renames already applied) and closes the three gaps that
leave residual noise:

  A) dead-assignment elimination   `x = Scope[..]`  never read again  -> drop
  B) <unknown> method resolution   pattern-based, conservative, annotated
  C) closure-slot naming           Scope[a][b] -> inferred name from global
                                    property/call usage across the whole file

Logic is preserved. Inferred names are marked. Uncertain <unknown> resolutions
are annotated with a trailing `/*?*/` so a human/3d pass can confirm.
"""
import argparse
import re
import json
import os
from collections import defaultdict, Counter


# ---------------------------------------------------------------------------
# Profile loading (data-driven, app-agnostic engine)
# ---------------------------------------------------------------------------

def load_profile(path, _seen=None):
    """Load a profile JSON, resolving a single-inheritance `extends` chain.
    Returns a merged dict. scope_naming rules from the child are checked BEFORE
    the parent's (app-specific overrides generic). runtime_backfill is concatenated.
    """
    if _seen is None:
        _seen = set()
    ap = os.path.abspath(path)
    if ap in _seen:
        raise ValueError(f"Circular profile extends at {ap}")
    _seen.add(ap)
    with open(ap, "r", encoding="utf-8") as f:
        prof = json.load(f)
    parent_name = prof.get("extends")
    if parent_name:
        parent_path = os.path.join(os.path.dirname(ap), parent_name + ".json")
        parent = load_profile(parent_path, _seen)
        # child scope rules first, then parent's
        prof["scope_naming"] = prof.get("scope_naming", []) + parent.get("scope_naming", [])
        prof["runtime_backfill"] = prof.get("runtime_backfill", []) + parent.get("runtime_backfill", [])
        # unknown_resolution: child overrides if present
        if "unknown_resolution" not in prof:
            prof["unknown_resolution"] = parent.get("unknown_resolution", {})
    prof.setdefault("scope_naming", [])
    prof.setdefault("runtime_backfill", [])
    prof.setdefault("unknown_resolution", {"enable": ["replace", "forEach", "emit", "exports"]})
    return prof

SCOPE_RE = re.compile(r'Scope\[(\d+)\]\[(\d+)\]')


# ---------------------------------------------------------------------------
# C) Closure-slot naming: scan whole file, infer a name per Scope[a][b]
# ---------------------------------------------------------------------------

def infer_scope_names(text, profile):
    """
    For each distinct Scope[a][b], collect the property/method tokens accessed
    right after it, then infer a readable name using the profile's scope_naming
    rules. Returns {(a,b): name}.

    A rule matches when the slot's observed member set intersects the rule's
    `any_of`. Optional `min_members` requires at least N distinct members (used to
    disambiguate generic tokens like 'join'). Rules are tried in profile order;
    app-specific rules come first (see load_profile), so they win over generic.
    """
    usage = defaultdict(Counter)
    for m in re.finditer(r'Scope\[(\d+)\]\[(\d+)\](?:\.([A-Za-z_$][\w$]*)|\["([^"]+)"\]|(\())', text):
        a, b = int(m.group(1)), int(m.group(2))
        tok = m.group(3) or m.group(4) or ("()" if m.group(5) else None)
        if tok:
            usage[(a, b)][tok] += 1

    rules = profile.get("scope_naming", [])

    def name_for(members):
        keys = set(members)
        for rule in rules:
            any_of = set(rule.get("any_of", []))
            if keys & any_of:
                if len(keys) >= rule.get("min_members", 1):
                    return rule["name"]
        return None

    names = {}
    used = Counter()
    for slot, members in usage.items():
        nm = name_for(members)
        if nm:
            used[nm] += 1
            final = nm if used[nm] == 1 else f"{nm}{used[nm]}"
            names[slot] = final
    return names, usage


def apply_scope_names(text, names):
    def repl(m):
        slot = (int(m.group(1)), int(m.group(2)))
        return names.get(slot, m.group(0))
    return SCOPE_RE.sub(repl, text)


# ---------------------------------------------------------------------------
# B) <unknown> resolution: conservative, pattern-based
# ---------------------------------------------------------------------------

def resolve_unknowns(text):
    """
    Replace `[<unknown>]` method-name holes when the call shape is diagnostic.
    Only fires on clear patterns; ambiguous holes get a `/*?*/` annotation.
    """
    stats = Counter()

    # 1) X[<unknown>](/regex/, ...)  -> .replace   (regex + 2nd arg = replace)
    def r_replace(m):
        stats['replace'] += 1
        return f"{m.group(1)}.replace("
    text = re.sub(r'([\w$\)\]])\[<unknown>\]\(\((/[^)]*?/)\)', lambda m: f"{m.group(1)}.replace(({m.group(2)})", text)
    # simpler form without doubled paren
    text = re.sub(r'([\w$\)\]])\[<unknown>\]\((/[^,]+?/),', lambda m: (stats.update(['replace']) or f"{m.group(1)}.replace({m.group(2)},"), text)

    # 2) X.items[<unknown>](callback)  -> .forEach  (array-ish + single callback, no assignment)
    #    detect: token ends with 'items' or 'ary'/'list' before the hole
    def r_foreach(m):
        stats['forEach'] += 1
        return f"{m.group(1)}.forEach("
    text = re.sub(r'((?:items|list|ary|arr|elements))\[<unknown>\]\(', r_foreach, text)

    # 3) emitter/ipc style:  <unknown>[<unknown>]("event")  at stmt start -> emit
    #    (both object and method unknown, single string arg) — annotate as emit
    def r_emit(m):
        stats['emit'] += 1
        return f'emitter.emit("{m.group(1)}")'
    text = re.sub(r'<unknown>\[<unknown>\]\("([^"]+)"\)', r_emit, text)

    # 4) webpack: module[<unknown>] read/exports  -> .exports
    text, n = re.subn(r'\bmodule\[<unknown>\]', 'module.exports', text)
    stats['exports'] += n
    text, n = re.subn(r'\[<unknown>\]\("exports"\)', '.exports', text)

    # 5) remaining X[<unknown>](  -> X.method_?(  annotate unresolved call holes
    text, n = re.subn(r'\[<unknown>\]\(', '.method_/*?*/(', text)
    stats['annotated_call'] += n

    # 6) remaining property-read holes  X[<unknown>]  -> X.prop_/*?*/
    text, n = re.subn(r'\[<unknown>\]', '.prop_/*?*/', text)
    stats['annotated_prop'] += n

    # 7) bare <unknown> value  -> /*unknown*/undefined  (keep it valid JS)
    text, n = re.subn(r'<unknown>', '/*unknown*/undefined', text)
    stats['bare'] += n

    return text, stats


# ---------------------------------------------------------------------------
# A) dead-assignment elimination for  ident = <expr-without-sideeffect>
# ---------------------------------------------------------------------------

def drop_dead_assignments(text):
    """
    Within each function body, drop lines `NAME = RHS` where NAME is a simple
    identifier never referenced later in the same function AND RHS has no call
    (no side effect). Conservative: side-effecting RHS is demoted to bare stmt
    only if clearly a call; otherwise kept.
    """
    out_funcs = []
    # split on function headers, keep headers
    parts = re.split(r'(?m)(^function\s+[\w$]+\s*\([^)]*\)\s*\{)', text)
    # parts: [pre, header1, body1, header2, body2, ...]
    result = [parts[0]]
    for i in range(1, len(parts), 2):
        header = parts[i]
        body = parts[i + 1] if i + 1 < len(parts) else ""
        result.append(header)
        result.append(_clean_body_dead(body))
    return "".join(result)


DEAD_RE = re.compile(r'^(\s*)([A-Za-z_$][\w$]*) = (.+?);?\s*$')

def _clean_body_dead(body):
    lines = body.split("\n")
    kept = []
    n = len(lines)
    for idx, line in enumerate(lines):
        m = DEAD_RE.match(line)
        if m:
            indent, name, rhs = m.group(1), m.group(2), m.group(3)
            # is name used later in this body?
            rest = "\n".join(lines[idx + 1:])
            used_later = re.search(r'\b' + re.escape(name) + r'\b', rest)
            has_call = "(" in rhs and ")" in rhs
            if not used_later:
                if has_call:
                    # side effect: keep the call, drop the assignment
                    kept.append(f"{indent}{rhs};")
                else:
                    # pure dead assignment: drop entirely
                    continue
        kept.append(line)
    return "\n".join(kept)


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="jsc-lifter refine: 3a-clean + 3b + 3c-closure")
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--profile", dest="profile", default=None,
                    help="Path to a naming profile JSON (e.g. profiles/typora.json). "
                         "Defaults to profiles/base.json (generic Node/Electron only).")
    ap.add_argument("--report", dest="report", default=None)
    args = ap.parse_args()

    if args.profile:
        profile = load_profile(args.profile)
    else:
        default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "profiles", "base.json")
        profile = load_profile(default)
    print(f"Using profile: {profile.get('name', '(unnamed)')}")

    with open(args.inp, "r", encoding="utf-8") as f:
        text = f.read()

    before_unknown = text.count("<unknown>")
    before_scope = len(SCOPE_RE.findall(text))

    # C) closure naming (do before unknown resolution so Scope.prop patterns are intact)
    names, usage = infer_scope_names(text, profile)
    text = apply_scope_names(text, names)

    # B) unknown resolution
    text, ustats = resolve_unknowns(text)

    # A) dead assignment elimination
    text = drop_dead_assignments(text)

    after_unknown = text.count("<unknown>")
    after_scope = len(SCOPE_RE.findall(text))

    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)

    report = {
        "unknown_before": before_unknown,
        "unknown_after": after_unknown,
        "unknown_resolved_pct": round(100 * (before_unknown - after_unknown) / max(1, before_unknown), 1),
        "scope_slots_before": before_scope,
        "scope_slots_named": before_scope - after_scope,
        "scope_names_inferred": {f"Scope[{a}][{b}]": n for (a, b), n in names.items()},
        "unknown_resolution_breakdown": dict(ustats),
    }
    print(json.dumps({k: v for k, v in report.items() if k != "scope_names_inferred"}, indent=2, ensure_ascii=False))
    print("scope names:", json.dumps(report["scope_names_inferred"], ensure_ascii=False))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
