#!/usr/bin/env python3
"""Two-tab persistence checks in real Chromium.

Launches its own headless Chrome profile, opens two pages on the same origin,
and drives them over CDP with separate sessions. Each case seeds fresh storage
and asserts what is actually stored, not what a tab believes.

Run: python lesson/tests/two_tab_check.py
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

try:
    from websockets.sync.client import connect
except ImportError:  # pragma: no cover
    print("SKIP  websockets is not installed")
    sys.exit(0)

CHROME = os.environ.get(
    "CHROME", r"C:/Program Files/Google/Chrome/Application/chrome.exe"
)
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
PORT = int(os.environ.get("CDP_PORT", "9333"))


def free_port():
    """A port no other run is holding: a leaked Chrome on a fixed port would
    silently serve the previous suite's page, and its state, to this one."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p
URL = os.environ.get(
    "LESSON_URL",
    "http://127.0.0.1:8765/r35-collateral/B2-C17-Margin-Collateral-and-Settlement.html",
)
KEY = "frm2-lesson-progress"  # only used to read storage generically

passed = failed = skipped = 0


class Browser:
    def __init__(self, ws_url):
        self.ws = connect(ws_url, max_size=None)
        self.n = 0
        self.sessions = {}
        self.events = []

    def send(self, method, session=None, **params):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        while True:
            got = json.loads(self.ws.recv())
            if got.get("id") == self.n:
                if "error" in got:
                    raise RuntimeError(f"{method}: {got['error']}")
                return got.get("result", {})
            self.events.append(got)

    def page(self):
        target = self.send("Target.createTarget", url="about:blank")["targetId"]
        sid = self.send("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        self.send("Page.enable", session=sid)
        return sid

    def ev(self, sid, expression):
        r = self.send(
            "Runtime.evaluate",
            session=sid,
            expression=expression,
            returnByValue=True,
            awaitPromise=True,
        )
        if "exceptionDetails" in r:
            det = r["exceptionDetails"]
            raise RuntimeError(
                (det.get("exception") or {}).get("description") or det.get("text") or str(det)
            )
        return r.get("result", {}).get("value")

    def goto(self, sid, url=URL, tries=60):
        self.send("Page.navigate", session=sid, url=url)
        for _ in range(tries):
            time.sleep(0.1)
            try:
                if self.ev(sid, "document.readyState === 'complete' && !!window.LESSON"):
                    return
            except RuntimeError:
                pass
        raise RuntimeError("page did not finish loading")

    def reload(self, sid):
        self.send("Page.reload", session=sid)
        for _ in range(60):
            time.sleep(0.1)
            try:
                if self.ev(sid, "document.readyState === 'complete' && !!window.LESSON"):
                    return
            except RuntimeError:
                pass
        raise RuntimeError("reload did not finish")


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}" + (f"  [{detail}]" if detail else ""))
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


def skip(name, why):
    """A case this pack cannot exercise. Printed, never counted as a pass."""
    global skipped
    skipped += 1
    print(f"  N/A  {name}  [{why}]")


STORED = "JSON.parse(localStorage.getItem(Store.KEY))"


def settle(b, sid):
    """Wait until every write this tab queued has finished."""
    b.ev(sid, "Store.flush().then(() => 1)")


def seed(b, A, B):
    # the two tabs must agree on which chapter they are serving before anything is seeded:
    # progress written against one reading key must never be read by another chapter's page
    ka, kb = b.ev(A, "LESSON.pack.reading.key"), b.ev(B, "LESSON.pack.reading.key")
    if ka != kb:
        raise RuntimeError(f"the two tabs serve different packs: {ka} / {kb}")
    if BIND.get("key") and ka != BIND["key"]:
        raise RuntimeError(f"page changed packs under the test: bound {BIND['key']}, serving {ka}")
    for sid in (A, B):
        settle(b, sid)
        b.ev(sid, "localStorage.clear(); sessionStorage.clear(); 1")
    # a save queued behind the lock can land just after the clear: clear again, then reload
    time.sleep(0.3)
    for sid in (A, B):
        b.ev(sid, "localStorage.clear(); sessionStorage.clear(); 1")
    b.reload(A)
    b.reload(B)



def rows(b, sid):
    return b.ev(sid, f"{STORED}.attempts.map(a => a.question_id)")


# --- pack bindings ------------------------------------------------------------------------
# Nothing below names an item id. Every case asks the opened page what it can do and picks a
# real item from that pack, so the same suite certifies any chapter instead of only the one it
# was written against.
BIND: dict = {}


