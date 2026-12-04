#!/usr/bin/env python3
"""One command for the chapter release gate.

    python lesson/release.py                                  # every pack, with browser checks
    python lesson/release.py --no-browser                     # offline: structure, build, tests, sources
    python lesson/release.py --packs r37-future-value-exposure
    python lesson/release.py --packs r35-collateral,fixture-objectives-test

Prints one row per gate with PASS / FAIL / NOT VERIFIED / N/A, the command that produced it, its exit
status and the first actionable failure. Exit code is 1 if any gate fails, 2 if the request itself is
wrong (an unknown pack name). A run that leaves required gates unverified reports the release as
INCOMPLETE in the JSON report even when every executed check passed.

Selection is resolved once, here, and the resolved manifest and artifact path are what every later
gate uses. A requested pack that does not exist is an error, never a silent omission.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lesson"))
from build import output_path  # noqa: E402

ORIGIN = os.environ.get("LESSON_ORIGIN", "http://127.0.0.1:8765")
CHROME = os.environ.get("CHROME", r"C:/Program Files/Google/Chrome/Application/chrome.exe")
SUITE_TIMEOUT = int(os.environ.get("LESSON_SUITE_TIMEOUT", "420"))

PASS, FAIL, NV, NA = "PASS", "FAIL", "NOT VERIFIED", "N/A"
rows: list[dict] = []
numeric: list[dict] = []


def row(gate, status, scope, expected, observed, command="", exit_code=None,
        counts="", evidence=""):
    rows.append({"gate": gate, "status": status, "scope": scope, "expected": expected,
                 "observed": observed, "command": command, "exit": exit_code,
                 "counts": counts, "evidence": evidence})
    print(f"  {status:12} {gate:34} {scope[:26]:26} {observed}")
    return status


def sha(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], timeout: int = 900, env: dict | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=timeout, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return -9, (out or "") + f"\n[timed out after {timeout}s]"


def cmdline(cmd: list[str]) -> str:
    return " ".join(("python" if c == sys.executable else str(c)) for c in cmd)


# ----------------------------------------------------------------- selection


def resolve(names: list[str]) -> list[dict]:
    """Resolve pack names to manifests once. Unknown names are fatal."""
    found = {p.parent.name: p for p in sorted((ROOT / "chapters").glob("*/pack.json"))}
    if names:
        missing = [n for n in names if n not in found]
        if missing:
            print(f"unknown pack: {', '.join(missing)}")
            print(f"available: {', '.join(sorted(found)) or 'none'}")
            raise SystemExit(2)
        chosen = [found[n] for n in names]
    else:
        chosen = list(found.values())
    out = []
    for path in chosen:
        pack = json.loads(path.read_text(encoding="utf-8"))
        out.append({"name": path.parent.name, "path": path, "pack": pack,
                    "artifact": output_path(pack),
                    "synthetic": str(pack.get("reading", {}).get("key", "")).startswith("fixture")})
    return out


def scope_of(sel: list[dict]) -> str:
    return ", ".join(s["name"] for s in sel)


# ----------------------------------------------------------------- structure


def gate_structure(sel: list[dict]) -> bool:
    ok = True
    for s in sel:
        cmd = [sys.executable, "lesson/validate.py", str(s["path"])]
        rc, out = run(cmd)
        errors = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("x ")]
        facts = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("! ")]
        tail = next((ln.strip() for ln in out.splitlines() if "RESULT" in ln), out.strip()[-120:])
        ok = ok and rc == 0
        row("structure and coverage", PASS if rc == 0 else FAIL, s["name"],
            "schema, coverage, keys, sources all valid",
            tail + (f" | {len(facts)} factual gap(s)" if facts else ""),
            cmdline(cmd), rc, evidence=(errors[0] if errors else ""))
    return ok


# ----------------------------------------------------------------- build


def build_pass(sel: list[dict]) -> tuple[dict, str]:
    """Build each selected pack on its own; return {name: {path, sha256, bytes}}."""
    built: dict[str, dict] = {}
    for s in sel:
        cmd = [sys.executable, "lesson/build.py", "--pack", str(s["path"])]
        rc, out = run(cmd, timeout=300)
        if rc != 0:
            return {}, f"{s['name']}: build exited {rc} — {out.strip().splitlines()[-1][:140]}"
        printed = re.findall(r"built (\S+)", out)
        target = s["artifact"]
        if not target.exists():
            return {}, f"{s['name']}: build printed {printed or 'nothing'} but {target} is missing"
        if printed:
            wrote = printed[0].replace("\\", "/").lstrip("./")
            resolved = str(target).replace("\\", "/")
            if wrote not in resolved and resolved not in wrote:
                return {}, f"{s['name']}: build wrote {printed[0]}, selection resolved {target}"
        built[s["name"]] = {"path": str(target), "sha256": sha(target),
                            "bytes": target.stat().st_size}
    return built, ""


def gate_build(sel: list[dict]) -> dict:
    first, err = build_pass(sel)
    if err:
        row("build", FAIL, scope_of(sel), "one artifact per selected pack, at its resolved path", err)
        return {}
    second, err2 = build_pass(sel)
    if err2:
        row("reproducibility", FAIL, scope_of(sel), "byte-identical rebuild", err2)
        return first
    same_keys = set(first) == set(second)
    diffs = [n for n in first if n in second and
             (first[n]["sha256"] != second[n]["sha256"] or first[n]["bytes"] != second[n]["bytes"])]
    stable = same_keys and not diffs
    detail = ", ".join(f"{pathlib.Path(v['path']).name} {v['bytes']:,}B {v['sha256'][:12]}…"
                       for v in first.values())
    row("reproducibility", PASS if stable else FAIL, scope_of(sel),
        "same artifact set, same bytes, same hash on the second build",
        ("identical; " if stable else
         f"DIFFERS in {', '.join(diffs) or 'artifact set'}; ") + detail,
        "lesson/build.py ×2", 0 if stable else 1,
        evidence=first[next(iter(first))]["sha256"] if first else "")
    return first


# ----------------------------------------------------------------- shared tests


def gate_tests(sel: list[dict]) -> bool:
    cmd = [sys.executable, "lesson/tests/run_tests.py", "--packs"] + [s["name"] for s in sel]
    rc, out = run(cmd, timeout=SUITE_TIMEOUT)
    m = re.search(r"(\d+)\s*/\s*(\d+)\s*checks passed", out)
    counts = m.group(0) if m else ""
    first_fail = next((ln.strip() for ln in out.splitlines() if ln.strip().startswith("FAIL")), "")
    if not counts:
        row("shared tests and recovery", NV, scope_of(sel),
            "runtime, recovery, validator self-test, determinism",
            "suite produced no check count — treat as not run",
            cmdline(cmd), rc,
            evidence=out.strip().splitlines()[-1][:140] if out.strip() else "")
        return False
    row("shared tests and recovery", PASS if rc == 0 else FAIL, scope_of(sel),
        "runtime, recovery, validator self-test, determinism",
        counts + (f" | {first_fail[:90]}" if first_fail else ""), cmdline(cmd), rc, counts)
    return rc == 0


# ----------------------------------------------------------------- sources


def gate_sources(sel: list[dict]) -> bool:
    ok = True
    for s in sel:
        pack = s["pack"]
        sources = pack.get("sources", [])
        if s["synthetic"]:
            row("source fidelity", NA, s["name"],
                "every ledger row names an inspected source",
                f"synthetic test data; {len(sources)} ledger row(s), no inspection claimed",
                evidence="fixture pack")
            continue
        if not sources:
            ok = False
            row("source fidelity", NV, s["name"], "a source ledger exists",
                "pack declares no sources — nothing to check")
            continue
        problems = []
        for src in sources:
            verified = src.get("verified") is True
            locator = (src.get("locator") or "").strip()
            basis = (src.get("page_basis") or "").strip()
            if verified and locator and basis:
                continue
            objs = [o["id"] for o in pack.get("objectives", [])
                    if src.get("id") in (o.get("sources") or [])]
            items = [it["id"] for it in pack.get("items", [])
                     if src.get("id") in (it.get("source_refs") or [])]
            problems.append(
                f"{src.get('id')} verified={src.get('verified')} basis={basis or 'none'} "
                f"locator={'yes' if locator else 'MISSING'} → objectives "
                f"{', '.join(objs) or 'none'}, {len(items)} item(s)")
        if problems:
            ok = False
            row("source fidelity", NV, s["name"],
                "every ledger row: verified, locator, page basis",
                f"{len(problems)}/{len(sources)} claim(s) unproven | " + "; ".join(problems[:2]),
                evidence="; ".join(problems))
        else:
            bases = sorted({(src.get("page_basis") or "") for src in sources})
            row("source fidelity", PASS, s["name"],
                "every ledger row: verified, locator, page basis",
                f"{len(sources)}/{len(sources)} verified; bases {', '.join(bases)}")
    return ok


def numeric_coverage(sel: list[dict]) -> None:
    for s in sel:
        pack = s["pack"]
        checked = [it for it in pack.get("items", []) if it.get("check")]
        numeric_items = [it for it in pack.get("items", [])
                         if isinstance((it.get("answer") or {}).get("value"), (int, float))]
        if not numeric_items:
            numeric.append({"pack": s["name"], "checked": len(checked), "numeric": 0,
                            "status": NA})
            row("numeric check coverage", NA, s["name"], "numeric keys reproduce from a model",
                f"no numeric keys; {len(checked)} checked item(s) of "
                f"{len(pack.get('items', []))}")
            continue
        uncovered = [it["id"] for it in numeric_items if not it.get("check")]
        status = PASS if not uncovered else FAIL
        numeric.append({"pack": s["name"], "checked": len(checked), "numeric": len(numeric_items),
                        "status": status, "uncovered": uncovered})
        row("numeric check coverage", status, s["name"],
            "every numeric key has a runnable check",
            f"{len(numeric_items) - len(uncovered)}/{len(numeric_items)} numeric keys checked"
            + (f" | unchecked {', '.join(uncovered[:4])}" if uncovered else ""))


# ----------------------------------------------------------------- browser


BROWSER_SUITES = [
    ("persistence", "lesson/tests/two_tab_check.py",
     "two tabs, drafts, imports, dates, versions"),
    ("persistence contention", "lesson/tests/contention_check.py",
     "held lock, failure injection, pruning"),
    ("learner path", "lesson/tests/browser_regression.py",
     "perfect drill, dispute, retries, blanks"),
    ("ui and delivery", "lesson/tests/ui_widths.py", "desktop and narrow width, stages"),
]

STARTED = re.compile(r"\d+\s+passed|\d+\s+failed|FAIL\b|PASS\b")


def suite_result(script: str, url: str) -> dict:
    env = dict(os.environ, CHROME=CHROME, LESSON_URL=url)
    cmd = [sys.executable, script]
    rc, out = run(cmd, timeout=SUITE_TIMEOUT, env=env)
    counts_m = re.search(r"(\d+)\s+passed(?:,\s*(\d+)\s+failed)?", out)
    counts = counts_m.group(0) if counts_m else ""
    first_fail = next((ln.strip() for ln in out.splitlines()
                       if ln.strip().startswith("FAIL") or "error:" in ln), "")
    result = {"command": cmdline(cmd), "exit": rc, "counts": counts,
              "first_failure": first_fail[:160], "url": url}
    if rc == -9:
        result.update(status=FAIL, observed=f"started, then timed out after {SUITE_TIMEOUT}s"
                      + (f" | {counts}" if counts else ""))
        return result
    if counts and rc == 0:
        result.update(status=PASS, observed=counts)
        return result
    if counts and rc != 0:
        result.update(status=FAIL, observed=counts + (f" | {first_fail[:110]}" if first_fail else ""))
        return result
    if rc == 0 and re.search(r"all [\w \-]*passed|no regressions", out, re.I):
        # the suite states its own pass; the gate only refuses to read a SKIP as one
        result.update(status=PASS, observed="suite reports every check passed")
        return result
    if re.search(r"not installed|ModuleNotFoundError|No module named|unavailable|"
                 r"connection refused|cannot start|SKIP", out, re.I) and not STARTED.search(out):
        reason = next((ln.strip() for ln in out.splitlines()
                       if re.search(r"not installed|No module|unavailable|refused|SKIP", ln, re.I)), "")
        result.update(status=NV, observed="could not run: " + (reason[:110] or out.strip()[-110:]))
        return result
    result.update(status=FAIL if rc != 0 else NV,
                  observed=(first_fail[:110] or out.strip().splitlines()[-1][:110]
                            if out.strip() else "no output"))
    return result


def server_up() -> str:
    for probe in (ORIGIN + "/", ORIGIN):
        try:
            urllib.request.urlopen(probe, timeout=2)
            return "up"
        except Exception:
            continue
    return f"no server at {ORIGIN}"


def artifact_url(artifact: pathlib.Path) -> str:
    rel = artifact.relative_to(ROOT / "outputs").as_posix()
    return f"{ORIGIN}/{rel}"


def gate_browser(sel: list[dict], built: dict) -> None:
    if not pathlib.Path(CHROME).exists():
        for gate, _, what in BROWSER_SUITES:
            row(gate, NV, scope_of(sel), what, "Chrome not found on this machine")
        return
    state = server_up()
    if state != "up":
        for gate, _, what in BROWSER_SUITES:
            row(gate, NV, scope_of(sel), what, state + " (start: python -m http.server "
                f"{ORIGIN.rsplit(':', 1)[-1]} --directory outputs)")
        return
    for s in sel:
        if s["name"] not in built:
            row("persistence (reset, retry)", NV, s["name"], "reset and retry on the built page",
                "artifact missing — build did not produce it")
            continue
        url = artifact_url(pathlib.Path(built[s["name"]]["path"]))
        for gate, script, expected in (
            ("persistence (reset, retry)", "lesson/tests/persistence_check.py",
             "reset leaves nothing behind; a retry stores no error"),
            ("learner mechanics", "lesson/tests/learner_smoke.py",
             "answer stored once, wrong stored as wrong, exam rows, Mastery"),
        ):
            r = suite_result(script, url)
            row(gate, r["status"], s["name"], expected, r["observed"], r["command"],
                r["exit"], r["counts"], r["first_failure"])
        for gate, script, what in BROWSER_SUITES:
            r = suite_result(script, url)
            row(gate, r["status"], s["name"], what, r["observed"], r["command"],
                r["exit"], r["counts"], r["first_failure"])


# ----------------------------------------------------------------- main


def write_markdown(report: dict, path: pathlib.Path) -> None:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        commit = ""
    lines = [f"# Release gate — {report['at']}", "",
             f"**{report['release']}** · requested: `{report['requested']}` · origin {report['origin']}",
             f"commit `{commit[:12]}`" if commit else "commit unknown (not a git checkout)", "",
             "## Artifacts", "",
             "| pack | reading key | file | bytes | sha256 |", "|---|---|---|---|---|"]
    for name, art in (report.get("artifacts") or {}).items():
        key = report["packs"][name]["reading_key"]
        lines.append(f"| {name} | {key} | {pathlib.Path(art['path']).name} | "
                     f"{art['bytes']:,} | `{art['sha256']}` |")
    lines += ["", "## Gates", "", "| gate | scope | result | expected | observed |", "|---|---|---|---|---|"]
    for r in report["gates"]:
        obs = (r["observed"] or "").replace("|", "\\|")
        exp = (r["expected"] or "").replace("|", "\\|")
        lines.append(f"| {r['gate']} | {r['scope']} | **{r['status']}** | {exp} | {obs} |")
    open_rows = [r for r in report["gates"] if r["status"] in (FAIL, NV)]
    lines += ["", "## Open", ""]
    if open_rows:
        for r in open_rows:
            lines.append(f"- {r['gate']} · {r['scope']} — {r['observed']}")
    else:
        lines.append("nothing open")
    if report.get("numeric"):
        lines += ["", "## Numeric check coverage", ""]
        for n in report["numeric"]:
            lines.append(f"- {n['pack']}: {n.get('checked')} checked / {n['numeric']} numeric keys"
                         + (f" — unchecked {', '.join(n['uncovered'])}" if n.get("uncovered") else ""))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--packs", default="", help="comma-separated pack directories under chapters/")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    names = [n.strip() for n in args.packs.split(",") if n.strip()]
    sel = resolve(names)
    if not sel:
        print("no packs found")
        return 2
    scope = scope_of(sel)
    print(f"release gate · {scope} · {time.strftime('%Y-%m-%d %H:%M')}\n")

    gate_structure(sel)
    built = gate_build(sel)
    gate_tests(sel)
    numeric_coverage(sel)
    if args.no_browser:
        for gate, _, what in BROWSER_SUITES:
            row(gate, NV, scope, what, "--no-browser: browser checks not executed")
    else:
        gate_browser(sel, built)
    gate_sources(sel)

    failed = [r for r in rows if r["status"] == FAIL]
    unverified = [r for r in rows if r["status"] == NV]
    passed = [r for r in rows if r["status"] == PASS]
    print(f"\n{len(passed)} PASS · {len(failed)} FAIL · {len(unverified)} NOT VERIFIED · "
          f"{len([r for r in rows if r['status'] == NA])} N/A")
    if failed:
        print("failed: " + ", ".join(r["gate"] + " (" + r["scope"] + ")" for r in failed))
    if unverified:
        print("open: " + ", ".join(r["gate"] + " (" + r["scope"] + ")" for r in unverified))

    full = "COMPLETE" if not failed and not unverified else "INCOMPLETE"
    print(f"release: {full}")
    if full != "COMPLETE":
        print("  a release is incomplete while any required gate is unverified — "
              "run without --no-browser on a served artifact")

    out = pathlib.Path(args.json) if args.json else ROOT / "outputs" / "release-gate.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "release": full,
        "requested": names or "all",
        "origin": ORIGIN,
        "packs": {s["name"]: {"pack": str(s["path"].relative_to(ROOT)).replace("\\", "/"),
                              "reading_key": s["pack"].get("reading", {}).get("key"),
                              "synthetic": s["synthetic"]} for s in sel},
        "artifacts": built,
        "numeric": numeric,
        "gates": rows,
    }
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md = out.with_suffix(".md")
    write_markdown(report, md)
    print(f"report: {out.relative_to(ROOT) if str(out).startswith(str(ROOT)) else out}"
          f" (+ {md.name})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
