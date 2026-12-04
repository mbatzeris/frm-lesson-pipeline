/* FRM lesson runtime — state, storage, evidence, rail, diagnose, learn. */
(function () {
  "use strict";
  var C = window.FRMCore;
  var P = window.LESSON.pack;
  var KEY = "frm-lesson:v3:" + P.curriculum.exam_year + ":" + P.reading.key;
  var LEGACY_KEY = P.reading.legacy_storage_key || null;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]; }); };

  var App = window.App = {
    state: null,
    stage: "diagnose",
    diag: { i: 0, answers: [] },
    learn: { chunk: 0 },
    drill: { queue: [], i: 0, answers: {}, submitted: false, mode: "practice", retry: false },
    lab: { mode: "guided", step: 0, revealed: {}, params: null },
    today: C.localDate(new Date().toISOString())
  };

  /* ---------- state ---------- */
  function blankState() {
    return {
      schema: "frm-lesson-progress/3",
      key: P.reading.key,
      exam_year: P.curriculum.exam_year,
      attempts: [],
      session: { stage: "diagnose", question_id: null, queue: [], queue_pos: 0, drill_mode: "practice" },
      ui: { chunks_seen: {}, chunks_skipped: {}, recall_done: {}, desk_done: {}, seq_done: false, risks_done: {} },
      legacy_imported: false
    };
  }

  function load() {
    var raw = null;
    try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
    var st = blankState();
    if (raw) {
      try {
        var parsed = JSON.parse(raw);
        if (parsed && parsed.key === P.reading.key) st = Object.assign(st, parsed);
      } catch (e) { /* corrupt: keep a copy, start clean */ }
    }
    if (!st.legacy_imported && LEGACY_KEY) {
      var legacyRaw = null;
      try { legacyRaw = localStorage.getItem(LEGACY_KEY); } catch (e) { }
      if (legacyRaw) {
        try {
          var legacy = JSON.parse(legacyRaw);
          var rows = C.migrateLegacy(legacy, new Date().toISOString(), P.reading.key);
          if (rows.length) {
            var merged = C.mergeProgress(st, { attempts: rows });
            st.attempts = merged.attempts;
          }
          st.legacy_imported = true;
          st.legacy_note = rows.length + " attempt(s) imported from the previous lesson (practice evidence only)";
        } catch (e) { }
      } else {
        st.legacy_imported = true;
      }
    }
    st.session = st.session || {};
    // older builds kept one draft in session.run; carry it into the keyed map
    if (!st.session.drafts) {
      st.session.drafts = {};
      if (st.session.run && st.session.run.id) st.session.drafts[st.session.run.id] = st.session.run;
    }
    remember(st.attempts);
    App.state = st;
    if (!st.ui) st.ui = {};
    return st;
  }

  /* ---------- persistence ----------
   * One transaction per write. The tab acquires the per-pack lock FIRST, then reads
   * the stored copy, merges its own change and persists, all inside the lock, so two
   * tabs can never interleave a read and a write. There is no unlocked first write.
   * Attempts are append-only and unioned by attempt_id; run drafts are keyed by run
   * id and owned by the tab named in sessionStorage; stage is this tab's view. A
   * failed merge or write leaves the last good record untouched and surfaces the
   * error, and every save returns a promise the caller can await.
   */
  var TAB = (function () {
    var t = null;
    try { t = window.sessionStorage.getItem("frm-tab"); } catch (e) { t = null; }
    if (!t) {
      t = "tab-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 7);
      try { window.sessionStorage.setItem("frm-tab", t); } catch (e) { }
    }
    return t;
  })();
  // pointers are namespaced per chapter so two chapters in one tab keep their own
  var ACTIVE_RUN_KEY = "frm-active-run:" + P.reading.key;
  var STAGE_KEY = "frm-stage:" + P.reading.key;
  var LOCK = "frm-lesson-write:" + KEY;
  var DRAFT_LIMIT = 24;
  var seen = {};
  var saveChain = Promise.resolve();
  var saveDepth = 0;

  function remember(rows) {
    (rows || []).forEach(function (a) {
      if (!a || !a.attempt_id) return;
      var prior = seen[a.attempt_id];
      seen[a.attempt_id] = (prior && prior.superseded === true) ? prior : a;
    });
  }

  function unionAttempts() {
    var out = [], added = {};
    Array.prototype.slice.call(arguments).forEach(function (list) {
      (list || []).forEach(function (a) {
        if (!a || !a.attempt_id || added[a.attempt_id]) return;
        added[a.attempt_id] = true;
        out.push(a.superseded !== true && seen[a.attempt_id] && seen[a.attempt_id].superseded === true
          ? seen[a.attempt_id] : a);
      });
    });
    return out;
  }

  function readLatest() {
    var raw = localStorage.getItem(KEY);
    if (!raw) return null;
    var p = JSON.parse(raw);            // throws on corruption: the caller refuses to overwrite
    if (!p || p.key !== P.reading.key) return null;
    return p;
  }

  function myActiveRun() {
    try { return window.sessionStorage.getItem(ACTIVE_RUN_KEY); } catch (e) { return null; }
  }

  function isTerminal(d) {
    return !!(d && (d.submitted === true || d.abandoned === true));
  }

  // An export carries whatever run was open when it was written. Restoring it is a
  // deliberate act now, so the copy is stamped with that moment: it survives the reset that
  // may have happened in between, and the answers it collects afterwards count as new.
  function adoptDrafts(imported) {
    var taken = 0;
    App.state.session = App.state.session || {};
    App.state.session.drafts = App.state.session.drafts || {};
    Object.keys(imported || {}).forEach(function (id) {
      var inc = imported[id];
      if (!inc || typeof inc !== "object" || !inc.id) return;
      var mine = App.state.session.drafts[id];
      if (mine && isTerminal(mine)) return;                  // a submitted run stays submitted
      if (isTerminal(inc)) return;                           // never resurrect a finished run
      if (mine && String(mine.updated_at || "") >= String(inc.updated_at || "")) return;
      var copy = Object.assign({}, inc);
      copy.restoredAt = new Date().toISOString();
      copy.updated_at = copy.restoredAt;
      App.state.session.drafts[id] = copy;
      taken++;
      if (!window.sessionStorage.getItem(ACTIVE_RUN_KEY)) {
        try { window.sessionStorage.setItem(ACTIVE_RUN_KEY, id); } catch (e) { }
      }
    });
    return taken;
  }

  // Terminal drafts go first, oldest first, and an active run is never dropped — the
  // old code deleted the earliest keys whatever state those runs were in.
  function pruneDrafts(drafts) {
    var ids = Object.keys(drafts);
    var excess = ids.length - DRAFT_LIMIT;
    if (excess <= 0) return drafts;
    var terminal = ids.filter(function (id) {
      var d = drafts[id] || {};
      return d.submitted === true || d.abandoned === true;
    }).sort(function (a, b) {
      return String(drafts[a].updated_at || "").localeCompare(String(drafts[b].updated_at || ""));
    });
    var mine = myActiveRun();
    terminal.forEach(function (id) {
      if (excess > 0 && id !== mine) { delete drafts[id]; excess--; }
    });
    return drafts;
  }

  // Transient: it describes the last write attempt, never the stored profile.
  var TRANSIENT_UI = ["save_error", "save_error_at"];

  function stripTransient(ui) {
    var out = Object.assign({}, ui || {});
    TRANSIENT_UI.forEach(function (k) { delete out[k]; });
    return out;
  }

  function isAfterReset(run, resetAt) {
    if (!resetAt) return true;
    // A stale tab can edit a pre-reset exam, which gives the draft a fresh updated_at;
    // the run's start time is what says whether it belongs to this profile generation.
    var started = run.restoredAt || run.startedAt || run.started_at || null;
    return !!started && String(started) > resetAt;
  }

  function attemptAfterReset(a, resetAt) {
    if (!resetAt) return true;
    // A card the learner was looking at when the reset happened belongs to the discarded
    // period, even if its answer was only committed afterwards.
    if (a && a.rendered_at && String(a.rendered_at) < String(resetAt)) return false;
    // An exam opened before a reset is not a later-day review: its answers are invalid
    // even when the learner only pressed submit afterwards. The run's start is the fact
    // that decides, exactly as it does for drafts.
    var start = a && (a.run_started_at || null);
    if (start) return String(start) > resetAt;
    return String((a && a.ts) || "") > resetAt;
  }

  // The per-item learn flags are maps inside one ui object: a shallow merge lets whichever
  // tab writes last drop the other tab's entries. Merge them key by key instead.
  var UI_MAPS = ["chunks_seen", "chunks_skipped", "recall_done", "desk_done", "risks_done"];
  function mergeUi(base, incoming) {
    var b = base || {}, m = incoming || {};
    var out = Object.assign({}, b, m);
    UI_MAPS.forEach(function (k) {
      out[k] = Object.assign({}, b[k] || {}, m[k] || {});
    });
    out.seq_done = !!(b.seq_done || m.seq_done);
    return out;
  }

  // Feedback shown for a check that predates the reset is no longer true: forget it so the
  // card can be answered again under the new period.
  function scrubRecall(ui, resetAt) {
    if (!ui || !resetAt || !ui.recall_done) return ui;
    Object.keys(ui.recall_done).forEach(function (id) {
      var d = ui.recall_done[id] || {};
      var seen = d.rendered_at || d.ts;
      if (seen && String(seen) < String(resetAt)) delete ui.recall_done[id];
    });
    return ui;
  }

  function mergeInto(latest, mine) {
    if (!latest) {
      var solo = JSON.parse(JSON.stringify(mine));
      solo.ui = stripTransient(solo.ui);
      if (solo.reset_at) {
        solo.attempts = (solo.attempts || []).filter(function (a) { return attemptAfterReset(a, solo.reset_at); });
        var keep = {};
        Object.keys((solo.session && solo.session.drafts) || {}).forEach(function (id) {
          if (isAfterReset(solo.session.drafts[id], solo.reset_at)) keep[id] = solo.session.drafts[id];
        });
        solo.session.drafts = keep;
      }
      return solo;
    }
    var out = JSON.parse(JSON.stringify(latest));
    // The newest reset wins, and it is applied to attempts and drafts BEFORE the write.
    var resetAt = out.reset_at || null;
    if (mine.reset_at && (!resetAt || mine.reset_at > resetAt)) resetAt = mine.reset_at;
    out.reset_at = resetAt;

    out.attempts = unionAttempts(latest.attempts, mine.attempts,
      Object.keys(seen).map(function (k) { return seen[k]; }));
    if (resetAt) {
      out.attempts = out.attempts.filter(function (a) { return attemptAfterReset(a, resetAt); });
    }
    out.session = out.session || {};
    // A draft belongs to the tab that owns it: this tab may replace only the run it
    // is actually on, and takes whatever other tabs committed for every other run.
    var mineDrafts = (mine.session && mine.session.drafts) || {};
    var outDrafts = Object.assign({}, out.session.drafts || {});
    var mineActive = myActiveRun();
    Object.keys(mineDrafts).forEach(function (id) {
      var stored = outDrafts[id];
      var incoming = mineDrafts[id];
      // A submitted run is final. A stale tab that was editing the same draft cannot put it
      // back into play, and a second finish does not replace the submission already accepted.
      if (stored && isTerminal(stored)) return;
      if (incoming && isTerminal(incoming)) { outDrafts[id] = incoming; return; }
      if (id === mineActive) outDrafts[id] = incoming;
      else if (!stored) outDrafts[id] = incoming;
    });
    if (resetAt) {
      Object.keys(outDrafts).forEach(function (id) {
        if (!isAfterReset(outDrafts[id], resetAt)) delete outDrafts[id];
      });
    }
    out.session.drafts = pruneDrafts(outDrafts);
    // A tab that has not yet seen the current reset is answering a page that predates it.
    // Nothing it newly writes is evidence: only rows storage already had survive its commit.
    var staleTab = !!(resetAt && (!mine.reset_at || String(mine.reset_at) < String(resetAt)));
    if (staleTab) {
      var knownIds = {};
      (latest.attempts || []).forEach(function (a) { knownIds[a.attempt_id] = true; });
      out.attempts = out.attempts.filter(function (a) { return knownIds[a.attempt_id]; });
    }
    // A late answer from a stale copy of a run that was already finished in storage is not
    // evidence. Only runs that were terminal *before* this commit count: the tab that submits
    // is writing a run that was still active when it read storage, and keeps its own rows.
    var wasFinished = {};
    Object.keys((latest.session && latest.session.drafts) || {}).forEach(function (id) {
      if (isTerminal(latest.session.drafts[id])) wasFinished[id] = true;
    });
    if (Object.keys(wasFinished).length) {
      var already = {};
      (latest.attempts || []).forEach(function (a) { already[a.attempt_id] = true; });
      out.attempts = out.attempts.filter(function (a) {
        return !(a.run_id && wasFinished[a.run_id] && !already[a.attempt_id]);
      });
    }
    if (mine.session) {
      if (mine.session.stage) out.session.stage = mine.session.stage;
      if ("question_id" in mine.session) out.session.question_id = mine.session.question_id;
    }
    out.ui = stripTransient(mergeUi(out.ui, mine.ui));
    if (resetAt) scrubRecall(out.ui, resetAt);
    if (mine.legacy_imported) out.legacy_imported = true;
    if (mine.legacy_note) out.legacy_note = mine.legacy_note;
    return out;
  }

  function failSave(kind, err) {
    var msg = "Progress could not be saved in this browser (" + kind + ": " +
      ((err && (err.name || err.message)) || "error") + "). The last saved version is unchanged — " +
      "keep this tab open and export your progress.";
    App.state.ui = App.state.ui || {};
    App.state.ui.save_error = msg;
    App.state.ui.save_error_at = new Date().toISOString();
    // the learner must not have to guess: a refused write says so, wherever they are
    if (window.__frmReport) window.__frmReport(msg);
    return false;
  }

  // Runs only inside the lock: read, merge, write, adopt.
  function commit() {
    var latest, merged;
    try { latest = readLatest(); }
    catch (e) { return failSave("stored data unreadable", e); }
    try { merged = mergeInto(latest, App.state); }
    catch (e) { return failSave("merge", e); }
    merged.ui = stripTransient(merged.ui);            // a saved profile never carries a failure notice
    try { localStorage.setItem(KEY, JSON.stringify(merged)); }
    catch (e) { return failSave("write", e); }
    var resetAt = merged.reset_at || null;
    var adopted = unionAttempts(merged.attempts, App.state.attempts);
    if (resetAt) adopted = adopted.filter(function (a) { return attemptAfterReset(a, resetAt); });
    App.state.attempts = adopted;
    App.state.session = App.state.session || {};
    App.state.session.drafts = merged.session.drafts;
    App.state.reset_at = merged.reset_at || null;
    remember(App.state.attempts);
    if (App.state.ui) { delete App.state.ui.save_error; delete App.state.ui.save_error_at; }
    return true;
  }

  function withinLock(fn) {
    if (navigator.locks && navigator.locks.request) {
      return navigator.locks.request(LOCK, { mode: "exclusive" }, function () { return fn(); });
    }
    // No Web Locks: the merge still runs, but cross-tab safety cannot be promised.
    App.state.ui = App.state.ui || {};
    App.state.ui.save_warning = "This browser cannot lock storage between tabs. " +
      "Save one tab at a time, or export your progress.";
    return Promise.resolve().then(function () { return fn(); });
  }

  function save() {
    saveDepth++;
    saveChain = saveChain
      .then(function () { return withinLock(commit); })
      .catch(function (e) { return failSave("save", e); })
      .then(function (ok) { saveDepth--; return ok; });
    return saveChain;
  }

  // Resolves when every save this tab has queued has finished.
  function flush() { return saveChain; }

  function saveStatus() {
    return { pending: saveDepth, error: (App.state.ui && App.state.ui.save_error) || null,
      warning: (App.state.ui && App.state.ui.save_warning) || null };
  }

  // Deliberate reset: recorded as a timestamp so a stale tab cannot restore what it erased.
  function resetProgress() {
    var at = new Date().toISOString();
    App.state.reset_at = at;
    App.state.attempts = App.state.attempts.filter(function (a) { return attemptAfterReset(a, at); });
    App.state.session = { stage: App.state.session && App.state.session.stage, drafts: {} };
    App.state.ui = { superseded: 0 };
    try {
      window.sessionStorage.removeItem(ACTIVE_RUN_KEY);
    } catch (e) { }
    return save();
  }

  function session(patch) {
    Object.assign(App.state.session, patch || {});
    return save();
  }

  function activeRun() {
    var drafts = (App.state.session && App.state.session.drafts) || {};
    var id = null;
    try { id = window.sessionStorage.getItem(ACTIVE_RUN_KEY); } catch (e) { id = null; }
    if (id && drafts[id] && drafts[id].abandoned !== true) return drafts[id];
    return null;
  }

  function saveDraft(run) {
    if (!run || !run.id) return;
    App.state.session = App.state.session || {};
    App.state.session.drafts = App.state.session.drafts || {};
    run.updated_at = new Date().toISOString();
    App.state.session.drafts[run.id] = run;
    try { window.sessionStorage.setItem(ACTIVE_RUN_KEY, run.id); } catch (e) { }
    return save();
  }

  function clearDraft(id) {
    if (!id || !App.state.session || !App.state.session.drafts || !App.state.session.drafts[id]) return;
    // keep the row but retire it: deleting it locally cannot delete another tab's copy
    App.state.session.drafts[id] = Object.assign({}, App.state.session.drafts[id],
      { abandoned: true, updated_at: new Date().toISOString() });
    try {
      if (window.sessionStorage.getItem(ACTIVE_RUN_KEY) === id) window.sessionStorage.removeItem(ACTIVE_RUN_KEY);
    } catch (e) { }
    return save();
  }

  // Adopt what other tabs committed without touching this tab's own draft.
  function refreshFromStorage() {
    var latest = readLatest();
    if (!latest) return false;
    var mine = App.state;
    if (latest.reset_at && (!mine.reset_at || latest.reset_at > mine.reset_at)) mine.reset_at = latest.reset_at;
    var mergedRows = unionAttempts(latest.attempts, mine.attempts);
    if (mine.reset_at) mergedRows = mergedRows.filter(function (a) { return attemptAfterReset(a, mine.reset_at); });
    App.state.attempts = mergedRows;
    App.state.ui = mergeUi(latest.ui, mine.ui);
    if (mine.reset_at) scrubRecall(App.state.ui, mine.reset_at);
    App.state.session = App.state.session || {};
    var adopted = Object.assign({}, (latest.session && latest.session.drafts) || {});
    var myActive = null;
    try { myActive = window.sessionStorage.getItem(ACTIVE_RUN_KEY); } catch (e) { myActive = null; }
    Object.keys(mine.session.drafts || {}).forEach(function (id) {
      if (id === myActive || !adopted[id]) adopted[id] = mine.session.drafts[id];
    });
    App.state.session.drafts = adopted;
    remember(App.state.attempts);
    return true;
  }

  /* ---------- evidence ---------- */
  function newId(prefix) {
    return prefix + "-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
  }

  function record(item, response, opts) {
    var o = opts || {};
    var grade = C.grade(item, response);
    var correct = (typeof o.correct === "boolean") ? o.correct : !!grade.correct;
    // The study date comes from the moment the learner answered, not from the
    // moment the run finished: an exam opened before midnight and submitted after
    // it must keep each answer on its own day.
    var nowIso = (o && o.ts) || new Date().toISOString();
    if (isNaN(Date.parse(nowIso))) nowIso = new Date().toISOString();
    // Freshness is a property of the attempt, not of the call site. An answer is
    // fresh when the learner has not answered this question yet today and has not
    // just been shown the solution: same-day replays, helped answers and reveals
    // never create evidence, while a later-day review is a genuine retrieval and
    // does -- otherwise the bank would run out and nothing could ever be retained.
    var today = C.localDate(nowIso);
    var priorToday = 0;
    App.state.attempts.forEach(function (a) {
      if (a.question_id === item.id && a.local_date === today) priorToday++;
    });
    var revealed = (o.help_used || []).indexOf("reveal") !== -1;
    var attempt = {
      attempt_id: o.attempt_id || newId("att"),
      question_id: item.id,
      objective_id: item.objective || null,
      subskills: o.subskills || item.subskills || [],
      response: response,
      correct: correct,
      score: correct ? 1 : 0,
      mode: o.mode || "practice",
      evidence_version: (o && o.itemVersion) || (item && item.version) || (P && P.evidence_version) || 1,
      fresh: o.fresh === false ? false : (priorToday === 0 && !revealed),
      help_used: o.help_used || [],
      applied: o.applied != null ? !!o.applied : !!item.applied,
      case_id: o.case_id || item.case_id || null,
      ts: nowIso,
      local_date: C.localDate(nowIso),
      mistake_tag: correct ? null : (item.mistake_tag || "unclassified")
    };
    // Exam answers carry the run they belong to, so a reset can invalidate the whole run
    // rather than guessing from answer timestamps, which are always newer than the reset.
    if (o.run_id) attempt.run_id = o.run_id;
    if (o.run_started_at) attempt.run_started_at = o.run_started_at;
    // A card that was already on screen when progress was wiped is not evidence afterwards.
    if (o.rendered_at) attempt.rendered_at = o.rendered_at;
    var res = C.addAttempt(App.state, attempt);
    App.state.attempts = res.attempts;
    save();
    return { attempt: attempt, grade: grade, added: res.added };
  }

  function statusOf(obj) { return C.objectiveStatus(obj, App.state.attempts); }
  function reviewOf(obj) { return C.reviewState(obj.id, App.state.attempts, App.today); }

  function counts() {
    var out = { Unseen: 0, Practiced: 0, Demonstrated: 0, Retained: 0 };
    P.objectives.forEach(function (o) { out[statusOf(o).status]++; });
    return out;
  }

  function progressPct() {
    var c = counts(), n = P.objectives.length;
    return Math.round(((c.Demonstrated + c.Retained) / n) * 100);
  }

  /* ---------- rail ---------- */
  function renderRail() {
    var rail = $("#rail");
    if (!rail) return;
    var c = counts();
    var map = { Unseen: "unseen", Practiced: "learning", Demonstrated: "secure", Retained: "secure" };
    var items = P.objectives.map(function (o) {
      var s = statusOf(o), r = reviewOf(o);
      var due = (s.status === "Demonstrated" || s.status === "Retained") && r.overdue;
      return '<button class="lo-item" data-lo="' + o.id + '" data-state="' + map[s.status] + '">' +
        '<span class="dot"></span>' +
        '<span class="lo-id">' + esc(o.id) + '</span>' +
        '<span class="lo-label">' + esc(o.short || o.verb) + (due ? ' <em class="due">due</em>' : '') + '</span></button>';
    }).join("");
    rail.innerHTML =
      '<div class="rail-card">' +
        '<div class="rail-head"><span class="eyebrow">Objectives</span><span class="mini" id="railCount">' +
          (c.Demonstrated + c.Retained) + "/" + P.objectives.length + '</span></div>' +
        '<div class="lo-list">' + items + '</div>' +
        '<div class="status-grid">' +
          statCell("Unseen", c.Unseen) + statCell("Practiced", c.Practiced) +
          statCell("Demonstrated", c.Demonstrated) + statCell("Retained", c.Retained) +
        '</div>' +
        '<div class="tiny" id="railSource">' + esc(P.reading.source_line || "") + '</div>' +
      '</div>';

    var pct = progressPct();
    var bar = $("#progressBar"); if (bar) bar.style.width = pct + "%";
    var lab = $("#progressLabel"); if (lab) lab.textContent = pct + "%";
    $$(".lo-item", rail).forEach(function (b) {
      b.addEventListener("click", function () {
        var id = b.getAttribute("data-lo");
        go("learn");
        setTimeout(function () {
          var card = document.querySelector('[data-chunk-lo="' + id + '"]');
          if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 40);
      });
    });
  }
  function statCell(label, n) {
    return '<div class="stat"><span class="n">' + n + '</span><span class="tiny">' + label + '</span></div>';
  }

  /* ---------- navigation ---------- */
  function renderNav() {
    var nav = $("#nav");
    if (!nav) return;
    nav.innerHTML = P.stages.map(function (s) {
      return '<button class="stage-btn" data-stage="' + s.id + '">' +
        '<span class="idx">' + s.n + '</span><span>' + esc(s.label) + '</span></button>';
    }).join("");
    $$(".stage-btn", nav).forEach(function (b) {
      b.addEventListener("click", function () { go(b.getAttribute("data-stage")); });
    });
  }

  function preferredStage() {
    try { return window.sessionStorage.getItem(STAGE_KEY); } catch (e) { return null; }
  }

  function go(stage) {
    App.stage = stage;
    try { window.sessionStorage.setItem(STAGE_KEY, stage); } catch (e) { }
    session({ stage: stage });
    $$(".stage-btn").forEach(function (b) { b.classList.toggle("is-active", b.getAttribute("data-stage") === stage); });
    $$(".stage").forEach(function (s) { s.classList.toggle("is-active", s.getAttribute("data-stage") === stage); });
    if (stage === "learn") renderLearn();
    if (stage === "drill" && window.renderDrill) window.renderDrill();
    if (stage === "mastery" && window.renderMastery) window.renderMastery();
    if (stage === "diagnose") renderDiagnose();
    if (stage === "lab" && window.Lab) window.Lab.render();
    if (stage === "apply" && window.Apply) window.Apply.render();
    renderRail();
    window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });
  }

  /* ---------- diagnose ---------- */
  function renderDiagnose() {
    var host = $("#s-diagnose");
    if (!host) return;
    var items = P.diagnostic.item_ids.map(function (id) { return byId(id); }).filter(Boolean);
    var i = App.diag.i;
    var head =
      '<div class="stage-head"><span class="eyebrow">Step 1 · placement</span>' +
      '<h2>' + esc(P.diagnostic.title) + '</h2><p class="small">' + P.diagnostic.intro + '</p></div>';

    if (i >= items.length) {
      var rec = recommend();
      host.innerHTML = head +
        '<div class="card"><div class="kicker">Where to start</div>' +
        '<p>' + rec.why + '</p>' +
        '<div class="chips">' + rec.focus.map(function (id) {
          return '<button class="chip" data-focus="' + id + '">' + esc(id) + " · " + esc(byLo(id).short) + '</button>';
        }).join("") + '</div>' +
        '<div class="tl-actions"><button class="btn primary" data-goto="learn">Start the lesson</button>' +
        '<button class="btn ghost" data-goto="drill">Skip to the drill</button></div></div>';
      host.querySelectorAll("[data-goto]").forEach(function (b) {
        b.addEventListener("click", function () { go(b.getAttribute("data-goto")); });
      });
      host.querySelectorAll("[data-focus]").forEach(function (b) {
        b.addEventListener("click", function () {
          go("learn");
          setTimeout(function () {
            var card = document.querySelector('[data-chunk-lo="' + b.getAttribute("data-focus") + '"]');
            if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
          }, 40);
        });
      });
      return;
    }

    var item = items[i];
    host.innerHTML = head + itemCard(item, { index: i, total: items.length, mode: "diagnostic" });
    bindItem(host, item, function (resp) {
      App.diag.answers.push({ id: item.id, response: resp });
      record(item, resp, { mode: "diagnostic", fresh: false });
      App.diag.i++;
      renderDiagnose();
    });
  }

  function recommend() {
    var wrong = {};
    App.diag.answers.forEach(function (a) {
      var item = byId(a.id);
      if (!item) return;
      var g = C.grade(item, a.response);
      if (!g.correct) {
        var lo = item.objective;
        wrong[lo] = (wrong[lo] || 0) + 1;
      }
    });
    var focus = Object.keys(wrong).sort(function (a, b) { return wrong[b] - wrong[a]; });
    var unseen = P.objectives.filter(function (o) { return statusOf(o).status === "Unseen"; }).map(function (o) { return o.id; });
    if (focus.length < 3) {
      unseen.forEach(function (id) { if (focus.indexOf(id) < 0 && focus.length < 3) focus.push(id); });
    }
    if (!focus.length) focus = P.objectives.slice(0, 3).map(function (o) { return o.id; });
    var why = focus.length
      ? "Your placement answers point at <strong>" + focus.join(", ") + "</strong>. Start there; the sidebar keeps every objective available."
      : "Nothing to flag — start with the first objective.";
    return { focus: focus.slice(0, 3), why: why };
  }

  /* ---------- learn ---------- */
  function renderLearn() {
    var host = $("#s-learn");
    if (!host) return;
    var html = P.learn_intro ? '<div class="stage-head"><span class="eyebrow">Step 2 · teach</span><h2>' +
      esc(P.learn_intro.title) + '</h2><p class="small">' + P.learn_intro.body + '</p></div>' : "";

    var chunks = P.chunks;
    html += chunks.map(function (ch, idx) {
      var obj = byLo(ch.objective);
      var st = statusOf(obj);
      var recall = P.recall.filter(function (r) { return r.chunk === ch.id; });
      var skipped = !!App.state.ui.chunks_skipped[ch.id];
      return '<article class="card chunk' + (skipped ? " is-skipped" : "") + '" data-chunk-lo="' + esc(ch.objective) + '" data-chunk="' + esc(ch.id) + '">' +
        '<div class="chunk-head"><span class="lo-badge">' + esc(ch.objective) + '</span>' +
        '<span class="lo-verb">' + esc(obj.verb) + '</span>' +
        '<span class="mini" style="margin-left:auto">' + esc(st.status) + '</span></div>' +
        '<h3>' + esc(ch.title) + '</h3>' +
        blocks(ch.blocks) +
        (recall.length ? recallBlock(recall[0]) : "") +
        '<div class="chunk-foot"><span class="tiny">' + esc(ch.module || "") + " · " + wordCount(ch.blocks) + ' words</span>' +
        '<button class="btn ghost mini-btn" data-skip="' + esc(ch.id) + '"' + (skipped ? ' disabled' : '') + '>' +
          (skipped ? "Skipped — unassessed" : "Skip — leave unassessed") + '</button></div>' +
      '</article>';
    }).join("");

    host.innerHTML = html;
    host.querySelectorAll("[data-skip]").forEach(function (b) {
      b.addEventListener("click", function () {
        App.state.ui.chunks_skipped[b.getAttribute("data-skip")] = true;
        var card = b.closest(".chunk");
        card.classList.add("is-skipped");
        b.textContent = "Skipped — unassessed";
        b.disabled = true;
        save();
      });
    });
    host.querySelectorAll("[data-recall]").forEach(function (form) { bindRecall(form); });
  }

  function blocks(list) {
    return (list || []).map(function (b) {
      if (b.type === "p") return '<p>' + b.html + '</p>';
      if (b.type === "ul") return '<ul>' + b.items.map(function (i) { return '<li>' + i + '</li>'; }).join("") + '</ul>';
      if (b.type === "ol") return '<ol>' + b.items.map(function (i) { return '<li>' + i + '</li>'; }).join("") + '</ol>';
      if (b.type === "formula") return '<div class="formula">' + esc(b.html) + '</div>';
      if (b.type === "note") return '<div class="note">' + b.html + '</div>';
      if (b.type === "table") return '<div class="table-block">' + b.html + '</div>';
      return "";
    }).join("");
  }
  function wordCount(list) {
    var txt = (list || []).map(function (b) {
      if (b.html) return b.html;
      if (b.items) return b.items.join(" ");
      return "";
    }).join(" ").replace(/<[^>]+>/g, " ");
    return txt.trim().split(/\s+/).filter(Boolean).length;
  }

  // When the learner first saw a card in this page, not when it was last re-rendered: a
  // background refresh must not make an old card look freshly written after a reset.
  var recallShown = {};

  function recallBlock(r) {
    var done = App.state.ui.recall_done[r.id];
    var shown = recallShown[r.id] || (recallShown[r.id] = new Date().toISOString());
    return '<form class="recall" data-recall="' + esc(r.id) + '" data-rendered="' + shown + '">' +
      '<div class="kicker">Check yourself</div>' +
      '<p class="q-stem">' + esc(r.prompt) + '</p>' +
      (r.kind === "choice"
        ? '<div class="opts">' + Object.keys(r.options).map(function (k) {
            return '<button type="button" class="opt" data-k="' + k + '"><span class="k">' + k + '</span><span>' + esc(r.options[k]) + '</span></button>';
          }).join("") + '</div>'
        : '<div class="ctrl-row"><input class="input" name="answer" placeholder="' + esc(r.placeholder || "Type your answer") + '" autocomplete="off" ' +
          (done ? "disabled" : "") + '><button class="btn primary" type="submit">Commit</button></div>') +
      '<div class="fb" data-fb hidden></div></form>';
  }

  function bindRecall(form) {
    var id = form.getAttribute("data-recall");
    var r = P.recall.filter(function (x) { return x.id === id; })[0];
    if (!r) return;
    var done = App.state.ui.recall_done[id];
    var fb = form.querySelector("[data-fb]");
    if (done && fb) { showRecallFeedback(fb, r, done.response); form.querySelectorAll("button,input").forEach(function (x) { x.disabled = true; }); }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (App.state.ui.recall_done[id]) return;
      var field = form.querySelector("input[name=answer]");
      commitRecall(form, r, field ? field.value : "");
    });
    form.querySelectorAll(".opt").forEach(function (b) {
      b.addEventListener("click", function () {
        if (App.state.ui.recall_done[id]) return;
        commitRecall(form, r, b.getAttribute("data-k"));
      });
    });
    var input = form.querySelector("input[name=answer]");
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); commitRecall(form, r, input.value); }
      });
    }
  }

  function commitRecall(form, r, response) {
    if (!response) return;
    var g = r.kind === "choice" ? C.gradeChoice(response, r.answer) :
      (r.kind === "numeric" ? C.gradeNumeric(response, r.answer) : C.gradeText(response, r.answer.accepted));
    var nowIso = new Date().toISOString();
    var shown = form.getAttribute("data-rendered") || nowIso;
    App.state.ui.recall_done[r.id] = { response: response, correct: g.correct, ts: nowIso, rendered_at: shown };
    // practice evidence only: recall answers never earn mastery credit
    record({
      id: r.id, objective: r.objective, subskills: [], correct_answer: r.answer,
      answer: r.answer, explanations: {}
    }, response, { mode: "recall", fresh: false, help_used: ["learn-check"],
                   ts: nowIso, rendered_at: shown });
    save();
    showRecallFeedback(form.querySelector("[data-fb]"), r, response);
    form.querySelectorAll("button,input").forEach(function (x) { x.disabled = true; });
    renderRail();
  }

  function showRecallFeedback(fb, r, response) {
    var g = r.kind === "choice" ? C.gradeChoice(response, r.answer) :
      (r.kind === "numeric" ? C.gradeNumeric(response, r.answer) : C.gradeText(response, r.answer.accepted));
    var expected = r.kind === "choice" ? (r.options || {})[r.answer] :
      (r.kind === "numeric" ? C.money(r.answer.value) : r.answer.accepted[0]);
    fb.hidden = false;
    fb.innerHTML = '<div class="fb-head ' + (g.correct ? "ok" : "no") + '">' +
      (g.correct ? "Correct" : "Not yet — the answer is " + esc(expected)) + '</div>' +
      '<p>' + esc(r.explain) + '</p>' +
      (r.trap ? '<div class="trap"><span class="trap-tag">Trap</span>' + esc(r.trap) + '</div>' : "") +
      '<div class="tiny">Counted as practice, not as mastery evidence.</div>';
  }

  /* ---------- shared item component ---------- */
  function itemCard(item, opts) {
    var o = opts || {};
    var meta = o.mode === "exam" ? "" :
      '<div class="q-meta"><span>' + esc(item.concept || "") + '</span>' +
      '<span class="src">' + esc((item.source_refs || [])[0] || "") + '</span></div>';
    var numeric = item.answer && item.answer.kind === "numeric";
    var text = item.answer && item.answer.kind === "text";
    var body;
    if (numeric || text) {
      body = '<div class="ctrl-row"><input class="input" name="response" autocomplete="off" placeholder="' +
        esc(numeric ? (item.answer.placeholder || "Enter an amount") : "Type your answer") + '">' +
        '<span class="unit">' + esc((item.answer.unit || "")) + '</span>' +
        '<button class="btn primary" data-submit="1">Submit</button></div>';
    } else {
      body = '<div class="opts">' + Object.keys(item.options).map(function (k) {
        return '<button type="button" class="opt" data-k="' + k + '"><span class="k">' + k + '</span><span>' + esc(item.options[k]) + '</span></button>';
      }).join("") + '</div>';
    }
    return '<div class="card q-card" data-qid="' + esc(item.id) + '">' +
      '<div class="kicker">' + (o.index != null ? "Question " + (o.index + 1) + " of " + o.total : "Question") + '</div>' +
      meta +
      '<p class="q-stem">' + esc(item.stem) + '</p>' + body +
      '<div class="fb" data-fb hidden></div>' +
      (o.mode === "exam" ? "" : '<div class="qnav"><span class="tiny">' + esc(item.id) + '</span></div>') +
      '</div>';
  }

  function bindItem(host, item, onAnswer) {
    var card = host.querySelector(".q-card");
    if (!card) return;
    var answered = false;
    function submit(resp) {
      if (answered) return;
      answered = true;
      onAnswer(resp);
    }
    card.querySelectorAll(".opt").forEach(function (b) {
      b.addEventListener("click", function () {
        if (answered) return;
        card.querySelectorAll(".opt").forEach(function (x) { x.classList.add("dim"); });
        b.classList.remove("dim"); b.classList.add("picked");
        submit(b.getAttribute("data-k"));
      });
    });
    var input = card.querySelector("input[name=response]");
    var btn = card.querySelector("[data-submit]");
    if (btn) btn.addEventListener("click", function () { submit(input.value); });
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); submit(input.value); }
      });
      input.focus();
    }
  }

  function byId(id) { return P.items.filter(function (i) { return i.id === id; })[0] || null; }
  function byLo(id) { return P.objectives.filter(function (o) { return o.id === id; })[0] || { id: id, short: id, verb: "" }; }

  window.Store = {
    App: App, KEY: KEY, load: load, save: save, session: session, record: record,
    statusOf: statusOf, reviewOf: reviewOf, counts: counts, progressPct: progressPct,
    renderRail: renderRail, renderNav: renderNav, go: go, itemCard: itemCard, bindItem: bindItem,
    blocks: blocks, byId: byId, byLo: byLo, esc: esc, $: $, $$: $$,
    saveDraft: saveDraft, activeRun: activeRun, clearDraft: clearDraft, preferredStage: preferredStage,
    flush: flush, saveStatus: saveStatus, resetProgress: resetProgress, adoptDrafts: adoptDrafts,
    refreshFromStorage: refreshFromStorage, tab: TAB
  };
})();
