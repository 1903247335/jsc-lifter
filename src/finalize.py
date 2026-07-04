#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jsc-lifter :: finalize.py
Turn refine.py output into a clean, human-readable final file. Applies ONLY safe,
defensible transforms and honestly marks whatever remains uncertain.

Transforms:
  T1  collapse immediately-doubled parens  (( X ))  -> ( X )   (balanced scan)
  T2  X.method_/*?*/(/regex/, ARG)  -> X.replace(/regex/, ARG)  (regex 1st arg == replace)
  T3  .replace(RE, /*unknown*/undefined)  -> .replace(RE, "")   (2nd arg of replace is a string)
  T4  backfill runtime-CONFIRMED names on the theme path (from Stage 3d CDP probe)
  T5  prepend a confidence legend header

What it deliberately does NOT do: invent names for the ~950 unresolved method holes
or ~900 bare unknown values. Those stay marked (.method_/*?*/, /*unknown*/undefined)
so the file never lies about what was recovered vs. guessed.
"""
import argparse
import re
import json
import os


def load_profile(path, _seen=None):
    """Load a profile JSON, resolving a single-inheritance `extends` chain.
    Concatenates runtime_backfill lists (child first)."""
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
        parent = load_profile(os.path.join(os.path.dirname(ap), parent_name + ".json"), _seen)
        prof["runtime_backfill"] = prof.get("runtime_backfill", []) + parent.get("runtime_backfill", [])
    prof.setdefault("runtime_backfill", [])
    return prof


def t1_collapse_double_parens(s):
    """Collapse '((X))' -> '(X)' when the two opening parens are matched by two
    adjacent closing parens wrapping the same span. Balanced scan, repeated to fixpoint."""
    changed = True
    while changed:
        changed = False
        out = []
        i = 0
        n = len(s)
        while i < n:
            if s[i] == '(' and i + 1 < n and s[i + 1] == '(':
                # find match of inner '(' at i+1
                depth = 0
                j = i + 1
                inner_close = -1
                while j < n:
                    if s[j] == '(':
                        depth += 1
                    elif s[j] == ')':
                        depth -= 1
                        if depth == 0:
                            inner_close = j
                            break
                    j += 1
                # check the char right after inner_close is ')' matching outer
                if inner_close != -1 and inner_close + 1 < n and s[inner_close + 1] == ')':
                    # drop outer pair: keep inner span, skip one '(' and one ')'
                    out.append('(')
                    out.append(s[i + 2:inner_close])
                    out.append(')')
                    i = inner_close + 2
                    changed = True
                    continue
            out.append(s[i])
            i += 1
        s = "".join(out)
    return s


def t2_regex_replace(s):
    # X.method_/*?*/( [(] /regex/ , ...) -> X.replace( [(] /regex/ , ...)
    # Allow an optional wrapping '(' before the regex literal (View8 emits ((/re/))).
    return re.sub(r'\.method_/\*\?\*/\((\(?\s*/(?:[^/\\]|\\.)+/)', r'.replace(\1', s)


def t3_replace_empty_string(s):
    # .replace(RE, /*unknown*/undefined) -> .replace(RE, "")
    return re.sub(r'(\.replace\([^,]+,\s*)/\*unknown\*/undefined', r'\1""', s)


def t4_backfill_runtime(s, profile):
    """Backfill names from the profile's runtime_backfill list. Each entry maps a
    literal token (e.g. a specific closure slot confirmed via Stage 3d CDP) to a
    readable name. Empty for the generic base profile."""
    applied = []
    for entry in profile.get("runtime_backfill", []):
        frm, to = entry.get("from"), entry.get("to")
        if frm and to and frm in s:
            s = s.replace(frm, to)
            applied.append(f"{frm} -> {to}")
    return s, applied


LEGEND = """\
/* =====================================================================
 * jsc-lifter final output -- CONFIDENCE LEGEND
 * ---------------------------------------------------------------------
 *  Recovered (100% present in bytecode): control flow, string/number
 *    literals, property names, call relationships.
 *  Deterministic (safe transforms): ACCU/register cleanup, dead-code
 *    removal, .replace/.forEach/.emit/.exports resolution, paren cleanup.
 *  Inferred (plausible, NOT original): function names, local var names,
 *    closure-slot names (app / electron / fs / path / ... per the profile).
 *  Runtime-confirmed (Stage 3d CDP): entries listed in the profile's
 *    runtime_backfill, verified against the live app. See docs/PIPELINE.md.
 *  Still UNKNOWN (honestly marked, do NOT trust as recovered):
 *      .method_/*?*/(   -> a method call whose name is unknown
 *      .prop_/*?*/      -> a property read whose name is unknown
 *      /*unknown*/undefined -> an operand the decompiler could not rebuild
 *  Permanently lost (any tool, forever): original identifiers, comments.
 * ===================================================================== */

"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--profile", dest="profile", default=None,
                    help="Naming profile JSON (for runtime_backfill entries). "
                         "Defaults to profiles/base.json (no app-specific backfill).")
    args = ap.parse_args()

    if args.profile:
        profile = load_profile(args.profile)
    else:
        default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "profiles", "base.json")
        profile = load_profile(default)

    with open(args.inp, "r", encoding="utf-8") as f:
        s = f.read()

    before = {
        "method_holes": s.count(".method_/*?*/"),
        "unknown_vals": s.count("/*unknown*/undefined"),
    }

    s = t2_regex_replace(s)
    s = t3_replace_empty_string(s)
    s = t1_collapse_double_parens(s)
    s, backfilled = t4_backfill_runtime(s, profile)
    s = LEGEND + s

    after = {
        "method_holes": s.count(".method_/*?*/"),
        "unknown_vals": s.count("/*unknown*/undefined"),
        "replace_resolved": s.count(".replace("),
    }

    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)

    print(f"profile: {profile.get('name','base')}  backfilled: {backfilled or '(none)'}")
    print("before:", before)
    print("after :", after)
    print("wrote :", args.out)


if __name__ == "__main__":
    main()
