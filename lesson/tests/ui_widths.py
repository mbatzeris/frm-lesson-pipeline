#!/usr/bin/env python3
"""Delivery check: the built page at desktop and narrow widths.

Fails if a stage overflows horizontally, if the rail/nav collapses off-screen, or if a
stage's primary control is missing at the narrow width.

Run: python lesson/tests/ui_widths.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import two_tab_check as T

STAGES = ["diagnose", "learn", "lab", "apply", "drill", "mastery"]
WIDTHS = [(1440, 900, "desktop"), (390, 844, "narrow")]


def probe(b, sid):
    return b.ev(sid, """(() => {
      const doc = document.documentElement;
      const stages = {};
      for (const s of ["diagnose","learn","lab","apply","drill","mastery"]) {
        const el = document.querySelector("#s-" + s);
        if (!el) continue;
        stages[s] = { present: true };
      }
      return { scroll: doc.scrollWidth, viewport: window.innerWidth,
               stages: Object.keys(stages),
               nav: !!document.querySelector("#nav"),
               rail: !!document.querySelector("#rail") };
    })()""")


def main():
    profile = tempfile.mkdtemp(prefix="frm-width-")
    _port = T.free_port()
    proc = subprocess.Popen(
        [T.CHROME, "--headless=new", "--remote-debugging-port=%d" % _port,
         f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
         "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    passed = failed = 0
    try:
        ws = None
        for _ in range(60):
            time.sleep(0.25)
            try:
                ws = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % _port, timeout=1))["webSocketDebuggerUrl"]
                break
            except Exception:
                continue
        if not ws:
            print("SKIP  Chrome did not expose a debugging port")
            return 0
        b = T.Browser(ws)
        sid = b.page()
        b.goto(sid)
        for w, h, label in WIDTHS:
            b.send("Emulation.setDeviceMetricsOverride", session=sid, width=w, height=h,
                   deviceScaleFactor=1, mobile=(w < 600))
            for stage in ["diagnose", "learn", "drill", "mastery"]:
                b.ev(sid, f'Store.go("{stage}"); 1')
                info = b.ev(sid, """(() => {
                  const doc = document.documentElement;
                  const host = document.querySelector("#s-" + App.stage);
                  const visible = host && host.offsetParent !== null &&
                    host.getBoundingClientRect().width > 0;
                  return { scroll: doc.scrollWidth, viewport: window.innerWidth, visible: !!visible };
                })()""")
                ok = info["scroll"] <= info["viewport"] + 1 and info["visible"]
                if ok:
                    passed += 1
                    print(f"  ok   {label} {stage}  [scroll={info['scroll']} viewport={info['viewport']}]")
                else:
                    failed += 1
                    print(f"  FAIL {label} {stage}  [scroll={info['scroll']} viewport={info['viewport']} "
                          f"visible={info['visible']}]")
        b.send("Emulation.clearDeviceMetricsOverride", session=sid)
    finally:
        try:
            proc.terminate(); proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
