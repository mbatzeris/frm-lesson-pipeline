/* FRM lesson runtime — stage UI (lab, apply, drill, mastery).
 * v3.1: guided scenarios are bound to their own parameters, retries carry a route,
 * exam runs persist as a unit, and revealed answers are recorded as replayed.
 */
(function () {
  "use strict";
  var C = window.FRMCore;
  var P = window.LESSON.pack;
  var Store = window.Store;
  var App = window.App;

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c];
    });
  };
  var byId = function (id) { return P.items.filter(function (i) { return i.id === id; })[0] || null; };
  var byLo = function (id) {
    return P.objectives.filter(function (o) { return o.id === id; })[0] || { id: id, short: id, verb: "" };
  };

  function dirLabel(n) {
    if (n > 0) return "Call " + C.money(n);
    if (n < 0) return "Return " + C.money(-n);
    return "No transfer";
  }

  /* =======================================================================
   * LAB
   * The guided exercise owns its scenario: the sliders are pinned to the
   * scenario's parameters and the expected answer is computed from those same
   * parameters, so the prompt, the simulator and the feedback cannot disagree.
   * ===================================================================== */
  var lab = {
    mode: "guided",
    scenarioId: null,
    response: "",
    correct: null,
    revealed: false,
    free: null,
    hair: { call: null, haircut: null, response: "", correct: null, revealed: false }
  };

  function marginPresets() { return (P.lab.margin.presets || []); }
  function scenario() {
    var list = marginPresets();
    return list.filter(function (p) { return p.id === lab.scenarioId; })[0] || list[0] || null;
  }
  function paramsOf(sc) {
    return Object.assign({
      exposure: 0, threshold: 0, held: 0, mta: 0, rounding: 0, initialMargin: 0
    }, sc ? sc.params : {});
  }
  function currentParams() {
    if (lab.mode === "guided") return paramsOf(scenario());
    return Object.assign(paramsOf(null), lab.free || P.lab.margin.defaults || {});
  }
  function guidedPrompt(sc) {
    var p = paramsOf(sc), bits;
    bits = "Exposure " + C.money(p.exposure) + ", threshold " + C.money(p.threshold) +
      ", effective collateral held " + C.money(p.held) + ", minimum transfer amount " + C.money(p.mta);
    if (p.rounding) bits += ", movement rounded to " + C.money(p.rounding);
    if (p.initialMargin) bits += ", independent amount " + C.money(p.initialMargin);
    return bits + ". How much variation margin moves today?";
  }

  function working(m) {
    var rows = [
      ["Target VM", "max(0, " + C.money(m.exposure) + " \u2212 " + C.money(m.threshold) + ")", C.money(m.targetVM)],
      ["Effective VM held", "", C.money(m.held)],
      ["Raw gap", C.money(m.targetVM) + " \u2212 " + C.money(m.held), C.signedMoney(m.rawGap)],
      ["MTA gate", m.mta ? "|gap| " + C.money(m.absGap) + (m.mtaApplied ? " < " : " \u2265 ") + C.money(m.mta) : "none",
        m.mtaApplied ? "suppressed" : "passes"],
      ["Rounding", m.rounding ? "down to " + C.money(m.rounding) : "none", m.rounded ? C.signedMoney(m.transfer) : "\u2014"],
      ["Transfer", "", C.signedMoney(m.transfer)]
    ];
    return '<div class="table-block"><table class="calc"><tbody>' + rows.map(function (r) {
      return "<tr><th>" + esc(r[0]) + "</th><td>" + esc(r[1]) + "</td><td><b>" + esc(r[2]) + "</b></td></tr>";
    }).join("") + "</tbody></table></div>";
  }

  function slider(name, label, value, min, max, step, disabled) {
    return '<div class="slider-row"><label for="lab-' + name + '">' + esc(label) + "</label>" +
      '<input type="range" id="lab-' + name + '" data-lab="' + name + '" min="' + min + '" max="' + max +
      '" step="' + step + '" value="' + value + '"' + (disabled ? " disabled" : "") + ">" +
      '<output class="slider-val" data-out="' + name + '">' + C.money(value) + "</output></div>";
  }

  function renderLab() {
    var host = $("#s-lab");
    if (!host) return;
    host.innerHTML =
      '<div class="stage-head"><span class="eyebrow">Step 3 · model</span><h2>' + esc(P.lab.title) + "</h2>" +
      '<p class="small">' + esc(P.lab.intro) + "</p></div>" +
      '<div class="seg" id="labModes">' +
        '<button class="seg-btn" data-labmode="guided">Guided</button>' +
        '<button class="seg-btn" data-labmode="free">Free exploration</button>' +
      "</div>" +
      '<div id="labMargin"></div><div id="labHaircut"></div>';
    renderMargin();
    renderHaircut();
    $$("[data-labmode]", host).forEach(function (b) {
      b.classList.toggle("on", b.getAttribute("data-labmode") === lab.mode);
      b.addEventListener("click", function () {
        lab.mode = b.getAttribute("data-labmode");
        if (lab.mode === "free" && !lab.free) lab.free = paramsOf(scenario());
        renderLab();
      });
    });
  }

  function labSeen(id) { return !!(ui().lab_seen && ui().lab_seen[id]); }
  function markLabSeen(id) {
    if (!id) return;
    ui().lab_seen = ui().lab_seen || {};
    ui().lab_seen[id] = true;
    Store.save();
  }

  function renderMargin() {
    var box = $("#labMargin");
    if (!box) return;
    var guided = lab.mode === "guided";
    var sc = scenario();
    var p = currentParams();
    var m = C.margin(p);
    var cfg = P.lab.margin;
    // Free mode shows the model's answer, so that scenario is no longer unseen.
    if (!guided && sc) markLabSeen(sc.id);

    var html = '<section class="card lab-card"><div class="kicker">Model 1 \u00b7 margin call</div>' +
      "<h3>" + esc(cfg.title) + "</h3><p class=\"small\">" + esc(cfg.intro) + "</p>";

    html += '<div class="presets">' + marginPresets().map(function (x) {
      return '<button class="preset' + (guided && x.id === (sc && sc.id) ? " on" : "") +
        '" data-preset="' + esc(x.id) + '">' + esc(x.label) + "</button>";
    }).join("") + "</div>";

    var paramsBlock = slider("exposure", "Exposure", p.exposure, 0, cfg.max_exposure, cfg.step_exposure, guided) +
      slider("threshold", "Threshold", p.threshold, 0, cfg.max_threshold, cfg.step_threshold, guided) +
      slider("held", "Effective VM held", p.held, 0, cfg.max_held, cfg.step_held, guided) +
      slider("mta", "Minimum transfer amount", p.mta, 0, 250000, 50000, guided) +
      slider("rounding", "Rounding increment", p.rounding, 0, cfg.max_rounding, cfg.step_rounding, guided) +
      slider("initialMargin", "Independent amount (IM)", p.initialMargin, 0, cfg.max_im, cfg.step_im, guided);

    var hideResult = guided && !lab.revealed && lab.correct === null;
    html += '<div class="readout"' + (hideResult ? ' data-hidden="1"' : "") + ">" +
      '<div class="readout-label">Actual transfer</div>' +
      '<div class="readout-value" id="labOut">' + (hideResult ? "\u2014" : esc(dirLabel(m.transfer))) + "</div>" +
      '<div class="tiny" id="labSub">' + (hideResult ? "Commit a prediction to see the model's answer." :
        "Target " + C.money(m.targetVM) + " \u00b7 held " + C.money(m.held) + " \u00b7 gap " + C.signedMoney(m.rawGap) +
        (m.mtaApplied ? " \u00b7 below the MTA" : "") + (m.rounded ? " \u00b7 rounded" : "")) + "</div>" +
      "</div>";

    if (guided && sc) {
      html += '<div class="guided" id="labGuided">' +
        '<div class="kicker">Guided exercise \u00b7 ' + esc(sc.label) + "</div>" +
        '<p class="q-stem" id="labPrompt">' + esc(guidedPrompt(sc)) + "</p>" +
        '<div class="ctrl-row"><input class="input" id="labAnswer" autocomplete="off" placeholder="Amount, negative for a return"' +
          (lab.correct !== null ? " disabled" : "") + ' value="' + esc(lab.response || "") + '">' +
          '<button class="btn primary" id="labCommit"' + (lab.correct !== null ? " disabled" : "") + ">Commit</button>" +
          '<button class="btn ghost" id="labReveal">Reveal</button>' +
          (lab.correct !== null ? '<button class="btn" id="labAgain">Try again</button>' : "") + "</div>" +
        (labSeen(scenario() ? scenario().id : "free")
          ? '<p class="tiny">This scenario has already been shown in free mode, so answers here count as practice, not as evidence.</p>' : "") +
        '<div class="fb" id="labFb"' + (lab.correct === null && !lab.revealed ? " hidden" : "") + ">" +
          (lab.correct === null && !lab.revealed ? "" : labFeedback(m, guidedPrompt(sc)) +
            ((sc && (sc.params || {}).initialMargin)
              ? '<p class="tiny">The independent amount here is ' + C.money(sc.params.initialMargin) +
                " and sits on top of the variation-margin transfer: total collateral required is " +
                C.money(m.totalRequired) + ". This question asked only for the transfer.</p>"
              : "")) + "</div>" +
        "</div>";
    } else {
      html += '<p class="tiny">Free mode: move any input; the readout follows. Guided mode pins a scenario so the question and the answer cannot drift.</p>';
    }
    html += '<details class="params"' + (guided ? "" : " open") + "><summary>Parameters</summary>" + paramsBlock + "</details>";

    html += '<p class="small" style="margin-top:14px">' + esc(cfg.perspective) + "</p></section>";
    box.innerHTML = html;

    $$("[data-preset]", box).forEach(function (b) {
      b.addEventListener("click", function () {
        lab.scenarioId = b.getAttribute("data-preset");
        lab.correct = null; lab.response = ""; lab.revealed = false;
        if (lab.mode === "free") lab.free = paramsOf(scenario());
        renderMargin();
      });
    });
    $$("[data-lab]", box).forEach(function (inp) {
      inp.addEventListener("input", function () {
        if (lab.mode === "guided") return;
        lab.free = lab.free || {};
        lab.free[inp.getAttribute("data-lab")] = Number(inp.value);
        var o = box.querySelector('[data-out="' + inp.getAttribute("data-lab") + '"]');
        if (o) o.textContent = C.money(Number(inp.value));
        var mm = C.margin(lab.free);
        $("#labOut").textContent = dirLabel(mm.transfer);
        $("#labSub").textContent = "Target " + C.money(mm.targetVM) + " \u00b7 held " + C.money(mm.held) +
          " \u00b7 gap " + C.signedMoney(mm.rawGap) + (mm.mtaApplied ? " \u00b7 below the MTA" : "") +
          (mm.rounded ? " \u00b7 rounded" : "");
      });
    });

    var again = $("#labAgain");
    if (again) again.addEventListener("click", function () {
      lab.correct = null; lab.revealed = false; lab.response = "";
      renderMargin();
    });
    var commit = $("#labCommit");
    if (commit) commit.addEventListener("click", function () {
      var raw = ($("#labAnswer") || {}).value || "";
      lab.response = raw;
      lab.correct = C.gradeNumeric(raw, { value: m.transfer, tolerance: 0 }).correct;
      lab.revealed = true;
      try { recordLab(raw, m, sid0()); } catch (e) { report(e); }
      renderMargin();
    });
    var reveal = $("#labReveal");
    if (reveal) reveal.addEventListener("click", function () {
      lab.revealed = true; lab.correct = lab.correct === true ? true : lab.correct;
      if (lab.correct === null) {
        Store.record({
          id: "lab-margin-1", objective: P.lab.margin.guided.objective,
          subskills: (scenario() && scenario().subskills) || P.lab.margin.guided.subskills,
          concept: "margin call", answer: { kind: "numeric", value: m.transfer }, applied: true
        }, "(revealed)", { mode: "lab", fresh: false, help_used: ["reveal"], applied: true, correct: false,
          case_id: "lab-" + (scenario() ? scenario().id : "free") });
        markLabSeen(scenario() ? scenario().id : "free");
      }
      renderMargin();
    });
  }

  function sid0() { return scenario() ? scenario().id : "free"; }

  function recordLab(raw, m, sid) {
    Store.record({
      id: "lab-margin-1", objective: P.lab.margin.guided.objective,
      subskills: (scenario() && scenario().subskills) || P.lab.margin.guided.subskills,
      concept: "margin call", answer: { kind: "numeric", value: m.transfer }, applied: true
    }, raw, { mode: "lab", fresh: !labSeen(sid), applied: true, case_id: "lab-" + sid });
  }

  function labFeedback(m, prompt) {
    var ok = lab.correct === true;
    var head = ok ? "Correct \u2014 " + esc(dirLabel(m.transfer)) :
      (lab.correct === false ? "Not quite \u2014 " + esc(dirLabel(m.transfer)) : "Answer");
    return '<div class="fb-head ' + (ok ? "ok" : "no") + '">' + head + "</div>" +
      '<p class="tiny">' + esc(prompt) + "</p>" + working(m) +
      (m.suppressed === "mta" ? '<p class="tiny">The gap is real but below the MTA, so nothing moves.</p>' : "") +
      (m.cappedReturn ? '<p class="tiny">A return is capped at the collateral actually held \u2014 the balance cannot go negative.</p>' : "");
  }

  /* ---- haircut lab: its own container, so a margin re-render cannot remove it ---- */
  function renderHaircut() {
    var box = $("#labHaircut");
    if (!box) return;
    var guided = lab.mode === "guided";
    var cfg = P.lab.haircut;
    var call = guided ? cfg.defaults.call : (lab.hair.call != null ? lab.hair.call : cfg.defaults.call);
    var h = guided ? cfg.defaults.haircut : (lab.hair.haircut != null ? lab.hair.haircut : cfg.defaults.haircut);
    var r = C.haircutCall(call, h);
    var show = !guided || lab.hair.revealed;
    if (!guided) markLabSeen("haircut");

    box.innerHTML = '<section class="card lab-card"><div class="kicker">Model 2 \u00b7 haircut</div>' +
      "<h3>" + esc(cfg.title) + "</h3><p class=\"small\">" + esc(cfg.intro) + "</p>" +
      '<div class="slider-row"><label for="hc-call">Call</label>' +
        '<input type="range" id="hc-call" min="0" max="' + cfg.max_call + '" step="' + cfg.step_call + '" value="' + call + '"' + (guided ? " disabled" : "") + ">" +
        '<output class="slider-val" id="hcCallVal">' + C.money(call) + "</output></div>" +
      '<div class="slider-row"><label for="hc-h">Haircut</label>' +
        '<input type="range" id="hc-h" min="0" max="0.30" step="0.01" value="' + h + '"' + (guided ? " disabled" : "") + ">" +
        '<output class="slider-val" id="hcHVal">' + (h * 100).toFixed(0) + "%</output></div>" +
      '<div class="readout"><div class="readout-label">Market value required</div>' +
        '<div class="readout-value" id="hcOut">' + (show ? C.money(r.faceRequired) : "\u2014") + "</div>" +
        '<div class="tiny" id="hcSub">' + (show ? esc(C.money(call)) + " / " + r.valuationPct.toFixed(2) + " = " + C.money(r.faceRequired) :
          "Commit an answer to see the calculation.") + "</div></div>" +
      (guided ? '<div class="guided"><div class="kicker">Guided exercise</div><p class="q-stem">' + esc(cfg.guided.prompt) + "</p>" +
        '<div class="ctrl-row"><input class="input" id="hcAnswer" autocomplete="off" placeholder="Market value"' + (lab.hair.revealed ? " disabled" : "") + ">" +
        '<button class="btn primary" id="hcCommit"' + (lab.hair.revealed ? " disabled" : "") + ">Commit</button></div>" +
        '<div class="fb" id="hcFb"' + (lab.hair.revealed ? "" : " hidden") + ">" +
          (lab.hair.revealed ? '<div class="fb-head ' + (lab.hair.correct ? "ok" : "no") + '">' +
            (lab.hair.correct ? "Correct" : "Not quite") + " \u2014 " + esc(C.money(r.faceRequired)) + "</div>" +
            "<p>" + esc(cfg.guided.explain) + "</p>" : "") + "</div></div>" : "") +
      "</section>";

    if (!guided) {
      $("#hc-call").addEventListener("input", function (e) {
        lab.hair.call = Number(e.target.value); $("#hcCallVal").textContent = C.money(lab.hair.call);
        var rr = C.haircutCall(lab.hair.call, lab.hair.haircut != null ? lab.hair.haircut : cfg.defaults.haircut);
        $("#hcOut").textContent = C.money(rr.faceRequired);
        $("#hcSub").textContent = C.money(lab.hair.call) + " / " + rr.valuationPct.toFixed(2) + " = " + C.money(rr.faceRequired);
      });
      $("#hc-h").addEventListener("input", function (e) {
        lab.hair.haircut = Number(e.target.value); $("#hcHVal").textContent = (lab.hair.haircut * 100).toFixed(0) + "%";
        var rr = C.haircutCall(lab.hair.call != null ? lab.hair.call : cfg.defaults.call, lab.hair.haircut);
        $("#hcOut").textContent = C.money(rr.faceRequired);
        $("#hcSub").textContent = C.money(lab.hair.call != null ? lab.hair.call : cfg.defaults.call) + " / " + rr.valuationPct.toFixed(2) + " = " + C.money(rr.faceRequired);
      });
    } else {
      var hc = $("#hcCommit");
      if (hc) hc.addEventListener("click", function () {
        var raw = $("#hcAnswer").value;
        lab.hair.correct = C.gradeNumeric(raw, { value: r.faceRequired, tolerance: 2 }).correct;
        lab.hair.revealed = true;
        Store.record({
          id: "lab-haircut-1", objective: cfg.guided.objective, subskills: cfg.guided.subskills,
          concept: "haircut", answer: { kind: "numeric", value: r.faceRequired }, applied: true
        }, raw, { mode: "lab", fresh: !labSeen("haircut"), applied: true, case_id: "lab-haircut" });
        renderHaircut();
      });
    }
  }

  /* =======================================================================
   * APPLY
   * Every activity records with applied:true and its own case id, so the two
   * application objectives can reach a second, genuinely different case.
   * Each activity locks once it has been answered: clicking around after the
   * fact cannot manufacture more evidence.
   * ===================================================================== */
  var applyState = { seq: [], done: false };

  // The sequencer must not present the answer in order. The pack stores the
  // display permutation; the answer stays the reading's sequence.
  function displaySteps(d) {
    var n = (d.steps || []).length;
    var fallback = [];
    for (var i = 0; i < n; i++) fallback.push(i);
    var order = d.display_order;
    if (!Array.isArray(order) || order.length !== n) return fallback;
    var seen = {};
    for (var k = 0; k < order.length; k++) {
      var v = order[k];
      if (typeof v !== "number" || v < 0 || v >= n || seen[v]) return fallback;
      seen[v] = true;
    }
    return order;
  }

  function ui() { return App.state.ui; }

  function renderApply() {
    var host = $("#s-apply");
    if (!host) return;
    var A = P.apply;
    var html = '<div class="stage-head"><span class="eyebrow">Step 4 · application</span><h2>' + esc(A.title) + "</h2>" +
      '<p class="small">' + esc(A.intro) + "</p></div>";

    /* --- dispute sequencer --- */
    var d = A.dispute;
    var seqDone = ui().seq_done;
    var chosen = seqDone ? seqDone.order.map(function (i) { return d.steps[i]; }) : applyState.seq.map(function (i) { return d.steps[i]; });
    html += '<section class="card"><div class="kicker">Procedure</div><h3>' + esc(d.title) + "</h3>" +
      "<p class=\"small\">" + esc(d.intro) + "</p>" +
      '<div class="seq">' + displaySteps(d).map(function (i) {
        var s = d.steps[i];
        var pickedIdx = seqDone ? seqDone.order.indexOf(i) : applyState.seq.indexOf(i);
        return '<button class="opt" data-step="' + i + '"' + ((pickedIdx !== -1 || seqDone) ? " disabled" : "") + ">" +
          '<span class="k">' + (pickedIdx !== -1 ? (pickedIdx + 1) : "+") + "</span><span>" + s.text + "</span></button>";
      }).join("") + "</div>" +
      '<div class="ctrl-row"><button class="btn" id="seqReset"' + (seqDone ? " disabled" : "") + ">Reset</button></div>" +
      '<div class="fb" id="seqFb"' + (seqDone ? "" : " hidden") + ">" +
        (seqDone ? '<div class="fb-head ' + (seqDone.correct ? "ok" : "no") + '">' +
          (seqDone.correct ? "Correct order" : "Not the reading's order") + "</div><p>" + esc(d.note) + "</p>" : "") +
      "</div></section>";

    /* --- risk classifier --- */
    var R = A.risks;
    html += '<section class="card"><div class="kicker">Classification</div><h3>' + esc(R.title) + "</h3>" +
      "<p class=\"small\">" + esc(R.intro) + "</p>" +
      R.scenarios.map(function (sc, i) {
        var done = ui().risks_done[String(i)];
        return '<div class="day" data-risk="' + i + '"><p class="q-stem">' + esc(sc.text) + "</p>" +
          '<div class="presets">' + R.buckets.map(function (b) {
            var cls = "";
            if (done) {
              if (b.key === sc.answer) cls = " correct";
              else if (b.key === done.choice) cls = " miss";
            }
            return '<button class="preset' + cls + '" data-bucket="' + esc(b.key) + '" data-riskidx="' + i + '"' +
              (done ? " disabled" : "") + ">" + esc(b.label) + "</button>";
          }).join("") + "</div>" +
          '<div class="fb"' + (done ? "" : " hidden") + ">" +
            (done ? '<div class="fb-head ' + (done.correct ? "ok" : "no") + '">' +
              esc(R.buckets.filter(function (b) { return b.key === sc.answer; })[0].label) + "</div><p>" + esc(sc.why) + "</p>" : "") +
          "</div></div>";
      }).join("") + "</section>";

    /* --- desk cases --- */
    A.desk.cases.forEach(function (c) {
      html += '<section class="card"><div class="kicker">' + esc(c.label) + "</div><h3>" + esc(c.title) + "</h3>" +
        '<p class="small">' + esc(c.briefing) + "</p>" +
        c.days.map(function (day) {
          var key = c.id + ":" + day.day;
          var done = ui().desk_done[key];
          return '<div class="day"><div class="kicker">' + esc(day.day) + "</div>" +
            '<p class="small">' + esc(day.facts) + "</p>" +
            '<p class="q-stem">' + esc(day.question) + "</p>" +
            '<div class="opts">' + Object.keys(day.options).map(function (k) {
              var cls = "";
              if (done) {
                if (k === day.answer) cls = " correct";
                else if (k === done.choice) cls = " miss";
              }
              return '<button type="button" class="opt' + cls + '" data-desk="' + esc(key) + '" data-k="' + k + '"' +
                (done ? " disabled" : "") + '><span class="k">' + k + "</span><span>" + esc(day.options[k]) + "</span></button>";
            }).join("") + "</div>" +
            '<div class="fb"' + (done ? "" : " hidden") + ">" +
              (done ? '<div class="fb-head ' + (done.correct ? "ok" : "no") + '">' +
                (done.correct ? "Correct" : "Not quite") + "</div><p>" + esc(day.explain) + "</p>" : "") +
            "</div></div>";
        }).join("") + "</section>";
    });

    host.innerHTML = html;

    /* bindings */
    $$("[data-step]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        if (ui().seq_done || applyState.seq.length >= d.steps.length) return;
        var i = Number(b.getAttribute("data-step"));
        if (applyState.seq.indexOf(i) !== -1) return;
        applyState.seq.push(i);
        if (applyState.seq.length === d.steps.length) {
          var correct = applyState.seq.join(",") === d.steps.map(function (_, k) { return k; }).join(",");
          ui().seq_done = { order: applyState.seq.slice(), correct: correct };
          Store.record({
            id: "apply-dispute", objective: d.objective, subskills: d.subskills,
            concept: "dispute process", applied: true
          }, applyState.seq.join(">"), { mode: "apply", applied: true, correct: correct, case_id: "dispute-activity" });
        }
        Store.save();
        renderApply();
      });
    });
    var reset = $("#seqReset");
    if (reset) reset.addEventListener("click", function () { applyState.seq = []; renderApply(); });

    $$("[data-bucket]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        var i = Number(b.getAttribute("data-riskidx"));
        if (ui().risks_done[String(i)]) return;
        var sc = R.scenarios[i];
        var pick = b.getAttribute("data-bucket");
        var correct = pick === sc.answer;
        ui().risks_done[String(i)] = { choice: pick, correct: correct };
        Store.record({
          id: "apply-risk-" + i, objective: R.objective, subskills: sc.subskills,
          concept: "risk classification", applied: true
        }, pick, { mode: "apply", applied: true, correct: correct, case_id: "risk-case-" + i });
        Store.save();
        renderApply();
      });
    });

    $$("[data-desk]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        var key = b.getAttribute("data-desk");
        if (ui().desk_done[key]) return;
        var parts = key.split(":");
        var c = A.desk.cases.filter(function (x) { return x.id === parts[0]; })[0];
        var day = c.days.filter(function (x) { return x.day === parts[1]; })[0];
        var pick = b.getAttribute("data-k");
        var correct = pick === day.answer;
        ui().desk_done[key] = { choice: pick, correct: correct };
        Store.record({
          id: "apply-" + key, objective: c.objective, subskills: c.subskills,
          concept: "desk case", applied: true
        }, pick, { mode: "apply", applied: true, correct: correct, case_id: "desk-" + key });
        Store.save();
        renderApply();
      });
    });
  }

  /* =======================================================================
   * DRILL
   * A run is one object: mode, queue, position, its own answers, submitted.
   * It is persisted whole, so a reload resumes the same run rather than
   * starting a fresh one or borrowing answers from an older attempt.
   * ===================================================================== */
  var run = { id: null, mode: "practice", queue: [], i: 0, answers: {}, submitted: false, retry: false, feedback: null, orders: {} };

  function seedOf(str) {
    var h = 2166136261;
    for (var i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function shuffled(seed) {
    var arr = ["A", "B", "C", "D"], x = seed || 1;
    for (var i = arr.length - 1; i > 0; i--) {
      x ^= x << 13; x ^= x >>> 17; x ^= x << 5; x = x >>> 0;
      var j = x % (i + 1);
      var t = arr[i]; arr[i] = arr[j]; arr[j] = t;
    }
    return arr;
  }
  // Each run fixes its own display order, so a reload shows the same thing and a
  // second sitting is not the same position pattern. Grading uses the view's key.
  function viewItem(it) {
    if (!it || !it.options) return it;
    var order = (run.orders && run.orders[it.id]) || ["A", "B", "C", "D"];
    var opts = {}, expl = {}, correct = null;
    order.forEach(function (k, i) {
      var label = "ABCD".charAt(i);
      opts[label] = it.options[k];
      expl[label] = (it.explanations || {})[k];
      if (k === it.correct_answer) correct = label;
    });
    return Object.assign({}, it, { options: opts, explanations: expl, correct_answer: correct });
  }

  function runKey() { return App.state.session.run && App.state.session.run.id; }
  function persistRun() { App.state.session.run = run; Store.saveDraft(run); }
  function restoreRun() {
    var r = Store.activeRun() || App.state.session.run;
    if (r && r.queue && r.queue.length) {
      run = Object.assign({ id: null, mode: "practice", queue: [], i: 0, answers: {}, submitted: false, retry: false, feedback: null, orders: {} }, r);
    }
  }

  function versionOf(qid) {
    var it = byId(qid);
    return (it && it.version) || P.evidence_version || 1;
  }

  function supersedeNow() {
    var cur = C.supersede(App.state.attempts, versionOf);
    App.state.attempts = cur.attempts;
    App.state.ui = App.state.ui || {};
    App.state.ui.superseded = App.state.attempts.filter(function (a) { return a.superseded === true; }).length;
    return cur.flagged;
  }

  function latestByQuestion() {
    var map = {};
    App.state.attempts.forEach(function (a) {
      if (a.mode === "diagnostic" || a.mode === "recall" || a.mode === "lab") return;
      if (a.superseded === true) return;      // retired evidence cannot drive a retry
      map[a.question_id] = a;
    });
    return map;
  }

  function retryIds() {
    var map = latestByQuestion(), out = [];
    Object.keys(map).forEach(function (qid) {
      if (map[qid].correct === true) return;
      if (!byId(qid)) return;
      out.push(qid);
    });
    return out.sort(function (a, b) { return String(map[a].ts).localeCompare(String(map[b].ts)); });
  }

  function applyMisses() {
    var map = latestByQuestion(), out = [];
    Object.keys(map).forEach(function (qid) {
      if (map[qid].correct === true) return;
      if (byId(qid)) return;
      out.push({ id: qid, attempt: map[qid], route: routeOf(qid) });
    });
    return out;
  }

  function routeOf(qid) {
    if (byId(qid)) return { stage: "drill", label: "Drill" };
    if (qid.indexOf("lab") === 0) return { stage: "lab", label: "Lab" };
    return { stage: "apply", label: "Apply" };
  }

  function reviewIds() {
    var out = [], used = {};
    P.objectives.forEach(function (o) {
      var r = Store.reviewOf(o);
      var missing = C.missingSubskills(o, App.state.attempts);
      var practisedGap = Store.statusOf(o).status === "Practiced" && missing.length > 0;
      if (!r.overdue && !practisedGap) return;
      C.pickReviewItems(o, P.items, App.state.attempts, App.today, 2).forEach(function (it) {
        if (used[it.id]) return;
        used[it.id] = true;
        out.push(it.id);
      });
    });
    return out;
  }

  function startRun(mode, ids, opts) {
    var o = opts || {};
    if (!ids || !ids.length) return;
    var rid = "run-" + Date.now().toString(36) + "-" + String(Store.tab || "tab").slice(-4);
    var startedAt = new Date().toISOString();
    var orders = {};
    ids.forEach(function (id) {
      var it = byId(id);
      if (it && it.options) orders[id] = shuffled(seedOf(rid + ":" + id));
    });
    run = { id: rid, mode: mode, queue: ids.slice(), i: 0, startedAt: startedAt,
      answers: {}, submitted: false, retry: !!o.retry, feedback: null, orders: orders };
    renderDrill();                 // the run is visible even if storage refuses the draft
    try { persistRun(); } catch (e) { report(e); }
  }

  function renderDrill() {
    var host = $("#s-drill");
    if (!host) return;
    var D = P.drill;
    var retries = retryIds();

    var html = '<div class="stage-head"><span class="eyebrow">Step 5 · drill</span><h2>' + esc(D.title) + "</h2>" +
      '<p class="small">' + esc(D.intro) + "</p></div>" +
      '<div class="seg" id="drillModes">' +
        '<button class="seg-btn" data-drillmode="practice">Practice</button>' +
        '<button class="seg-btn" data-drillmode="exam">Exam mode</button>' +
        (retries.length ? '<button class="seg-btn" data-drillmode="retry">Retry (' + retries.length + ")</button>" : "") +
      "</div>";

    if (!run.queue.length) {
      html += '<section class="card"><p>Start a set: <b>' + D.item_ids.length + "</b> questions in the bank" +
        (retries.length ? ", <b>" + retries.length + "</b> due for retry" : "") + ".</p>" +
        '<div class="ctrl-row"><button class="btn primary" data-start="practice">Practice all</button>' +
        '<button class="btn" data-start="exam">Exam all</button>' +
        (retries.length ? '<button class="btn" data-start="retry">Retry queue</button>' : "") + "</div></section>";
      host.innerHTML = html;
      $$("[data-start]", host).forEach(function (b) {
        b.addEventListener("click", function () {
          var m = b.getAttribute("data-start");
          startRun(m, m === "retry" ? retries : D.item_ids.slice(), { retry: m === "retry" });
        });
      });
      $$("[data-drillmode]", host).forEach(function (b) { b.addEventListener("click", function () { startRun(b.getAttribute("data-drillmode"), D.item_ids.slice()); }); });
      return;
    }

    var item = viewItem(byId(run.queue[run.i]));
    var answered = run.answers[item.id];
    var total = run.queue.length;

    html += '<section class="card"><div class="kicker">' +
      (run.mode === "exam" ? "Exam" : run.mode === "retry" ? "Retry" : "Practice") +
      " \u00b7 " + (run.i + 1) + " of " + total + "</div>";

    if (!item) {
      html += "<p>This run's queue no longer matches the chapter data. Start a new set.</p></section>";
      host.innerHTML = html;
      return;
    }

    if (run.submitted) {
      var s = C.scoreRun(run.queue, P.items, run.answers);
      html += (run.legacyRows
        ? '<p class="tiny">' + run.legacyRows + " answer" + (run.legacyRows === 1 ? "" : "s") +
          " came from an older saved run without a response time, so they are kept as practice history and do " +
          "not count towards mastery.</p>"
        : "") +
        '<h3>Result: ' + s.correct + " / " + s.total + " (" + s.pct + "%)</h3>" +
        '<div class="table-block"><table class="calc"><tbody>' + s.rows.map(function (r) {
          return "<tr><th>" + esc(r.item ? r.item.id : r.id) + "</th><td>" +
            (r.answered ? esc(String(r.response)) : "not answered") + "</td><td><b>" +
            (r.answered ? (r.correct ? "correct" : "wrong") : "\u2014") + "</b></td></tr>";
        }).join("") + "</tbody></table></div>" +
        '<div class="ctrl-row"><button class="btn primary" id="drillRestart">New set</button>' +
        (s.correct < s.total ? '<button class="btn" id="drillMisses">Retry the misses</button>' : "") + "</div>" +
        "</section>";
      host.innerHTML = html;
      $("#drillRestart").addEventListener("click", function () {
      Store.clearDraft(run.id);
      run = { id: null, mode: "practice", queue: [], i: 0, answers: {}, submitted: false, retry: false, feedback: null, orders: {} };
      App.state.session.run = null;
      renderDrill();
    });
      var missBtn = $("#drillMisses");
      if (missBtn) missBtn.addEventListener("click", function () {
        startRun("retry", s.rows.filter(function (r) { return !r.correct; }).map(function (r) { return r.id; }), { retry: true });
      });
      return;
    }

    html += '<p class="q-stem">' + esc(item.stem) + "</p>";
    var numeric = item.answer && item.answer.kind === "numeric";
    if (numeric) {
      html += '<div class="ctrl-row"><input class="input" id="drillInput" autocomplete="off" placeholder="' +
        esc(item.answer.placeholder || "Enter an amount") + '"' + (answered ? " disabled" : "") + ' value="' +
        esc(answered ? answered.response : "") + '"><span class="unit">$</span>' +
        '<button class="btn primary" id="drillSubmit"' + (answered ? " disabled" : "") + ">Submit</button></div>";
    } else {
      html += '<div class="opts">' + Object.keys(item.options).map(function (k) {
        var cls = "";
        if (answered && run.mode !== "exam") {
          if (k === item.correct_answer) cls = " correct";
          else if (k === answered.response) cls = " miss";
        } else if (answered && k === answered.response) cls = " picked";
        return '<button class="opt' + cls + '" data-opt="' + k + '"' + (answered ? " disabled" : "") +
          '><span class="k">' + k + "</span><span>" + esc(item.options[k]) + "</span></button>";
      }).join("") + "</div>";
    }

    if (answered && run.mode !== "exam") {
      var g = C.grade(item, answered.response);
      html += '<div class="fb"><div class="fb-head ' + (g.correct ? "ok" : "no") + '">' +
        (g.correct ? "Correct" : "Not correct") + "</div>" +
        (item.answer && item.answer.kind === "numeric"
          ? "<p><b>" + esc(C.money(item.answer.value)) + "</b> " + esc(item.work || "") + "</p>"
          : "<p>" + esc((item.explanations || {})[item.correct_answer] || "") + "</p>") +
        (item.trap ? '<div class="trap"><span class="trap-tag">Trap</span>' + esc(item.trap) + "</div>" : "") +
        "</div>";
    }

    html += '<div class="ctrl-row">' +
      (run.i > 0 ? '<button class="btn ghost" id="drillPrev">Back</button>' : "") +
      '<button class="btn primary" id="drillNext">' + (run.i + 1 < total ? "Next" : "Finish") + "</button>" +
      (run.mode === "exam" ? '<span class="tiny">Answers are scored when you submit; a reload keeps this run.</span>' : "") +
      "</div></section>";

    host.innerHTML = html;

    $$("[data-opt]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        if (run.answers[item.id]) return;
        answer(item, b.getAttribute("data-opt"));
      });
    });
    var submit = $("#drillSubmit");
    if (submit) submit.addEventListener("click", function () {
      var v = $("#drillInput").value;
      if (v === "") return;
      answer(item, v);
    });
    var prev = $("#drillPrev");
    if (prev) prev.addEventListener("click", function () { run.i = Math.max(0, run.i - 1); persistRun(); renderDrill(); });
    var next = $("#drillNext");
    if (next) next.addEventListener("click", function () { advance(); });
  }

  function answer(item, resp) {
    var g = C.grade(item, resp);
    run.answers[item.id] = { response: resp, correct: g.correct };
    if (run.mode === "exam") {
      // recorded when the learner commits, so a finish after midnight cannot move
      // the study date; the version pins which item the answer belongs to
      run.answers[item.id] = {
        response: resp, correct: g.correct, ts: new Date().toISOString(), version: item.version || null
      };
      persistRun();
      advance(true);
      return;
    }
    Store.record(item, resp, { mode: run.mode === "retry" ? "retry" : "practice", applied: !!item.applied });
    persistRun();
    renderDrill();
    Store.renderRail();
  }

  function advance(silent) {
    if (run.submitted) return;                       // a reload or a second click cannot resubmit
    if (run.i + 1 < run.queue.length) {
      run.i += 1;
      persistRun();
      renderDrill();
      return;
    }
    run.submitted = true;
    run.finishedAt = new Date().toISOString();
    if (run.mode === "exam") {
      var legacy = 0;
      C.examRecords(run.queue, P.items, run.answers).forEach(function (r) {
        var a = run.answers[r.item.id] || {};
        if (!a.ts) legacy++;                          // older saved run: no answer time, no evidence
        Store.record(r.item, r.response, {
          mode: a.ts ? "exam" : "legacy",
          applied: !!r.item.applied,
          correct: r.correct,
          ts: a.ts || run.startedAt || run.finishedAt,
          itemVersion: a.version || null,
          attempt_id: "att-" + run.id + "-" + r.item.id,
          run_id: run.id,
          run_started_at: run.restoredAt || run.startedAt || null
        });
      });
      run.legacyRows = legacy;
      supersedeNow();          // an answer to an item versioned since it was set is history, not evidence
    }
    persistRun();
    renderDrill();
    Store.renderRail();
    // report the submission only once the write has actually landed (or failed)
    Store.flush().then(function () {
      var el = $("#saveState");
      if (!el) return;
      var st = Store.saveStatus();
      el.className = st.error ? "notice no" : "tiny";
      el.textContent = st.error ? "NOT SAVED — export your progress now." : "Saved to this browser.";
    });
  }

  /* =======================================================================
   * MASTERY
   * ===================================================================== */
  function renderMastery() {
    var host = $("#s-mastery");
    if (!host) return;
    // an open tab can cross midnight: recompute the Athens date for this render
    App.today = window.FRMCore.localDate(new Date().toISOString());
    var c = Store.counts();
    var reviews = reviewIds();
    var carried = App.state.ui.superseded || 0;
    var retries = retryIds();
    var misses = applyMisses();

    var html = (App.state.ui.save_error
      ? '<p class="notice no">' + esc(App.state.ui.save_error) + "</p>" : "") +
      '<div class="stage-head"><span class="eyebrow">Step 6 · mastery</span><h2>Where you stand</h2>' +
      '<p class="small">Demonstrated means every subskill answered correctly, unaided, on an item you had not seen before. ' +
      "Retained means each subskill has been repeated on a later day; application objectives also need a different case.</p></div>";

    if (carried) {
      html += '<div class="notice"><b>' + carried + " earlier attempt" + (carried === 1 ? "" : "s") +
        " kept as history.</b> The questions changed in this release, so those answers no longer count as evidence — " +
        "the skills they covered need a fresh answer.</div>";
    }
    html += '<section class="card"><div class="pills">' +
      '<span class="status-pill s-unseen">Unseen ' + c.Unseen + "</span>" +
      '<span class="status-pill s-practiced">Practiced ' + c.Practiced + "</span>" +
      '<span class="status-pill s-demonstrated">Demonstrated ' + c.Demonstrated + "</span>" +
      '<span class="status-pill s-retained">Retained ' + c.Retained + "</span></div>";

    html += '<div class="table-block"><table class="calc"><tbody>' + P.objectives.map(function (o) {
      var st = Store.statusOf(o), rv = Store.reviewOf(o);
      var needsCase = !!(st.missing && st.missing.indexOf("second, different case") !== -1);
      var didDispute = App.state.attempts.some(function (a) {
        return a.question_id === "apply-dispute" && a.objective_id === o.id && !a.superseded;
      });
      var note, action = "";
      if (st.status === "Unseen") note = "\u2014";
      else if (needsCase) note = didDispute ? "review a different case" : "second case needed";
      else if (st.missing && st.missing.length) note = "missing " + st.missing.length;
      else if (rv.overdue) note = "review due";
      else note = "next " + rv.due;
      if (needsCase) {
        action = didDispute
          ? '<button class="btn ghost mini-btn" data-route="drill">Review a different case</button>'
          : '<button class="btn ghost mini-btn" data-route="apply" data-qid="apply-dispute">Complete dispute exercise</button>';
      }
      return "<tr><th>" + esc(o.id) + "</th><td>" + esc(st.status) + "</td><td><b>" + esc(note) +
        "</b></td><td>" + action + "</td></tr>";
    }).join("") + "</tbody></table></div></section>";

    html += '<section class="card"><div class="kicker">Review</div><h3>Spaced retrieval</h3>' +
      '<p class="small">Schedule 1 \u2192 3 \u2192 7 \u2192 14 days from the first clean attempt. A review due today counts as due. ' +
      "A miss brings the objective back tomorrow; repeating a question on the same day does not move the ladder.</p>" +
      (reviews.length
        ? '<div class="ctrl-row"><button class="btn primary" id="startReview">Review ' + reviews.length + " item(s)</button></div>"
        : '<p class="tiny">Nothing due right now.</p>') + "</section>";

    html += '<section class="card"><div class="kicker">Retry</div><h3>Latest result per question</h3>' +
      (retries.length || misses.length
        ? '<div class="ctrl-row">' + (retries.length ? '<button class="btn" id="startRetry">Retry ' + retries.length + " item(s)</button>" : "") + "</div>"
        : '<p class="tiny">Nothing outstanding: every answered question is correct on its latest attempt.</p>') +
      (misses.length ? '<div class="retry-list">' + misses.map(function (m) {
        return '<div class="retry-item"><b>' + esc(m.id) + "</b><span>" + esc(byLo(m.attempt.objective_id || "").short) +
          '</span><button class="btn ghost mini-btn" data-route="' + esc(m.route.stage) + '" data-qid="' + esc(m.id) + '">' + esc(m.route.label) + "</button></div>";
      }).join("") + "</div>" : "") +
      (retries.length ? '<div class="retry-list">' + retries.map(function (q) {
        return '<div class="retry-item"><b>' + esc(q) + "</b><span>" + esc(byLo((byId(q) || {}).objective || "").short) +
          '</span><span class="no">wrong</span></div>';
      }).join("") + "</div>" : "") + "</section>";

    html += '<section class="card"><div class="kicker">Data</div><h3>Export and import</h3>' +
      '<p class="small">Export before clearing a browser or moving the file to another origin. Import is validated in full ' +
      "before anything is written, so a damaged file cannot half-apply.</p>" +
      '<div class="ctrl-row"><button class="btn" id="exportBtn">Export progress</button>' +
      '<label class="btn ghost" for="importFile">Import progress</label>' +
      '<input id="importFile" type="file" accept="application/json" class="sr-only"></div>' +
      '<div class="tiny" id="ioMsg"></div></section>';

    host.innerHTML = html;

    var sr = $("#startReview");
    if (sr) sr.addEventListener("click", function () {
      App.today = window.FRMCore.localDate(new Date().toISOString());
      startRun("review", reviewIds());
      Store.go("drill");
    });
    var st = $("#startRetry");
    if (st) st.addEventListener("click", function () { startRun("retry", retries, { retry: true }); Store.go("drill"); });
    $$("[data-route]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        var stage = b.getAttribute("data-route");
        if (stage === "apply" && b.getAttribute("data-qid")) Apply.retry(b.getAttribute("data-qid"));
        else Store.go(stage);
      });
    });
    $("#exportBtn").addEventListener("click", exportProgress);
    $("#importFile").addEventListener("change", importProgress);
  }

  function exportProgress() {
    var blob = new Blob([JSON.stringify(App.state, null, 2)], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = (P.reading.output_file || "lesson").replace(/\.html$/, "") + "-progress.json";
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    var msg = $("#ioMsg"); if (msg) msg.textContent = "Exported " + App.state.attempts.length + " attempts.";
  }

  function importProgress(e) {
    var file = e.target.files && e.target.files[0];
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function () {
      var msg = $("#ioMsg");
      var data;
      try { data = JSON.parse(String(reader.result)); }
      catch (err) { if (msg) msg.textContent = "Import rejected: not valid JSON. Nothing was changed."; return; }
      try { C.validateProgress(data, P.reading.key); }
      catch (err) { if (msg) msg.textContent = "Import rejected: " + err.message + ". Nothing was changed."; return; }
      var merged = C.mergeProgress(App.state, data);
      App.state.attempts = merged.attempts;
      // an export also carries the run that was open when it was written
      var restored = Store.adoptDrafts(data.session && data.session.drafts);
      // an export can be older than the current bank: apply the same version rules
      // it would get on load, before anything is written or counted
      var flaggedOnImport = supersedeNow();
      renderMastery();
      // say what happened only after the write has landed, and say so if it did not
      Store.save().then(function () {
        var m2 = $("#ioMsg");
        if (!m2) return;
        var st2 = Store.saveStatus();
        if (st2.error) {
          m2.textContent = "Imported " + merged.added + " attempt(s), but they were NOT saved: " +
            st2.error + " Export your progress before closing this tab.";
        } else {
          m2.textContent = "Imported " + merged.added + " new attempt(s); " + merged.skipped +
            " already present." +
            (restored ? " Restored " + restored + " unfinished run(s)." : "") +
            (flaggedOnImport ? " " + flaggedOnImport + " superseded by a newer question version." : "");
        }
      });
      Store.renderRail();
    };
    reader.readAsText(file);
  }

  function report(e) {
    try {
      var msg = (e && (e.message || e.reason || e)) || "unknown error";
      var el = document.getElementById("frmDiag");
      if (!el) {
        el = document.createElement("div");
        el.id = "frmDiag";
        el.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:9999;padding:10px 14px;" +
          "background:#7f1d1d;color:#fff;font:12px/1.5 system-ui,-apple-system,sans-serif;" +
          "white-space:pre-wrap;box-shadow:0 -8px 24px rgba(0,0,0,.35)";
        document.body.appendChild(el);
      }
      el.textContent = String(msg) + " \u2014 send this line to Hermes. Your answers are still in this tab.";
    } catch (x) { /* reporting must never throw */ }
  }
  window.__frmReport = report;

  /* =======================================================================
   * BOOT
   * ===================================================================== */
  function installDiagnostics() {
    window.addEventListener("error", function (e) {
      report((e.message || "script error") + " @ " +
        String(e.filename || "").split("/").pop() + ":" + (e.lineno || "?"));
    });
    window.addEventListener("unhandledrejection", function (e) { report(e.reason); });
  }

  function boot() {
    installDiagnostics();
    Store.load();
    App.today = C.localDate(new Date().toISOString());
    var flagged = supersedeNow();
    if (flagged) Store.save();
    restoreRun();
    Store.renderNav();
    Store.renderRail();
    // the stage is this tab's view, not shared state: another tab navigating away
    // must not move an open exam out from under it
    var stage = Store.preferredStage() || (App.state.session && App.state.session.stage) || "diagnose";
    if (P.stages.filter(function (s) { return s.id === stage; }).length) Store.go(stage);
    else Store.go("diagnose");

    // another tab wrote: adopt its attempts, keep this tab's draft, refresh the view
    window.addEventListener("storage", function (e) {
      if (e.key !== Store.KEY) return;
      if (!Store.refreshFromStorage()) return;
      Store.renderRail();
      if (App.state.session && App.state.session.stage === "mastery") renderMastery();
    });
    // A page can stay visible across midnight. The date, the due state and the review
    // queue have to move with the clock, not with the next navigation: nothing here
    // waits for the learner to click something.
    function syncToday() {
      var today = C.localDate(new Date().toISOString());
      var moved = today !== App.today;
      App.today = today;
      if (!moved) return false;
      Store.refreshFromStorage();
      var st = App.state.session && App.state.session.stage;
      if (st === "mastery") renderMastery();
      else if (st === "drill") renderDrill();
      Store.renderRail();
      return true;
    }
    window.setInterval(syncToday, 5000);
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) return;
      // a tab can come back after midnight: the date and the due queue move with it
      var today = C.localDate(new Date().toISOString());
      if (today === App.today) {
        Store.refreshFromStorage();
        var st0 = App.state.session && App.state.session.stage;
        if (st0 === "mastery") renderMastery();
        else if (st0 === "drill") renderDrill();
        Store.renderRail();
      } else {
        syncToday();
      }
    });
  }

  window.Lab = { render: renderLab };
  function retryApply(qid) {
    if (!qid) return;
    var rest = qid.indexOf("apply-") === 0 ? qid.slice(6) : qid;
    if (rest === "dispute") {
      ui().seq_done = null;
      applyState.seq = [];
    } else if (rest.indexOf("risk-") === 0) {
      delete ui().risks_done[rest.slice(5)];
    } else {
      delete ui().desk_done[rest];
    }
    Store.save();
    Store.go("apply");
  }
  window.Apply = { render: renderApply, retry: retryApply };
  window.renderDrill = renderDrill;
  window.renderMastery = renderMastery;
  window.LessonBoot = boot;

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