def bind(b, sid):
    info = b.ev(sid, """(() => {
      const p = LESSON.pack;
      return {
        key: p.reading.key,
        stages: (p.stages || []).map(s => s.id),
        apply: !!p.apply,
        objectives: p.objectives.map(o => o.id),
        items: p.items.map(i => ({
          id: i.id, variant: i.variant, objective: i.objective,
          subskills: i.subskills || [], version: i.version || 1,
          numeric: !!(i.answer && typeof i.answer.value !== 'undefined' && i.answer.value !== null),
        })),
      };
    })()""")
    drill = [i for i in info["items"] if i["variant"] in ("initial", "review")]
    numeric = [i for i in info["items"] if i["numeric"]]
    revised = [i for i in info["items"] if i["version"] > 1]
    BIND.clear()
    BIND.update({
        "key": info["key"],
        "stages": info["stages"],
        "apply": info["apply"],
        "objectives": info["objectives"],
        "drill": [i["id"] for i in drill],
        "numeric": [i["id"] for i in numeric],
        "revised": revised,
        "versions": {i["id"]: i["version"] for i in info["items"]},
        "live": [i["id"] for i in info["items"] if i["version"] <= 1][:2],
        "first": drill[0] if drill else None,
        "first_obj": drill[0]["objective"] if drill else (info["objectives"] or [None])[0],
        "first_skills": drill[0]["subskills"] if drill else [],
    })
    if len(drill) < 4:
        raise RuntimeError(f"{info['key']}: needs at least four drill items, found {len(drill)}")
    BIND["q"] = [i["id"] for i in drill[:6]]
    return BIND


def artifacts():
    """Every built chapter page under outputs/, as URLs on the same origin."""
    from urllib.parse import urlsplit
    out = ROOT / "outputs"
    parts = urlsplit(URL)
    base = f"{parts.scheme}://{parts.netloc}"
    return [f"{base}/{p.relative_to(out).as_posix()}" for p in sorted(out.rglob("*.html"))]


def q(i):
    """The i-th drill item of whatever pack is open."""
    ids = BIND.get("q") or []
    return ids[i % len(ids)] if ids else None



def answer_here(b, sid):
    """Answer whatever question is on screen, correctly, through the interface."""
    return b.ev(sid, """(() => {
      const stem = (document.querySelector("#s-drill .q-stem") || {}).textContent || "";
      const norm = s => s.replace(/\\s+/g, " ").trim();
      const it = LESSON.pack.items.find(i => norm(i.stem) === norm(stem));
      if (!it) return null;
      if (it.answer && it.answer.kind === "numeric") {
        const el = document.querySelector("#drillInput");
        el.value = String(it.answer.value);
        document.querySelector("#drillSubmit").click();
      } else {
        const want = String(it.options[it.correct_answer]).replace(/\\s+/g, " ").trim().slice(0, 40);
        const opt = Array.from(document.querySelectorAll("#s-drill .opt")).find(o =>
          o.textContent.replace(/^[A-D]\\s*/, "").replace(/\\s+/g, " ").trim().slice(0, 40) === want);
        if (!opt) return null;
        opt.click();
      }
      return it.id; })()""")


def advance(b, sid):
    return b.ev(sid, """(() => { const n = document.querySelector("#drillNext");
      if (!n) return false; n.click(); return true; })()""")


