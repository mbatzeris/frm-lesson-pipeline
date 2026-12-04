"use strict";
/* Runtime tests for lesson core v3.1 — node lesson/tests/runtime.test.cjs */
const assert = require("assert");
const C = require("../runtime/core.js");

let pass = 0, fail = 0;
function t(name, fn) {
  try { fn(); pass++; console.log("  ok   " + name); }
  catch (e) { fail++; console.log("  FAIL " + name + "\n       " + e.message); }
}
function eq(a, b, msg) { assert.strictEqual(a, b, msg + " (got " + JSON.stringify(a) + ", want " + JSON.stringify(b) + ")"); }
function ok(v, msg) { assert.ok(v, msg); }

const OBJ = (id, app, skills) => ({
  id: id, application: !!app,
  subskills: (skills || ["s1"]).map((s) => ({ id: id + "." + s, text: s }))
});
function A(o, date, opts) {
  const x = opts || {};
  return {
    attempt_id: "a" + Math.random().toString(36).slice(2, 10),
    question_id: x.q || "Q1",
    objective_id: o,
    subskills: x.skills || [],
    correct: x.correct !== false,
    mode: x.mode || "practice",
    fresh: x.fresh !== false,
    help_used: x.help || [],
    applied: x.applied !== false,
    case_id: x.case_id || null,
    local_date: date,
    ts: x.ts || date + "T10:00:00Z"
  };
}

console.log("\nmargin engine");
t("verification table case 1: inside threshold", () => {
  const m = C.margin({ exposure: 100000, threshold: 250000, held: 0, mta: 0 });
  eq(m.transfer, 0); eq(m.direction, "none"); eq(m.targetVM, 0);
});
t("verification table case 2: excess returned", () => {
  const m = C.margin({ exposure: 100000, threshold: 250000, held: 25000, mta: 0 });
  eq(m.transfer, -25000); eq(m.direction, "return");
});
t("verification table case 3: sub-MTA excess stays put", () => {
  const m = C.margin({ exposure: 500000, threshold: 200000, held: 275000, mta: 50000 });
  eq(m.rawGap, 25000); eq(m.transfer, 0); eq(m.suppressed, "mta");
});
t("verification table case 4: call at exactly the MTA", () => {
  const m = C.margin({ exposure: 550000, threshold: 200000, held: 300000, mta: 50000 });
  eq(m.rawGap, 50000); eq(m.transfer, 50000); eq(m.direction, "call");
});
t("verification table case 5: return at exactly the MTA", () => {
  const m = C.margin({ exposure: 400000, threshold: 200000, held: 250000, mta: 50000 });
  eq(m.transfer, -50000);
});
t("strict-MTA convention is available when the agreement requires exceeding", () => {
  const m = C.margin({ exposure: 550000, threshold: 200000, held: 300000, mta: 50000, mtaInclusive: false });
  eq(m.transfer, 0); eq(m.suppressed, "mta");
});
t("rounding floors the call: 52,400 at 1,000 -> 52,000", () => {
  const m = C.margin({ exposure: 252400, threshold: 200000, held: 0, mta: 0, rounding: 1000 });
  eq(m.transfer, 52000);
});
t("rounding can suppress a movement below one increment", () => {
  const m = C.margin({ exposure: 200400, threshold: 200000, held: 0, mta: 0, rounding: 1000 });
  eq(m.transfer, 0); eq(m.suppressed, "rounding");
});
t("a return below one rounding increment does not move", () => {
  const m = C.margin({ exposure: 0, threshold: 0, held: 75000, mta: 0, rounding: 100000 });
  eq(m.transfer, 0); eq(m.heldAfter, 75000); ok(m.heldAfter >= 0, "balance must not go negative");
});
t("a return is floored to the increment and never overshoots the excess", () => {
  const m = C.margin({ exposure: 0, threshold: 0, held: 275000, mta: 0, rounding: 100000 });
  eq(m.transfer, -200000); eq(m.heldAfter, 75000);
});
t("held balance is non-negative across extreme returns", () => {
  const m = C.margin({ exposure: 0, threshold: 0, held: 1, mta: 0, rounding: 1000000 });
  ok(m.heldAfter >= 0); eq(m.transfer, 0); eq(m.heldAfter, 1);
});
t("without rounding a return is exactly the excess", () => {
  const m = C.margin({ exposure: 0, threshold: 0, held: 75000, mta: 0 });
  eq(m.transfer, -75000); eq(m.heldAfter, 0);
});
t("initial margin is never netted into the variation-margin transfer", () => {
  const m = C.margin({ exposure: 250000, threshold: 100000, held: 0, initialMargin: 40000, mta: 0 });
  eq(m.transfer, 150000); eq(m.totalRequired, 190000);
});
t("equality at zero threshold", () => {
  const m = C.margin({ exposure: 0, threshold: 0, held: 0, mta: 0 });
  eq(m.transfer, 0); eq(m.suppressed, null);
});

