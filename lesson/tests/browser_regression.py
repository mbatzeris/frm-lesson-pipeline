#!/usr/bin/env python3
"""Learner-path regression in real Chromium, driven by whatever pack the page carries.

A perfect Drill, the mastery actions, one numeric item answered wrong then right, and an exam
submitted with blanks. The suite computes its expectations from the pack it opens, so it can
certify any chapter. A chapter that wants its exact counts pinned (the disputed-exercise total,
a named numeric item, the exam length) puts them in `browser_expectations.json` next to its own
pack — private numbers stay with private data.

Run: python lesson/tests/browser_regression.py
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import two_tab_check as T

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent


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
            ws = json.load(urllib.request.urlopen(
                "http://127.0.0.1:%d/json/version" % _port, timeout=1))["webSocketDebuggerUrl"]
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
    for _ in range(80):
        cur = b.ev(page, CURRENT)
        if cur["id"] == qid:
            return True
        if answer_correct(b, page) is None:
            return False
        next_q(b, page)
    return False


def expectations(key: str) -> dict:
    """A chapter's own pinned numbers, if it has any. Absent for packs that do not need them."""
    for pack_path in sorted((ROOT / "chapters").glob("*/pack.json")):
        try:
            pack = json.loads(pack_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if pack.get("reading", {}).get("key") != key:
            continue
        exp = pack_path.parent / "browser_expectations.json"
        if exp.exists():
            data = json.loads(exp.read_text(encoding="utf-8"))
            print(f"  expectations from {exp.relative_to(ROOT)}")
            return data
    return {}


def main():
    b, page, proc, profile = start()
    failures = []
    try:
        T.bind(b, page)
        key = T.BIND["key"]
        exp = expectations(key)
        objectives = T.BIND["objectives"]

        # --- a perfect Drill, answering every item through the interface
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="practice"]\').click(); 1')
        seen = []
        for _ in range(120):
            cur = answer_correct(b, page)
            if cur is None:
                break
            seen.append(cur["id"])
            if not next_q(b, page):
                break
        b.ev(page, 'Store.go("mastery"); 1')
        counts = b.ev(page, "Store.counts()")
        print(f"  drilled {len(seen)} items; counts={counts}")
        want = exp.get("drill_demonstrated")
        if want is not None:
            if counts["Demonstrated"] != want:
                failures.append(f"perfect drill should demonstrate {want}, got {counts['Demonstrated']}")
        elif counts["Demonstrated"] < 1:
            failures.append("a perfect drill demonstrated no objective at all")

        acts = b.ev(page, """Array.from(document.querySelectorAll("#s-mastery button")).map(x => x.textContent)""")
        if T.BIND.get("apply") and not any("dispute" in a.lower() for a in acts):
            failures.append(f"pack has an Apply stage but Mastery offers no dispute: {acts}")

        # --- the dispute exercise, when the pack ships one
        if b.ev(page, "!!(LESSON.pack.apply && LESSON.pack.apply.dispute)"):
            b.ev(page, """(() => {
              const btn = Array.from(document.querySelectorAll("#s-mastery button"))
                .find(x => /dispute/i.test(x.textContent));
              if (btn) btn.click(); return !!btn; })()""")
            steps = b.ev(page, "LESSON.pack.apply.dispute.steps.length")
            for i in range(steps):
                b.ev(page, f"""(() => {{
                  const btn = document.querySelector('#s-apply [data-step="{i}"]');
                  if (btn && !btn.disabled) btn.click();
                  return !!btn; }})()""")
                time.sleep(0.05)
            b.ev(page, 'Store.go("mastery"); 1')
            after = b.ev(page, "Store.counts()")
            print(f"  after dispute: counts={after}")
            want2 = exp.get("after_dispute")
            if want2 is not None and after["Demonstrated"] != want2:
                failures.append(f"dispute should reach {want2} demonstrated, got {after['Demonstrated']}")
            if want2 is None and after["Demonstrated"] < counts["Demonstrated"]:
                failures.append("the dispute exercise lost demonstrated objectives")
        else:
            print("  N/A  dispute exercise: this pack ships no Apply stage")

        # --- one numeric item, answered wrong then right
        numeric_id = exp.get("numeric_item")
        if numeric_id and not b.ev(page, f"!!LESSON.pack.items.find(i => i.id === {json.dumps(numeric_id)})"):
            failures.append(f"expectations name {numeric_id} but the pack has no such item")
            numeric_id = None
        if numeric_id is None:
            probe = b.ev(page, """(() => {
              const it = LESSON.pack.items.find(i => i.answer && i.answer.kind === "numeric");
              return it ? {id: it.id, value: String(it.answer.value)} : null; })()""")
            numeric_id = probe["id"] if probe else None
        if numeric_id is None:
            print("  N/A  numeric entry: this pack has no numeric-answer item")
        elif not goto_question(b, page, numeric_id):
            failures.append(f"could not reach {numeric_id}")
        else:
            right = b.ev(page, f"""(() => {{
              const it = LESSON.pack.items.find(i => i.id === {json.dumps(numeric_id)});
              return String(it.answer.value); }})()""")
            wrong_val = exp.get("numeric_wrong") or str(int(float(right)) + 1111)
            wrong = b.ev(page, f"""(() => {{
              const el = document.querySelector("#drillInput");
              el.value = {json.dumps(str(wrong_val))};
              document.querySelector("#drillSubmit").click();
              const fb = document.querySelector("#s-drill").innerText;
              return {{trap: /Trap/i.test(fb), wrong: /Not correct/i.test(fb),
                text: fb.replace(/\\s+/g, " ").slice(0, 400)}}; }})()""")
            if not (wrong["trap"] and wrong["wrong"]):
                failures.append(f"{wrong_val} was not marked wrong with the trap explanation")
            print(f"  {numeric_id} with {wrong_val}:", wrong["text"][:160])
            if not goto_question(b, page, numeric_id):
                failures.append(f"could not reach {numeric_id} the second time")
            else:
                ok = b.ev(page, f"""(() => {{
                  const el = document.querySelector("#drillInput");
                  el.value = {json.dumps(right)};
                  document.querySelector("#drillSubmit").click();
                  return {{correct: /Correct/.test(document.querySelector("#s-drill").innerText),
                    text: document.querySelector("#s-drill").innerText.replace(/\\s+/g, " ").slice(0, 200)}}; }})()""")
                if not ok["correct"]:
                    failures.append(f"{right} was not accepted ({ok['text'][:80]})")
                print(f"  {numeric_id} with {right}:", ok["text"][:120])

        # --- an exam with one answer and the rest blank
        fresh(b, page)
        settle(b, page)
        before = b.ev(page, f"{T.STORED}.attempts.length")
        b.ev(page, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
        queue_len = b.ev(page, """(() => { const d = App.state.session &&
          (App.state.session.run || Object.values(App.state.session.drafts || {})[0]);
          return d && d.queue ? d.queue.length : null; })()""")
        answer_correct(b, page)
        for _ in range(120):
            if not next_q(b, page):
                break
        res = b.ev(page, 'document.querySelector("#s-drill").innerText')
        settle(b, page)
        after = b.ev(page, f"{T.STORED}.attempts.length")
        m3 = re.search(r"Result:\s*(\d+)\s*/\s*(\d+)", res)
        print("  exam result:", m3.group(0) if m3 else res[:60], "rows +", after - before)
        total = exp.get("exam_total") or queue_len
        answered = int(m3.group(1)) if m3 else None
        if not m3:
            failures.append("no exam result was rendered")
        else:
            if total and int(m3.group(2)) != int(total):
                failures.append(f"exam should contain {total} questions, rendered {m3.group(2)}")
            if answered != 1:
                failures.append(f"one answered question should score 1, scored {answered}")
            if after - before != 1:
                failures.append(f"one answered question should store 1 row, stored {after - before}")
        # --- the review queue spends its slots on credit the learner still needs: a distinct
        # missing subskill, and an item that can actually earn it (application objectives only
        # award credit through application items). Computed from the pack, not from fixed ids.
        queue = b.ev(page, """(() => {
          const out = [];
          LESSON.pack.objectives.forEach(function (o) {
            if (!o.application) return;
            const items = LESSON.pack.items.filter(i => i.objective === o.id);
            const sids = (o.subskills || []).map(s => s.id);
            if (sids.length < 2) return;
            const seedFor = function (keep) {
              return sids.slice(0, keep).map(function (sid, n) {
                const it = items.find(i => i.applied === true && (i.subskills || []).indexOf(sid) !== -1);
                return it ? {attempt_id: "seed-" + sid, question_id: it.id, objective_id: o.id,
                  subskills: [sid], correct: true, mode: "practice", fresh: true, applied: true,
                  case_id: "seed-case-" + n, local_date: "2026-12-01",
                  ts: "2026-12-01T09:0" + n + ":00.000Z"} : null;
              }).filter(Boolean);
            };
            const pick = function (rows) {
              return FRMCore.pickReviewItems(o, LESSON.pack.items, rows, "2026-12-02", 2);
            };
            const none = pick([]);
            const one = pick(seedFor(sids.length - 1));
            const gap = sids.slice(sids.length - 1);
            out.push({
              objective: o.id, missing: FRMCore.missingSubskills(o, []),
              none: none.map(i => ({id: i.id, applied: !!i.applied, skills: i.subskills || []})),
              one: one.map(i => ({id: i.id, applied: !!i.applied, skills: i.subskills || []})),
              gap: gap
            });
          });
          return out;
        })()""") or []
        for row in queue:
            picked = row["none"][:2]
            covered = {s for it in picked for s in it["skills"] if s in row["missing"]}
            if len(row["missing"]) >= 2 and len(covered) < min(2, len(picked)):
                failures.append(
                    f"{row['objective']}: the queue repeated a subskill — picked {[i['id'] for i in picked]}")
            late = row["one"]
            if any(not i["applied"] for i in late):
                failures.append(
                    f"{row['objective']}: queued an item that cannot earn application credit — {[i['id'] for i in late]}")
            if late and not any(set(i["skills"]) & set(row["gap"]) for i in late):
                failures.append(
                    f"{row['objective']}: the queue ignores the subskill still missing ({row['gap']}) — "
                    f"{[i['id'] for i in late]}")
        if queue:
            print(f"  review queue checked on {len(queue)} application objective(s)")
        else:
            print("  N/A  review queue: this pack has no application objective with two subskills")

        # --- Athens midnight while the page stays open: no reload, no navigation
        b.ev(page, 'Store.go("drill"); 1')
        b.ev(page, "(() => { const s = document.querySelector('[data-start=\"practice\"]'); if (s) s.click(); return 1; })()")
        answered = answer_correct(b, page)
        b.ev(page, 'Store.go("mastery"); 1')
        view = """(() => ({today: App.today,
            overdue: LESSON.pack.objectives.filter(o => Store.reviewOf(o).overdue).map(o => o.id),
            review: !!document.querySelector("#startReview"),
            stage: (App.state.session || {}).stage,
            sentinel: window.__stay || 0}))()"""
        before = b.ev(page, "window.__stay = 7; " + view)
        b.ev(page, """(() => {
          const Real = Date, shift = 24 * 3600 * 1000;
          function Fake() {
            if (!arguments.length) return new Real(Real.now() + shift);
            const a = Array.prototype.slice.call(arguments);
            return new (Function.prototype.bind.apply(Real, [null].concat(a)))();
          }
          Fake.prototype = Real.prototype;
          Fake.now = function () { return Real.now() + shift; };
          Fake.parse = Real.parse; Fake.UTC = Real.UTC;
          window.Date = Fake; return 1; })()""")
        after = before
        for _ in range(20):                     # the page has to notice by itself
            time.sleep(0.5)
            after = b.ev(page, view)
            if after["today"] != before["today"]:
                break
        ok_midnight = (after["today"] != before["today"]
                       and after["sentinel"] == 7 and after["stage"] == before["stage"]
                       and len(after["overdue"]) > len(before["overdue"]))
        if ok_midnight:
            print("  ok  the due state follows Athens midnight with the page left open")
        else:
            failures.append(
                "the page did not follow Athens midnight with the page left open: "
                f"before={before['today']} overdue={before['overdue']} → "
                f"after={after['today']} overdue={after['overdue']} reloaded={after['sentinel'] != 7}")

        # --- an answer keeps the local date it was committed on, even after midnight.
        # This is the same commit path an exam answer takes: record() stamps the row with
        # the day the answer is committed, not with the day the run was opened.
        b.ev(page, """(() => { const it = LESSON.pack.items[0];
          const key = it.correct_answer != null ? it.correct_answer : String(it.answer.value);
          Store.record(it, key, {mode: "practice", applied: false, correct: true}); return 1; })()""")
        time.sleep(0.4)
        days = b.ev(page, "(App.state.attempts || []).map(a => a.local_date)") or []
        today_rows = [d for d in days if d == after["today"]]
        older_rows = [d for d in days if d == before["today"]]
        ok_date = bool(today_rows) and bool(older_rows) and after["today"] != before["today"]
        if ok_date:
            print(f"  ok  an answer keeps the local date it was committed on "
                  f"({len(today_rows)} on {after['today']}, {len(older_rows)} still on {before['today']})")
        else:
            failures.append(
                "an answer did not keep the local date it was committed on: "
                f"days={sorted(set(days))} page day={after['today']}")

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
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
