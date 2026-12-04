#!/usr/bin/env python3
"""The validator has to fail when the data is wrong, or it certifies nothing.

Runs on the synthetic fixture, so the self-test works in a clean checkout with no private
packs present. Targets are chosen by capability, not by name, and every mutation asserts
that it actually applied before the validator is asked about it — otherwise a rename turns
the test into a vacuous pass.

    python lesson/tests/test_validator.py
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "lesson"))

import validate as V  # noqa: E402

FIXTURE = ROOT / "chapters" / "fixture-objectives-test" / "pack.json"
PACK = json.loads(FIXTURE.read_text(encoding="utf-8"))
passed = failed = 0


def pick(items, pred, what):
    hit = [x for x in items if pred(x)]
    if not hit:
        raise AssertionError(f"no item satisfies {what} — the self-test cannot run against this pack")
    return hit[0]


def numeric_items(data):
    return [it for it in data["items"]
            if isinstance((it.get("answer") or {}).get("value"), (int, float))]


def checked_items(data):
    return [it for it in data["items"]
            if it.get("check") and isinstance((it.get("answer") or {}).get("value"), (int, float))]


def run(mutate):
    data = copy.deepcopy(PACK)
    mutate(data)
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "pack.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return V.validate(path).errors


def check(name, mutate, needle):
    global passed, failed
    try:
        errs = run(mutate)
        hit = [e for e in errs if needle in e]
        assert hit, f"expected an error containing {needle!r}; got {errs[:4]}"
        passed += 1
        print(f"  ok   {name}")
    except AssertionError as exc:
        failed += 1
        print(f"  FAIL {name}\n       {exc}")


# --- mutations, each of which proves it applied -------------------------------------------


def drop_check(data):
    it = pick(checked_items(data), lambda x: True, "a numeric key with a runnable check")
    it.pop("check")
    assert "check" not in it, "mutation did not remove the check block"


def wrong_key(data):
    it = pick(checked_items(data), lambda x: True, "a numeric key with a runnable check")
    before = it["answer"]["value"]
    it["answer"]["value"] = before + 1000
    assert it["answer"]["value"] != before, "mutation did not change the key"


def wrong_params(data):
    it = pick(checked_items(data), lambda x: isinstance((x.get("check") or {}).get("params"), dict),
              "a check block with numeric parameters")
    params = it["check"]["params"]
    key = pick(list(params), lambda k: isinstance(params[k], (int, float)), "a numeric parameter")
    before = params[key]
    params[key] = round(before * 0.97 + 0.001, 6)
    assert params[key] != before, "mutation did not change a calculation input"


def thin_skill(data):
    counts = {}
    for it in data["items"]:
        if it.get("variant") == "bank":
            continue
        for sk in it.get("subskills") or []:
            counts[sk] = counts.get(sk, 0) + 1
    skill = pick([k for k, n in counts.items() if n >= 2], lambda k: True,
                 "a subskill with at least two assessable items")
    removed = 0
    for it in list(data["items"]):
        if skill in (it.get("subskills") or []) and it.get("variant") != "bank":
            data["items"].remove(it)
            removed += 1
    assert removed >= 1, "mutation removed no item"
    assert sum(1 for it in data["items"] if skill in (it.get("subskills") or [])) <= 1, \
        "mutation left the subskill with more than one item"


# --- positive control: the unmodified fixture must be clean --------------------------------


def control():
    global passed, failed
    errs = V.validate(FIXTURE).errors
    if errs:
        failed += 1
        print(f"  FAIL the fixture itself does not validate\n       {errs[:4]}")
    else:
        passed += 1
        print("  ok   the unmodified fixture validates")


control()
check("a numeric key with no check is rejected", drop_check, "numeric key has no check")
check("a key the model does not reproduce is rejected", wrong_key, "does not reproduce")
check("check inputs that disagree with the key are rejected", wrong_params, "does not reproduce")
check("a subskill with one item is rejected", thin_skill, "a wrong or blank answer would leave no unseen way")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
