# Contributing

## Before you start

```bash
python -m pip install jsonschema
python lesson/validate.py chapters/fixture-objectives-test/pack.json
python lesson/build.py  --pack chapters/fixture-objectives-test/pack.json
```

Both commands must pass on a clean checkout before you change anything. If they do not, say so in the
issue rather than working around it.

## What a pull request has to carry

1. **The pack you tested with.** The fixture is enough for structural work. If you built a real chapter,
   say which one and paste its `validate.py` audit block.
2. **The artifact hash.** `build.py` prints a sha256; include it. A build that is not byte-identical on a
   second run is a bug, and the gate checks exactly this.
3. **The rule you changed, and the test that proves it.** Compiler changes belong with a test in
   `lesson/tests/`. A change to a validator rule needs a pack that the old validator rejected and the new
   one accepts — or the reverse, if you are tightening it.

## Commit messages

Imperative, one change per commit, and the body says what breaks if the change is reverted. Corrections are
new commits; history is not rewritten.

## The invariants you may not break

- A pack builds byte-identically twice.
- Answers live in `correct_answer` and nowhere else; the explanations are keyed to the same letters.
- No answer letter above 40%, no displayed position above 40%.
- Every subskill keeps at least two items, and both variants stay available at objective level.
- A pack-specific assertion never enters a shared suite. Shared suites read `LESSON.pack.items`.
- Nothing in the runtime reaches the network.

## Style

Python: standard library first, `pathlib` over string paths, no silent `except`. JavaScript in `lesson/runtime`
is plain ES2020, no build step, no dependencies. Prose in packs is written to be read once, slowly; no
filler, no summary-of-a-summary.

## Proposing without writing code

Issues are welcome and useful when they contain: what you did, what happened, what you expected, and the
pack or artifact you saw it on. The four known limitations in the README are the highest-value places to
start.