def case_stale_run_after_reset(b, A, B):
    """An exam opened before a reset cannot deposit evidence after it."""
    seed(b, A, B)
    b.ev(B, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
    opened = answer_here(b, B)
    b.ev(A, "Store.resetProgress().then(() => 1)")
    after_reset = answer_here(b, B)          # the stale tab keeps going after the reset
    for _ in range(200):
        if not advance(b, B):
            break
        if b.ev(B, "!!(App.state.session && Object.keys(App.state.session.drafts || {}).length === 0)"):
            break
    settle(b, A)
    settle(b, B)
    b.reload(A)
    b.reload(B)
    stale = rows(b, A)
    drafts = b.ev(A, "Object.keys((App.state.session || {}).drafts || {}).length")
    check(
        "an exam opened before a reset deposits no evidence after it",
        opened and after_reset and stale == [] and drafts == 0,
        f"opened={opened} after_reset={after_reset} rows={stale} drafts={drafts}",
    )
    # and the reset must not have broken a genuinely new run, which is what B sees after a reload
    b.reload(B)
    b.ev(B, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
    fresh_q = answer_here(b, B)
    for _ in range(200):
        if not advance(b, B):
            break
    settle(b, B)
    rows_now = rows(b, B)
    check(
        "a run started after the reset still saves",
        bool(fresh_q) and fresh_q in rows_now,
        f"answered={fresh_q} rows={rows_now}",
    )


def case_reset_invalidates_run_evidence(b, A, B):
    """A run opened before the reset cannot leave evidence, whatever the answer timestamps say."""
    seed(b, A, B)
    doc = {
        "schema": "frm-lesson-progress/3",
        "key": b.ev(A, "LESSON.pack.reading.key"),
        "ui": {},
        "reset_at": "2026-12-01T10:00:00.000Z",
        "attempts": [
            {"attempt_id": "stale-run", "question_id": q(0), "objective_id": BIND["first_obj"],
             "subskills": BIND["first_skills"], "response": "A", "correct": True, "score": 1,
             "mode": "exam", "evidence_version": 1, "fresh": True, "help_used": [],
             "applied": False, "ts": "2026-12-01T10:05:00.000Z", "local_date": "2026-12-01",
             "run_started_at": "2026-12-01T09:50:00.000Z"},
            {"attempt_id": "kept-practice", "question_id": q(1), "objective_id": BIND["first_obj"],
             "subskills": BIND["first_skills"], "response": "A", "correct": True, "score": 1,
             "mode": "practice", "evidence_version": 1, "fresh": True, "help_used": [],
             "applied": False, "ts": "2026-12-01T10:05:00.000Z", "local_date": "2026-12-01"},
        ],
        "session": {"stage": "mastery", "drafts": {}},
    }
    b.ev(A, f"localStorage.setItem(Store.KEY, {json.dumps(json.dumps(doc))}); 1")
    b.reload(A)
    keep = b.ev(A, f"{STORED}.attempts.map(a => a.attempt_id)")
    check(
        "an exam opened before a reset leaves no evidence, whatever its answer times",
        keep == ["kept-practice"],
        f"kept={keep}",
    )


def case_submitted_draft_cannot_reopen(b, A, B):
    """Once a run is submitted, a stale tab editing the same draft cannot reopen it."""
    seed(b, A, B)
    b.ev(B, 'Store.go("drill"); document.querySelector(\'[data-start="exam"]\').click(); 1')
    answer_here(b, B)
    settle(b, B)
    run_id = b.ev(B, "App.state.session.run && App.state.session.run.id")
    key = b.ev(B, "Object.keys(sessionStorage).filter(function(k){return sessionStorage.getItem(k)==="
                  + json.dumps(run_id) + "})[0]") if run_id else None
    if not run_id or not key:
        return skip("a submitted draft cannot be reopened by a stale tab",
                    "the second tab did not open an exam run")
    # A duplicated tab inherits the active-run pointer, so both tabs now hold the same draft.
    b.ev(A, "sessionStorage.setItem(" + json.dumps(key) + ", " + json.dumps(run_id) + "); 1")
    b.reload(A)
    b.ev(A, 'Store.go("drill"); 1')
    for _ in range(200):
        if not advance(b, A):
            break
    settle(b, A)
    accepted = b.ev(A, f"JSON.stringify(App.state.session.drafts[{json.dumps(run_id)}] || null)")
    rows_accepted = sorted(rows(b, A))
    # the stale tab answers one more question and finishes its own copy of the same run
    answer_here(b, B)
    for _ in range(200):
        if not advance(b, B):
            break
    settle(b, B)
    b.reload(A)
    after = b.ev(A, f"JSON.stringify(App.state.session.drafts[{json.dumps(run_id)}] || null)")
    stayed = json.loads(after) if after else {}
    check(
        "a submitted draft cannot be reopened by a stale tab",
        bool(run_id) and after == accepted and sorted(rows(b, A)) == rows_accepted
        and stayed.get("submitted") is True,
        f"run={run_id} submitted={stayed.get('submitted')} "
        f"same={after == accepted} rows={len(rows(b, A))}",
    )


def commit_recall(b, sid, rid):
    """Answer the recall check for one card, the way the learner would."""
    return b.ev(sid, """(() => {
      const f = document.querySelector('.recall[data-recall="%s"]');
      if (!f) return "no-form";
      const opt = f.querySelector('.opt');
      if (opt) { opt.click(); return "choice"; }
      const inp = f.querySelector('input[name=answer]');
      if (inp && inp.value === "") inp.value = "x";
      const btn = f.querySelector('button[type=submit]');
      if (btn) { btn.click(); return "typed"; }
      return "nothing";
    })()""" % rid)


def case_learn_reset_and_two_tabs(b, A, B):
    """A learn check belongs to the tab that saw it, and dies with a reset."""
    seed(b, A, B)
    ids = b.ev(A, "LESSON.pack.recall.map(r => r.id)")
    if not ids or len(ids) < 3:
        return skip("learn checks from two tabs survive a reset", "this pack has fewer than three recall checks")
    b.ev(A, 'Store.go("learn"); 1')
    b.ev(B, 'Store.go("learn"); 1')
    if commit_recall(b, A, ids[0]) == "no-form":
        return skip("learn checks from two tabs survive a reset", "the learn stage renders no recall form")

    settle(b, A)
    commit_recall(b, B, ids[1])
    settle(b, B)
    b.reload(A)
    done = b.ev(A, "Object.keys(App.state.ui.recall_done || {})") or []
    rows = b.ev(A, "App.state.attempts.filter(a => a.mode === 'recall').map(a => a.question_id)") or []
    check(
        "a check committed in one tab does not erase the other tab's check",
        ids[0] in done and ids[1] in done and ids[0] in rows and ids[1] in rows,
        f"done={sorted(done)} rows={sorted(rows)}",
    )

    b.ev(A, "Store.resetProgress()")            # the learner wipes progress in this tab
    settle(b, A)
    before = b.ev(A, "(App.state.ui.recall_done || {})[" + json.dumps(ids[2]) + "] || null")
    commit_recall(b, B, ids[2])                 # a card B rendered before the reset
    settle(b, B)
    b.reload(A)
    after = b.ev(A, "(App.state.ui.recall_done || {})[" + json.dumps(ids[2]) + "] || null")
    rows2 = b.ev(A, "App.state.attempts.filter(a => a.question_id === " + json.dumps(ids[2]) + ").length") or 0
    check(
        "a learn card from before a reset cannot save after it",
        after is None and rows2 == 0,
        f"done={after!r} rows={rows2} (was {before!r} before the reset)",
    )
    seed(b, A, B)                               # leave no reset behind for the next case


def import_doc(b, sid, doc):
    """Hand the page a progress document through its own import control."""
    return b.ev(sid, """(() => {
      const f = new File([%s], "import.json", {type: "application/json"});
      const dt = new DataTransfer(); dt.items.add(f);
      const input = document.querySelector("#importFile");
      if (!input) return "no-input";
      input.files = dt.files; input.dispatchEvent(new Event("change", {bubbles: true}));
      return "ok";
    })()""" % json.dumps(json.dumps(doc)))


def case_import_keeps_newer_evidence(b, A, B):
    """Importing an older export must not cost the learner what they have done since."""
    seed(b, A, B)
    b.ev(A, 'Store.go("drill"); 1')
    b.ev(A, "(() => { const b = document.querySelector('[data-start=\"practice\"]'); if (b) b.click(); return 1; })()")
    answer_here(b, A)
    settle(b, A)
    newer = b.ev(A, f"{STORED}.attempts.map(a => a.attempt_id)") or []
    if not newer:
        return skip("an older import does not replace newer evidence", "no attempt could be answered")

    b.ev(A, 'Store.go("mastery"); 1')
    # A real export: the document the page itself would write, back-dated. Its rows keep their
    # shape and its drafts stay in place, so this exercises the validator, not a stub.
    outcome = b.ev(A, """(() => {
      const doc = JSON.parse(localStorage.getItem(Store.KEY));
      if (!doc) return "no-doc";
      doc.attempts = (doc.attempts || []).map(function (a, i) {
        const c = Object.assign({}, a);
        c.attempt_id = "old-export-" + i;
        c.ts = "2026-11-01T09:00:00.000Z";
        c.local_date = "2026-11-01";
        return c;
      });
      doc.saved_at = "2026-11-01T09:00:00.000Z";
      const input = document.querySelector("#importFile");
      if (!input) return "no-input";
      const dt = new DataTransfer();
      dt.items.add(new File([JSON.stringify(doc)], "older.json", {type: "application/json"}));
      input.files = dt.files;
      input.dispatchEvent(new Event("change", {bubbles: true}));
      return "ok";
    })()""")
    if outcome == "no-input":
        return skip("an older import does not replace newer evidence", "the mastery stage exposes no import control")
    if outcome == "no-doc":
        return skip("an older import does not replace newer evidence", "nothing stored to export")
    settle(b, A)
    note = b.ev(A, "(document.querySelector('#ioMsg') || {}).textContent || ''")
    got = b.ev(A, f"{STORED}.attempts.map(a => a.attempt_id)") or []
    check(
        "an older import does not replace newer evidence",
        "old-export-0" in got and all(a in got for a in newer),
        f"before={sorted(newer)} after={sorted(got)} note={note!r}",
    )


def case_exported_draft_restores(b, A, B):
    """An export taken mid-run has to come back as that same run, not as a blank stage."""
    seed(b, A, B)
    b.ev(A, 'Store.go("drill"); 1')
    b.ev(A, "(() => { const b = document.querySelector('[data-start=\"practice\"]'); if (b) b.click(); return 1; })()")
    answer_here(b, A)
    answer_here(b, A)
    settle(b, A)
    run = b.ev(A, """(() => { const r = Store.activeRun(); return r ? {
        id: r.id, i: r.i, queue: r.queue, answers: Object.keys(r.answers || {}),
        mode: r.mode, submitted: !!r.submitted } : null; })()""")
    if not run or not run["answers"]:
        return skip("an exported draft comes back as the same run", "no run could be opened and answered")

    b.ev(A, 'Store.go("mastery"); 1')
    payload = b.ev(A, "JSON.stringify(App.state)")
    b.ev(A, "Store.resetProgress()")            # the learner wipes the profile, then restores it
    settle(b, A)
    gone = b.ev(A, "Store.activeRun()")
    b.ev(A, 'Store.go("mastery"); 1')
    b.ev(A, """(() => {
      const dt = new DataTransfer();
      dt.items.add(new File([%s], "export.json", {type: "application/json"}));
      const input = document.querySelector("#importFile");
      input.files = dt.files; input.dispatchEvent(new Event("change", {bubbles: true}));
      return 1; })()""" % json.dumps(payload))
    settle(b, A)
    back = b.ev(A, """(() => { const r = Store.activeRun(); return r ? {
        id: r.id, i: r.i, queue: r.queue, answers: Object.keys(r.answers || {}),
        mode: r.mode, submitted: !!r.submitted } : null; })()""")
    b.reload(A)                                  # and it must still be there next time
    kept = b.ev(A, "(() => { const r = Store.activeRun(); return r ? {id: r.id, i: r.i} : null; })()")
    check(
        "an exported draft comes back as the same run",
        gone is None and back is not None and back["id"] == run["id"]
        and kept is not None and kept["id"] == run["id"]
        and back["queue"] == run["queue"] and back["answers"] == run["answers"]
        and back["i"] == run["i"] and back["mode"] == run["mode"],
        f"exported={ {k: run[k] for k in ('id','i','mode')} } restored={back and {k: back[k] for k in ('id','i','mode')} }",
    )


def case_stale_navigation(b, A, B):
    seed(b, A, B)
    first = b.ev(
        A,
        """(() => {
      Store.go("drill");
      document.querySelector('[data-start="practice"]').click();
      document.querySelectorAll("#s-drill .opt")[0].click();
      return App.state.attempts[0] && App.state.attempts[0].question_id;
    })()""",
    )
    settle(b, A)
    b.ev(B, 'Store.go("mastery"); 1')  # stale tab writes only its own view
    settle(b, B)
    stored = rows(b, A)
    b.reload(A)
    b.reload(B)
    check(
        "stale tab navigation keeps the other tab's answer",
        first in stored and first in rows(b, A) and first in rows(b, B),
        f"{first} stored={stored}",
    )


def case_simultaneous(b, A, B):
    seed(b, A, B)
    script = """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true});
      return 1; })()"""
    b.send("Runtime.evaluate", session=A, expression=script % q(1), returnByValue=True)
    b.send("Runtime.evaluate", session=B, expression=script % q(2), returnByValue=True)
    time.sleep(0.2)
    settle(b, A)
    settle(b, B)
    stored = sorted(rows(b, A))
    b.reload(A)
    b.reload(B)
    check(
        "two tabs answering at once keep both attempts, once each",
        stored == sorted([q(1), q(2)]) and sorted(rows(b, B)) == sorted([q(1), q(2)]),
        f"stored={stored}",
    )


DRAFT = (
    "Object.values(JSON.parse(localStorage.getItem(Store.KEY)).session.drafts || {})"
)


def case_exam_survives_other_tab(b, A, B):
    seed(b, A, B)
    b.ev(
        A,
        """(() => {
      Store.go("drill");
      document.querySelector('[data-start="exam"]').click();
      document.querySelectorAll("#s-drill .opt")[0].click();
      return 1;
    })()""",
    )
    settle(b, A)
    before = b.ev(A, f"{DRAFT}.map(d => ({{q: d.queue, orders: d.orders, answers: Object.keys(d.answers), i: d.i}}))")
    b.ev(
        B,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      const key = it.correct_answer ? it.correct_answer : String(it.answer.value);
      Store.record(it, key, {mode: "practice", applied: false, correct: true});
      Store.go("mastery"); return 1; })()""" % q(3),
    )
    settle(b, B)
    b.reload(A)
    after = b.ev(A, f"{DRAFT}.map(d => ({{q: d.queue, orders: d.orders, answers: Object.keys(d.answers), i: d.i}}))")
    resumed = b.ev(A, "!!document.querySelector('#drillInput, #s-drill .opt')")
    # finish it: click through the remaining items
    for _ in range(40):
        done = b.ev(A, "!!App.state.attempts.length && !!document.querySelector('#s-drill .res, #s-drill h3')")
        nxt = b.ev(A, "!!document.querySelector('#drillNext')")
        if not nxt:
            break
        b.ev(A, "document.querySelector('#drillNext').click(); 1")
        time.sleep(0.05)
    settle(b, A)
    exam_rows = [x for x in rows(b, A) if x == q(3)]
    check(
        "an exam draft survives the other tab and resumes with its own order",
        before == after and resumed and len(exam_rows) == 1,
        f"answers={before[0]['answers'] if before else None}",
    )


def case_stale_exam_finish(b, A, B):
    seed(b, A, B)
    b.ev(
        A,
        """(() => {
      Store.go("drill");
      document.querySelector('[data-start="exam"]').click();
      document.querySelectorAll("#s-drill .opt")[0].click();
      return 1;
    })()""",
    )
    settle(b, A)
    run = b.ev(A, f"{DRAFT}[0]")
    for _ in range(40):
        if not b.ev(A, "!!document.querySelector('#drillNext')"):
            break
        b.ev(A, "document.querySelector('#drillNext').click(); 1")
        time.sleep(0.05)
    settle(b, A)
    after_finish = rows(b, A)
    # a later, unrelated attempt
    b.ev(
        A,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      const key = it.correct_answer ? it.correct_answer : String(it.answer.value);
      Store.record(it, key, {mode: "practice", applied: false, correct: true}); return 1; })()""" % q(4),
    )
    if q(4) not in after_finish:
        after_finish.append(q(4))
    # B picks up the same exam as an unfinished draft and submits it again
    b.ev(
        B,
        f"""(() => {{
      const st = {STORED};
      st.session.drafts = st.session.drafts || {{}};
      st.session.drafts["{run['id']}"] = {json.dumps({**run, 'submitted': False})};
      localStorage.setItem(Store.KEY, JSON.stringify(st));
      sessionStorage.setItem("frm-active-run", "{run['id']}");
      return 1;
    }})()""",
    )
    b.reload(B)
    for _ in range(120):                        # walk the exam out, however slow the page is
        if not b.ev(B, "!!document.querySelector('#drillNext')"):
            break
        b.ev(B, "document.querySelector('#drillNext').click(); 1")
        time.sleep(0.1)
    for _ in range(40):                         # and wait for the rows the finish writes
        if q(4) in rows(b, B):
            break
        time.sleep(0.1)
    settle(b, B)
    final = rows(b, B)
    check(
        "a stale copy of a finished exam adds nothing and keeps later work",
        sorted(final) == sorted(set(final)) and q(4) in final
        and all(x in final for x in after_finish),
        f"rows={len(final)} ids={sorted(final)} q4={q(4)} after={sorted(after_finish)} reset={b.ev(B, 'App.state.reset_at || ""')}",
    )


