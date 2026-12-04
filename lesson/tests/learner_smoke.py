#!/usr/bin/env python3
"""Delivery smoke for any chapter: the mechanics that must work on every pack.

Semantic counts (10 → 11, Q20 = 980,000) belong to a pack's own test; this one only
asks that the interface records what the learner does, in any chapter:

  · a correct answer is stored once, with the item's id and the current version
  · a wrong answer is stored as wrong, not dropped
  · an exam finishes with one row per answered question and the full denominator
  · Mastery renders counts and offers export

Run against any built artifact:
    LESSON_URL=http://127.0.0.1:8765/<pack>/<file>.html python lesson/tests/learner_smoke.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browser_regression as BR
import two_tab_check as T

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}" + (f"  [{detail}]" if detail else ""))
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


def wrong_answer(b, page):
    """Answer the current question with something the pack does not accept."""
    cur = b.ev(page, BR.CURRENT)
    if not cur or not cur["id"]:
        return None
    if cur["numeric"]:
        b.ev(page, """(() => {
          const el = document.querySelector("#drillInput");
          el.value = "-123456789"; document.querySelector("#drillSubmit").click(); return 1; })()""")
    else:
        # pick an option whose wording is not the key, so the record must be wrong
        pick = b.ev(page, """(() => {
          const it = LESSON.pack.items.find(i => i.id === %s);
          const key = it.options[it.correct_answer].replace(/\\s+/g, " ").trim().slice(0, 40);
          const opts = Array.from(document.querySelectorAll("#s-drill .opt"));
          return opts.findIndex(o => o.textContent.replace(/^[A-D]\\s*/, "")
            .replace(/\\s+/g, " ").trim().slice(0, 40) !== key); })()""" % json.dumps(cur["id"]))
        if pick is None or pick < 0:
            return None
        b.ev(page, 'document.querySelectorAll("#s-drill .opt")[%d].click(); 1' % pick)
    return cur


def main():
    b, page, proc, profile = BR.start()
    failures = []
    try:
        key = b.ev(page, "LESSON.pack.reading.key")
        objectives = b.ev(page, "LESSON.pack.objectives.length")
        print(f"  pack {key} · {objectives} objectives")

        # --- a correct answer is stored once
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="practice"]\').click(); 1')
        before = b.ev(page, f"{T.STORED}.attempts.length")
        cur = BR.answer_correct(b, page)
        BR.settle(b, page)
        stored = b.ev(page, f"{T.STORED}.attempts.slice(-1)[0]")
        ok = (cur and stored and stored["question_id"] == cur["id"] and stored.get("correct") is True
              and b.ev(page, f"{T.STORED}.attempts.length") == before + 1)
        check("a correct answer is stored once, with its item", bool(ok),
              f"item={cur and cur['id']} stored={stored and stored['question_id']}")

        # --- a wrong answer is stored as wrong
        BR.next_q(b, page)
        before = b.ev(page, f"{T.STORED}.attempts.length")
        w = wrong_answer(b, page)
        BR.settle(b, page)
        last = b.ev(page, f"{T.STORED}.attempts.slice(-1)[0]")
        ok = bool(w) and last and last.get("correct") is False and \
            b.ev(page, f"{T.STORED}.attempts.length") == before + 1
        check("a wrong answer is stored as wrong", bool(ok),
              f"item={w and w['id']} correct={last and last.get('correct')}")

        # --- an exam with one answer and the rest blank
        BR.fresh(b, page)
        rows0 = b.ev(page, f"{T.STORED}.attempts.length")
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
        queue = b.ev(page, "App.drill ? 0 : 0") or 0
        BR.answer_correct(b, page)
        for _ in range(60):
            if not BR.next_q(b, page):
                break
        text = b.ev(page, 'document.querySelector("#s-drill").innerText')
        BR.settle(b, page)
        rows = b.ev(page, f"{T.STORED}.attempts.length") - rows0
        m = re.search(r"Result:\s*(\d+)\s*/\s*(\d+)", text)
        check("an exam finishes with one row and the full denominator",
              bool(m) and m.group(1) == "1" and int(m.group(2)) > 1 and rows == 1,
              f"{m.group(0) if m else text[:40]} rows+{rows}")

        # --- a retry run is visible even when the draft cannot be written
        b.ev(page, """(() => {
          const items = LESSON.pack.items.slice(0, 2);
          items.forEach(it => {
            const numeric = !!(it.answer && it.answer.kind === "numeric");
            const wrong = numeric ? Number(it.answer.value) + 7 : (it.correct_answer === 0 ? 1 : 0);
            Store.record(it, wrong, { mode: "practice", applied: false, correct: false });
          });
          const real = localStorage.setItem.bind(localStorage);
          window.__restoreSet = () => { localStorage.setItem = real; };
          localStorage.setItem = function (k, v) {
            if (k === Store.KEY) throw new DOMException("quota", "QuotaExceededError");
            return real(k, v);
          };
          Store.go("mastery"); return 1; })()""")
        b.ev(page, """(() => { const x = document.querySelector("#startRetry");
          if (!x) return { ok: false, why: "no retry button" };
          x.click();
          return true; })()""")
        time.sleep(0.8)                      # the write is queued behind the lock
        out = b.ev(page, """(() => ({ ok: !!document.querySelector("#s-drill .q-stem"), stage: App.stage,
          diag: !!document.getElementById("frmDiag"),
          text: (document.getElementById("frmDiag") || {}).textContent || "" }))()""")
        b.ev(page, "window.__restoreSet(); 1")
        check("a refused write is visible, and the retry run still renders",
              out.get("ok") is True and out.get("stage") == "drill" and out.get("diag") is True,
              json.dumps(out))

        # --- a committed lab can be tried again
        lab = b.ev(page, """(() => {
          Store.go("lab");
          const inp = document.querySelector("#labAnswer");
          if (!inp) return { skip: true };
          inp.value = "100000";
          document.querySelector("#labCommit").click();
          const after = document.querySelector("#labOut").textContent;
          const again = document.querySelector("#labAgain");
          if (!again) return { after: after, again: false };
          again.click();
          return { after: after, again: true, disabled: document.querySelector("#labCommit").disabled }; })()""")
        check("a committed lab can be tried again",
              lab.get("skip") or (lab.get("again") is True and lab.get("disabled") is False
                                  and lab.get("after") not in (None, "\u2014", "")),
              json.dumps(lab))

        # --- Mastery shows counts and keeps the export
        b.ev(page, 'Store.go("mastery"); 1')
        mastery = b.ev(page, 'document.querySelector("#s-mastery").innerText')
        counts = b.ev(page, "Store.counts()")
        check("Mastery renders counts and export",
              bool(mastery) and "demonstrated" in mastery.lower() and bool(b.ev(page, '!!document.querySelector("#exportBtn")')),
              f"counts={counts}")
    finally:
        try:
            proc.terminate(); proc.wait(timeout=5)
        except Exception:
            pass
        import shutil
        shutil.rmtree(profile, ignore_errors=True)

    for f in failures:
        print("  FAIL", f)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
