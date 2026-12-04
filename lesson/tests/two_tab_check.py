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

passed = failed = 0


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
            raise RuntimeError(r["exceptionDetails"].get("text") or r["exceptionDetails"])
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


STORED = "JSON.parse(localStorage.getItem(Store.KEY))"


def settle(b, sid):
    """Wait until every write this tab queued has finished."""
    b.ev(sid, "Store.flush().then(() => 1)")


def seed(b, A, B):
    for sid in (A, B):
        settle(b, sid)
        b.ev(sid, "localStorage.clear(); sessionStorage.clear(); 1")
    b.reload(A)
    b.reload(B)


def rows(b, sid):
    return b.ev(sid, f"{STORED}.attempts.map(a => a.question_id)")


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
    b.send("Runtime.evaluate", session=A, expression=script % "R35-Q02", returnByValue=True)
    b.send("Runtime.evaluate", session=B, expression=script % "R35-Q03", returnByValue=True)
    time.sleep(0.2)
    settle(b, A)
    settle(b, B)
    stored = sorted(rows(b, A))
    b.reload(A)
    b.reload(B)
    check(
        "two tabs answering at once keep both attempts, once each",
        stored == ["R35-Q02", "R35-Q03"] and sorted(rows(b, B)) == ["R35-Q02", "R35-Q03"],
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
        """(() => { const it = LESSON.pack.items.find(i => i.id === "R35-D01");
      Store.record(it, String(it.answer.value), {mode: "practice", applied: false, correct: true});
      Store.go("mastery"); return 1; })()""",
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
    exam_rows = [q for q in rows(b, A) if q == "R35-D01"]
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
        """(() => { const it = LESSON.pack.items.find(i => i.id === "R35-Q05");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true}); return 1; })()""",
    )
    if "R35-Q05" not in after_finish:
        after_finish.append("R35-Q05")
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
    for _ in range(40):
        if not b.ev(B, "!!document.querySelector('#drillNext')"):
            break
        b.ev(B, "document.querySelector('#drillNext').click(); 1")
        time.sleep(0.05)
    settle(b, B)
    final = rows(b, B)
    check(
        "a stale copy of a finished exam adds nothing and keeps later work",
        sorted(final) == sorted(set(final)) and "R35-Q05" in final
        and all(q in final for q in after_finish),
        f"rows={len(final)}",
    )


def case_import_race(b, A, B):
    seed(b, A, B)
    b.ev(B, 'Store.go("mastery"); 1')
    b.ev(
        A,
        """(() => { const it = LESSON.pack.items.find(i => i.id === "R35-Q01");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true});
      return 1; })()""",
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
        """(() => { const it = LESSON.pack.items.find(i => i.id === "R35-Q03");
      Store.record(it, it.correct_answer, {mode: "practice", applied: false, correct: true});
      return 1; })()""",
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
        len(ids) == len(set(ids)) and set(rows(b, B)) >= {"R35-Q01", "R35-Q03"},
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
                "question_id": "R35-Q01",
                "objective_id": "35.a",
                "subskills": ["35.a.s1"],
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
                "queue": ["R35-Q01", "R35-Q02"],
                "i": 1,
                "answers": {"R35-Q01": {"response": "A", "correct": True, "ts": "2026-11-20T09:00:00Z"}},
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
        """(() => { const it = LESSON.pack.items.find(i => i.id === "R35-Q01");
      Store.record(it, it.correct_answer,
        {mode: "practice", applied: false, correct: true, ts: "2026-12-01T21:59:00Z"});
      return 1; })()""",
    )
    obj = "LESSON.pack.objectives.find(o => o.id === '35.a')"
    before = b.ev(A, f"({{date: Store.reviewOf({obj}), ids: App.state.attempts.map(a => [a.attempt_id, a.local_date])}})")
    b.ev(A, CLOCK % json.dumps("2026-12-01T21:59:00Z"))
    b.ev(A, 'Store.go("learn"); Store.go("mastery"); 1')
    early = b.ev(A, f"({{due: Store.reviewOf({obj}).overdue, btn: !!document.querySelector('#startReview')}})")
    b.ev(A, CLOCK % json.dumps("2026-12-01T22:01:00Z"))
    b.ev(A, 'Store.go("learn"); Store.go("mastery"); 1')
    late = b.ev(
        A,
        f"({{due: Store.reviewOf({obj}).overdue, btn: !!document.querySelector('#startReview'), ids: App.state.attempts.map(a => [a.attempt_id, a.local_date])}})",
    )
    check(
        "an open tab crosses Athens midnight and the review becomes due",
        early["due"] is False and early["btn"] is False and late["due"] is True and late["btn"] is True
        and late["ids"] == before["ids"],
        f"early={early['due']} late={late['due']}",
    )


def case_versions(b, A, B):
    seed(b, A, B)
    rows_in = [
        ("old-q04", "R35-Q04", 2), ("old-q20", "R35-Q20", 2),
        ("old-q22", "R35-Q22", 2), ("old-q23", "R35-Q23", 2),
        ("keep-q05", "R35-Q05", 2), ("new-q04", "R35-Q04", 3),
    ]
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
    b.ev(A, script)
    settle(b, A)
    out = b.ev(A, f"{STORED}.attempts.map(a => [a.attempt_id, !!a.superseded, a.evidence_version])")
    retired = sorted(r[0] for r in out if r[1])
    live = sorted(r[0] for r in out if not r[1])
    check(
        "exactly the four revised items are retired; compatible rows stay live",
        retired == ["old-q04", "old-q20", "old-q22", "old-q23"]
        and live == ["keep-q05", "new-q04"],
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
        cases = [
            case_stale_navigation,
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
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
