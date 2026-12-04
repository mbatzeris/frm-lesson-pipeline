#!/usr/bin/env python3
"""Persistence defects that a merge alone does not catch — pack-agnostic.

  1. A reset must be durable: after `Store.resetProgress()` resolves, the stored profile
     has no attempts and no drafts, and a stale tab cannot put either back.
  2. A stale tab that edits a pre-reset exam must not resurrect it, even though the edit
     gives the draft a fresh updated_at.
  3. A successful retry must not persist the previous save_error.

Every case works from `LESSON.pack.items`, so the same file runs against any chapter:

    LESSON_URL=http://127.0.0.1:8765/r35-collateral/<file>.html python lesson/tests/persistence_check.py
    LESSON_URL=http://127.0.0.1:8765/fixture-two-objectives/<file>.html python lesson/tests/persistence_check.py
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

RECORD = """(() => {
  const items = LESSON.pack.items;
  const it = items.find(i => i.check && i.check.result !== undefined) || items[0];
  const val = (it.check && it.check.result !== undefined) ? it.check.result
    : (it.correct_answer !== undefined ? it.correct_answer : String(it.answer.value));
  Store.record(it, val, { mode: "practice", applied: false, correct: true });
  return it.id; })()"""

DRAFT = """(() => {
  const it = LESSON.pack.items[0];
  const id = "run-exam-" + Date.now().toString(36);
  Store.saveDraft({ id: id, mode: "exam", queue: [it.id], i: 0,
    startedAt: new Date().toISOString(), answers: {}, submitted: false,
    retry: false, feedback: null, orders: {} });
  return id; })()"""

PROFILE = """(() => {
  const raw = localStorage.getItem(Store.KEY);
  if (!raw) return { attempts: 0, drafts: 0, ui: {} };
  const p = JSON.parse(raw);
  return { attempts: (p.attempts || []).length,
           drafts: Object.keys((p.session && p.session.drafts) || {}).length,
           reset_at: p.reset_at || null, ui: p.ui || {} }; })()"""


def settle(b, sid):
    b.ev(sid, "Store.flush().then(() => 1)")


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}" + (f"  [{detail}]" if detail else ""))
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


passed = failed = 0


def case_reset_is_durable(b, A, B):
    T.seed(b, A, B)
    item = b.ev(A, RECORD)
    run = b.ev(A, DRAFT)
    settle(b, A)
    b.ev(B, "Store.load(); 1")                      # B now holds the pre-reset copy
    before = b.ev(A, PROFILE)
    b.ev(A, "Store.resetProgress().then(() => 1)")  # waits for the commit
    after = b.ev(A, PROFILE)                        # inspected before any other save
    b.reload(A)
    reloaded = b.ev(A, PROFILE)
    check("a reset stores no attempts and no drafts",
          after["attempts"] == 0 and after["drafts"] == 0 and reloaded["attempts"] == 0
          and reloaded["drafts"] == 0,
          f"before={before['attempts']}/{before['drafts']} "
          f"after={after['attempts']}/{after['drafts']} reload={reloaded['attempts']}/{reloaded['drafts']}")

    b.ev(B, 'Store.go("mastery"); 1')               # stale tab writes its old state
    settle(b, B)
    stale = b.ev(A, PROFILE)
    check("a stale tab cannot put a reset profile back",
          stale["attempts"] == 0 and stale["drafts"] == 0,
          f"attempts={stale['attempts']} drafts={stale['drafts']} item={item} run={run}")


def case_pre_reset_exam_is_not_resurrected(b, A, B):
    T.seed(b, A, B)
    b.ev(A, RECORD)
    run = b.ev(A, DRAFT)
    settle(b, A)
    b.ev(B, "Store.load(); 1")
    b.ev(A, "Store.resetProgress().then(() => 1)")
    # B edits the exam it still holds: the edit is newer than the reset, the run is not
    b.ev(B, f"""(() => {{
      const key = "frm-active-run:" + LESSON.pack.reading.key;
      sessionStorage.setItem(key, "{run}");
      const d = App.state.session.drafts["{run}"];
      d.answers[{json.dumps(b.ev(B, "LESSON.pack.items[0].id"))}] = {{ value: "x", ts: new Date().toISOString() }};
      Store.saveDraft(d);
      return true; }})()""")
    settle(b, B)
    stored = b.ev(A, PROFILE)
    check("editing a pre-reset exam does not bring it back",
          stored["drafts"] == 0 and stored["attempts"] == 0,
          f"drafts={stored['drafts']} attempts={stored['attempts']}")


def case_retry_does_not_store_the_error(b, A, B):
    T.seed(b, A, B)
    b.ev(A, RECORD)
    settle(b, A)
    b.ev(A, """(() => {
      const real = localStorage.setItem.bind(localStorage);
      window.__restoreSet = () => { localStorage.setItem = real; };
      localStorage.setItem = function (k, v) {
        if (k === Store.KEY) throw new DOMException("quota", "QuotaExceededError");
        return real(k, v);
      };
      return 1; })()""")
    b.ev(A, "(() => { const it = LESSON.pack.items[LESSON.pack.items.length - 1]; return 1; })()")
    b.ev(A, "Store.save().then(() => 1)")
    failed_state = b.ev(A, "Store.saveStatus()")
    b.ev(A, "window.__restoreSet(); 1")
    b.ev(A, "Store.save().then(() => 1)")            # retry, await success
    ok_state = b.ev(A, "Store.saveStatus()")
    stored = b.ev(A, PROFILE)
    b.reload(A)
    reloaded = b.ev(A, PROFILE)
    in_memory = b.ev(A, "App.state.attempts.length")
    clean = ("save_error" not in stored["ui"]) and ("save_error_at" not in stored["ui"])
    clean_reload = ("save_error" not in reloaded["ui"]) and ("save_error_at" not in reloaded["ui"])
    check("a successful retry persists the answer once and no error",
          bool(failed_state["error"]) and not ok_state["error"] and stored["attempts"] == 1
          and reloaded["attempts"] == 1 and in_memory == 1 and clean and clean_reload,
          f"failed_error={bool(failed_state['error'])} ok_error={bool(ok_state['error'])} "
          f"attempts={stored['attempts']}/{reloaded['attempts']} ui={sorted(stored['ui'].keys())}")


def main():
    profile = tempfile.mkdtemp(prefix="frm-persist-")
    _port = T.free_port()
    proc = subprocess.Popen(
        [T.CHROME, "--headless=new", "--remote-debugging-port=%d" % _port,
         f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
         "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws = None
        for _ in range(60):
            time.sleep(0.25)
            try:
                ws = json.load(urllib.request.urlopen("http://127.0.0.1:%d" % _port + "/json/version", timeout=1))["webSocketDebuggerUrl"]
                break
            except Exception:
                continue
        if not ws:
            print("SKIP  Chrome did not expose a debugging port")
            return 0
        b = T.Browser(ws)
        A, B = b.page(), b.page()
        for sid in (A, B):
            b.goto(sid)
        print(f"  pack {b.ev(A, 'LESSON.pack.reading.key')} · {b.ev(A, 'LESSON.pack.items.length')} items")
        for case in (case_reset_is_durable, case_pre_reset_exam_is_not_resurrected,
                     case_retry_does_not_store_the_error):
            try:
                case(b, A, B)
            except Exception as exc:
                check(case.__name__, False, f"error: {exc}")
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