def case_import_race(b, A, B):
    seed(b, A, B)
    b.ev(B, 'Store.go("mastery"); 1')
    b.ev(
        A,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true});
      return 1; })()""" % q(0),
    )
    payload = b.ev(A, "JSON.stringify(App.state)")
    b.ev(
        B,
        f"""(() => {{
      const file = new File([{json.dumps(payload)}], "p.json", {{type: "application/json"}});
      const dt = new DataTransfer(); dt.items.add(file);
      const input = document.querySelector("#importFile");
      input.files = dt.files;
      input.dispatchEvent(new Event("change", {{bubbles: true}}));
      return 1;
    }})()""",
    )
    settle(b, B)
    b.ev(
        A,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true});
      return 1; })()""" % q(2),
    )
    b.ev(
        B,
        f"""(() => {{
      const file = new File([{json.dumps(payload)}], "p.json", {{type: "application/json"}});
      const dt = new DataTransfer(); dt.items.add(file);
      const input = document.querySelector("#importFile");
      input.files = dt.files;
      input.dispatchEvent(new Event("change", {{bubbles: true}}));
      return 1;
    }})()""",
    )
    settle(b, B)
    ids = b.ev(B, f"{STORED}.attempts.map(a => a.attempt_id)")
    b.reload(B)
    check(
        "an import during another tab's answer keeps both, and repeats change nothing",
        len(ids) == len(set(ids)) and set(rows(b, B)) >= {q(0), q(2)},
        f"ids={len(ids)} rows={sorted(rows(b, B))}",
    )


