/* FRM lesson runtime — core logic.
 * No DOM. Loaded inline in the generated page and require()-able by node tests.
 *
 * Evidence model
 * --------------
 * An attempt is recorded for every answer. What it proves depends on three things:
 *   fresh     — the item's solution had never been shown before this attempt;
 *   unaided   — no hint, reveal, learn check, diagnostic or imported legacy row;
 *   correct   — it matched the key.
 * "Demonstrated" needs fresh+unaided+correct evidence covering every subskill;
 * "Retained" needs that evidence per subskill on two different local dates (and,
 * for application objectives, a genuinely different case later on). Reviews are
 * repeats by design, so they never create freshness — they advance the schedule.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.FRMCore = factory();
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const VERSION = "3.1.0";
  const INTERVALS = [1, 3, 7, 14];
  const TZ = "Europe/Athens";
  const NON_EVIDENCE_MODES = ["recall", "diagnostic", "legacy", "practice-guided"];

  const num = (v) => (typeof v === "number" && isFinite(v) ? v : Number(v) || 0);
  const clean = (n) => Math.round(n * 1e6) / 1e6;

  /* ---------- formatting ---------- */
  function group(n) {
    const s = Math.abs(Math.round(n)).toString();
    return s.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }
  function money(n, opts) {
    const o = opts || {};
    const sign = n < 0 ? "\u2212" : "";
    return sign + (o.bare ? "" : "$") + group(n);
  }
  function signedMoney(n) {
    if (n > 0) return "+" + money(n);
    if (n < 0) return money(n);
    return "$0";
  }

  /* ---------- margin engine ----------
   * One-direction model: the reader is the party with positive exposure, so the
   * target variation-margin balance cannot fall below zero and a return can never
   * exceed what is actually held. Collateral held is effective (haircut-adjusted)
   * VM only; initial margin is tracked separately and never netted into VM.
   *
   * Rounding is applied to the movement, downward to the agreed increment, after
   * the MTA gate: a return is rounded towards zero so it cannot overshoot the
   * excess, and a call is rounded down so it cannot overshoot the shortfall.
   */
  function margin(p) {
    const exposure = num(p.exposure);
    const threshold = num(p.threshold);
    const held = num(p.held);
    const im = num(p.initialMargin);
    const mta = num(p.mta);
    const step = num(p.rounding);
    const inclusive = p.mtaInclusive !== false;

    const targetVM = Math.max(0, clean(exposure - threshold));
    const rawGap = clean(targetVM - held);
    const absGap = Math.abs(rawGap);
    const passesMta = mta === 0 ? rawGap !== 0 : (inclusive ? absGap >= mta : absGap > mta);

    const proposed = passesMta ? rawGap : 0;
    let transfer = proposed;
    if (step > 0 && proposed !== 0) {
      const magnitude = Math.floor(Math.abs(proposed) / step) * step;
      transfer = proposed > 0 ? magnitude : -magnitude;
    }
    let cappedReturn = false, cappedCall = false;
    if (transfer < 0 && -transfer > held) { transfer = -held; cappedReturn = true; }
    if (transfer > 0 && transfer > targetVM) { transfer = targetVM; cappedCall = true; }
    transfer = clean(transfer);
    if (transfer === 0) transfer = 0;   // normalise -0

    let direction = "none";
    if (transfer > 0) direction = "call";
    else if (transfer < 0) direction = "return";

    let suppressed = null;
    if (direction === "none" && rawGap !== 0) {
      if (!passesMta) suppressed = "mta";
      else if (step > 0) suppressed = "rounding";
    }

    const heldAfter = clean(held + transfer);
    return {
      exposure: exposure, threshold: threshold, held: held, initialMargin: im, mta: mta,
      rounding: step, mtaInclusive: inclusive,
      targetVM: targetVM, rawGap: rawGap, absGap: absGap,
      mtaApplied: !passesMta,
      proposed: proposed, transfer: transfer, direction: direction, suppressed: suppressed,
      rounded: step > 0 && clean(proposed) !== clean(transfer),
      cappedReturn: cappedReturn, cappedCall: cappedCall,
      totalRequired: clean(targetVM + im),
      heldAfter: heldAfter,
      unsecuredExposure: Math.max(0, clean(exposure - Math.max(heldAfter, 0))),
      excessCollateral: Math.max(0, clean(heldAfter - targetVM)),
      thresholdBand: Math.max(0, clean(Math.min(exposure, threshold)))
    };
  }

  /* ---------- haircut ----------
   * valuation percentage = 1 - haircut. Market value is the basis: to satisfy a
   * call of C with haircut h you must post C / (1 - h) of market value.
   */
  function haircutCall(call, haircutPct) {
    const h = num(haircutPct);
    const valuationPct = clean(1 - h);
    if (valuationPct <= 0) return { haircut: h, valuationPct: valuationPct, faceRequired: Infinity, creditPerUnit: 0 };
    return { haircut: h, valuationPct: valuationPct, faceRequired: Math.round(num(call) / valuationPct), exact: clean(num(call) / valuationPct), creditPerUnit: valuationPct };
  }
  function haircutCredit(face, haircutPct) {
    const h = num(haircutPct);
    return { haircut: h, valuationPct: clean(1 - h), credit: clean(num(face) * (1 - h)) };
  }

  /* ---------- local-date arithmetic (Europe/Athens) ---------- */
  function localDate(iso, tz) {
    const d = iso ? new Date(iso) : new Date();
    if (isNaN(d.getTime())) return null;
    try {
      return new Intl.DateTimeFormat("en-CA", {
        timeZone: tz || TZ, year: "numeric", month: "2-digit", day: "2-digit"
      }).format(d);
    } catch (e) { return null; }
  }
  function isDate(s) { return typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s); }
  function addDays(dateStr, n) {
    if (!isDate(dateStr)) return null;
    const d = new Date(dateStr + "T12:00:00Z");
    if (isNaN(d.getTime())) return null;
    d.setUTCDate(d.getUTCDate() + (num(n) || 0));
    return d.toISOString().slice(0, 10);
  }
  function daysBetween(a, b) {
    if (!isDate(a) || !isDate(b)) return null;
    return Math.round((new Date(b + "T12:00:00Z") - new Date(a + "T12:00:00Z")) / 86400000);
  }

  /* ---------- attempt log ---------- */
  function helpOf(a) { return (a && a.help_used) || []; }
  function isUnaided(a) {
    if (!a) return false;
    if (helpOf(a).length) return false;
    return NON_EVIDENCE_MODES.indexOf(a.mode) === -1;
  }
  function subskillsOf(a) { return Array.isArray(a && a.subskills) ? a.subskills : []; }
  function isQualifying(a, objective) {
    if (!a || a.correct !== true) return false;
    if (!isUnaided(a)) return false;
    if (a.fresh === false) return false;
    if (a.superseded === true) return false;      // scored against an older version of the item
    const o = objective || {};
    if (o.application && !a.applied) return false;
    return true;
  }

  function addAttempt(log, attempt) {
    const attempts = (log && log.attempts) ? log.attempts.slice() : [];
    if (attempts.some((x) => x.attempt_id === attempt.attempt_id)) {
      return { attempts: attempts, added: false };
    }
    attempts.push(attempt);
    attempts.sort((x, y) => String(x.ts).localeCompare(String(y.ts)) || String(x.attempt_id).localeCompare(String(y.attempt_id)));
    return { attempts: attempts, added: true };
  }

  function evidenceFor(objectiveId, attempts) {
    return attempts.filter((a) => a.objective_id === objectiveId);
  }
  function newestAttempt(attempts, questionId) {
    const mine = attempts.filter((a) => a.question_id === questionId);
    return mine.length ? mine[mine.length - 1] : null;
  }

  /* ---------- objective status ----------
   * Unseen -> Practiced -> Demonstrated -> Retained
   * Retained is per subskill: each one needs qualifying evidence on two different
   * days. One skill tested on Monday and a different skill on Tuesday is two days
   * of evidence for the objective but one day for each skill, so it is not retention.
   */
  function objectiveStatus(objective, attempts) {
    const mine = evidenceFor(objective.id, attempts).filter((a) => a.mode !== "diagnostic");
    if (!mine.length) {
      return { status: "Unseen", qualifying: 0, reasons: ["no attempts recorded"], dates: [], skills: {} };
    }
    const qual = mine.filter((a) => isQualifying(a, objective));
    const reasons = [];
    if (!qual.length) {
      const correctButAided = mine.some((a) => a.correct && helpOf(a).length);
      reasons.push(correctButAided ? "correct answers so far used a hint or reveal" : "no unaided correct answer yet");
      if (mine.some((a) => a.mode === "recall")) reasons.push("learn-check answers do not count as evidence");
      if (mine.some((a) => a.mode === "legacy")) reasons.push("legacy record without per-question evidence");
      return { status: "Practiced", qualifying: 0, reasons: reasons, dates: uniqueDates(mine), skills: {} };
    }

    const skills = {};
    (objective.subskills || []).forEach((s) => {
      const rows = qual.filter((a) => subskillsOf(a).indexOf(s.id) !== -1);
      skills[s.id] = {
        dates: uniqueDates(rows),
        questions: Array.from(new Set(rows.map((a) => a.question_id)))
      };
    });
    const missing = Object.keys(skills).filter((id) => skills[id].dates.length === 0);

    let demonstrated = missing.length === 0;
    if (demonstrated && objective.application) {
      const cases = new Set(qual.map((a) => a.case_id).filter(Boolean));
      if (cases.size < 2) {
        demonstrated = false;
        missing.push("second, different case");
        reasons.push("application objective: needs a genuinely different case");
      }
    }
    if (!demonstrated) {
      reasons.push("subskills not yet covered: " + missing.join(", "));
      return { status: "Practiced", qualifying: qual.length, missing: missing, reasons: reasons, dates: uniqueDates(qual), skills: skills };
    }

    const shorthanded = Object.keys(skills).filter((id) => skills[id].dates.length < 2);
    if (shorthanded.length) {
      return {
        status: "Demonstrated", qualifying: qual.length, missing: [], dates: uniqueDates(qual), skills: skills,
        reasons: ["each subskill needs later-day evidence to be Retained; waiting on: " + shorthanded.join(", ")]
      };
    }
    if (objective.application) {
      const first = qual.slice().sort((a, b) => String(a.ts).localeCompare(String(b.ts)))[0];
      const firstCase = first ? first.case_id : null;
      const laterDifferentCase = qual.some((a) => a.local_date > first.local_date && a.case_id && a.case_id !== firstCase);
      if (!laterDifferentCase) {
        return {
          status: "Demonstrated", qualifying: qual.length, missing: [], dates: uniqueDates(qual), skills: skills,
          reasons: ["application objective: retention needs a later-day answer on a different case"]
        };
      }
    }
    return {
      status: "Retained", qualifying: qual.length, missing: [], dates: uniqueDates(qual), skills: skills,
      reasons: ["every subskill answered unaided on two separate days"]
    };
  }
  function uniqueDates(attempts) {
    const s = new Set();
    (attempts || []).forEach((a) => { if (isDate(a.local_date)) s.add(a.local_date); });
    return Array.from(s).sort();
  }

  /* ---------- review schedule ----------
   * A clean answer on a due day advances one rung (1, 3, 7, 14). A day only counts
   * once, so hammering the same question cannot jump the ladder. A miss or a helped
   * answer resets to a fresh attempt tomorrow. "Overdue" includes today.
   */
  function reviewState(objectiveId, attempts, today) {
    const mine = (attempts || [])
      .filter((a) => a.objective_id === objectiveId && NON_EVIDENCE_MODES.indexOf(a.mode) === -1)
      .filter((a) => a.superseded !== true)   // retired evidence cannot move a ladder
      .slice()
      .sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
    if (!mine.length) {
      return { stage: 0, due: today, reason: "not started", overdue: false, clean: 0, lastClean: null };
    }
    const last = mine[mine.length - 1];
    const lastDate = isDate(last.local_date) ? last.local_date : today;

    if (!(isUnaided(last) && last.correct === true)) {
      const due = addDays(lastDate, 1) || today;
      return {
        stage: 0, due: due, reason: "last attempt was missed or helped — fresh attempt tomorrow",
        overdue: due <= today, clean: 0, lastClean: null
      };
    }

    // Walk the log in order. A miss or helped answer resets the ladder, and rungs
    // before the most recent reset no longer count — otherwise a learner who
    // climbed to 14 days and then failed would jump straight back to 14.
    let stage = 0, due = null, lastClean = null, resetAt = null;
    const counted = new Set();
    mine.forEach((a) => {
      if (!isDate(a.local_date)) return;
      const clean = isUnaided(a) && a.correct === true;
      if (!clean) {
        if (!resetAt || a.local_date >= resetAt) {
          resetAt = a.local_date;
          stage = 0;
          due = addDays(a.local_date, 1) || today;
          lastClean = null;
          counted.clear();
        }
        return;
      }
      if (resetAt && a.local_date < resetAt) return;
      if (counted.has(a.local_date)) return;          // one rung per day
      counted.add(a.local_date);
      if (due === null) { due = addDays(a.local_date, INTERVALS[0]) || today; lastClean = a.local_date; return; }
      if (a.local_date >= due) {
        stage = Math.min(stage + 1, INTERVALS.length - 1);
        lastClean = a.local_date;
        due = addDays(a.local_date, INTERVALS[stage]) || today;
      }
    });
    if (resetAt && !lastClean) {
      return { stage: 0, due: addDays(resetAt, 1) || today, reason: "reset after a miss — fresh attempt tomorrow",
        overdue: (addDays(resetAt, 1) || today) <= today, clean: 0, lastClean: null };
    }
    return {
      stage: stage, due: due || today,
      reason: stage === 0
        ? "next review on day " + INTERVALS[0]
        : "review " + (stage + 1) + " of " + INTERVALS.length + " (day " + INTERVALS[stage] + ")",
      overdue: due <= today,
      clean: counted.size,
      lastClean: lastClean
    };
  }

  /* ---------- grading ----------
   * Numbers must be the whole answer: no trailing junk, no partial parses.
   * Accepted: 50000, 50,000, 50.000 (thousands), 50 000, $50,000, +50,000,
   * (50,000), -50,000, 0.98, 1.234,56, 5%.
   */
  function parseNumber(text) {
    if (typeof text === "number") return isFinite(text) ? text : NaN;
    if (text == null) return NaN;
    let s = String(text).trim();
    if (!s) return NaN;
    let neg = false;
    if (/^\(.*\)$/.test(s)) { neg = true; s = s.slice(1, -1).trim(); }
    s = s.replace(/[\s\u00a0]/g, "").replace(/^\$/, "").replace(/\$$/, "");
    let pct = false;
    if (s.slice(-1) === "%") { pct = true; s = s.slice(0, -1); }
    if (s.charAt(0) === "+") s = s.slice(1);
    else if (s.charAt(0) === "-" || s.charAt(0) === "\u2212") { neg = !neg; s = s.slice(1); }
    if (!/^\d[\d.,]*$/.test(s)) return NaN;
    let norm;
    const hasComma = s.indexOf(",") !== -1, hasDot = s.indexOf(".") !== -1;
    if (hasComma && hasDot) {
      const lastSep = Math.max(s.lastIndexOf(","), s.lastIndexOf("."));
      const intPart = s.slice(0, lastSep).replace(/[.,]/g, "");
      const frac = s.slice(lastSep + 1);
      if (!/^\d+$/.test(frac) || !/^\d+$/.test(intPart)) return NaN;
      norm = intPart + "." + frac;
    } else if (hasComma || hasDot) {
      const sep = hasComma ? "," : ".";
      const parts = s.split(sep);
      if (parts.some((x) => x === "" || !/^\d+$/.test(x))) return NaN;
      if (parts.length > 2) {
        if (!parts.slice(1).every((g) => g.length === 3)) return NaN;
        norm = parts.join("");
      } else {
        const intPart = parts[0], frac = parts[1];
        const intZero = /^0+$/.test(intPart);
        norm = (frac.length === 3 && !intZero) ? intPart + frac : intPart + "." + frac;
      }
    } else {
      norm = s;
    }
    const v = Number(norm);
    if (!isFinite(v)) return NaN;
    return (neg ? -v : v) * (pct ? 0.01 : 1);
  }
  function gradeNumeric(response, spec) {
    const v = parseNumber(response);
    const expected = num(spec && spec.value);
    if (isNaN(v)) return { correct: false, parsed: null, expected: expected, note: "could not read a number from that answer" };
    const tol = spec && spec.tolerance != null ? num(spec.tolerance) : 0;
    return { correct: Math.abs(v - expected) <= tol + 1e-9, parsed: v, expected: expected, tolerance: tol };
  }
  function normaliseText(s) {
    return String(s == null ? "" : s)
      .toLowerCase()
      .replace(/[\u2019']/g, "'")
      .replace(/[^a-z0-9%$\-\s.]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }
  function gradeText(response, accepted) {
    const r = normaliseText(response);
    const hit = (accepted || []).some((a) => normaliseText(a) === r);
    return { correct: hit, normalised: r, accepted: accepted || [] };
  }
  function gradeChoice(response, key) {
    return { correct: String(response).trim().toUpperCase() === String(key).trim().toUpperCase() };
  }
  function grade(item, response) {
    if (!item) return { correct: false };
    if (item.answer && item.answer.kind === "numeric") return gradeNumeric(response, item.answer);
    if (item.answer && item.answer.kind === "text") return gradeText(response, item.answer.accepted);
    return gradeChoice(response, item.correct_answer);
  }

  /* ---------- run scoring and retry routing ----------
   * A run is scored only from its own responses. An unanswered question is wrong;
   * it is never filled in from an older run.
   */
  function scoreRun(ids, items, answers) {
    const byId = {};
    (items || []).forEach((it) => { byId[it.id] = it; });
    const rows = (ids || []).map((id, index) => {
      const item = byId[id] || null;
      const answer = answers ? answers[id] : null;
      const has = answer && answer.response !== undefined && answer.response !== null && answer.response !== "";
      // The answer was graded when it was given, against the option order the
      // learner actually saw; re-grading here would use a different order.
      const correct = has && (typeof answer.correct === "boolean")
        ? answer.correct
        : (has && item ? grade(item, answer.response).correct : false);
      return { index: index, id: id, item: item, answered: !!has, response: has ? answer.response : null, correct: correct };
    });
    const correct = rows.filter((r) => r.correct).length;
    return { rows: rows, correct: correct, total: rows.length, pct: rows.length ? Math.round((correct / rows.length) * 100) : 0 };
  }

  function needsPractice(attempts, questionId) {
    const last = newestAttempt(attempts, questionId);
    return last ? last.correct !== true : false;
  }

  /* ---------- progress import ----------
   * The whole payload is checked before anything is written, so a malformed file
   * cannot half-apply and break the next launch.
   */
  function validateProgress(data, readingKey) {
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("not a progress file");
    if (data.schema !== "frm-lesson-progress/3") throw new Error("unsupported progress schema");
    if (data.key !== readingKey) throw new Error("progress belongs to " + data.key + ", not " + readingKey);
    if (!Array.isArray(data.attempts)) throw new Error("attempts is missing or not a list");
    const seen = new Set();
    data.attempts.forEach((a, i) => {
      const at = "attempt " + (i + 1);
      if (!a || typeof a !== "object") throw new Error(at + " is not an object");
      if (typeof a.attempt_id !== "string" || !a.attempt_id) throw new Error(at + " has no attempt id");
      if (seen.has(a.attempt_id)) throw new Error(at + " repeats id " + a.attempt_id);
      seen.add(a.attempt_id);
      if (typeof a.question_id !== "string" || !a.question_id) throw new Error(at + " has no question id");
      if (typeof a.correct !== "boolean") throw new Error(at + " has no correct flag");
      if (a.ts != null && (typeof a.ts !== "string" || isNaN(Date.parse(a.ts)))) throw new Error(at + " has an unreadable timestamp");
      if (a.local_date != null && !isDate(a.local_date)) throw new Error(at + " has an invalid local date");
      if (a.objective_id != null && typeof a.objective_id !== "string") throw new Error(at + " has a non-text objective");
      if (a.mode != null && typeof a.mode !== "string") throw new Error(at + " has a non-text mode");
      if (a.fresh != null && typeof a.fresh !== "boolean") throw new Error(at + " has a non-boolean fresh flag");
      if (a.applied != null && typeof a.applied !== "boolean") throw new Error(at + " has a non-boolean applied flag");
      if (a.case_id != null && typeof a.case_id !== "string") throw new Error(at + " has a non-text case id");
      if (a.evidence_version != null && typeof a.evidence_version !== "number") throw new Error(at + " has a non-numeric evidence version");
      if (a.help_used != null && !Array.isArray(a.help_used)) throw new Error(at + " has a help list that is not a list");
      if ((a.help_used || []).some((h) => typeof h !== "string")) throw new Error(at + " has a non-text help entry");
      if (a.subskills != null && !Array.isArray(a.subskills)) throw new Error(at + " has subskills that are not a list");
      if ((a.subskills || []).some((sk) => typeof sk !== "string" || !sk)) throw new Error(at + " has a non-text subskill id");
    });
    return true;
  }


  /* ---------- queue selection ----------
   * Shared by the UI and the recovery test: which items should be served next for
   * an objective. Missing subskills come first, then unseen items, then review
   * variants; an item answered today is the last resort, never the first choice.
   */
  function missingSubskills(objective, attempts) {
    const st = objectiveStatus(objective, attempts);
    if (st.status === "Retained") return [];
    // Before demonstration a subskill needs one qualifying answer; after it, it
    // needs that answer repeated on a later day. Both are gaps the queue serves.
    const need = st.status === "Practiced" ? 1 : 2;
    return (objective.subskills || []).map((x) => x.id).filter((sid) => {
      const days = (st.skills && st.skills[sid] && st.skills[sid].dates.length) || 0;
      return days < need;
    });
  }

  function pickReviewItems(objective, items, attempts, today, limit) {
    const missing = missingSubskills(objective, attempts);
    const latest = {};
    (attempts || []).forEach((a) => { if (a.superseded !== true && a.question_id) latest[a.question_id] = a; });
    // An application objective awards its credit through application items: a plain
    // recall item tagged with the subskill cannot close that gap, however often it is
    // queued. Where the pack marks an item as applied, only those count.
    const eligible = (items || []).filter((i) => i.objective === objective.id)
      .filter((i) => !objective.application || i.applied === true);
    const pool = eligible.length ? eligible : (items || []).filter((i) => i.objective === objective.id);
    const covered = [];
    const rank = (it) => {
      const skills = Array.isArray(it.subskills) ? it.subskills : [];
      const fresh = skills.some((x) => missing.indexOf(x) !== -1 && covered.indexOf(x) === -1) ? 0 : 1;
      const covers = skills.some((x) => missing.indexOf(x) !== -1) ? 0 : 1;
      const seen = latest[it.id] ? 1 : 0;
      const review = it.variant === "review" ? 0 : 1;
      const todayHit = latest[it.id] && latest[it.id].local_date === today ? 1 : 0;
      return fresh * 1000 + covers * 100 + seen * 10 + review * 2 + todayHit;
    };
    const out = [];
    const take = limit || 2;
    // Greedy, one slot at a time: after a pick, the subskill it covers is spoken for, so
    // the next slot goes to an item that closes a different gap rather than a second
    // question on the same subskill.
    while (out.length < take) {
      const ranked = pool.filter((it) => out.indexOf(it) === -1).sort((a, b) => rank(a) - rank(b));
      if (!ranked.length) break;
      const pick = ranked[0];
      out.push(pick);
      (Array.isArray(pick.subskills) ? pick.subskills : []).forEach((s) => {
        if (missing.indexOf(s) !== -1 && covered.indexOf(s) === -1) covered.push(s);
      });
    }
    return out;
  }

  // What to write to the evidence log when an exam is submitted: the questions the
  // learner actually answered. Blanks count against the score, but they are not
  // exposure — nothing was asked and no solution was shown.
  function examRecords(queue, items, answers) {
    const rows = scoreRun(queue, items, answers).rows;
    return rows.filter((r) => r.item && r.answered).map((r) => ({
      item: r.item, response: r.response, correct: r.correct
    }));
  }

  // current may be a number (pack-wide) or a function question id -> version, so a
  // single corrected item retires only the evidence that item earned.
  function supersede(attempts, current) {
    const versionOf = typeof current === "function" ? current : () => current;
    let flagged = 0;
    const out = (attempts || []).map((a) => {
      const v = typeof a.evidence_version === "number" ? a.evidence_version : 1;
      const need = versionOf(a.question_id);
      if (a.superseded === true || !(v < need)) return a;
      flagged++;
      return Object.assign({}, a, { superseded: true, evidence: "superseded" });
    });
    return { attempts: out, flagged: flagged };
  }

  function mergeProgress(current, incoming) {
    const base = (current && current.attempts) ? current.attempts.slice() : [];
    const seen = new Set(base.map((a) => a.attempt_id));
    let added = 0, skipped = 0;
    (incoming.attempts || []).forEach((a) => {
      if (!a || !a.attempt_id) { skipped++; return; }
      if (seen.has(a.attempt_id)) { skipped++; return; }
      seen.add(a.attempt_id);
      base.push(a); added++;
    });
    base.sort((x, y) => String(x.ts).localeCompare(String(y.ts)) || String(x.attempt_id).localeCompare(String(y.attempt_id)));
    return { attempts: base, added: added, skipped: skipped };
  }

  /* ---------- legacy migration ---------- */
  function migrateLegacy(legacy, nowIso, readingKey) {
    const out = [];
    if (!legacy || !legacy.answered) return out;
    Object.keys(legacy.answered).forEach((qid, i) => {
      const rec = legacy.answered[qid] || {};
      const ts = rec.ts || rec.at || nowIso;
      const correct = rec.correct === true || rec.correct === 1;
      out.push({
        attempt_id: "legacy-" + readingKey + "-" + qid + "-" + i,
        question_id: qid,
        objective_id: rec.lo || null,
        subskills: [],
        response: rec.response != null ? rec.response : (rec.chosen != null ? rec.chosen : null),
        correct: correct,
        score: correct ? 1 : 0,
        mode: "legacy",
        fresh: false,
        help_used: ["legacy-import"],
        applied: false,
        local_date: rec.ts ? localDate(rec.ts) : null,
        ts: ts,
        evidence: "legacy",
        mistake_tag: null
      });
    });
    return out;
  }

  return {
    VERSION: VERSION, INTERVALS: INTERVALS, TZ: TZ,
    money: money, signedMoney: signedMoney, num: num, clean: clean,
    margin: margin, haircutCall: haircutCall, haircutCredit: haircutCredit,
    localDate: localDate, addDays: addDays, daysBetween: daysBetween, isDate: isDate,
    addAttempt: addAttempt, objectiveStatus: objectiveStatus, reviewState: reviewState,
    isQualifying: isQualifying, isUnaided: isUnaided, uniqueDates: uniqueDates,
    newestAttempt: newestAttempt, needsPractice: needsPractice,
    parseNumber: parseNumber, gradeNumeric: gradeNumeric, gradeText: gradeText,
    gradeChoice: gradeChoice, grade: grade, normaliseText: normaliseText,
    scoreRun: scoreRun, validateProgress: validateProgress, mergeProgress: mergeProgress,
    supersede: supersede, missingSubskills: missingSubskills, pickReviewItems: pickReviewItems,
    examRecords: examRecords,
    migrateLegacy: migrateLegacy
  };
}));
