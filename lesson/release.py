#!/usr/bin/env python3
"""One command for the chapter release gate.

    python lesson/release.py                 # every pack, with browser checks if possible
    python lesson/release.py --no-browser    # offline: structure, build, determinism, tests, sources
    python lesson/release.py --packs r35-collateral

Runs the whole standard on the packs it is given and prints one row per gate with
PASS / FAIL / NOT VERIFIED plus the observation behind it. Exit code is 1 if any
gate fails. Browser gates are reported NOT VERIFIED when Chrome or the local
server is unavailable — never silently skipped.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGIN = os.environ.get("LESSON_ORIGIN", "http://127.0.0.1:8765")
CHROME = os.environ.get("CHROME", r"C:/Program Files/Google/Chrome/Application/chrome.exe")

rows = []          # (gate, status, scope, expected, observed)


def row(gate, status, scope, expected, observed):
    rows.append({"gate": gate, "status": status, "scope": scope,
                 "expected": expected, "observed": observed})
    print(f"  {status:12} {gate:30} {scope[:22]:22} {observed}")


def run(cmd, timeout=900):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def packs(names):
    out = []
    for name in names:
        path = os.path.join(ROOT, "chapters", name, "pack.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            out.append((name, path, json.load(f)))
    return out


def server_up():
    try:
        urllib.request.urlopen(ORIGIN + "/", timeout=2)
        return True
    except Exception:
        try:
            urllib.request.urlopen(ORIGIN, timeout=2)
            return True
        except Exception:
            return False


def gate_structure(selected):
    rc, out = run([sys.executable, "lesson/validate.py"] + [p for _, p, _ in selected])
    tail = [l for l in out.splitlines() if "RESULT" in l or "sources:" in l]
    row("structure and coverage", "PASS" if rc == 0 else "FAIL",
        "all packs", "validator accepts every pack",
        "; ".join(t.strip() for t in tail[-2:]) or out.strip()[-120:])
    return rc == 0


def gate_build(selected):
    rc, out = run([sys.executable, "lesson/build.py", "--all"])
    built = re.findall(r"built (\S+)", out)
    if rc != 0 or len(built) < len(selected):
        row("build", "FAIL", "all packs", "one artifact per pack", out.strip()[-160:])
        return {}
    first = {}
    for path in built:
        full = os.path.join(ROOT, path) if not os.path.isabs(path) else path
        first[path] = (sha(full), os.path.getsize(full))
    rc2, out2 = run([sys.executable, "lesson/build.py", "--all"])
    built2 = re.findall(r"built (\S+)", out2)
    stable = True
    for path in built2:
        full = os.path.join(ROOT, path) if not os.path.isabs(path) else path
        if path not in first or first[path] != (sha(full), os.path.getsize(full)):
            stable = False
    detail = ", ".join(f"{os.path.basename(p)} {v[1]}B" for p, v in first.items())
    row("reproducibility", "PASS" if stable and rc2 == 0 else "FAIL",
        "all packs", "byte-identical rebuild", ("identical; " if stable else "DIFFERS; ") + detail)
    return first


def gate_tests():
    rc, out = run([sys.executable, "lesson/tests/run_tests.py"])
    m = re.search(r"(\d+)\s*/\s*(\d+)\s*checks passed", out)
    counts = [l.strip() for l in out.splitlines() if "passed" in l or "checks" in l]
    row("shared tests and recovery", "PASS" if rc == 0 else "FAIL",
        "both packs", "runtime, recovery, validator self-test, harness",
        f"{m.group(0)}" if m else (counts[-1] if counts else
                                   (out.strip().splitlines() or ["no output"])[-1][-120:]))
    return rc == 0


BROWSER_TESTS = [
    ("persistence", "lesson/tests/two_tab_check.py", "two tabs, drafts, imports, dates, versions"),
    ("persistence contention", "lesson/tests/contention_check.py", "held lock, failure injection, pruning"),
    ("learner path", "lesson/tests/browser_regression.py", "perfect drill, dispute, Q20, blanks"),
    ("ui and delivery", "lesson/tests/ui_widths.py", "desktop and narrow width, four stages"),
]


def artifact_url(artifact):
    rel = os.path.relpath(artifact, os.path.join(ROOT, "outputs")).replace(os.sep, "/")
    return f"{ORIGIN}/{rel}"


def run_suite(script, url=None):
    env = dict(os.environ, CHROME=CHROME)
    if url:
        env["LESSON_URL"] = url
    p = subprocess.run([sys.executable, script], cwd=ROOT, capture_output=True, text=True,
                       timeout=900, env=env)
    lines = (p.stdout or "").splitlines()
    tail = [l.strip() for l in lines
            if re.search(r"\d+ passed|\d+/\d+ checks|all .* passed", l)]
    first_fail = next((l.strip() for l in lines if l.strip().startswith("FAIL")), "")
    detail = tail[-1] if tail else (p.stdout or p.stderr).strip()[-140:]
    if p.returncode and first_fail:
        detail = detail + " | " + first_fail[:110]
    return p.returncode == 0, detail


def gate_browser(primary, built):
    if not os.path.exists(CHROME):
        for gate, _, what in BROWSER_TESTS:
            row(gate, "NOT VERIFIED", primary, what, "Chrome not found on this machine")
        return
    if not server_up():
        for gate, _, what in BROWSER_TESTS:
            row(gate, "NOT VERIFIED", primary, what, f"no server at {ORIGIN}")
        return
    # reset / retry persistence is pack-agnostic: run it on every artifact that was built
    for path in built:
        full = os.path.join(ROOT, path) if not os.path.isabs(path) else path
        ok, detail = run_suite("lesson/tests/persistence_check.py", artifact_url(full))
        row("persistence (reset, retry)", "PASS" if ok else "FAIL",
            os.path.splitext(os.path.basename(path))[0],
            "reset leaves nothing behind; a retry stores no error", detail)
        ok, detail = run_suite("lesson/tests/learner_smoke.py", artifact_url(full))
        row("learner mechanics", "PASS" if ok else "FAIL",
            os.path.splitext(os.path.basename(path))[0],
            "answer stored once, wrong stored as wrong, exam rows, Mastery", detail)
    artifact = next((p for p in built if primary in p), next(iter(built), ""))
    url = artifact_url(os.path.join(ROOT, artifact)) if artifact else None
    for gate, script, what in BROWSER_TESTS:
        ok, detail = run_suite(script, url)
        row(gate, "PASS" if ok else "FAIL", primary, what, detail)


def gate_sources(selected):
    problems = []
    for name, _, pack in selected:
        for src in pack.get("sources", []):
            basis = (src.get("page_basis") or "").lower()
            if basis != "printed-page":
                problems.append(f"{name}/{src.get('id')}: {src.get('page_basis') or 'no page basis'}")
    if problems:
        row("source fidelity", "NOT VERIFIED", ", ".join(n for n, _, _ in selected),
            "every ledger row names an inspected printed page",
            "; ".join(problems[:3]) + (f" (+{len(problems) - 3} more)" if len(problems) > 3 else ""))
    else:
        row("source fidelity", "PASS", ", ".join(n for n, _, _ in selected),
            "every ledger row names an inspected printed page", "all ledger rows inspected")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--packs", default="")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    names = [n for n in args.packs.split(",") if n] or [
        os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(ROOT, "chapters", "*", "pack.json"))
    ]
    selected = packs(names)
    if not selected:
        print("no packs found")
        return 2
    print(f"release gate · {', '.join(n for n, _, _ in selected)} · {time.strftime('%Y-%m-%d %H:%M')}\n")

    ok = gate_structure(selected)
    built = gate_build(selected)
    ok = gate_tests() and ok
    if args.no_browser:
        for gate, _, what in BROWSER_TESTS:
            row(gate, "NOT VERIFIED", selected[0][0], what, "--no-browser")
    else:
        primary = "r35-collateral" if "r35-collateral" in names else names[0]
        gate_browser(primary, built)
    gate_sources(selected)

    failed = [r for r in rows if r["status"] == "FAIL"]
    unverified = [r for r in rows if r["status"] == "NOT VERIFIED"]
    print(f"\n{sum(1 for r in rows if r['status'] == 'PASS')} PASS · {len(failed)} FAIL · "
          f"{len(unverified)} NOT VERIFIED")
    if failed:
        print("failed: " + ", ".join(r["gate"] for r in failed))
    if unverified:
        print("open: " + ", ".join(r["gate"] for r in unverified))

    out = args.json or os.path.join(ROOT, "outputs", "release-gate.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "origin": ORIGIN,
                   "artifacts": {k: {"sha256": v[0], "bytes": v[1]} for k, v in built.items()},
                   "gates": rows}, f, indent=2)
    print(f"report: {os.path.relpath(out, ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