def case_upgrade(b, A, B):
    seed(b, A, B)
    legacy = {
        "schema": "frm-lesson-progress/3",
        "key": b.ev(A, "LESSON.pack.reading.key"),
        "ui": {},
        "attempts": [
            {
                "attempt_id": "old-1",
                "question_id": q(0),
                "objective_id": BIND["first_obj"],
                "subskills": BIND["first_skills"],
                "response": "A",
                "correct": True,
                "mode": "practice",
                "evidence_version": 2,
                "fresh": True,
                "help_used": [],
                "applied": False,
                "local_date": "2026-11-20",
            }
        ],
        "session": {
            "stage": "drill",
            "run": {
                "id": "run-legacy",
                "mode": "practice",
                "queue": [q(0), q(1)],
                "i": 1,
                "answers": {q(0): {"response": "A", "correct": True, "ts": "2026-11-20T09:00:00Z"}},
                "submitted": False,
                "retry": False,
                "feedback": None,
                "orders": {},
            },
        },
    }
    b.ev(A, f"localStorage.setItem(Store.KEY, {json.dumps(json.dumps(legacy))}); 1")
    b.reload(A)
    migrated = b.ev(A, f"Object.keys({STORED}.session.drafts || {{}})")
    ids = b.ev(A, f"{STORED}.attempts.map(a => a.attempt_id)")
    check(
        "an existing profile upgrades: attempt ids kept, old single draft migrated",
        ids == ["old-1"] and migrated == ["run-legacy"],
        f"ids={ids} drafts={migrated}",
    )



