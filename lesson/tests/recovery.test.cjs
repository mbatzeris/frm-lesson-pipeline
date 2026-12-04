"use strict";
/* End-to-end recovery gate: a learner who gets things wrong must still be able
 * to demonstrate and retain every objective through normal navigation.
 *   node lesson/tests/recovery.test.cjs chapters/r35-collateral/pack.json
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const C = require("../runtime/core.js");

const packPath = process.argv[2] || path.join(__dirname, "../../chapters/r35-collateral/pack.json");
const P = JSON.parse(fs.readFileSync(packPath, "utf8"));

let pass = 0, fail = 0;
function t(name, fn) {
  try { fn(); pass++; console.log("  ok   " + name); }
  catch (e) { fail++; console.log("  FAIL " + name + "\n       " + e.message); }
}

/* ---- a learner model: answers through the same rules the page uses ---- */
function Learner() {
  this.attempts = [];
  this.clock = 0;
}
Learner.prototype.day = function (n) {
  const d = new Date(Date.UTC(2026, 0, 5 + n));
  return d.toISOString().slice(0, 10);
};
Learner.prototype.seen = function (qid) {
  return this.attempts.some((a) => a.question_id === qid);
};
Learner.prototype.answeredToday = function (qid, date) {
  return this.attempts.some((a) => a.question_id === qid && a.local_date === date);
};
Learner.prototype.answer = function (item, dayIndex, opts) {
  const o = opts || {};
  const date = this.day(dayIndex);
  const prior = this.answeredToday(item.id, date);
  const correct = o.correct !== false;
  this.attempts.push({
    attempt_id: "a" + this.attempts.length,
    question_id: item.id,
    objective_id: item.objective,
    subskills: item.subskills || [],
    correct: correct,
    mode: o.mode || "practice",
    fresh: prior ? false : true,
    evidence_version: item.version || 1,
    help_used: o.help || [],
    applied: !!item.applied,
    case_id: item.case_id || null,
    local_date: date,
    ts: date + "T10:00:00Z"
  });
};
Learner.prototype.status = function (o) { return C.objectiveStatus(o, this.attempts); };
Learner.prototype.next = function (o, date, limit) {
  return C.pickReviewItems(o, P.items, this.attempts, date, limit || 2);
};

function byId(id) { return P.items.filter((i) => i.id === id)[0]; }

console.log("\nrecovery through the normal queue");
const L = new Learner();

// Day 0: answer every initial item, but deliberately miss the first one that
// covers each subskill. This is the learner who needs the practice.
const missed = new Set();
P.objectives.forEach((o) => {
  (o.subskills || []).forEach((s) => {
    const it = P.items.filter((i) => i.variant === "initial" && (i.subskills || []).indexOf(s.id) !== -1)[0];
    if (it) missed.add(it.id);
  });
});
P.items.filter((i) => i.variant === "initial").forEach((it) => {
  L.answer(it, 0, { correct: !missed.has(it.id) });
});
const afterFirst = P.objectives.map((o) => ({ id: o.id, st: L.status(o).status }));
const blocked = afterFirst.filter((r) => r.st !== "Demonstrated" && r.st !== "Retained");
console.log("  after the first sitting:", afterFirst.map((r) => r.id + "=" + r.st).join(", "));
assert.ok(blocked.length > 0, "the scenario must actually start from misses");

// Days 1..6: whatever is still Practiced, serve the queue's next unseen item.
let dayIndex = 1;
for (let round = 0; round < 6; round++) {
  const pending = P.objectives.filter((o) => {
    const st = L.status(o).status;
    return st !== "Demonstrated" && st !== "Retained";
  });
  if (!pending.length) break;
  pending.forEach((o) => {
    const picks = L.next(o, L.day(dayIndex), 3);
    picks.forEach((it) => {
      if (!it) return;
      if (L.status(o).status === "Demonstrated" || L.status(o).status === "Retained") return;
      L.answer(it, dayIndex, { correct: true });
    });
  });
  dayIndex++;
}

t("every objective can be demonstrated after first-attempt misses", () => {
  const stuck = P.objectives.filter((o) => {
    const st = L.status(o).status;
    return st !== "Demonstrated" && st !== "Retained";
  });
  assert.deepStrictEqual(stuck.map((o) => o.id), [],
    "stuck: " + stuck.map((o) => o.id + " " + L.status(o).status + " " + JSON.stringify(L.status(o).missing)).join("; "));
});
t("no objective was demonstrated by repeating the item it missed", () => {
  const replayed = L.attempts.filter((a) => a.fresh === false && a.correct && a.mode !== "review");
  replayed.forEach((a) => {
    const o = P.objectives.filter((x) => x.id === a.objective_id)[0];
    assert.ok(!C.isQualifying(a, o), "a replayed answer must not qualify");
  });
});