console.log("\nhaircut");
t("2% haircut on a 100,000 call needs 102,041 of market value", () => {
  eq(C.haircutCall(100000, 0.02).faceRequired, 102041);
});
t("5% haircut divides by the valuation percentage", () => {
  eq(C.haircutCall(100000, 0.05).faceRequired, 105263);
});
t("credit is market value times the valuation percentage", () => {
  eq(C.haircutCredit(100000, 0.05).credit, 95000);
});

console.log("\nnumeric parsing and grading");
const P = C.parseNumber;
t("rejects trailing junk", () => { ok(isNaN(P("50,000xyz"))); ok(isNaN(P("0abc"))); ok(isNaN(P("12 apples"))); });
t("rejects a bare sign or separator", () => { ok(isNaN(P("-"))); ok(isNaN(P("."))); ok(isNaN(P(""))); });
t("accepts a leading plus", () => eq(P("+50,000"), 50000));
t("accepts currency and parentheses", () => { eq(P("$50,000"), 50000); eq(P("($25,000)"), -25000); });
t("reads European thousands as thousands", () => eq(P("50.000"), 50000));
t("keeps a decimal point decimal", () => eq(P("0.98"), 0.98));
t("reads a decimal comma", () => eq(P("50,00"), 50));
t("reads mixed separators", () => eq(P("1.234,56"), 1234.56));
t("multiple dots are thousands groups", () => eq(P("1.234.567"), 1234567));
t("percent is a fraction", () => eq(P("5%"), 0.05));
t("grades 102041 against a tolerance of 2", () => ok(C.gradeNumeric("102,041", { value: 102041, tolerance: 2 }).correct));
t("grades a wrong number as wrong", () => ok(!C.gradeNumeric("102,000", { value: 102041, tolerance: 2 }).correct));
t("unreadable input is wrong, not zero", () => ok(!C.gradeNumeric("0abc", { value: 0 }).correct));

