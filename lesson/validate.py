#!/usr/bin/env python3
"""Validate an FRM chapter data pack.

Schema validation and factual-verification reporting are deliberately separate:
a pack can be structurally perfect and still contain an unverified claim.

    python lesson/validate.py chapters/r35-collateral/pack.json
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "lesson" / "schema" / "pack.schema.json"
KNOWN_STAGES = ["diagnose", "learn", "lab", "apply", "drill", "mastery"]


# ---------------------------------------------------------------- helpers
def money(n: int) -> str:
    return ("\u2212" if n < 0 else "") + "$" + f"{abs(int(round(n))):,}"


def margin(params: dict) -> dict:
    """Independent reimplementation of the runtime margin model, for cross-checking."""
    exposure = params.get("exposure", 0)
    threshold = params.get("threshold", 0)
    held = params.get("held", 0)
    im = params.get("initialMargin", 0)
    mta = params.get("mta", 0)
    step = params.get("rounding", 0)
    inclusive = params.get("mtaInclusive", True)

    target = max(0, exposure - threshold)
    raw = target - held
    passes = (abs(raw) >= mta) if inclusive else (abs(raw) > mta)
    proposed = raw if passes else 0
    if step and proposed:
        magnitude = math.floor(abs(proposed) / step) * step
        transfer = magnitude if proposed > 0 else -magnitude
    else:
        transfer = proposed
    if transfer < 0:
        transfer = -min(-transfer, held)      # a return cannot exceed what is held
    return {
        "targetVM": target, "rawGap": raw, "transfer": transfer,
        "direction": "call" if transfer > 0 else "return" if transfer < 0 else "none",
        "totalRequired": target + im,
    }



def haircut_credit(face: float, haircut: float) -> dict:
    return {"credit": int(math.floor(float(face) * (1.0 - float(haircut)) + 0.5))}


def haircut_call(call: float, haircut: float) -> dict:
    valuation = 1.0 - float(haircut)
    if valuation <= 0:
        return {"faceRequired": float("inf")}
    return {"faceRequired": int(math.floor(float(call) / valuation + 0.5))}

def words_in(blocks: list) -> int:
    parts = []
    for b in blocks:
        if isinstance(b.get("html"), str):
            parts.append(re.sub(r"<[^>]+>", " ", b["html"]))
        if isinstance(b.get("items"), list):
            parts.extend(re.sub(r"<[^>]+>", " ", str(x)) for x in b["items"])
    return len(" ".join(parts).split())


def stem_fingerprint(stem: str) -> str:
    norm = re.sub(r"[^a-z0-9 ]", " ", stem.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- validation
class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.info: list[str] = []
        self.factual: list[str] = []

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def note(self, msg: str) -> None:
        self.info.append(msg)


def validate(pack_path: pathlib.Path) -> Report:
    rep = Report()
    try:
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        rep.err(f"cannot read pack: {exc}")
        return rep

    try:
        import jsonschema

        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        struct = sorted(validator.iter_errors(pack), key=lambda e: list(e.path))
        if struct:
            for e in struct[:12]:
                where = "/".join(str(p) for p in e.path) or "(root)"
                rep.err(f"schema: {where}: {e.message}")
        else:
            rep.note("schema: valid")
    except ImportError:
        rep.warn("jsonschema not installed — schema validation skipped")

    objectives = {o["id"]: o for o in pack.get("objectives", [])}
    sources = {s["id"]: s for s in pack.get("sources", [])}
    items = pack.get("items", [])
    items_by_id = {}
    for it in items:
        if it["id"] in items_by_id:
            rep.err(f"duplicate item id {it['id']}")
        items_by_id[it["id"]] = it

    # ---- objective map
    for o in pack.get("objectives", []):
        if not o.get("subskills"):
            rep.err(f"{o['id']}: no subskills declared")
        for sid in [s["id"] for s in o.get("subskills", [])]:
            if not sid.startswith(o["id"] + "."):
                rep.warn(f"{o['id']}: subskill id {sid} does not start with the objective id")
        for ref in o.get("sources", []):
            if ref not in sources:
                rep.err(f"{o['id']}: unknown source ref {ref}")
    rep.note(f"objectives: {len(objectives)}")

    # ---- chunks
    chunk_ids = set()
    for ch in pack.get("chunks", []):
        if ch["id"] in chunk_ids:
            rep.err(f"duplicate chunk id {ch['id']}")
        chunk_ids.add(ch["id"])
        if ch["objective"] not in objectives:
            rep.err(f"chunk {ch['id']}: unknown objective {ch['objective']}")
        actual = words_in(ch.get("blocks", []))
        declared = ch.get("words", actual)
        if abs(actual - declared) > max(12, declared * 0.2):
            rep.err(f"chunk {ch['id']}: declared {declared} words, actual {actual}")
        if actual > 170:
            rep.warn(f"chunk {ch['id']}: {actual} words — split it (target 80–150)")
        if actual < 60:
            rep.warn(f"chunk {ch['id']}: only {actual} words — probably too thin to teach")

    # ---- recall
    recall_ids = set()
    for r in pack.get("recall", []):
        if r["id"] in recall_ids:
            rep.err(f"duplicate recall id {r['id']}")
        recall_ids.add(r["id"])
        if r["chunk"] not in chunk_ids:
            rep.err(f"recall {r['id']}: unknown chunk {r['chunk']}")
        if r["objective"] not in objectives:
            rep.err(f"recall {r['id']}: unknown objective {r['objective']}")
        if r["kind"] == "choice":
            if r["answer"] not in (r.get("options") or {}):
                rep.err(f"recall {r['id']}: answer {r['answer']} not among options")

    # ---- items
    for it in items:
        oid = it["objective"]
        if oid not in objectives:
            rep.err(f"{it['id']}: unknown objective {oid}")
            obj_subskills = set()
        else:
            obj_subskills = {s["id"] for s in objectives[oid]["subskills"]}
        for sid in it.get("subskills", []):
            if sid not in obj_subskills:
                rep.err(f"{it['id']}: subskill {sid} not declared on {oid}")
        if not it.get("source_refs"):
            rep.err(f"{it['id']}: no source_refs")
        if it.get("options"):
            opts = it["options"]
            if len(opts) != 4:
                rep.err(f"{it['id']}: {len(opts)} options (need exactly 4)")
            if it.get("correct_answer") not in opts:
                rep.err(f"{it['id']}: correct_answer {it.get('correct_answer')} not among options")
            expl = it.get("explanations") or {}
            for k in opts:
                if not expl.get(k):
                    rep.err(f"{it['id']}: option {k} has no explanation")
        elif it.get("answer"):
            kind = it["answer"].get("kind")
            if kind not in ("numeric", "text"):
                rep.err(f"{it['id']}: answer.kind must be numeric or text")
            if kind == "numeric" and "value" not in it["answer"]:
                rep.err(f"{it['id']}: numeric answer needs value")
            if kind == "text" and not it["answer"].get("accepted"):
                rep.err(f"{it['id']}: text answer needs accepted equivalents")
        else:
            rep.err(f"{it['id']}: needs either options or answer")

        # independent recomputation where the pack asks for it
        chk = it.get("check")
        if chk:
            if chk.get("type") == "margin":
                got = margin(chk["params"])
                field = chk.get("field", "transfer")
                if got[field] != chk["expect"]:
                    rep.err(f"{it['id']}: recompute {field}={got[field]} but pack says {chk['expect']}")
                else:
                    keyed = (it.get("options") or {}).get(it.get("correct_answer", ""), "")
                    if it.get("options") and money(got[field]) not in keyed and f"{abs(got[field]):,}" not in keyed:
                        rep.err(f"{it['id']}: keyed option does not contain the recomputed {money(got[field])}")
            elif chk.get("type") == "haircut":
                valuation = 1 - chk["haircut"]
                got = round(chk["call"] / valuation)
                if got != chk["expect"]:
                    rep.err(f"{it['id']}: recompute haircut value={got} but pack says {chk['expect']}")
            elif chk.get("engine"):
                pass        # engine/result/params form, verified by the reproduction pass
            else:
                rep.warn(f"{it['id']}: unknown check type {chk.get('type')}")

    # ---- coverage
    by_objective: dict[str, list] = {oid: [] for oid in objectives}
    for it in items:
        by_objective.setdefault(it["objective"], []).append(it)

    for oid, obj in objectives.items():
        mine = by_objective.get(oid, [])
        if not any(c["objective"] == oid for c in pack.get("chunks", [])):
            rep.err(f"{oid}: no teaching chunk")
        if not mine:
            rep.err(f"{oid}: no assessment item")
            continue
        if not any(it.get("variant") == "initial" for it in mine):
            rep.err(f"{oid}: no initial assessment item")
        if not any(it.get("variant") == "review" for it in mine):
            rep.err(f"{oid}: no fresh review variant")
        covered = set()
        for it in mine:
            covered.update(it.get("subskills", []))
        missing = {s["id"] for s in obj["subskills"]} - covered
        if missing:
            rep.err(f"{oid}: subskills with no item: {', '.join(sorted(missing))}")

    # review variants must not be a copy of the initial item
    for oid in objectives:
        mine = [i for i in by_objective.get(oid, []) if i.get("variant") == "review"]
        initials = {stem_fingerprint(i["stem"]) for i in by_objective.get(oid, []) if i.get("variant") == "initial"}
        for r in mine:
            if stem_fingerprint(r["stem"]) in initials:
                rep.err(f"{r['id']}: review variant duplicates the initial stem")

    # ---- drill / diagnostic wiring
    for qid in pack.get("drill", {}).get("item_ids", []):
        if qid not in items_by_id:
            rep.err(f"drill references unknown item {qid}")
    for qid in pack.get("diagnostic", {}).get("item_ids", []):
        if qid not in items_by_id:
            rep.err(f"diagnostic references unknown item {qid}")

    # ---- stages vs activities
    stage_ids = [s["id"] for s in pack.get("stages", [])]
    for s in stage_ids:
        if s not in KNOWN_STAGES:
            rep.err(f"unknown stage id {s}")
    if "lab" in stage_ids and not pack.get("lab"):
        rep.err("lab stage declared but no lab data")
    if pack.get("lab") and "lab" not in stage_ids:
        rep.warn("lab data present but no lab stage")
    if "apply" in stage_ids and not pack.get("apply"):
        rep.err("apply stage declared but no apply data")

    # ---- mandatory template checks -------------------------------------
    # (1) every objective demonstrable through normal navigation, (2) declared
    # skill ids only, (3) every chunk has a recall check, (4) numeric feedback
    # carries its working, (5) answer keys are spread and never referenced by
    # letter in prose.
    declared = {s["id"] for o in objectives.values() for s in o["subskills"]}

    def check_skills(where: str, ids) -> None:
        for sid in ids or []:
            if sid not in declared:
                rep.err(f"{where}: undeclared skill id {sid}")

    nav: dict[str, dict] = {oid: {"skills": set(), "cases": set()} for oid in objectives}
    for it in items:
        if it.get("variant") == "initial":
            nav[it["objective"]]["skills"].update(it.get("subskills", []))
            if it.get("case_id"):
                nav[it["objective"]]["cases"].add(it["case_id"])

    lab = pack.get("lab") or {}
    for key in ("margin", "haircut"):
        g = (lab.get(key) or {}).get("guided") or {}
        if g:
            oid = g.get("objective")
            check_skills(f"lab.{key}.guided", g.get("subskills"))
            if oid in nav:
                nav[oid]["skills"].update(g.get("subskills", []))

    ap = pack.get("apply") or {}
    if ap.get("dispute"):
        d = ap["dispute"]
        check_skills("apply.dispute", d.get("subskills"))
        if d.get("objective") in nav:
            nav[d["objective"]]["skills"].update(d.get("subskills", []))
            nav[d["objective"]]["cases"].add("dispute-activity")
    for i, sc in enumerate((ap.get("risks") or {}).get("scenarios", [])):
        check_skills(f"apply.risks[{i}]", sc.get("subskills"))
        oid = (ap.get("risks") or {}).get("objective")
        if oid in nav:
            nav[oid]["skills"].update(sc.get("subskills", []))
            nav[oid]["cases"].add(f"risk-case-{i}")
    for c in (ap.get("desk") or {}).get("cases", []):
        check_skills(f"apply.desk {c.get('id')}", c.get("subskills"))
        oid = c.get("objective")
        if oid in nav:
            nav[oid]["skills"].update(c.get("subskills", []))
            for day in c.get("days", []):
                check_skills(f"apply.desk {c.get('id')} {day.get('day')}", day.get("subskills"))
                nav[oid]["cases"].add(f"desk-{c.get('id')}:{day.get('day')}")

    for oid, obj in objectives.items():
        missing = {s["id"] for s in obj["subskills"]} - nav[oid]["skills"]
        if missing:
            rep.err(
                f"{oid}: NOT demonstrable through normal navigation — "
                f"{', '.join(sorted(missing))} is only reachable after review is unlocked"
            )
        if obj.get("application") and len(nav[oid]["cases"]) < 2:
            rep.err(f"{oid}: application objective has {len(nav[oid]['cases'])} case(s) in normal navigation, needs 2")

    chunks_with_recall = {r["chunk"] for r in pack.get("recall", [])}
    for ch in pack.get("chunks", []):
        if ch["id"] not in chunks_with_recall:
            rep.err(f"chunk {ch['id']}: no recall check (the introduction promises one per card)")

    keys: list[str] = []
    for it in items:
        if it.get("options"):
            keys.append(it.get("correct_answer", ""))
            for field in ("trap", "stem"):
                txt = it.get(field) or ""
                if re.search(r"\b(option|answer)\s+[A-D]\b", txt):
                    rep.err(f"{it['id']}: {field} refers to an option letter — the key rotation breaks it")
            if not str((it.get("explanations") or {}).get(it.get("correct_answer"), "")).lower().startswith("correct"):
                rep.warn(f"{it['id']}: key explanation does not open with 'Correct'")
        if (it.get("answer") or {}).get("kind") == "numeric" and not it.get("work"):
            rep.err(f"{it['id']}: numeric item has no worked calculation shown with the answer")
    if keys:
        top = max(keys.count(k) for k in set(keys))
        if top > len(keys) * 0.4:
            rep.err(f"answer keys are concentrated: one letter holds {top} of {len(keys)} multiple-choice items")
        rep.note("key spread: " + ", ".join(f"{k}={keys.count(k)}" for k in "ABCD"))

    # Displayed position is what the learner actually picks, so it has to be spread
    # independently of the letter the key carries.
    positions = [0, 0, 0, 0]
    for it in items:
        if not it.get("options"):
            continue
        order = list(it["options"].keys())
        if len(order) != 4:
            rep.err(f"{it['id']}: has {len(order)} options, needs 4")
            continue
        key = it.get("correct_answer")
        if key not in order:
            rep.err(f"{it['id']}: key {key} is not one of the displayed options")
            continue
        positions[order.index(key)] += 1
    if any(positions):
        worst = max(positions)
        if worst > sum(positions) * 0.4:
            rep.err(
                "displayed answer positions are concentrated: position "
                f"{positions.index(worst) + 1} holds {worst} of {sum(positions)} "
                "multiple-choice items — shuffle the options, not just the letters"
            )
        rep.note("position spread: " + ", ".join(f"{i + 1}={n}" for i, n in enumerate(positions)))


    # ---- numeric keys must be reproducible from the stem's own inputs ----
    # A key that no model or formula reproduces is a guess with a number attached.
    numeric = [it for it in items if (it.get("answer") or {}).get("kind") == "numeric"]
    engines = {
        "margin": margin,
        "haircut": lambda pr: haircut_call(pr.get("call", 0), pr.get("haircut", 0)),
        "haircutCredit": lambda pr: haircut_credit(pr.get("face", 0), pr.get("haircut", 0)),
    }
    for it in numeric:
        chk = it.get("check")
        if not isinstance(chk, dict):
            rep.err(f"{it['id']}: numeric key has no check — nothing reproduces {it['answer']['value']} from the stem")
            continue
        eng = chk.get("engine")
        if eng not in engines:
            rep.err(f"{it['id']}: check engine {eng!r} is not one of {sorted(engines)}")
            continue
        params = chk.get("params")
        if not isinstance(params, dict):
            rep.err(f"{it['id']}: check has no params")
            continue
        try:
            out = engines[eng](params)
        except TypeError as exc:
            rep.err(f"{it['id']}: check params do not fit {eng}: {exc}")
            continue
        field = chk.get("result")
        if field not in out:
            rep.err(f"{it['id']}: check asks for {field!r}, which {eng} does not return")
            continue
        tol = it["answer"].get("tolerance") or 0
        got, want = out[field], it["answer"]["value"]
        if abs(got - want) > tol:
            rep.err(
                f"{it['id']}: key {want} does not reproduce — {eng}({params}) -> {field} = {got}"
            )
    rep.note(f"numeric checks: {sum(1 for i in numeric if i.get('check'))}/{len(numeric)}")

    # Every subskill needs more than one item: a single item means one miss can
    # exhaust the evidence path for that subskill for the rest of the day.
    per_skill: dict[str, list[str]] = {}
    for it in items:
        for sid in it.get("subskills") or []:
            per_skill.setdefault(sid, []).append(it["id"])
    for oid, obj in objectives.items():
        for sk in obj["subskills"]:
            pool = per_skill.get(sk["id"], [])
            if len(pool) < 2:
                rep.err(
                    f"{sk['id']}: only {len(pool)} item(s) ({', '.join(pool) or 'none'}) — "
                    "a wrong or blank answer would leave no unseen way to demonstrate it"
                )

    # Evidence versioning: an attempt is scored against the item version it was
    # answered under, so changed items must declare a version and the pack must too.
    if not isinstance(pack.get("evidence_version"), int):
        rep.err("pack has no evidence_version — upgraded banks cannot retire stale credit")
    for it in items:
        if not isinstance(it.get("version"), int):
            rep.err(f"{it['id']}: no version — old attempts on it cannot be retired")

    # Lab presets declare the skills their prompt actually tests, so a VM-only
    # prediction cannot award the initial-margin skill.
    for pr in ((pack.get("lab") or {}).get("margin") or {}).get("presets", []):
        ids = pr.get("subskills")
        if not ids:
            rep.err(f"lab preset {pr.get('id')}: declares no subskills")
        else:
            check_skills(f"lab preset {pr.get('id')}", ids)

    # The sequencer must not display its steps in the answer order.
    dispute = ((pack.get("apply") or {}).get("dispute") or {})
    if dispute:
        order = dispute.get("display_order")
        if not isinstance(order, list) or sorted(order) != list(range(len(dispute.get("steps", [])))):
            rep.err("apply.dispute: display_order is not a permutation of its steps")
        elif order == sorted(order):
            rep.err("apply.dispute: steps are displayed in the correct order")

    # ---- factual status
    unverified = [s for s in pack.get("sources", []) if not s.get("verified")]
    if unverified:
        for s in unverified:
            rep.factual.append(f"source unverified: {s['id']} — {s['label']}")
    if pack.get("reading", {}).get("official_id_status") == "provisional":
        rep.factual.append(
            "official GARP reading id provisional: " + str(pack["reading"].get("official_id_note", ""))
        )

    rep.note(
        f"items: {len(items)} "
        f"({sum(1 for i in items if i.get('variant') == 'initial')} initial, "
        f"{sum(1 for i in items if i.get('variant') == 'review')} review, "
        f"{sum(1 for i in items if i.get('variant') == 'bank')} bank)"
    )
    rep.note(f"sources: {len(sources) - len(unverified)} verified, {len(unverified)} unverified")
    return rep


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: validate.py <pack.json> [pack.json ...]")
        return 2
    failed = False
    for arg in argv[1:]:
        path = pathlib.Path(arg)
        print(f"\nPACK  {path}")
        rep = validate(path)
        for line in rep.info:
            print(f"  · {line}")
        if rep.factual:
            print("  FACTUAL — not schema problems:")
            for line in rep.factual:
                print(f"  ! {line}")
        if rep.warnings:
            print(f"  warnings ({len(rep.warnings)}):")
            for line in rep.warnings:
                print(f"  ~ {line}")
        if rep.errors:
            failed = True
            print(f"  ERRORS ({len(rep.errors)}):")
            for line in rep.errors:
                print(f"  x {line}")
        else:
            print("  RESULT: valid")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