// Retention: later days, same subskills, and for application objectives a
// different case on a later day.
let retainDay = dayIndex;
for (let round = 0; round < 8; round++) {
  const pending = P.objectives.filter((o) => L.status(o).status !== "Retained");
  if (!pending.length) break;
  pending.forEach((o) => {
    const picks = L.next(o, L.day(retainDay), 2);
    picks.forEach((it) => { if (it) L.answer(it, retainDay, { correct: true }); });
  });
  retainDay += 3;
}

t("every objective reaches Retained through reviews alone", () => {
  const stuck = P.objectives.filter((o) => L.status(o).status !== "Retained");
  assert.deepStrictEqual(stuck.map((o) => o.id + " " + L.status(o).status + " " +
    JSON.stringify(L.status(o).reasons)), []);
});
t("retention used a later day for every subskill", () => {
  P.objectives.forEach((o) => {
    const st = L.status(o);
    Object.keys(st.skills).forEach((sid) => {
      assert.ok(st.skills[sid].dates.length >= 2, o.id + " " + sid + " has " + st.skills[sid].dates.length + " day(s)");
    });
  });
});

console.log("\nladder reset");
t("a miss at the 14-day rung returns the ladder to tomorrow, not to 14", () => {
  const o = P.objectives[0];
  const log = [];
  const at = (date, correct) => log.push({
    attempt_id: "L" + log.length, question_id: "Q", objective_id: o.id, subskills: [o.subskills[0].id],
    correct: correct, mode: "practice", fresh: true, help_used: [], applied: true, case_id: "c",
    local_date: date, ts: date + "T09:00:00Z"
  });
  at("2026-01-05", true);
  at("2026-01-06", true);
  at("2026-01-09", true);
  at("2026-01-16", true);
  const before = C.reviewState(o.id, log, "2026-01-16");
  at("2026-01-20", false);
  at("2026-01-21", true);
  const after = C.reviewState(o.id, log, "2026-01-21");
  assert.strictEqual(before.stage, 3, "expected the 14-day rung before the miss");
  assert.strictEqual(after.stage, 1, "one correct answer after the reset is one rung, not a rebuilt ladder");
  assert.strictEqual(after.due, "2026-01-24", "3 days out, not 14");
  assert.ok(after.stage < before.stage, "the pre-reset rungs must not come back");
});

console.log("\nevidence versions");
t("older attempts are kept but never count as credit", () => {
  const o = P.objectives[0];
  const rows = [{
    attempt_id: "old1", question_id: "R35-Q10", objective_id: o.id, subskills: o.subskills.map((s) => s.id),
    correct: true, mode: "practice", fresh: true, help_used: [], applied: true, local_date: "2026-01-05",
    ts: "2026-01-05T09:00:00Z", evidence_version: 1
  }];
  const out = C.supersede(rows, 2);
  assert.strictEqual(out.flagged, 1);
  assert.strictEqual(out.attempts[0].superseded, true);
  assert.strictEqual(out.attempts.length, 1, "history is kept, not deleted");
  assert.ok(!C.isQualifying(out.attempts[0], o), "superseded evidence must not qualify");
});

console.log("\nimport validation");
t("subskills that are not a list are rejected", () => {
  const bad = { schema: "frm-lesson-progress/3", key: P.reading.key, attempts: [
    { attempt_id: "x", question_id: "Q", correct: true, subskills: { "35.a.s1": true } }] };
  assert.throws(() => C.validateProgress(bad, P.reading.key), /subskills that are not a list/);
});
t("a help list that is not a list is rejected", () => {
  const bad = { schema: "frm-lesson-progress/3", key: P.reading.key, attempts: [
    { attempt_id: "x", question_id: "Q", correct: true, help_used: "reveal" }] };
  assert.throws(() => C.validateProgress(bad, P.reading.key), /help list that is not a list/);
});
t("a non-boolean applied flag is rejected", () => {
  const bad = { schema: "frm-lesson-progress/3", key: P.reading.key, attempts: [
    { attempt_id: "x", question_id: "Q", correct: true, applied: "yes" }] };
  assert.throws(() => C.validateProgress(bad, P.reading.key), /non-boolean applied/);
});

console.log("\noption order");
t("no displayed position holds more than 40% of the keys", () => {
  const mcq = P.items.filter((i) => i.options);
  const pos = { 1: 0, 2: 0, 3: 0, 4: 0 };
  mcq.forEach((it) => {
    const keys = Object.keys(it.options);
    pos[keys.indexOf(it.correct_answer) + 1] += 1;
  });
  Object.keys(pos).forEach((k) => {
    assert.ok(pos[k] <= mcq.length * 0.4, "position " + k + " holds " + pos[k] + " of " + mcq.length);
  });
});

console.log("\n" + pass + " passed, " + fail + " failed");
process.exit(fail ? 1 : 0);
