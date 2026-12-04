#!/usr/bin/env python3
"""Every automated check the lesson has, in one command.

    python lesson/tests/run_tests.py

Runs: runtime unit tests (node), pack validation, deterministic rebuild, and an
output sanity check. Browser behaviour is smoke-tested separately — see the
runbook's "Verification" section for the exact steps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "lesson"))
from build import build_one, render, output_name, output_path  # noqa: E402
from validate import validate  # noqa: E402

results: list[tuple[str, str, str]] = []


def run_node() -> None:
    proc = subprocess.run(
        ["node", str(ROOT / "lesson" / "tests" / "runtime.test.cjs")],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    tail = [l for l in proc.stdout.strip().splitlines() if l.strip()]
    summary = tail[-1] if tail else (proc.stderr.strip()[:120] or "no output")
    results.append(("runtime unit tests", "PASS" if proc.returncode == 0 else "FAIL", summary))


def check_packs(packs: list[pathlib.Path]) -> list[pathlib.Path]:
    for p in packs:
        rep = validate(p)
        detail = f"{len(rep.errors)} errors, {len(rep.warnings)} warnings"
        if rep.factual:
            detail += f", {len(rep.factual)} factual gap(s)"
        results.append((f"validate {p.parent.name}", "PASS" if not rep.errors else "FAIL", detail))
        for line in rep.factual:
            results.append((f"  factual: {p.parent.name}", "NOTE", line))
        for line in rep.warnings:
            results.append((f"  warning: {p.parent.name}", "WARN", line))
    return packs


def check_determinism(packs: list[pathlib.Path]) -> None:
    for p in packs:
        pack = json.loads(p.read_text(encoding="utf-8"))
        a = hashlib.sha256(render(pack, p).encode("utf-8")).hexdigest()
        b = hashlib.sha256(render(pack, p).encode("utf-8")).hexdigest()
        folder = pack["reading"].get("output") or pack["reading"]["key"]
        out = output_path(pack)
        exists = out.exists()
        same_file = exists and hashlib.sha256(out.read_bytes()).hexdigest() == a
        ok = a == b and exists and same_file
        results.append((
            f"deterministic build {p.parent.name}",
            "PASS" if ok else "FAIL",
            ("identical on rebuild, output on disk matches" if ok else
             f"render stable={a == b}, output exists={exists}, disk matches={same_file}")
        ))


def check_outputs(packs: list[pathlib.Path]) -> None:
    for p in packs:
        pack = json.loads(p.read_text(encoding="utf-8"))
        folder = pack["reading"].get("output") or pack["reading"]["key"]
        out = output_path(pack)
        if not out.exists():
            results.append((f"output {folder}", "FAIL", "missing"))
            continue
        html = out.read_text(encoding="utf-8")
        stages = [s["id"] for s in pack["stages"]]
        # every declared stage must have a panel; a chapter without a lab must not ship one
        panels = all(f'data-stage="{s}"' in html for s in stages)
        no_lab = 'data-stage="lab"' not in html if "lab" not in stages else True
        results.append((
            f"output {folder}",
            "PASS" if panels and no_lab else "FAIL",
            f"{out.stat().st_size:,} bytes, stages {','.join(stages)}"
            + ("" if panels else ", missing panel")
            + ("" if no_lab else ", stray lab panel"),
        ))


def run_recovery(packs: list[pathlib.Path]) -> None:
    """Miss -> retry -> demonstrate -> retain, against the real pack."""
    for pack in packs:
        proc = subprocess.run(
            ["node", str(ROOT / "lesson" / "tests" / "recovery.test.cjs"), str(pack)],
            capture_output=True, text=True,
        )
        tail = [ln for ln in proc.stdout.splitlines() if ln.strip()][-1:]
        print(f"  recovery {pack.parent.name}: {tail[0] if tail else 'no output'}")
        if proc.returncode != 0:
            print(proc.stdout[-1500:])
            raise SystemExit(f"recovery gate failed for {pack}")


def run_validator_selftest() -> None:
    proc = subprocess.run([sys.executable, str(ROOT / "lesson" / "tests" / "test_validator.py")],
                          capture_output=True, text=True)
    tail = [ln for ln in proc.stdout.splitlines() if ln.strip()][-1:]
    print(f"  validator self-test: {tail[0] if tail else 'no output'}")
    if proc.returncode != 0:
        print(proc.stdout[-1200:])
        raise SystemExit("validator self-test failed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packs", nargs="*", default=[],
                    help="pack directories under chapters/ (default: all)")
    args = ap.parse_args()

    available = {p.parent.name: p for p in sorted((ROOT / "chapters").glob("*/pack.json"))}
    if args.packs:
        missing = [n for n in args.packs if n not in available]
        if missing:
            print(f"unknown pack: {', '.join(missing)}")
            return 2
        packs = [available[n] for n in args.packs]
    else:
        packs = list(available.values())
    if not packs:
        print("no packs found")
        return 2

    run_node()
    run_recovery(packs)
    run_validator_selftest()
    check_packs(packs)
    check_determinism(packs)
    check_outputs(packs)

    width = max(len(r[0]) for r in results) + 2
    for name, status, detail in results:
        print(f"{status:<6} {name:<{width}} {detail}")
    failures = sum(1 for _, s, _ in results if s == "FAIL")
    print(f"\n{len(results) - failures}/{len(results)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
