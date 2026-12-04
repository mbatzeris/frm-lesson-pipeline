# FRM lesson compiler

A deterministic compiler that turns a chapter "pack" — one JSON file — into a single self-contained
HTML study page: teaching cards with recall checks, a diagnostic, a drill with practice and exam modes,
and a mastery view whose status is derived from the attempt log rather than from cards opened.

The same pack always produces byte-identical HTML. No build server, no framework, no network at runtime.

## What is in here

```
lesson/                      compiler, validator, runtime, release gate, tests
lesson/schema/pack.schema.json   the pack contract
chapters/fixture-objectives-test/  the worked example (synthetic test data, 3 objectives)
docs/CHAPTER-RUNBOOK.md      the authoring process in full: authoring rules, gates, failure modes
```

Nothing else. The production chapter packs are not here: they carry licensed third-party study material,
so they stay private. The process is public because that is the part worth reviewing.

## Quick start

```bash
python -m pip install jsonschema          # the only third-party dependency
python lesson/validate.py chapters/fixture-objectives-test/pack.json
python lesson/build.py --pack chapters/fixture-objectives-test/pack.json
# then open outputs/fixture-objectives-test/*.html in a browser
```

`validate.py` prints an audit block: objective count, key spread, item counts by variant, source
verification status. `build.py` refuses to build a pack that does not validate.

## The pipeline in one screen

1. **Author** `pack.json` — objectives with subskills, teaching chunks (each ending in a recall check),
   and an item bank. Prose, not prompts: every claim in a chunk is traceable to a cited source.
2. **Count words** — `lesson/tools/set_word_counts.py` recomputes each chunk's word count from its own
   text, so the declared number can never drift from the prose.
3. **Validate** — schema, coverage, key spread, source verification, duplicate stems, answer/explanations
   consistency, and the "no letter holds more than 40% of the keys" rule.
4. **Build** — one HTML file per pack, runtime inlined.
5. **Release gate** — `lesson/release.py` re-runs structure, a byte-for-byte rebuild, the shared test
   suites, and per-artifact persistence and learner-mechanics checks.

The gate is the only delivery evidence. A chapter is not done because it looks right; it is done when the
gate says so and the artifact hash is recorded.

## Rules the validator enforces

- Every objective: at least one teaching chunk, at least one initial item, at least one review variant.
- Every subskill: at least two items, and at least one of each variant across the objective.
- Every chunk: exactly one recall check.
- No answer letter above 40% of the key; no displayed position above 40%.
- Items that assert numbers must either carry a machine-checkable `check` block or stay qualitative.
- Every source is either verified or its dependent items stay out of the drill.

## Known limitations — the interesting part

These are the things worth opening an issue about:

1. **Three browser suites are hard-wired to one production pack.** `lesson/tests/two_tab_check.py`,
   `contention_check.py` and `browser_regression.py` look up `R35-*` item ids by name. Against any other
   pack they fail on lookup, and `contention_check.py` hangs until the gate's 900 s limit kills it. They
   should take their ids from `LESSON.pack.items`, which is what `persistence_check.py` and
   `learner_smoke.py` already do.
2. **Numeric checking is narrow.** The `check` engines cover margin and haircut arithmetic only. A chapter
   whose maths is something else has to use multiple choice with a worked explanation, which is weaker
   evidence than a recomputed answer.
3. **No Lab or Apply stage without a simulator.** When a chapter has no interactive model, those stages are
   omitted rather than stubbed — which means the page has four stages instead of six, and the coverage rule
   then rests entirely on the item bank.
4. **Source verification is manual.** The pack records `verified: true` plus a note; nothing checks the quoted
   page against the book. It is an honesty field, not a proof.

## Proposing changes

Open an issue or a pull request. For a change to the compiler, please include:

- the pack you tested with (the fixture is fine for structural work; say so if you built another),
- the before/after of `validate.py` and the artifact sha256 from `build.py`,
- which of the four limitations above the change touches, if any.

Reviewers should be able to reproduce any claim from a clean checkout with the three commands in the
quick start.
