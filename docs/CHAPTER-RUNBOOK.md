# FRM Chapter Runbook

**Status:** Reading 35 shipped as the pilot; the engine, validator and build are chapter-agnostic and
verified by a second synthetic chapter. Last verified: 2026-12-01, on this machine, with the commands
below and the results recorded in §7.

**Who this is for:** Manos, and any future Hermes session that has none of this conversation. Everything
needed to build the next chapter is here; nothing is left implicit in a chat log.

---

## 1. Project map and source of truth

Working root: `H:\Projects\FRM`. All commands below run from there.

| Role | Path | Edit or generated |
|---|---|---|
| Chapter data pack (one per reading) | `chapters/r35-collateral/pack.json` | **edit** — the only file a new chapter needs |
| Second fixture (reuse proof) | `chapters/fixture-objectives-test/pack.json` | edit; synthetic, keep it small |
| Pack schema | `lesson/schema/pack.schema.json` | edit only when the data structure changes |
| Shared page template | `lesson/template/index.template.html` | edit with care — affects every chapter |
| Runtime: pure logic | `lesson/runtime/core.js` | edit + add a unit test in the same change |
| Runtime: state, rail, diagnose, learn | `lesson/runtime/ui-core.js` | edit |
| Runtime: lab, apply, drill, mastery, boot | `lesson/runtime/ui-stages.js` | edit |
| Theme | `lesson/runtime/lesson.css` (extracted from the pilot lesson) + `lesson/runtime/extra.css` (new components) | edit |
| Validator | `lesson/validate.py` | edit when a new failure class matters |
| Builder | `lesson/build.py` | rarely edit |
| Unit tests | `lesson/tests/runtime.test.cjs` | edit with every runtime change |
| Full check suite | `lesson/tests/run_tests.py` | add checks here, not ad hoc |
| Generated lesson | `outputs/<reading.output>/B<b>-C<cc>-<Title>.html` | **generated — never edit** |

Source of truth is `pack.json` plus the shared runtime. The HTML in `outputs/` is a build artefact: if
you fix a typo in the generated file, the next build deletes the fix.