CLOCK = """(() => {
  const Real = Date, fixed = %s;
  window.Date = class extends Real {
    constructor(...a) { if (a.length) super(...a); else super(fixed); }
    static now() { return Real.parse(fixed); }
  };
  App.today = window.FRMCore.localDate(fixed);
  return App.today;
})()"""


def case_midnight_without_reload(b, A, B):
    seed(b, A, B)
    b.ev(
        A,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "%s");
      const key = it.correct_answer ? it.correct_answer : String(it.answer.value);
      Store.record(it, key,
        {mode: "practice", applied: false, correct: true, ts: "2026-12-01T21:59:00Z"});
      return 1; })()""" % q(0),
    )
    obj = "LESSON.pack.objectives.find(o => o.id === %s)" % json.dumps(BIND["first_obj"])
    before = b.ev(A, f"({{date: Store.reviewOf({obj}), ids: App.state.attempts.map(a => [a.attempt_id, a.local_date])}})")
    probe = """(() => {
      const obj = %s;
      const tr = Array.from(document.querySelectorAll("#s-mastery tbody tr"))
        .find(t => ((t.querySelector("th") || {}).textContent || "").trim() === obj);
      const note = tr ? tr.querySelectorAll("td")[1].textContent.trim() : null;
      return {note: note, overdue: Store.reviewOf(LESSON.pack.objectives.find(o => o.id === obj)).overdue,
              ids: App.state.attempts.map(a => [a.attempt_id, a.local_date])};
    })()""" % json.dumps(BIND["first_obj"])
    b.ev(A, CLOCK % json.dumps("2026-12-01T21:59:00Z"))
    b.ev(A, 'Store.go("learn"); Store.go("mastery"); 1')
    early = b.ev(A, probe)
    b.ev(A, CLOCK % json.dumps("2026-12-01T22:01:00Z"))
    b.ev(A, 'Store.go("learn"); Store.go("mastery"); 1')
    late = b.ev(A, probe)
    check(
        "an open tab crosses Athens midnight and the review becomes due",
        # the label is not asserted literally: a missing-case objective outranks "review due"
        # in the status cell, so the stable signal is the due flag plus a changed label
        early["overdue"] is False and late["overdue"] is True
        and (not (early["note"] or "").startswith("next") or late["note"] != early["note"])
        and late["ids"] == before["ids"],
        f"early={early} late={late} ids_same={late['ids'] == before['ids']}",
    )


def case_versions(b, A, B):
    seed(b, A, B)
    revised = BIND["revised"]
    if not revised:
        skip("a stale evidence version is retired",
             "no item in this pack is above evidence version 1")
        return
    stale = [{"id": f"old-{it['id']}", "qid": it["id"], "v": it["version"] - 1}
             for it in revised[:4]]
    keep_ids = BIND["live"][:2] or [it["id"] for it in revised[:2]]
    keep = [{"id": f"keep-{qid}", "qid": qid, "v": BIND["versions"].get(qid, 1)}
            for qid in keep_ids]
    rows_in = [[r["id"], r["qid"], r["v"]] for r in stale + keep]
    script = """(() => {
      const pack = LESSON.pack, key = pack.reading.key;
      const rows = %s.map(([id, qid, v]) => {
        const it = pack.items.find(i => i.id === qid);
        return { attempt_id: id, question_id: qid, objective_id: it.objective,
          subskills: it.subskills.slice(), response: it.options ? it.correct_answer : String(it.answer.value),
          correct: true, mode: "practice", evidence_version: v, fresh: true, help_used: [],
          applied: false, local_date: "2026-12-01" };
      });
      const doc = {schema: "frm-lesson-progress/3", key: key, ui: {}, attempts: rows,
        session: {stage: "mastery", drafts: {}}};
      const f = new File([JSON.stringify(doc)], "v.json", {type: "application/json"});
      const dt = new DataTransfer(); dt.items.add(f);
      const input = document.querySelector("#importFile");
      input.files = dt.files; input.dispatchEvent(new Event("change", {bubbles: true}));
      return 1;
    })()""" % json.dumps(rows_in)
    b.ev(A, 'Store.go("mastery"); 1')
    if not b.ev(A, "!!document.querySelector('#importFile')"):
        skip("stale evidence versions are retired and current ones stay live",
             "the mastery stage exposes no import control")
        return
    b.ev(A, script)
    settle(b, A)
    out = []
    for _ in range(50):                                # the import is async: wait for its rows
        out = b.ev(A, f"{STORED}.attempts.map(a => [a.attempt_id, !!a.superseded, a.evidence_version])")
        if out:
            break
        time.sleep(0.1)
    retired = sorted(r[0] for r in out if r[1])
    live = sorted(r[0] for r in out if not r[1])
    check(
        "stale evidence versions are retired and current ones stay live",
        retired == sorted(r["id"] for r in stale) and live == sorted(r["id"] for r in keep),
        f"retired={retired} live={live}",
    )


def main():
    profile = tempfile.mkdtemp(prefix="frm-cdp-")
    proc = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            f"--remote-debugging-port={PORT}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ws_url = None
    try:
        for _ in range(80):
            time.sleep(0.25)
            try:
                info = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1))
                ws_url = info["webSocketDebuggerUrl"]
                break
            except Exception:
                continue
        if not ws_url:
            print("SKIP  Chrome did not expose a debugging port")
            return 0
        b = Browser(ws_url)
        A, B = b.page(), b.page()
        for sid in (A, B):
            b.goto(sid)
        bind(b, A)
        cases = [
            case_stale_navigation,
            case_stale_run_after_reset,
            case_reset_invalidates_run_evidence,
            case_submitted_draft_cannot_reopen,
            case_learn_reset_and_two_tabs,
            case_import_keeps_newer_evidence,
            case_exported_draft_restores,
            case_simultaneous,
            case_exam_survives_other_tab,
            case_stale_exam_finish,
            case_import_race,
            case_upgrade,
            case_midnight_without_reload,
            case_versions,
        ]
        for case in cases:
            try:
                case(b, A, B)
            except Exception as exc:  # keep going: one broken case still reports
                check(case.__name__, False, f"error: {exc}")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)
    if passed + failed == 0:
        print("no checks ran")
        return 1
    print(f"\n{passed} passed, {failed} failed, {skipped} n/a")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
