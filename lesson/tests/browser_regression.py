#!/usr/bin/env python3
"""Learner-path regression in real Chromium: a perfect Drill, the 35.f dispute,
Q20's two answers, and an exam with blanks.

Run: python lesson/tests/browser_regression.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import two_tab_check as T


def start():
    profile = tempfile.mkdtemp(prefix="frm-reg-")
    _port = T.free_port()
    proc = subprocess.Popen(
        [T.CHROME, "--headless=new", "--remote-debugging-port=%d" % _port,
         f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
         "--disable-gpu", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ws = None
    for _ in range(80):
        time.sleep(0.25)
        try:
            ws = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % _port, timeout=1))["webSocketDebuggerUrl"]
            break
        except Exception:
            continue
    b = T.Browser(ws)
    page = b.page()
    b.goto(page)
    b.ev(page, "localStorage.clear(); sessionStorage.clear(); 1")
    b.reload(page)
    return b, page, proc, profile


CURRENT = """(() => {
  const stem = (document.querySelector("#s-drill .q-stem") || {}).textContent || "";
  const norm = s => s.replace(/\\s+/g, " ").trim();
  const it = LESSON.pack.items.find(i => norm(i.stem) === norm(stem));
  const kicker = (document.querySelector("#s-drill .kicker") || {}).textContent || "";
  if (!it) return {id: null, kicker: kicker};
  const numeric = !!(it.answer && it.answer.kind === "numeric");
  let idx = -1;
  if (!numeric) {
    // options are shown in a shuffled order: match on the wording, not the letter
    const wanted = it.options[it.correct_answer].replace(/\\s+/g, " ").trim();
    idx = Array.from(document.querySelectorAll("#s-drill .opt")).findIndex(o =>
      o.textContent.replace(/^[A-D]\\s*/, "").replace(/\\s+/g, " ").trim().slice(0, 40) ===
      wanted.slice(0, 40));
  }
  return {id: it.id, numeric: numeric, index: idx,
    key: numeric ? String(it.answer.value) : it.correct_answer, kicker: kicker};
})()"""


def answer_correct(b, page):
    cur = b.ev(page, CURRENT)
    if not cur or not cur["id"]:
        return None
    if cur["numeric"]:
        b.ev(page, f"""(() => {{
          const el = document.querySelector("#drillInput");
          el.value = {json.dumps(cur["key"])};
          document.querySelector("#drillSubmit").click(); return 1; }})()""")
    else:
        b.ev(page, f"""document.querySelectorAll("#s-drill .opt")[{cur["index"]}].click(); 1""")
    return cur


def next_q(b, page):
    return b.ev(page, """(() => { const n = document.querySelector("#drillNext");
      if (n) { n.click(); return true; } return false; })()""")


def settle(b, page):
    b.ev(page, "Store.flush().then(() => 1)")


def fresh(b, page):
    # a write queued behind the Web Lock can land just after a clear; let it settle
    settle(b, page)
    b.ev(page, "localStorage.clear(); sessionStorage.clear(); 1")
    time.sleep(0.3)
    b.ev(page, "localStorage.clear(); sessionStorage.clear(); 1")
    b.reload(page)


def goto_question(b, page, qid):
    fresh(b, page)
    b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="practice"]\').click(); 1')
    for _ in range(60):
        cur = b.ev(page, CURRENT)
        if cur["id"] == qid:
            return True
        if answer_correct(b, page) is None:
            return False
        next_q(b, page)
    return False


def mastery_text(b, page):
    b.ev(page, 'Store.go("mastery"); 1')
    return b.ev(page, 'document.querySelector("#s-mastery").innerText')


def main():
    b, page, proc, profile = start()
    failures = []
    try:
        # --- a perfect Drill, answering every item through the interface
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="practice"]\').click(); 1')
        seen = []
        for _ in range(60):
            cur = answer_correct(b, page)
            if cur is None:
                break
            seen.append(cur["id"])
            if not next_q(b, page):
                break
        b.ev(page, 'Store.go("mastery"); 1')
        counts = b.ev(page, "Store.counts()")
        print(f"  drilled {len(seen)} items; counts={counts}")
        if counts["Demonstrated"] != 10:
            failures.append(f"perfect drill should demonstrate 10 objectives, got {counts['Demonstrated']}")
        acts = b.ev(page, """Array.from(document.querySelectorAll("#s-mastery button")).map(x => x.textContent)""")
        if not any("dispute" in a.lower() for a in acts):
            failures.append(f"no dispute-exercise action on Mastery: {acts}")

        # --- 35.f through the dispute exercise
        b.ev(page, """(() => {
          const btn = Array.from(document.querySelectorAll("#s-mastery button"))
            .find(x => /dispute/i.test(x.textContent));
          if (btn) btn.click(); return !!btn; })()""")
        steps = b.ev(page, "LESSON.pack.apply.dispute.steps.length")
        for i in range(steps):
            b.ev(page, f"""(() => {{
              const b = document.querySelector('#s-apply [data-step="{i}"]');
              if (b && !b.disabled) b.click();
              return !!b; }})()""")
            time.sleep(0.05)
        b.ev(page, 'Store.go("mastery"); 1')
        counts2 = b.ev(page, "Store.counts()")
        print(f"  after dispute: counts={counts2}")
        if counts2["Demonstrated"] != 11:
            failures.append(f"dispute should reach 11 demonstrated, got {counts2['Demonstrated']}")

        # --- Q20 rejects 680,000 and accepts 980,000
        if not goto_question(b, page, "R35-Q20"):
            failures.append("could not reach Q20")
        else:
            wrong = b.ev(page, """(() => {
              const el = document.querySelector("#drillInput");
              el.value = "680000"; document.querySelector("#drillSubmit").click();
              const fb = document.querySelector("#s-drill").innerText;
              return {trap: /Trap/i.test(fb), wrong: /Not correct/i.test(fb),
                text: fb.replace(/\\s+/g, " ").slice(0, 400)}; })()""")
            if not (wrong["trap"] and wrong["wrong"]):
                failures.append("680,000 was not marked wrong with the trap explanation")
            print("  Q20 with 680,000:", wrong["text"][:200])
        if not goto_question(b, page, "R35-Q20"):
            failures.append("could not reach Q20 the second time")
        else:
            ok980 = b.ev(page, """(() => {
              const el = document.querySelector("#drillInput");
              el.value = "980000"; document.querySelector("#drillSubmit").click();
              return {correct: /Correct/.test(document.querySelector("#s-drill").innerText),
                text: document.querySelector("#s-drill").innerText.replace(/\\s+/g, " ").slice(0, 200)}; })()""")
            if not ok980["correct"]:
                failures.append(f"980,000 was not accepted ({ok980['text'][:80]})")
            print("  Q20 with 980,000:", ok980["text"][:120])

        # --- an exam with one answer and the rest blank
        fresh(b, page)
        settle(b, page)
        before = b.ev(page, f"{T.STORED}.attempts.length")
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
        answer_correct(b, page)
        for _ in range(40):
            if not next_q(b, page):
                break
        res = b.ev(page, 'document.querySelector("#s-drill").innerText')
        settle(b, page)
        after = b.ev(page, f"{T.STORED}.attempts.length")
        m3 = re.search(r"Result:\s*(\d+)\s*/\s*(\d+)", res)
        print("  exam result:", m3.group(0) if m3 else res[:60], "rows +", after - before)
        if not (m3 and m3.group(2) == "23" and m3.group(1) == "1" and after - before == 1):
            failures.append(f"blank exam: {m3.group(0) if m3 else '?'}, rows +{after - before}")
    finally:
        try:
            proc.terminate(); proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)

    if failures:
        for f in failures:
            print("  FAIL", f)
        print(f"\n{len(failures)} regression failure(s)")
        return 1
    print("\nall learner-path regressions passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