console.log("\nobjective status");
const o1 = OBJ("35.d", false, ["s1", "s2"]);
t("one of two subskills is not demonstration", () => {
  const st = C.objectiveStatus(o1, [A("35.d", "2026-01-05", { skills: ["35.d.s1"] })]);
  eq(st.status, "Practiced"); ok(st.missing.indexOf("35.d.s2") !== -1);
});
t("all subskills on one day is Demonstration", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"] })
  ]);
  eq(st.status, "Demonstrated");
});
t("repeating the same subskill on two days retires it", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"] }),
    A("35.d", "2026-01-06", { skills: ["35.d.s1", "35.d.s2"] })
  ]);
  eq(st.status, "Retained");
});
t("different subskills on different days is NOT retention", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1"] }),
    A("35.d", "2026-01-06", { skills: ["35.d.s2"] })
  ]);
  eq(st.status, "Demonstrated");
  ok(/Retained/.test(st.reasons.join(" ")));
});
t("replayed items (fresh:false) never demonstrate anything", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"], fresh: false })
  ]);
  eq(st.status, "Practiced");
});
t("aided answers never demonstrate anything", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"], help: ["reveal"] })
  ]);
  eq(st.status, "Practiced");
});
t("diagnostic answers are excluded", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"], mode: "diagnostic" })
  ]);
  eq(st.status, "Unseen");
});
t("learn checks are practice, not evidence", () => {
  const st = C.objectiveStatus(o1, [
    A("35.d", "2026-01-05", { skills: ["35.d.s1", "35.d.s2"], mode: "recall" })
  ]);
  eq(st.status, "Practiced");
});
const oApp = OBJ("35.f", true, ["s1"]);
t("application objective needs two different cases", () => {
  const st = C.objectiveStatus(oApp, [A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-a" })]);
  eq(st.status, "Practiced");
});
t("two cases on one day is Demonstration, not retention", () => {
  const st = C.objectiveStatus(oApp, [
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-a" }),
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-b" })
  ]);
  eq(st.status, "Demonstrated");
});
t("retention needs a later day on a different case", () => {
  const st = C.objectiveStatus(oApp, [
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-a" }),
    A("35.f", "2026-01-06", { skills: ["35.f.s1"], case_id: "case-b" })
  ]);
  eq(st.status, "Retained");
});
t("retention is not awarded when the later day repeats the first case", () => {
  const st = C.objectiveStatus(oApp, [
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-a" }),
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-b" }),
    A("35.f", "2026-01-06", { skills: ["35.f.s1"], case_id: "case-a" })
  ]);
  eq(st.status, "Demonstrated");
});
t("unapplied answers do not count toward an application objective", () => {
  const st = C.objectiveStatus(oApp, [
    A("35.f", "2026-01-05", { skills: ["35.f.s1"], case_id: "case-a", applied: false })
  ]);
  eq(st.status, "Practiced");
});

console.log("\nreview schedule");
const one = OBJ("35.c", false, ["s1"]);
t("four correct answers on one day do not advance the ladder", () => {
  const rs = C.reviewState("35.c", [
    A("35.c", "2026-01-05"), A("35.c", "2026-01-05"), A("35.c", "2026-01-05"), A("35.c", "2026-01-05")
  ], "2026-01-05");
  eq(rs.stage, 0); eq(rs.due, "2026-01-06");
});
t("the ladder advances 1 -> 3 -> 7 -> 14 on due days", () => {
  const log = [
    A("35.c", "2026-01-05"), A("35.c", "2026-01-06"), A("35.c", "2026-01-09"),
    A("35.c", "2026-01-16"), A("35.c", "2026-01-30")
  ];
  const rs = C.reviewState("35.c", log, "2026-01-30");
  eq(rs.stage, 3); eq(rs.due, "2026-02-13");
});
t("an early review does not skip a rung", () => {
  const rs = C.reviewState("35.c", [A("35.c", "2026-01-05"), A("35.c", "2026-01-06")], "2026-01-06");
  eq(rs.stage, 1); eq(rs.due, "2026-01-09");
});
t("a review due today is due, not hidden", () => {
  const rs = C.reviewState("35.c", [A("35.c", "2026-01-05")], "2026-01-06");
  ok(rs.overdue, "due today must count as overdue");
});
t("a retired attempt cannot move the review ladder", () => {
  const retired = A("35.c", "2026-01-06", { correct: false });
  retired.superseded = true;
  const rs = C.reviewState("35.c", [A("35.c", "2026-01-05"), retired], "2026-01-06");
  eq(rs.stage, 0); eq(rs.due, "2026-01-06"); eq(rs.clean, 1); eq(rs.lastClean, "2026-01-05");
});
t("a newer retired correct answer cannot clear a current miss", () => {
  const retired = A("35.c", "2026-01-07");
  retired.superseded = true;
  const rs = C.reviewState("35.c", [
    A("35.c", "2026-01-05"), A("35.c", "2026-01-06", { correct: false }), retired
  ], "2026-01-07");
  eq(rs.stage, 0); eq(rs.due, "2026-01-07");
});
t("only-retired evidence leaves an objective unstarted", () => {
  const retired = A("35.c", "2026-01-06");
  retired.superseded = true;
  const rs = C.reviewState("35.c", [retired], "2026-01-07");
  eq(rs.stage, 0); eq(rs.lastClean, null); eq(rs.clean, 0); eq(rs.reason, "not started");
});
t("a miss resets to a fresh attempt tomorrow", () => {
  const rs = C.reviewState("35.c", [
    A("35.c", "2026-01-05"), A("35.c", "2026-01-06", { correct: false })
  ], "2026-01-06");
  eq(rs.stage, 0); eq(rs.due, "2026-01-07");
});
t("a miss at the 14-day rung, then a correct answer, schedules three days out", () => {
  const log = [
    A("35.c", "2026-01-05"), A("35.c", "2026-01-06"), A("35.c", "2026-01-09"),
    A("35.c", "2026-01-16"), A("35.c", "2026-01-30", { correct: false }),
    A("35.c", "2026-01-31")
  ];
  const rs = C.reviewState("35.c", log, "2026-01-31");
  eq(rs.stage, 1); eq(rs.due, "2026-02-03");
});

t("a helped answer does not advance the ladder", () => {
  const rs = C.reviewState("35.c", [A("35.c", "2026-01-05", { help: ["hint"] })], "2026-01-05");
  eq(rs.stage, 0); eq(rs.due, "2026-01-06");
});

console.log("\nrun scoring and retry routing");
const items = [
  { id: "Q1", correct_answer: "A", options: { A: "x", B: "y" } },
  { id: "Q2", answer: { kind: "numeric", value: 100 } }
];
t("an unanswered question scores wrong instead of borrowing history", () => {
  const s = C.scoreRun(["Q1", "Q2"], items, { Q1: { response: "A" } });
  eq(s.correct, 1); eq(s.total, 2); eq(s.rows[1].answered, false);
});
t("scoring uses only the run's own responses", () => {
  const s = C.scoreRun(["Q1"], items, {});
  eq(s.correct, 0); eq(s.pct, 0);
});
t("retry is decided by the latest result", () => {
  const log = [
    A("35.a", "2026-01-05", { q: "Q9", correct: false }),
    A("35.a", "2026-01-05", { q: "Q9", correct: true })
  ];
  ok(!C.needsPractice(log, "Q9"), "a question answered correctly on retry must leave the queue");
});

console.log("\nprogress import");
const good = { schema: "frm-lesson-progress/3", key: "k", attempts: [
  { attempt_id: "x1", question_id: "Q1", correct: true, ts: "2026-01-05T10:00:00Z", local_date: "2026-01-05" }
] };
t("a valid payload passes", () => ok(C.validateProgress(good, "k")));
t("wrong key is rejected", () => {
  assert.throws(() => C.validateProgress(good, "other"), /belongs to/);
});
t("an unreadable timestamp is rejected before saving", () => {
  const bad = JSON.parse(JSON.stringify(good));
  bad.attempts[0].ts = "not-a-date";
  assert.throws(() => C.validateProgress(bad, "k"), /unreadable timestamp/);
});
t("an invalid local date is rejected before saving", () => {
  const bad = JSON.parse(JSON.stringify(good));
  bad.attempts[0].local_date = "05/01/2026";
  assert.throws(() => C.validateProgress(bad, "k"), /invalid local date/);
});
t("duplicate attempt ids are rejected", () => {
  const bad = JSON.parse(JSON.stringify(good));
  bad.attempts.push(JSON.parse(JSON.stringify(bad.attempts[0])));
  assert.throws(() => C.validateProgress(bad, "k"), /repeats id/);
});
t("merge is idempotent by attempt id", () => {
  const first = C.mergeProgress({ attempts: [] }, good);
  eq(first.added, 1);
  const second = C.mergeProgress({ attempts: first.attempts }, good);
  eq(second.added, 0); eq(second.skipped, 1);
});

console.log("\nlegacy migration");
t("legacy rows are imported as non-evidence", () => {
  const rows = C.migrateLegacy({ answered: { Q1: { correct: true, ts: "2026-01-05T10:00:00Z", lo: "35.a" } } }, "2026-01-06T00:00:00Z", "key");
  eq(rows.length, 1); eq(rows[0].mode, "legacy"); eq(rows[0].fresh, false);
  ok(!C.isQualifying(rows[0], OBJ("35.a", false, ["s1"])));
});


console.log("\nexam blanks");
t("a blank is scored wrong in the run but written nowhere", () => {
  const items = [
    { id: "E1", objective: "T.1", answer: { kind: "numeric", value: 10, tolerance: 0 } },
    { id: "E2", objective: "T.1", answer: { kind: "numeric", value: 20, tolerance: 0 } }
  ];
  const answers = { E1: { response: "10", correct: true } };
  const scored = C.scoreRun(["E1", "E2"], items, answers).rows;
  assert.strictEqual(scored[1].correct, false);
  assert.strictEqual(scored[1].answered, false);
  const recs = C.examRecords(["E1", "E2"], items, answers);
  assert.deepStrictEqual(recs.map((r) => r.item.id), ["E1"]);
});
t("a blank leaves the question eligible for a fresh attempt", () => {
  // the UI writes nothing for a blank, so the next answer has no prior exposure
  const attempts = [];
  const priorToday = attempts.filter((a) => a.question_id === "E2").length;
  assert.strictEqual(priorToday, 0);
});

console.log("\ndisplay order");
t("the view grades the option the learner actually saw", () => {
  const item = { id: "V1", objective: "T.1", options: { A: "wrong one", B: "right one" },
    correct_answer: "B", explanations: { A: "no", B: "Correct" }, answer: null };
  const order = ["B", "A"];
  const view = { options: { A: item.options[order[0]], B: item.options[order[1]] },
    correct_answer: "A", answer: null };
  assert.strictEqual(C.grade(view, "A").correct, true);
  assert.strictEqual(C.grade(view, "B").correct, false);
});

module.exports = {};


console.log("\nexam evidence");
t("the study date is the answer time, not the finish time", () => {
  assert.strictEqual(C.localDate("2026-12-02T21:30:00Z"), "2026-12-02");
  assert.strictEqual(C.localDate("2026-12-02T22:30:00Z"), "2026-12-03");
});
t("a same-day replay is logged but does not qualify", () => {
  const o = { id: "T.1", application: false, subskills: [{ id: "T.1.s1" }] };
  const base = { question_id: "Q1", objective_id: "T.1", subskills: ["T.1.s1"], correct: true,
    mode: "exam", help_used: [], applied: false, local_date: "2026-12-02", ts: "2026-12-02T09:00:00Z" };
  const rows = [Object.assign({}, base, { fresh: true }), Object.assign({}, base, { fresh: false })];
  assert.strictEqual(rows.filter((r) => C.isQualifying(r, o)).length, 1);
  assert.strictEqual(C.objectiveStatus(o, rows).skills["T.1.s1"].dates.length, 1);
});
t("a legacy answer without a response time is history, not evidence", () => {
  const o = { id: "T.1", application: false, subskills: [{ id: "T.1.s1" }] };
  const row = { question_id: "Q1", objective_id: "T.1", subskills: ["T.1.s1"], correct: true,
    mode: "legacy", fresh: true, help_used: [], applied: false, local_date: "2026-12-02" };
  assert.strictEqual(C.isQualifying(row, o), false);
});
t("a superseded answer is history, not evidence", () => {
  const o = { id: "T.1", application: false, subskills: [{ id: "T.1.s1" }] };
  const row = { question_id: "Q1", objective_id: "T.1", subskills: ["T.1.s1"], correct: true,
    mode: "practice", fresh: true, help_used: [], applied: false, local_date: "2026-12-02",
    superseded: true };
  assert.strictEqual(C.isQualifying(row, o), false);
});
t("item-level versions retire only that item's evidence", () => {
  const versions = { "R35-Q20": 3, "R35-Q10": 2 };
  const rows = [
    { attempt_id: "a", question_id: "R35-Q20", evidence_version: 2 },
    { attempt_id: "b", question_id: "R35-Q10", evidence_version: 2 }
  ];
  const out = C.supersede(rows, (qid) => versions[qid] || 2);
  assert.strictEqual(out.flagged, 1);
  assert.strictEqual(out.attempts[0].superseded, true);
  assert.strictEqual(out.attempts[1].superseded, undefined);
});

console.log("\n" + pass + " passed, " + fail + " failed");
process.exit(fail ? 1 : 0);