The previous pilot lesson lives untouched at `outputs/2026-12-01-reading35-collateral/` (its sources are
in that folder's `src/` and `content/`). It is the visual and pedagogical reference, not a dependency.

### 1.1 Naming convention

Files are named the way the book is navigated, in short form: **`B2-C17-Margin-Collateral-and-Settlement.html`**
— `B2` = Book 2, `C17` = Chapter 17, then the chapter title. The chapter number is zero-padded
(`C04`, `C17`) so a folder sorts in reading order rather than alphabetically. The name is pinned per pack
in `reading.output_file`; derivation from book, chapter and title is only the fallback, and a chapter with
no chapter number falls back to its reading number (`R99-…`).

Why book and chapter rather than the reading number: the file is read outside the app — downloaded, sent,
opened from disk — where "Book 2, Chapter 17" is the mental address, and the provider's reading number is
what the lesson itself already displays in its header and rail. Inside the page all three identities stay
visible (`Reading 35` = `GARP CR-17`, Book 2 Chapter 17), because they are separate things and the pack
keeps them in separate fields.

Renaming a file never touches progress: the storage key is `reading.key` (`frm-lesson:v3:2026:frm2-2026-r35`),
not the file name, so a new edition's renumbering can rename the deliverable without orphaning attempts.

## 2. Reading 35 implementation record

### 2.1 What the pilot did

A single self-contained HTML page with six stages, a dark study interface, an objective sidebar and 11
learning objectives. The teaching and the question bank were complete, but three things were wrong or
missing: the collateral calculator returned impossible values, the retry path lost attempts and jumped to
the wrong question, and nothing distinguished "I read the card" from "I can do this on a fresh question".

Verified identity of the reading:

- Provider numbering: Schweser Notes 2026, FRM Part II, Book 2 *Credit Risk Measurement and Management*,
  **Reading 35**, chapter 17 within the book, Study Session 6, pp. 211–220.
- Assigned text (printed in the Schweser LO list for this reading): Jon Gregory, *The xVA Challenge*,
  4th ed., Wiley 2020, **Chapter 7**.
- Official GARP reading identifier: **CR-17** in Credit Risk Measurement and Management, **verified** on
  2026-12-01 against the project's own extract of GARP's 2026 Part II learning objectives
  (`outputs/2026-10-16/frm-part-ii-learning-objectives-2026-v01.md`, section CR-17). All eleven objectives
  in the pack match that source verbatim once punctuation is normalised.

The three identifiers stay separate in the data: `provider_reading: 35`, `provider_chapter: 17`,
`official_id: "CR-17"`. That the provider's chapter number and GARP's reading code both read 17 is a
coincidence of the Schweser layout, not a reason to collapse the fields.

### 2.2 What changed, and why

| Area | Pilot | Now |
|---|---|---|
| Calculator | one number, no floor, no MTA gate, no rounding | target balance (floored at 0), effective collateral held, raw gap, MTA gate, rounding, IM separate; four quantities displayed |
| Retry | deleted saved records, swapped the question array, index drifted | explicit queue of stable question IDs; attempts are append-only |
| Progress | per-question pass/fail map | attempt log with IDs, mode, help used, timestamps; statuses derived from it |
| Learn | long cards, one explanation | 18 single-idea chunks of 84–118 words, each objective with a recall check that requires a commitment first |
| Lab | free sliders | guided Predict → Reveal → Explain, plus free exploration |
| Drill | practice only | practice and exam modes; exam withholds tags, traps and keys until submission |
| Build | hand-assembled HTML | one template + one data pack per reading; identical inputs produce identical bytes |

### 2.3 The two defects

**Defect 1 — impossible return.** Reproduced on the pilot before any change: exposure $100,000, threshold
$250,000, collateral held $0, MTA $0 returned **"Return $150,000"**. The target balance was computed as
`exposure − threshold` and passed through unfloored, so a position that never held collateral was told to
return some.

- Root cause: no floor at zero on the target variation-margin balance; the sign of the gap was treated as a
  direction without checking what was actually held.
- Fix: `core.js → margin()`, `targetVM = Math.max(0, exposure − threshold)`, then
  `rawGap = targetVM − held`. Regression test: *"zero collateral can never be returned"*.
- Second-order fix: the model now reports `unsecuredExposure` and `excessCollateral` separately, so
  "no transfer" is never printed as if the exposure were collateralised.

**Defect 2 — retry that loses attempts and jumps.** Reproduced: after missing Q03 and Q05 the retry path
showed **Q01, then Q02**, and the saved attempt count fell from **12 to 11** — the retry had deleted the
missed records before re-rendering.

- Root cause: `delete state.answered[id]` plus `LESSON.items = original.filter(...)`, restored in a
  `setTimeout`, so the render that followed used the filtered array while the index later ran against the
  full one.
- Fix: `App.drill.queue` holds stable question IDs for the whole session; `retryBtn` fills it from the
  missed list; nothing is deleted. Verified end-to-end: retry shows Q03 then Q05, a reload between them
  resumes on Q05, both original attempts survive, and each retake adds its own attempt record
  (13 attempts → 15, still 13 distinct items).

### 2.4 Source locations checked

All paths are under `viking://resources/FRM/Schweser Notes 2026/FRM 2026 Part II Book 2.pdf/`.

- `Readings_and_Learning_Objectives/Readings_and_Learning_Objectives_5.md` — the eleven objectives a–k,
  quoted verbatim in the pack, together with the Gregory citation.
- `outputs/2026-10-16/frm-part-ii-learning-objectives-2026-v01.md` (project copy of GARP's published 2026
  Part II objectives) — section CR-17; confirmed all eleven objective statements match the provider
  rendering word for word, which is what upgrades the official identifier from provisional to verified.
- `Reading_35_Margin_Collateral_and_Settlement/Module_35.1_Collateral/*` — objectives a–f: the four
  motivations, the CSA, the valuation agent, collateral mechanics, the dispute process.
- `.../Module_35.2_Collateral_Agreements/*` — objectives g–k: threshold and MTA additive
  ("exposure must exceed the sum of both"), the $100,000 / 0.98 = $102,041 haircut example, one-way and
  two-way CSAs, the death spiral, substitution and rehypothecation, the risk taxonomy, and the G20 rules.
- `.../Module_35.2_Collateral_Agreements/Module_35.2_Collateral_Agreements_4.md` — Figures 35.1 and 35.2
  (page marker 218): $250,000 − $100,000 = $150,000; the −$25,000 return; the $40,000 independent amount.
- `.../Answer_Key_for_Module_Quizzes.md` — keyed answers for Quiz 35.1 (Q1, Q2) and Quiz 35.2 (Q1–Q3).

Two caveats are recorded in the pack, not hidden here:

1. **Page basis.** `page_printed` values come from the extraction's `<!-- Page N -->` markers
   (`page_basis: "pdf-extraction-marker"`). They have not been reconciled against the PDF's printed
   pagination, which may differ by front matter.
2. **Figures are images.** The equations inside Figures 35.1 and 35.2 are not extractable text. Their
   values were read from the surrounding prose and are reproduced by the runtime and independently by
   `validate.py`; the pack's source note says so.

### 2.5 Conventions and assumptions

- **Perspective:** receiver of collateral, positive exposure only. The target balance cannot go below zero;
  a flip in exposure sign is a return of what is held, down to zero. Posting direction beyond that is not
  modelled and the Lab says so in the page.
- **Held collateral** is *effective* variation margin, i.e. already haircut-adjusted. Initial margin is
  tracked separately and never netted into the variation-margin figure.
- **MTA convention:** the Lab applies the MTA to the proposed transfer and triggers on equality
  (`|gap| ≥ MTA`). The reading states the additive rule as "exposure must exceed the sum of both", which
  reads as strict. This is a genuine source/interface divergence: it is configurable
  (`mtaInclusive: false` in `core.margin`) and both behaviours are pinned by tests. The UI uses the
  inclusive convention because the agreed test table requires it.
- **Rounding** is applied to the transfer after the MTA gate, not to the target balance.
- **Haircut** is a discount: to meet a call of C with haircut h, post `C / (1 − h)` of market value.
  Multiplication by `(1 + h)` is the error the feedback names.
- **Local dates** are Europe/Athens, via `Intl.DateTimeFormat('en-CA', …)`; all review scheduling uses
  local dates, never UTC timestamps.

### 2.6 Migration of existing progress

The pilot stored progress under `frm-lesson:2-35` as an `answered` map. On first open of the new page the
runtime reads that key once, converts each row into an attempt with `mode: "legacy"` and
`help_used: ["legacy-import"]`, and marks the state as migrated. Consequences, by design:

- Legacy rows are **practice evidence only** — they can never produce *Demonstrated* or *Retained*.
- The old key is **left in place**; nothing is overwritten or deleted.
- Rows carry no per-question help or fresh/replay information, so no attempt is invented for a question the
  old app deleted.
- The import is per reading: the 2026 record cannot leak into another edition, because the key includes the
  curriculum year and reading key.

Verified: two legacy rows imported, both `mode: legacy`, status `Practiced` with the reason *"legacy record
without per-question evidence"*, old key still present, new key written separately.

### 2.7 Collateral edge cases and actual results

All of these are asserted by `lesson/tests/runtime.test.cjs` (no rounding, no initial margin unless stated):

| Exposure | Threshold | Held | MTA | Expected | Actual |
|---:|---:|---:|---:|---|---|
| 100,000 | 250,000 | 0 | 0 | no transfer | $0 ✓ |
| 100,000 | 250,000 | 25,000 | 0 | return 25,000 | −$25,000 ✓ |
| 500,000 | 200,000 | 275,000 | 50,000 | no transfer | $0 ✓ |
| 550,000 | 200,000 | 300,000 | 50,000 | call 50,000 | +$50,000 ✓ |
| 400,000 | 200,000 | 250,000 | 50,000 | return 50,000 | −$50,000 ✓ |

Plus: Figure 35.1 both dates ($150,000 call, then −$25,000 return); Figure 35.2 with the $40,000
independent amount ($250,000 VM call, $290,000 total; second date $25,000 and $310,000); strict-vs-inclusive
MTA; a rounding case ($52,400 at a $1,000 step → $52,000); a rounded sub-MTA case that stays at zero;
2% ($102,041) and 5% ($105,263) haircuts; cash at 100%.

### 2.8 Limitations that remain

1. Page numbers are extraction markers, not confirmed printed folios.
2. The figure equations are images in the source; values were cross-checked from prose, not OCR'd.
3. The legacy key's exact shape was inferred from the pilot's write path. If a real key has a different
   shape the importer yields zero rows silently — after first open, check for the
   "attempt(s) imported from the previous lesson" note in Mastery.
4. One-direction model only: no exposure-sign flip, no per-party asymmetric MTA, no multi-currency haircuts.
5. The sidebar is hidden below 1040px by the original stylesheet; on a phone the objectives remain
   visible as badges on each chunk but are not separately navigable.
6. Recall checks: 11, one per objective, sited on the objective's first chunk — not one per chunk, because
   the second chunk of a two-chunk objective would otherwise repeat the same check.
7. Exam mode has no timer. The spec allowed the learner's own timer; the project has no timer convention to
   reuse, so none was invented.

---

## 3. From a new chapter to HTML

### 3.1 Prerequisites (checked on this machine)

```bash
node --version                      # v22+ used here
python -c "import jsonschema; print(jsonschema.__version__)"   # 4.26.0 used here
```

OpenViking must be up (`http://127.0.0.1:1933`) only for **source retrieval**; building from an existing
pack works with it down. If `viking_*` tools time out, use the `openviking-server-recovery` skill.

### 3.2 The workflow

1. **Fix the identity before writing anything.** Exam year, provider and edition, provider reading number,
   chapter-within-book, study session, and the assigned text with its edition and chapter. Resolve the
   official GARP reading ID separately — if you cannot cite a GARP document, leave `official_id: null`,
   set `official_id_status: "provisional"` and write the reason in `official_id_note`. Provider numbering,
   assigned-text chapters and official syllabus IDs are three different things; never collapse them.

2. **Retrieve the sources.** The project already holds GARP's official 2026 Part II objectives at
   `outputs/2026-10-16/frm-part-ii-learning-objectives-2026-v01.md` — check it first for the reading's
   official code (CR-17 for Reading 35) and its verbatim objective bullets. Then pull the provider text:
   ```
   viking_search("FRM Part II Reading <n> learning objectives")
   viking_browse(action="list", path="viking://resources/FRM/Schweser Notes <year>/FRM <year> Part II Book <k>.pdf/Reading_<n>_<Title>/")
   ```
   Read the objectives file and the module files that follow it. Copy the objective wording **verbatim**
   into `objectives[].text`; the paraphrase is your own sentence and must not smuggle in a claim the source
   does not make. Verify provider wording against the GARP extract; if they agree, mark the official ID
   `verified`. If the reading is not in the extract, or GARP renumbered, leave it provisional and say why.

3. **Open the pages behind any formula.** If the equations are images (as in Figures 35.1/35.2), read the
   surrounding prose and the answer key, then reproduce the numbers in the runtime **and** independently in
   `validate.py` through an `item.check` block. Record the page basis explicitly
   (`printed-page` / `pdf-index` / `pdf-extraction-marker` / `section`) and a `note` saying what you could
   not confirm.

4. **Create the pack.** Copy the closest existing pack and strip it:
   ```bash
   cp chapters/fixture-objectives-test/pack.json chapters/<slug>/pack.json
   ```
   Keep the top-level key order (`curriculum`, `reading`, `sources`, `stages`, `diagnostic`, `learn_intro`,
   `drill`, `mastery`, then the content). Set `reading.key` (progress identity), `reading.output`
   (folder under `outputs/`), `reading.output_file` (the deliverable's file name —
   `B<book>-C<cc>-<Title>.html`, matching how the book is navigated; never `index.html`) and `reading.legacy_storage_key`
   (only if a previous lesson stored progress). If `output_file` is omitted the builder derives it from
   `provider_reading` and the title, but pinning it keeps the file name stable when a title is edited.

5. **Map the objectives.** One entry per verb. Give each 2–3 subskills that are *assessable* — a subskill
   you cannot write a question for is not a subskill. Mark `application: true` only where the objective
   demands a case (calculate, apply, reconcile); those then need two genuinely different items to reach
   *Demonstrated*.

6. **Write the chunks, then fix the counts.**
   ```bash
   python lesson/tools/set_word_counts.py chapters/<slug>/pack.json
   ```
   Target 80–150 words per chunk, one idea each. Inline HTML is allowed (`<em>`, `<strong>`); no scripts.

7. **Write the checks and items.** Every objective needs ≥1 recall check, ≥1 `variant: "initial"` item and
   ≥1 `variant: "review"` item whose stem is materially different. Every subskill needs ≥1 item that tags
   it. Four options, one key, an explanation for each option, `source_refs`, and a `trap` where a named
   mistake is worth naming. For numeric items add `check` so the validator recomputes the answer:

   ```json
   "check": { "type": "margin", "params": { "exposure": 550000, "threshold": 200000, "held": 300000, "mta": 50000 }, "field": "transfer", "expect": 50000 }
   ```
   Supported check types: `margin` (fields `transfer`, `targetVM`, `rawTotal`…) and `haircut`.

8. **Validate, then build.**
   ```bash
   python lesson/validate.py chapters/<slug>/pack.json
   python lesson/build.py --pack chapters/<slug>/pack.json
   ```
   Validation failures block the build: `build_one()` validates first and writes nothing on error. Read the
   `FACTUAL` block separately from `ERRORS` — a schema-clean pack with an unverified source is not done.

9. **Smoke-test the page** (§3.4), then run everything:
   ```bash
   python lesson/tests/run_tests.py
   ```

### 3.2a The release gate — one command

```bash
python lesson/release.py                   # every pack: structure, build x2, tests, browser, sources
python lesson/release.py --no-browser      # offline machine: everything except the three browser suites
python lesson/release.py --packs r35-collateral
```

It resolves the selection once and prints one row per gate per pack — `PASS`, `FAIL`, `NOT VERIFIED` or a
justified `N/A`, never a silent skip. An unknown `--packs` name exits 2 and names it; only the selected packs
are built. Each row carries the command that produced it, its exit status and the first actionable failure,
and the run writes `outputs/release-gate.json` plus `outputs/release-gate.md`.

Exit code is 1 if any gate fails. It is **0 with the release still marked INCOMPLETE** when a required gate is
unverified — a `--no-browser` run is a partial check, and a suite that could not run (no Chrome, no server,
`websockets` missing) is `NOT VERIFIED`, never a pass. A browser suite that starts and then fails or times out
is `FAIL`.

| Gate | Runs |
|---|---|
| structure and coverage | `lesson/validate.py`, once per selected pack |
| reproducibility | `lesson/build.py --pack` per pack, twice, comparing artifact set, bytes and hashes |
| shared tests and recovery | `lesson/tests/run_tests.py --packs <selected>` |
| numeric check coverage | every numeric key must have a `check` block that reproduces it |
| persistence (reset, retry) | `lesson/tests/persistence_check.py`, per artifact |
| learner mechanics | `lesson/tests/learner_smoke.py`, per artifact |
| persistence | `lesson/tests/two_tab_check.py`, per artifact |
| persistence contention | `lesson/tests/contention_check.py`, per artifact |
| learner path | `lesson/tests/browser_regression.py`, per artifact |
| ui and delivery | `lesson/tests/ui_widths.py`, per artifact — 1440×900 and 390×844 |
| source fidelity | ledger rows in each `pack.json`: `verified`, `locator` and `page_basis` |

None of the shared browser suites names an item from a particular chapter: they bind to the opened page,
read `reading.key`, objectives and item variants, and pick their targets from that pack. A chapter that wants
numbers pinned (drill totals, a named numeric item, exam length) writes them in
`chapters/<pack>/browser_expectations.json` beside the private pack — Reading 35's file holds 10 → 11
demonstrated, a 23-question exam, and Q20 rejecting 680,000 for 980,000.

The source gate checks that each ledger row is `verified` **and** names a locator and a page basis. It cannot
tell an honest row from an optimistic one — only inspecting the cited edition can — so it reports
`NOT VERIFIED` while any row is unproven and names the affected objectives and item count. The synthetic
fixture reports `N/A`: no inspection is claimed for it.

Three negative tests prove the gate can fail: setting Q20's answer to `680000` fails structure and build;
setting a ledger row to `verified: false` with `page_basis: printed-page` makes source fidelity `NOT
VERIFIED` instead of passing on the label; and an attempt from a pre-reset exam run is dropped where the old
filter kept it (see `case_reset_invalidates_run_evidence`). All three were run and reverted on a branch.

### 3.2b Starting the next chapter

1. `mkdir chapters/<slug>` and copy the fixture pack as the skeleton:
   `cp chapters/fixture-objectives-test/pack.json chapters/<slug>/pack.json`, then replace `reading.key`,
   title, `output_file`, objectives and items. The fixture exists for exactly this — it builds with three
   objectives and no Lab or Apply, which proves the template is not wired to Reading 35.
2. `python lesson/build.py --pack chapters/<slug>/pack.json` and open the artifact on `127.0.0.1:8765`.
3. `python lesson/release.py --packs <slug>`. Expect `structure`, `reproducibility`, `shared tests`,
   `persistence (reset, retry)` and `learner mechanics` to run with no extra wiring. `source fidelity` stays
   NOT VERIFIED until pages are inspected — that is the normal starting state, not a failure.
4. Only then pin the numbers that matter for this chapter in `chapters/<slug>/browser_expectations.json`
   (`drill_demonstrated`, `after_dispute`, `exam_total`, `numeric_item`, `numeric_wrong`). Never add a chapter's
   item id to a shared suite: the suites bind to the opened page, and the file is where a chapter's own
   numbers live.

What a new chapter inherits automatically: the runtime, the write transaction, reset and retry rules, exam
evidence rules, retired-evidence filtering, the width and delivery checks, and the gate report. What it must
supply: its pack, its source ledger, and its own semantic assertions.

### 3.3 One real Reading 35 sequence

```bash
cd H:/Projects/FRM
python lesson/tools/set_word_counts.py chapters/r35-collateral/pack.json
python lesson/validate.py chapters/r35-collateral/pack.json
python lesson/build.py --pack chapters/r35-collateral/pack.json
python lesson/tests/run_tests.py
```

Observed output (2026-12-01):

```
chapters/r35-collateral/pack.json: 18 chunk(s) updated
PACK  chapters/r35-collateral/pack.json
  · schema: valid
  · objectives: 11
  · items: 27 (13 initial, 11 review, 3 bank)
  · sources: 8 verified, 0 unverified
  FACTUAL — not schema problems:
  ! (none for this pack; the official ID is now verified)
  RESULT: valid
built outputs/r35-collateral/B2-C17-Margin-Collateral-and-Settlement.html
  Margin (Collateral) and Settlement · 2026
  objectives 11 · items 27 · chunks 18 · stages diagnose,learn,lab,apply,drill,mastery
  sha256 f56272de8d058e2375405822b54609b56adfd92b4c6546f50e86ad679ae872ca
  222,150 bytes
12/12 checks passed
```

To build everything (both chapters, fresh clone, after a runtime change):

```bash
python lesson/build.py --all
```

### 3.4 Open it on a stable local origin — the tested way

`file://` works for reading, but browsers treat file origins inconsistently for storage. Use a loopback
static server so the origin is stable and every chapter shares it:

```bash
cd H:/Projects/FRM
python -m http.server 8765 --bind 127.0.0.1 --directory outputs
```

Then open, in this order:

- `http://127.0.0.1:8765/r35-collateral/B2-C17-Margin-Collateral-and-Settlement.html`
- `http://127.0.0.1:8765/fixture-two-objectives/Fixture-Haircut-Ladders.html`

Verified on 2026-12-01: both return 200, the page renders, and `localStorage` persists under
`frm-lesson:v3:2026:frm2-2026-r35`. Keep the server running in its own terminal; `Ctrl-C` stops it. Opening
the same file through `file:///` gives the same lesson but a **different storage origin** — export first if
you have been studying under one and then switch.

Smoke checklist (each line was actually run; see §7):

1. Six stage tabs render; clicking each shows its panel; no console errors.
2. Diagnose asks one question at a time and ends with a recommendation.
3. Learn: 18 chunks; a recall check shows no feedback until an answer is committed; Enter submits.
4. Lab guided: readout, waterfall and chart read "hidden" until a prediction is committed; then reveal.
   Arrow keys inside a slider do not change stage. Free mode updates live.
5. Apply: dispute order, six risk scenarios, four desk days, with feedback after each answer.
6. Drill practice: feedback immediately, one question at a time, count matches the pack (13).
7. Drill exam: no source tags, no concept labels, no traps, no keys until submission; then score and keys.
8. Mastery: statuses, retry queue, review-due rows, export/import.
9. Narrow viewport (430 px): no horizontal overflow; the stage bar scrolls.

---

## 4. Content authoring contract

### 4.1 The smallest usable pack

```json
{
  "schema": "frm-lesson-pack/1",
  "curriculum": { "exam_year": 2026, "level": "FRM Part II", "provider": "Schweser", "edition": "Schweser Notes 2026" },
  "reading": {
    "key": "frm2-2026-r36", "title": "Central Clearing", "provider_reading": 36,
    "official_id": null, "official_id_status": "provisional",
    "official_id_note": "provider numbering; GARP id not sighted",
    "source_line": "Schweser Notes 2026 · Book 2 · Reading 36",
    "output": "r36-central-clearing",
    "output_file": "B2-C18-Central-Clearing.html", "legacy_storage_key": null
  },
  "sources": [{ "id": "s1", "label": "Module 36.1", "uri": "viking://…", "locator": "Module_36.1_1.md",
                "page_basis": "pdf-extraction-marker", "verified": true }],
  "stages": [{ "id": "diagnose", "label": "Diagnose", "n": "01" },
             { "id": "learn", "label": "Learn", "n": "02" },
             { "id": "drill", "label": "Drill", "n": "03" },
             { "id": "mastery", "label": "Mastery", "n": "04" }],
  "diagnostic": { "title": "Placement", "item_ids": ["R36-D01"] },
  "drill": { "title": "Drill", "item_ids": ["R36-Q01"], "pass_mark": 0.7 },
  "mastery": { "title": "Mastery", "intro": "…" },
  "objectives": [{ "id": "36.a", "verb": "describe", "text": "describe …", "paraphrase": "…",
                   "short": "…", "subskills": [{ "id": "36.a.s1", "text": "…" }], "sources": ["s1"] }],
  "chunks": [{ "id": "c-36a-1", "objective": "36.a", "title": "…", "words": 0,
               "blocks": [{ "type": "p", "html": "…" }] }],
  "recall": [{ "id": "rq-36a", "chunk": "c-36a-1", "objective": "36.a", "kind": "choice",
               "prompt": "…", "options": { "A": "…", "B": "…", "C": "…", "D": "…" },
               "answer": "B", "explain": "…" }],
  "items": [{ "id": "R36-Q01", "objective": "36.a", "subskills": ["36.a.s1"], "variant": "initial",
              "stem": "…", "options": { "A": "…", "B": "…", "C": "…", "D": "…" }, "correct_answer": "B",
              "explanations": { "A": "…", "B": "…", "C": "…", "D": "…" },
              "source_refs": ["Module 36.1"], "concept": "…", "trap": "…" }]
}
```

Block types for `chunks[].blocks`: `p` (html), `ul`/`ol` (items), `formula` (html, rendered as a code
block), `note`, `table` (html).

Activity types: `diagnostic.items`, `lab.margin` + `lab.haircut`, `apply.dispute` + `apply.risks` +
`apply.desk`, `drill.item_ids`. Every one is optional except the drill, which needs at least one item.

### 4.2 When a chapter gets a Lab

Give the chapter a Lab when at least one objective is a *calculation with parameters a learner can move*
(margin call, haircut, exposure, VaR). Use the guided Predict → Reveal → Explain pattern: the learner must
commit before any number appears. If the objective is a procedure or a taxonomy, use Apply instead —
sorting steps, classifying cases, or a two-day desk decision. A chapter with no Lab declares
`"lab": null` and simply omits the stage; the builder then ships no Lab panel at all (verified on the
fixture).

### 4.3 Item-writing rules

- Four options; exactly one key; every distractor is a mistake someone actually makes, and its explanation
  names that mistake.
- The stem must be answerable without seeing the options.
- Numbers in stems and in options must agree with `check`; the validator recomputes and compares to the
  keyed option's text.
- `source_refs` every item. An item with no locator is not reviewable.
- `trap` is for the tempting wrong road, phrased as a warning, not as the answer.
- `variant: "review"` items must be materially different — the validator hashes stems and rejects a copy.
- Keep `application` items genuinely different in *case*, not just in numbers where the objective is about
  judgement.

### 4.4 Coverage rules the validator enforces

- Every objective: ≥1 chunk, ≥1 initial item, ≥1 review variant.
- Every subskill: ≥1 item that tags it.
- Every item: known objective, declared subskills only, source refs, valid key, explanation for each option.
- Every chunk: declared word count within 20% of the text (warning outside 80–150), and **one recall check**.
- Every numeric item: a `work` string, because the feedback must show the calculation, not just the number.
- Every apply activity and lab exercise: declared subskill IDs only. An undeclared ID (`35.i.s3`) is an error,
  not a warning — it silently creates evidence that nothing can ever satisfy.
- Answer keys must be spread: no letter may hold more than 40% of multiple-choice items. Prose in `trap` or
  `stem` must never name an option letter ("option B"), because rotating keys invalidates it.
- Every drill/diagnostic ID resolves to an item; stages match the activities present.

### 4.4a Pre-generation gate — five mandatory checks

A chapter is not a template until these five pass. They exist because each one failed on Reading 35 in a way
that a passing build could not detect.

1. **Every objective is demonstrable through normal navigation.** Not "reachable after review unlocks" — the
   initial bank plus Apply and Lab must cover every subskill, and an application objective needs two distinct
   cases before the review bank exists. The validator computes this from the pack alone and names the
   objectives that would cap the learner below 11/11.
2. **A revealed answer cannot earn fresh evidence.** `fresh` is computed from exposure, never passed in: the
   first attempt on a question is fresh, every later one is not. Reveal, hint, learn checks, diagnostics and
   legacy imports are excluded from evidence by mode and by `help_used`.
3. **An exam run resumes with the same responses after reload.** Mode, queue, position, responses and
   submitted state live in one `session.run` object. Scoring reads only that run: an unanswered question is
   wrong, never filled in from an older attempt.
4. **Every worked example agrees with its simulator and its key at the boundaries.** Standard case plus: a gap
   exactly equal to the MTA, a gap one dollar below it, rounding that suppresses a movement, and a return
   larger than the collateral held. The runtime tests pin all four; the Lab's guided answer is computed from
   the same parameters it displays, so the prompt and the model cannot drift.
5. **A learner who gets things wrong can still get there.** Simulate a first sitting that misses at least one
   item for every subskill, then drive the queue until the learner is Demonstrated, then Retained. A perfect
   run proves the bank can teach someone who never needs it; this proves it teaches the person who does.
   `lesson/tests/recovery.test.cjs` is that gate, and it runs per pack inside `run_tests.py`.

Every subskill also needs at least two items, and the queue serves missing subskills first, unseen items
second. One item per subskill means one miss exhausts that path for the day; the validator now refuses it.

### 4.4b Evidence model the runtime enforces

- **Demonstrated** = fresh, unaided, correct evidence for every subskill (and two different cases for an
  application objective).
- **Fresh** means "not answered today and not helped": a same-day replay of a revealed solution is not
  evidence, but a later-day review is a genuine retrieval and does count. Treating "never seen before" as
  fresh made retention impossible — the bank runs out and nothing can ever be repeated.
- **Retained** = the same, per subskill, on two different days. One subskill on Monday and a different one on
  Tuesday is one day of evidence for each, so it stays Demonstrated.
- **Evidence is versioned.** Every attempt records the item version it was answered under. When a bank changes
  its items, `evidence_version` moves and older attempts are kept as history but stop counting — otherwise a
  rebuild that fixes a mis-tagged question keeps awarding the old, wrong credit.
- **Exam blanks are scored, not logged.** A blank counts against the run's score and is never written as an
  attempt, because nothing was answered and no solution was shown.
- **Option order is per run.** The pack spreads the key positions, and each run shuffles its own display order
  (persisted in the run), so position is not a shortcut and a reload shows the same thing.
- **Review ladder** = 1 → 3 → 7 → 14 days, one rung per clean answer *on a due day*. A day counts once, so
  hammering a question cannot jump to day 14. A miss or a helped answer returns the objective tomorrow.
  "Due today" is due; the queue never depends on `due < today`.
- **Reviews never run dry**: the queue ranks by missing subskill first, then unseen item, then review variant,
  and a missed variant is not consumed. Once an objective is Demonstrated it keeps serving the subskills that
  still lack a later-day answer, which is what turns Demonstrated into Retained.
- **Retry uses the latest result per question**, and carries its route: a question routes to Drill, an apply
  activity routes to Apply, a lab exercise to Lab. No retry can open an empty bank.

### 4.4c Numeric keys must be reproducible from the stem

Every scored numeric item carries a `check` that names the model, the inputs and the output quantity:

```json
"check": { "engine": "margin", "result": "totalRequired",
           "params": { "exposure": 900000, "threshold": 0, "held": 300000,
                       "mta": 0, "rounding": 0, "initialMargin": 80000 } }
```

- Engines: `margin` (`transfer`, `totalRequired`, `targetVM`), `haircut` (`faceRequired`, from a call),
  `haircutCredit` (`credit`, from a face value). `validate.py` reimplements them independently of
  `core.js`, so agreement is a cross-check rather than the model grading itself.
- A numeric item with no check fails the build, and so does a key the check does not reproduce.
- State the **quantity** in the stem: `totalRequired` is the balance to hold, `transfer` is today's
  movement. Q20 and Q04 both ask for the balance so the held amount stays inside it; the movement is
  shown in the worked solution and the trap.
- `lesson/tests/test_validator.py` breaks a copy of the pack three ways (missing check, wrong key, wrong
  inputs) and requires the validator to fail each time. A validator that never fails certifies nothing.

### 4.4d Exam evidence: when it was answered, and only once

- **The response timestamp is captured at commit**, stored with the answer inside the run, and the
  attempt's `local_date` is derived from it in Europe/Athens. Finishing an exam after midnight must not
  move last night's answers to today; `run.finishedAt` is kept separately.
- **Completion is idempotent.** Attempt IDs are `att-<run id>-<question id>`, so a reload, a second click
  or a stale tab cannot append the same answer twice. `advance()` refuses to run on a submitted run.
- **Blanks are scored, never logged.** They count in the denominator; no attempt row is written, because
  nothing was answered and no solution was shown.
- **Legacy runs stay readable.** An answer saved by an older build has no timestamp; it is written as
  `mode: "legacy"`, shown in the results as practice history, and is ineligible for dated evidence. The
  results screen says how many rows that affected.
- **Correctness is decided once, when the learner answers**, and the same value drives the score, the
  stored `correct` flag and the mistake tag. Re-grading a shuffled item later would compare against an
  order the learner never saw.

### 4.4e Retired evidence is history, not evidence

A superseded attempt stays visible in history and export, but it contributes nothing to the present: no
last-clean date, no ladder rung, no retry, no mastery status. `reviewState()` and the review picker filter
`superseded === true` before finding the latest result; the retry queue skips retired rows. A learner whose
only attempts are retired reads as **not started** and can still receive an item for a missing skill.
Version resolution happens at the point it matters: on load, on import, and when an exam is submitted, so an
answer set to an item versioned since it was asked is retired in the same operation rather than after the
next reload.

### 4.4f The study date is recomputed, never cached

`App.today` is derived from `localDate(new Date().toISOString())` — the Athens date, never a fixed UTC
offset — at each Mastery render, at the Review click, and when a tab becomes visible. An open tab that
crosses midnight therefore shows the review that has just fallen due. Attempt rows keep the date of their
own response timestamp; advancing the clock changes the queue, not the history.

### 4.5 Correcting content without corrupting progress

Progress is keyed by question ID, so:

- **Copy fix** (typo, clearer wording, better explanation) — edit in place. The ID survives.
- **Key change or different construct** — new ID, or bump `version` on the same ID when the item is the
  only carrier of a subskill and a new ID would strand it. A version bump retires the evidence earned under
  the old key (it stays visible as history) without breaking the question's history; evidence is compared
  per item, not per pack, so unrelated attempts keep counting.
- **Deleting an item** — remove it from the drill list but leave it in `items` if you want its history to
  stay legible. Deleting the object orphans attempts, which still render, but the question text is gone.
- **Never renumber objectives.** Their IDs are the coverage and progress spine.

### 4.6 Marking a partial source or provisional map

- No citable GARP ID → `official_id: null`, `official_id_status: "provisional"`, reason in
  `official_id_note`. The validator prints it under `FACTUAL` on every run.
- Unconfirmed locator or unreadable figure → `sources[].verified: false` plus a `note` saying what is
  missing. Those items must not be scored if the *answer* depends on the unverified claim; keep them out of
  `drill.item_ids` until the source is read.
- Provider numbering vs official numbering is recorded in `reading.provider_reading` and
  `reading.official_id` separately, never merged into one field.

---

## 5. Progress and troubleshooting

### 5.1 Where state lives

- Key: `frm-lesson:v3:<exam_year>:<reading.key>` — e.g. `frm-lesson:v3:2026:frm2-2026-r35`.
- Value: one JSON object — `attempts[]` (append-only), `session.drafts{}` (one entry per run, keyed by run
  id) and small UI flags. `session.run` from older builds is migrated into `drafts{}` on load.
- Legacy key (read once, never deleted): `frm-lesson:2-35`.
- Browser storage is per origin. `http://127.0.0.1:8765` and `file:///…` are different origins with
  different histories; so is another browser or a private window.

**How writes work.** A save is one transaction per pack: the tab takes the exclusive lock
`frm-lesson-write:<key>` **first**, then reads the stored object, merges, writes, and refreshes its own view —
all inside the lock. There is no unlocked first write, so two tabs cannot interleave a read and a write.
`Store.save()` returns a promise and `Store.flush()` resolves when every queued write has landed; the drill
result says `Saved to this browser` only after it has, and an import reports what it stored only after the
write lands.

- **Merge.** Attempts are append-only and unioned by `attempt_id`, so a union can never lose one; every
  attempt the tab has seen is re-merged, so two racing tabs converge on the same set. Newer stored rows keep
  their timestamps, grading and question version; compatibility and version rules apply to out-of-order rows.
- **Ownership.** A run draft belongs to the tab named in `sessionStorage["frm-active-run:<key>"]`: another
  tab may not overwrite a run it does not own, and finishing a run is idempotent by run and question, so a
  stale copy of a finished exam adds nothing. Abandoning a run marks it `abandoned` rather than deleting a
  key another tab still holds.
- **View state.** Stage and question are per-tab, namespaced by chapter
  (`sessionStorage["frm-stage:<key>"]`), so navigation in one tab no longer moves an open exam in another,
  and two chapters in one tab keep their own pointers.
- **Failure.** A merge or write that throws leaves the last good record untouched, keeps the learner's input
  in the tab, sets `ui.save_error` and shows it on the result and Mastery screens; the next save retries. A
  corrupted stored object is refused rather than overwritten. `save_error` and `save_error_at` are transient:
  they are stripped from the profile before serialisation but kept in memory if the retry fails again, so a
  successful save never writes a failure notice into storage.
- **Pruning.** Drafts are capped at 24, oldest terminal drafts first. A draft with an active run is never
  dropped — the previous build deleted the earliest keys regardless of state.
- **Reset.** `Store.resetProgress()` stamps `reset_at`, and the merge picks the newest stamp from either side
  *before* merging, then applies it to attempts **and drafts** before the single write — so the stored profile
  is empty the moment the reset resolves, not merely empty in the tab that ran it. Drafts are judged by
  `startedAt`, not `updated_at`: a stale tab editing a pre-reset exam gives it a fresh update time but cannot
  make it look like a new run. `commit()` adopts exactly what it wrote, so the tab cannot keep showing a
  draft the profile no longer has.
- **No Web Locks.** The merge still runs but the screen warns that cross-tab safety is unavailable, and
  export preserves the work.

Covered by `lesson/tests/two_tab_check.py` (eight cases), `lesson/tests/contention_check.py` (six cases,
including a lock held in one page, an injected write failure and 30 seeded drafts) and
`lesson/tests/persistence_check.py` — four pack-agnostic cases (reset leaves zero attempts and zero drafts in
storage; a stale tab cannot restore them; a pre-reset exam survives no edit; a successful retry stores the
answer once and no error). It derives its answer and its exam from `LESSON.pack.items`, so the release gate
runs it on every built artifact, Reading 35 and the fixture alike.

### 5.2 Backup, restore, move to another browser

1. Mastery → **Export progress** writes `<reading.key>-progress-<YYYY-MM-DD>.json`.
2. On the other browser/origin, open the same chapter, Mastery → **Import progress**.
3. Import validates the schema, refuses a mismatched reading key (`progress belongs to X, not Y`) and merges
   by `attempt_id`. Importing the same file twice reports `0 new, N already present` and changes nothing.
4. Verified: 13 attempts → import twice → 13 attempts, identical after reload.

### 5.3 Resume

The stage and the current drill question are written on every render and every answer. Reloading resumes
the stage and question, including a retry queue; answers already recorded stay recorded. An answer typed
but not submitted is lost — that is the one thing a reload cannot recover.

### 5.4 Bad item or missed answer?

- **Missed answer:** the attempt is wrong, the objective drops to *Practiced* with reason
  *"no unaided correct answer yet"*, and the review ladder schedules a fresh attempt for tomorrow.
- **Bad item:** the answer key disagrees with the source, or no defensible reading yields the key. Tell:
  the same "miss" recurs across learners and the explanation cannot name the mistake the key assumes.
  Fix per §4.5 — new ID, correct the key, keep the history.
- **Not evidence at all:** a hint, a reveal, a guided-lab prediction, a recall check, a legacy row. These
  show as *Practiced* by design and can never promote an objective.

### 5.5 Failed build

`build_one()` validates before writing, so a failed build leaves the previous HTML in place. Read the
`ERRORS` block, fix the pack, re-run. If the template looks broken, `python lesson/build.py --all` rebuilds
every chapter from the same runtime — if only one chapter breaks, the fault is in its pack, not the engine.

Check `python lesson/tests/run_tests.py` first; it catches schema, coverage, determinism and output-shape
problems in one pass.

### 5.6 Steps that are manual

- Starting the static server (§3.4). Nothing auto-starts it.
- The browser smoke test. Two scripts exist and are run by hand, because both need Chrome and the local
  server: `python lesson/tests/two_tab_check.py` (eight two-tab/date/version cases in its own headless
  Chromium profile) and `python lesson/tests/browser_regression.py` (perfect Drill, 35.f dispute, Q20's two
  answers, an exam with blanks).
- Reading the `FACTUAL` block and deciding whether an unverified claim is acceptable for scoring.
- Deciding that a source is missing and labelling the objective map provisional.

---

## 6. Reusable request for Hermes

> Read `FRM-CHAPTER-RUNBOOK.md` in `H:\Projects\FRM`. Build FRM Part II for exam year **[YEAR]**, topic
> **[TOPIC]**, reading **[TITLE OR OFFICIAL ID]**, from **[OPENVIKING COLLECTION OR PATH]**. Use the
> existing shared template at `lesson/template/index.template.html` and write a new chapter data pack at
> `chapters/<slug>/pack.json` modelled on `chapters/r35-collateral/pack.json`. Verify the official
> objectives against the source, map each objective's verb to subskills, choose interactions suited to the
> reading (Lab only if a calculation has movable parameters), then run
> `python lesson/validate.py`, `python lesson/build.py --pack …` and `python lesson/tests/run_tests.py`.
> Report the output path, objective coverage, source gaps and test results. Preserve my saved attempts:
> never change existing question IDs, and never touch `frm-lesson:v3:*` keys.

---

## 7. Verification record

### Standard adoption (2026-12-02) — transaction, observability, release command

| Gate | Result | Observed |
|---|---|---|
| Structure and coverage | PASS | `valid`, 11 objectives / 37 items / 19 chunks; fixture 3 / 8 |
| Reproducibility | PASS | two builds byte-identical; 235,172 B, `d28522d6…` |
| Shared tests and recovery | PASS | 71 runtime units, 10+10 recovery, 4/4 validator self-test, 12/12 harness checks |
| Persistence | PASS | 8/8 two-tab cases |
| Persistence contention | PASS | 6/6; bytes unchanged while another page holds the lock, one row after release |
| Learner path | PASS | perfect drill 10 → dispute 11, Q20 980,000 accepted / 680,000 rejected, exam 1/23 with one row |
| Source fidelity | NOT VERIFIED | 8 ledger rows are `pdf-extraction-marker`; printed pagination and the Figure 35.2 equation were not inspected on paper |

Reset and retry, reproduced on the previous build (`13995a6`) and passing on this one:

| Case | Previous build | This build |
|---|---|---|
| Reset with one answer and one exam draft | stored 1 attempt + 1 draft while the tab showed 0; the draft came back after reload | 0/0 in storage before any other save, 0/0 after reload, 0/0 after a stale tab saves |
| Stale tab edits a pre-reset exam | draft resurrected (fresh `updated_at`) | judged by `startedAt`, stays deleted |
| Retry after an injected quota failure | `save_error` and `save_error_at` written into the stored profile | one attempt, no error fields, in memory and on disk |

Baseline for the transaction fix: with the previous build (`4b7d52b`) and the lock held in one page, an
answer written in the other landed anyway — one row present while the lock was held. On this build the same
probe finds zero rows until release, then exactly one.


### Fourth pass (2026-12-02) — persistence, review evidence, study date, item versions

Baseline `87beb31` / `0f4a1bc`, artifact `f56272de…` (222,150 bytes). Final artifact `60a2cfa2…`
(230,817 bytes). Commands from the repo root: `python lesson/validate.py chapters/*/pack.json`,
`python lesson/tests/run_tests.py`, `python lesson/build.py --all`, plus the two Chromium scripts above.

| Gate | Result | Evidence |
|---|---|---|
| Two-tab progress and stale exam submission | PASS | Baseline build at `87beb31`: A answered Q01, stale B opened Mastery, reload lost the row. Fixed build: same flow keeps `R35-Q01` in storage and both tabs after reload; simultaneous Q02/Q03 each stored once; a shuffled exam resumed with identical queue, `orders`, answers and index after B's Practice write, then finished with one row per answered question; a stale copy of a finished exam added nothing and kept a later `R35-Q05`; an import racing an answer kept both and a repeat import changed nothing; an existing profile upgraded with attempt ids and its single legacy draft intact |
| Superseded evidence and review reset | PASS | A retired attempt is filtered before the latest-result and ladder walk: a retired miss cannot reset the ladder, a newer retired correct cannot clear a current miss, and only-retired evidence reports `not started` with no last clean date. Version resolution also runs at exam submit |
| Athens midnight without reload | PASS | Same tab, no reload: correct answer at `2026-12-01T21:59:00Z` → review not due, no button; clock to `2026-12-01T22:01:00Z` → due, button present; attempt rows and their dates unchanged |
| Four item retirements and compatible history | PASS | Imported v2 attempts for Q04, Q20, Q22, Q23 → exactly those four superseded; a v2 attempt on unchanged Q05 stayed live; a v3 Q04 attempt counted. Pack versions read back as Q04/Q20/Q22/Q23 = v3, Q10 = v2 |
| Existing lesson regressions and both packs | PASS | 71 runtime tests, 10+10 recovery, 4/4 validator self-test, 12/12 harness checks, build byte-identical on rebuild. Learner path: perfect Drill → 10 Demonstrated with 35.f Practiced, dispute exercise → 11, Q20 rejects 680,000 with the trap and accepts 980,000, exam with one answer and 22 blanks scores 1/23 and writes exactly one row |
| Schweser source and pagination | NOT VERIFIED | The Schweser notes are no longer on this machine (`H:/Archive/.../Schweser Notes 2026` holds only a README), so the printed pages and the Figure 35.2 equation were not re-read. Arithmetic is verified against the engine and an independent replica, not against the book |

Engines exercised: Chrome (headless, two pages, own profile). Firefox and WebKit: NOT VERIFIED, neither is
installed here.

**Item versions in this build.** All four revised items carry `version: 3`, each for its own reason:
`R35-Q04` required-balance wording and check inputs (key $860,000); `R35-Q20` corrected key, with $680,000
documented as additional collateral under the stated assumptions (key $980,000); `R35-Q22` exposure now
stated as $100m → $107m (key $2m uncovered after $5m IM); `R35-Q23` rounding explanation and tolerance
(key $260,417). Only these four retire v2 evidence; the rest of the pack keeps its versions and its credit.

### Third pass (2026-12-02) — execution plan audit

Baseline `3088239`, artifact `ceea567e…`. Every acceptance check below was run on the final build
(`2369e0ee…`, 222,150 bytes), not on an earlier candidate.

| Check | Result |
|---|---|
| Q20 asks for the balance | Key 980,000 = 900,000 − 0 + 80,000; 680,000 is wrong in the Drill and the trap explains the difference |
| Q04 agrees with Q20's quantity | Stem and worked solution both use the balance; 660,000 named as today's movement |
| Every numeric key reproduces from its check | 10/10 R35, 3/3 fixture; validator self-test fails a missing check, a wrong key and wrong inputs (4/4) |
| Figure 35.2 assesses only its own skill | Guided answer 250,000 records `35.g.s1` alone; the $40,000 IA appears in the explanation with the 290,000 total |
| Exam study date = answer time | Seeded answers at 21:59Z and 22:01Z recorded as 2026-12-01 and 2026-12-02 |
| Same-day replay earns nothing | Practice then exam on one day: `fresh` true then false; objective stays Demonstrated from the first row |
| Blanks: scored, not logged | 3-question run with 1 answer wrote 1 attempt; results denominator stayed 3 |
| Resubmission adds nothing | Stale-tab resubmit left 2 rows, IDs `att-run-mid-…` unchanged |
| Shuffled grading is consistent | Pack key A displayed at label B: recorded correct, score 1, no mistake tag |
| Item versions retire only their own evidence | Q20 v2 attempts superseded, Q10 v2 untouched |
| Malformed import | `subskills` object, `help_used` string, non-boolean `applied`, invalid date: all rejected with the stored bytes unchanged |
| Old export imported | Q20 v2 attempt arrives superseded, message says "1 superseded by a newer question version", nothing over-credited |
| 35.f second case is discoverable | Mastery row reads "second case needed" with **Complete dispute exercise**; after the exercise the chapter is 11/11 |
| First sitting | 10/11 Demonstrated after a perfect Drill, 11/11 after the dispute exercise |
| Recovery | 10/10 per pack, miss → demonstrate → retain |
| Deterministic build | Both packs rebuild to identical bytes; 25/25 harness checks |
| Narrow viewport | 520px: no horizontal overflow, table and pills legible |
| WebKit / Firefox | NOT VERIFIED — no engine available in this environment |
| Original Schweser pages and Figure 35.2 image | NOT VERIFIED — the source corpus is no longer on disk; arithmetic checked against the engine and its independent replica only |

### Second review (2026-12-02, second pass)

Manos re-ran the built file in Node with simulated UI events and found five defects that the first round of
checks could not see. All are fixed and re-verified in Chromium.

| Reported | Result after the fix |
|---|---|
| A first miss permanently blocks mastery; 35.c stuck at Practiced | Every subskill has ≥2 items; the queue serves missing subskills and unseen items first; `recovery.test.cjs` takes a learner who misses every subskill to **11/11 Demonstrated, then 11/11 Retained** |
| Perfect sitting + next-day review reached only 8/11 Retained | Retention now reachable: the queue keeps serving subskills that lack a later-day answer |
| All 24 answers display in positions 1–2 | Pack positions are A=7, B=10, C=7, D=3, and each run shuffles its own display order; identical across reload, different across runs |
| Dispute steps displayed in the correct order | Display order is a stored permutation (1,0,2); the answer stays the reading's sequence |
| Import with `subskills` as an object passes, then crashes | Whole-payload type checks: subskills, help list, mode, flags, case id, evidence version; rejected before writing |
| Upgrade restored old credit for Q10 on 35.i | Attempts carry an item version; seeding a v1 attempt leaves it kept as history, flagged `superseded`, 35.i **Practiced**, and the Mastery screen says so |
| Ladder jumped back to 14 after a reset | Rebuilt from the most recent reset: one correct answer after the miss is one rung (3 days), not 14 |
| Apply retry opened a locked screen | Retry reopens the specific exercise: 3/3 steps enabled, Reset live, new attempt written alongside the old |
| Guided Lab awarded credit after a free-mode reveal | Reveal is tracked per scenario across modes; the guided answer records `fresh:false` and the screen says it counts as practice |
| VM-only preset awarded the gap-risk skill | Presets declare their subskills; a zero-IM scenario awards `35.g.s1` only |
| Q03/R03 stems omit the equality convention | Both stems now state it |

Also still green: 62/62 runtime tests, 12/12 harness checks, recovery 10/10 on both packs, both packs validate
clean, the rebuild is byte-identical, and a perfect first sitting still reaches 11/11 Demonstrated.

### First review (2026-12-02, first pass)

Automated:

```
node lesson/tests/runtime.test.cjs     59 passed, 0 failed
python lesson/tests/run_tests.py       12/12 checks passed
python lesson/validate.py              both packs valid; no coverage, key-spread or skill errors
```

The unit tests now pin the rules that the review broke: evidence freshness by exposure, per-subskill
retention, the review ladder (same-day repeats included), the return cap and floor rounding, strict numeric
parsing, own-run scoring, latest-result retry, and full-payload import validation.

Browser (Chromium, `http://127.0.0.1:8765`), re-running the reviewer's own reproductions:

| Reproduction | Result after the fix |
|---|---|
| Perfect initial answers only → 8 of 11 objectives | **11 of 11 Demonstrated**, no review bank touched |
| Four correct submissions of one item on one day → day-14 review | Only the first attempt is fresh; stage stays 0, due tomorrow |
| Q03 Monday + Q04 Tuesday → Retained on 35.c | **Demonstrated**, waiting on later-day evidence per subskill |
| Review hidden on its due date | Due today is offered; queue falls back rather than emptying |
| Q10 awarded substitution + rehypothecation for a double-loss question | Q10 tags `35.i.s2` only |
| Exam answered, reload → question 1, Practice mode | Resumes **Exam · 2 of 19 with 1 response** |
| Unanswered exam question scored from history | Scored wrong; own responses only |
| Apply miss opens "No questions in this bank" | Routes to **Apply**; mode controls live |
| Learn Commit button does nothing (text and numeric) | Both commit through the form's submit handler |
| `50,000xyz`, `0abc`, `+50,000`, `50.000` | rejected / rejected / 50000 / 50000 |
| Malformed import → "rejected" but saved, then `RangeError` | Rejected before any write; state unchanged; reload clean |
| Guided Lab grades $0 as correct while the model says $150,000 | "Not quite — Call $150,000"; the reveal agrees |
| Margin preset removes the haircut tool | Both models keep their own container |
| $0 exposure, $75,000 held, $0 MTA, $100,000 rounding → −$25,000 | **No transfer**, balance stays $75,000 |
| Every MCQ keyed to A or B | A=7, B=6, C=6, D=6 |
| 7 Learn cards with no recall check | 19 cards, 19 checks |

Also re-verified: six stages render and switch; Learn feedback stays hidden until commitment; Lab arrow keys do
not change stage; free mode updates live; export/import round-trips; fixture builds with four stages and no Lab
panel; 430 px viewport has no horizontal overflow.

Not verified, and therefore not asserted anywhere in the lesson:

- printed page numbers against the PDF's own pagination (the extraction markers were used);
- the equations inside Figures 35.1/35.2, which are images (values cross-checked from prose);
- the real-world shape of the legacy key beyond the pilot's write path;
- any browser other than Chromium.

Source note on the margin figures: the Schweser text does state **$650,000** (verified in the corpus). The
BCBS-IOSCO framework caps the MTA at **EUR 500,000**; the US prudential rule uses **$500,000** across IM and VM
combined, with a **EUR 50 million** group-level IM threshold. The lesson now teaches the provider's figure for
the exam and names the framework figures beside it, instead of presenting $650,000 as a universal cap.
