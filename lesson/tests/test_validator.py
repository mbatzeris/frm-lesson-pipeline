#!/usr/bin/env python3
"""The validator has to fail when the data is wrong, or it certifies nothing.

Copies the Reading 35 pack, breaks one thing at a time, and requires the
validator to name it. Run: python lesson/tests/test_validator.py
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

PACK = json.loads((ROOT / "chapters" / "r35-collateral" / "pack.json").read_text(encoding="utf-8"))
passed = failed = 0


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


def drop_check(data):
    for it in data["items"]:
        if it["id"] == "R35-Q20":
            it.pop("check", None)


def wrong_key(data):
    for it in data["items"]:
        if it["id"] == "R35-Q20":
            it["answer"]["value"] = 680000


def wrong_params(data):
    for it in data["items"]:
        if it["id"] == "R35-Q23":
            it["check"]["params"]["haircut"] = 0.05


def thin_skill(data):
    for it in list(data["items"]):
        if it["id"] == "R35-Q22":
            data["items"].remove(it)


check("a numeric key with no check is rejected", drop_check, "numeric key has no check")
check("a key the model does not reproduce is rejected", wrong_key, "does not reproduce")
check("check inputs that disagree with the key are rejected", wrong_params, "does not reproduce")
check("a subskill with one item is rejected", thin_skill, "a wrong or blank answer would leave no unseen way")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
