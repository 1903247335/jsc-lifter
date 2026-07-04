#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jsc-lifter :: cdp_probe.py  (Stage 3d — runtime verification)
Connect to a running Electron app over the Chrome DevTools Protocol and evaluate
expressions to CONFIRM or CORRECT static inferences from Stages 3b/3c.

Scope of this demo: verify the theme-switching code path (updateTheme). It probes
the real identity/type of objects we inferred statically (e.g. is Scope[5][4]
really an app object with .setting? does it expose execInAll?). It does NOT touch
license/authorization logic.

Usage:
    python cdp_probe.py --ws ws://127.0.0.1:9222/devtools/page/<ID> --probe probes.json
"""
import argparse
import json
import websocket


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, max_size=None)
        self.id = 0

    def send(self, method, params=None):
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.id:
                return msg

    def evaluate(self, expr):
        r = self.send("Runtime.evaluate", {
            "expression": expr,
            "returnByValue": True,
            "includeCommandLineAPI": True,
            "timeout": 5000,
        })
        res = r.get("result", {})
        if "exceptionDetails" in res:
            return {"error": res["exceptionDetails"].get("text", "exception")}
        return res.get("result", {}).get("value", res.get("result", {}))

    def close(self):
        self.ws.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", required=True)
    ap.add_argument("--probe", default=None, help="JSON file: {label: expression}")
    args = ap.parse_args()

    cdp = CDP(args.ws)
    cdp.send("Runtime.enable")

    # Default probes: characterize the runtime environment and theme path objects.
    probes = {
        "process.type": "typeof process !== 'undefined' ? process.type : 'n/a'",
        "has_require": "typeof require",
        "electron_keys": "(()=>{try{return Object.keys(require('electron')).slice(0,20)}catch(e){return String(e)}})()",
        "global_File_type": "typeof (globalThis.File)",
        "window_ClientCommand": "typeof (globalThis.window && window.ClientCommand)",
    }
    if args.probe:
        with open(args.probe, "r", encoding="utf-8") as f:
            probes.update(json.load(f))

    out = {}
    for label, expr in probes.items():
        out[label] = cdp.evaluate(expr)

    print(json.dumps(out, indent=2, ensure_ascii=False))
    cdp.close()


if __name__ == "__main__":
    main()
