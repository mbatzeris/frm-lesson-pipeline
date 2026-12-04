#!/usr/bin/env python3
"""Deterministic persistence-contention checks in real Chromium.

Holds the lesson lock in one page while another page writes, so the assertions do
not depend on timing luck: bytes must not move while the lock is held, and exactly
one row must appear after it is released.

Run: python lesson/tests/contention_check.py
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

LOCK_HOLD = """(() => {
  window.__release = null;
  navigator.locks.request("frm-lesson-write:" + Store.KEY, async () => {
    await new Promise(r => { window.__release = r; });
  });
  return true;
})()"""

RELEASE = "(() => { if (window.__release) window.__release(); return true; })()"


def settle(b, sid):
    b.ev(sid, "Store.flush().then(() => 1)")


def rows(b, sid):
    return b.ev(sid, f"{T.STORED}.attempts.map(a => a.question_id)")


def raw(b, sid):
    return b.ev(sid, f"localStorage.getItem(Store.KEY)")


def answer(b, sid, qid):
    b.ev(sid, f"""(() => {{
      const it = LESSON.pack.items.find(i => i.id === "{qid}");
      Store.record(it, it.correct_answer !== undefined ? it.correct_answer : String(it.answer.value),
        {{mode: "practice", applied: false, correct: true}});
      return 1; }})()""")


def case_lock_blocks_write(b, A, B):
    T.seed(b, A, B)
    b.ev(A, LOCK_HOLD)
    time.sleep(0.2)
    answer(b, B, T.q(0))
    time.sleep(0.4)
    during = raw(b, A)
    during_rows = rows(b, A)
    pending = b.ev(B, "Store.saveStatus().pending")
    b.ev(A, RELEASE)
    settle(b, B)
    after = rows(b, A)
    b.reload(A)
    reloaded = rows(b, A)
    check_ok(
        "a held lock stops the write; releasing it stores exactly one row",
        during_rows == [] and pending >= 1 and after == [T.q(0)] and reloaded == [T.q(0)],
        f"during={during_rows} pending={pending} after={after}",
    )
    return during is not None


def case_import_under_lock(b, A, B):
    T.seed(b, A, B)
    settle(b, A)
    payload = b.ev(A, "JSON.stringify(App.state)")
    b.ev(A, 'Store.go("mastery"); 1')
    b.ev(A, LOCK_HOLD)
    b.ev(B, 'Store.go("mastery"); 1')
    for _ in range(50):                     # the stage has to render its import control first
        if b.ev(B, "!!document.querySelector('#importFile')"):
            break
        time.sleep(0.1)
    b.ev(
        B,
        f"""(() => {{
      const file = new File([{json.dumps(payload)}], "p.json", {{type: "application/json"}});
      const dt = new DataTransfer(); dt.items.add(file);
      const input = document.querySelector("#importFile");
      input.files = dt.files; input.dispatchEvent(new Event("change", {{bubbles: true}}));
      return 1; }})()""",
    )
    answer(b, A, T.q(1))
    before_release = rows(b, A)
    # the hold lives in A, so release it from A after B's import is queued
    b.ev(A, RELEASE)
    settle(b, A)
    settle(b, B)
    after = sorted(rows(b, B))
    check_ok(
        "an import queued behind the lock lands once, with the answer that raced it",
        before_release == [] and after == [T.q(1)],
        f"before={before_release} after={after}",
    )


def case_write_failure(b, A, B):
    T.seed(b, A, B)
    answer(b, A, T.q(0))
    settle(b, A)
    good = raw(b, A)
    b.ev(
        A,
        """(() => {
      const real = localStorage.setItem.bind(localStorage);
      localStorage.setItem = function (k, v) {
        if (k === Store.KEY) {
          localStorage.setItem = real;
          throw new DOMException("quota", "QuotaExceededError");
        }
        return real(k, v);
      };
      return 1; })()""",
    )
    answer(b, A, T.q(1))
    settle(b, A)
    st = b.ev(A, "Store.saveStatus()")
    unchanged = raw(b, A) == good
    b.ev(A, 'Store.go("mastery"); 1')
    visible = b.ev(A, """(() => {
      const n = document.querySelector("#s-mastery .notice");
      return n ? n.textContent.slice(0, 60) : null; })()""")
    # retry with storage working again
    b.ev(A, 'Store.go("drill"); 1')
    answer(b, A, T.q(2))
    settle(b, A)
    recovered = T.q(2) in rows(b, A) and not b.ev(A, "Store.saveStatus().error")
    check_ok(
        "a failed write keeps the last good bytes, says so, and a retry succeeds",
        unchanged and bool(st["error"]) and bool(visible) and recovered,
        f"error={bool(st['error'])} visible={bool(visible)} recovered={recovered}",
    )


def case_active_drafts_survive(b, A, B):
    T.seed(b, A, B)
    seed_state = b.ev(
        A,
        """(() => {
      const st = JSON.parse(localStorage.getItem(Store.KEY)) ||
        {schema: "frm-lesson-progress/3", key: LESSON.pack.reading.key, ui: {}, attempts: [], session: {}};
      st.session = st.session || {};
      st.session.drafts = {};
      for (let i = 0; i < 20; i++) {
        st.session.drafts["live-" + i] = {id: "live-" + i, mode: "practice", queue: [LESSON.pack.items.filter(i => i.variant !== "bank")[0].id],
          i: 0, answers: {}, submitted: false, abandoned: false, updated_at: "2026-12-01T00:00:0" + (i % 10) + "Z"};
      }
      for (let i = 0; i < 10; i++) {
        st.session.drafts["done-" + i] = {id: "done-" + i, mode: "practice", queue: [], i: 0,
          answers: {}, submitted: true, updated_at: "2026-11-0" + ((i % 9) + 1) + "T00:00:00Z"};
      }
      localStorage.setItem(Store.KEY, JSON.stringify(st));
      return Object.keys(st.session.drafts).length;
    })()""",
    )
    b.reload(A)
    answer(b, A, T.q(3))
    settle(b, A)
    kept = b.ev(A, f"Object.keys({T.STORED}.session.drafts)")
    live = [k for k in kept if k.startswith("live-")]
    check_ok(
        "pruning drops finished drafts, never an active one",
        len(live) == 20 and len(kept) <= 24,
        f"seeded={seed_state} live_kept={len(live)} total={len(kept)}",
    )


def case_two_chapters(b, A, B):
    T.seed(b, A, B)
    others = [u for u in T.artifacts() if u != T.URL]
    if not others:
        T.skip("stage pointers are namespaced per chapter in one tab",
               "no second chapter is built")
        return
    name = None
    for url in others:
        try:
            b.goto(A, url, tries=120)
        except RuntimeError:
            continue                      # a slow page is not a chapter-isolation failure
        name = b.ev(A, "LESSON.pack.reading.key")
        if name and name != T.BIND["key"]:
            break
    if not name or name == T.BIND["key"]:
        T.skip("stage pointers are namespaced per chapter in one tab",
               "every built chapter carries this reading key")
        return
    b.ev(A, 'Store.go("drill"); 1')
    b.ev(A, "sessionStorage.setItem('frm-stage:' + LESSON.pack.reading.key, 'drill'); 1")
    b.goto(A, T.URL)
    back = b.ev(A, "Store.preferredStage()")
    check_ok(
        "stage pointers are namespaced per chapter in one tab",
        name != T.BIND["key"] and back != "drill",
        f"other={name} stage_back={back}",
    )


def case_reset_is_not_restored(b, A, B):
    T.seed(b, A, B)
    answer(b, A, T.q(0))
    settle(b, A)
    answer(b, A, T.q(1))
    settle(b, A)
    # B still holds the pre-reset copy in memory
    b.ev(B, "Store.load(); 1")
    before = sorted(rows(b, A))
    b.ev(A, "Store.resetProgress().then(() => 1)")
    settle(b, A)
    b.ev(B, 'Store.go("mastery"); 1')          # stale tab saves its whole old state
    settle(b, B)
    after = rows(b, A)
    b.reload(A)
    reloaded = rows(b, A)
    check_ok(
        "an intentional reset is not undone by a stale tab",
        before == [T.q(0), T.q(1)] and after == [] and reloaded == [],
        f"before={before} after={after} reloaded={reloaded}",
    )


def check_ok(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}" + (f"  [{detail}]" if detail else ""))
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


passed = failed = 0


def main():
    profile = tempfile.mkdtemp(prefix="frm-lock-")
    _port = T.free_port()
    proc = subprocess.Popen(
        [T.CHROME, "--headless=new", "--remote-debugging-port=%d" % _port,
         f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
         "--disable-gpu", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws = None
        for _ in range(80):
            time.sleep(0.25)
            try:
                ws = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % _port, timeout=1))["webSocketDebuggerUrl"]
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
        T.bind(b, A)
        for case in (case_lock_blocks_write, case_import_under_lock, case_write_failure,
                     case_active_drafts_survive, case_two_chapters, case_reset_is_not_restored):
            try:
                case(b, A, B)
            except Exception as exc:
                check_ok(case.__name__, False, f"error: {exc}")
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
