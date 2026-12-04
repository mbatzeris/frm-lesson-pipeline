#!/usr/bin/env python3
"""Build one self-contained chapter page from the shared template.

    python lesson/build.py --pack chapters/r35-collateral/pack.json
    python lesson/build.py --all
    python lesson/build.py --all --check          # validate only

The output is outputs/<reading.output>/<Reading-<number>-<Title>>.html — the file is named
for its reading (number and title), never index.html, so a downloaded chapter is
identifiable on its own. A pack may pin `reading.output_file`. Identical pack +
template + runtime produce byte-identical HTML: no timestamps are injected.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "lesson" / "template" / "index.template.html"
CSS = [ROOT / "lesson" / "runtime" / "lesson.css", ROOT / "lesson" / "runtime" / "extra.css"]
SCRIPTS = [
    ROOT / "lesson" / "runtime" / "core.js",
    ROOT / "lesson" / "runtime" / "ui-core.js",
    ROOT / "lesson" / "runtime" / "ui-stages.js",
]

sys.path.insert(0, str(ROOT / "lesson"))
from validate import validate  # noqa: E402


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def render(pack: dict, pack_path: pathlib.Path) -> str:
    template = read(TEMPLATE)
    css = "\n".join(read(p) for p in CSS)
    core = read(SCRIPTS[0])
    ui_core = read(SCRIPTS[1])
    ui_stages = read(SCRIPTS[2])

    data = json.dumps(pack, ensure_ascii=False, separators=(",", ":"), sort_keys=False)
    # a literal </script> inside prose would end the block early
    data = data.replace("</", "<\\/")

    reading = pack["reading"]
    mark = "R" + str(reading["provider_reading"])
    sub = " · ".join(
        x for x in [
            pack["curriculum"]["level"].upper(),
            "BOOK " + str(reading.get("book", {}).get("number", "")) if reading.get("book") else "",
            str(reading.get("book", {}).get("title", "")).upper() if reading.get("book") else "",
            "SS" + str(reading["study_session"]) if reading.get("study_session") else "",
        ] if x
    )

    out = template
    out = out.replace("__TITLE__", f"{reading['title']} · {pack['curriculum']['level']} Book {reading.get('book', {}).get('number', '')}")
    out = out.replace("__MARK__", mark)
    out = out.replace("__BRAND_TITLE__", reading["title"])
    out = out.replace("__BRAND_SUB__", sub)
    out = out.replace("__CSS__", css)
    out = out.replace("__DATA__", data)
    out = out.replace("__CORE__", core)
    out = out.replace("__UICORE__", ui_core)
    out = out.replace("__UISTAGES__", ui_stages)

    leftovers = [t for t in ("__TITLE__", "__CSS__", "__DATA__", "__CORE__", "__UICORE__", "__UISTAGES__", "__MARK__", "__BRAND_TITLE__", "__BRAND_SUB__") if t in out]
    if leftovers:
        raise SystemExit(f"template placeholders not substituted: {leftovers}")

    # a chapter that declares no Lab should not ship an empty Lab panel
    declared = {s["id"] for s in pack["stages"]}
    for stage in ("diagnose", "learn", "lab", "apply", "drill", "mastery"):
        if stage not in declared:
            out = re.sub(
                r'\n?<section class="stage" data-stage="%s" id="s-%s"></section>' % (stage, stage),
                "", out,
            )
    return out


def slug_title(title: str) -> str:
    """Reading titles become file names: 'Margin (Collateral) and Settlement' ->
    'Margin-Collateral-and-Settlement'."""
    t = re.sub(r"[()\[\]]", " ", title)
    t = re.sub(r"[^\w\s-]", "", t)
    return "-".join(w for w in re.split(r"[\s_]+", t) if w)


def output_name(pack: dict) -> str:
    """The deliverable is named the way the book is navigated, in short form.

    'B2-C17-Margin-Collateral-and-Settlement.html' = Book 2, Chapter 17. A pack may pin
    `reading.output_file`; otherwise the name is derived from the book number, the chapter
    number (zero-padded so a folder sorts in reading order) and the title. Chapters with
    no chapter number fall back to their reading number, 'R<n>-<Title>.html'.
    """
    reading = pack["reading"]
    pinned = reading.get("output_file")
    if pinned:
        return pinned if pinned.endswith(".html") else pinned + ".html"
    title = slug_title(reading["title"])
    book = reading.get("book") or {}
    chapter = reading.get("provider_chapter")
    if chapter is not None and book.get("number") is not None:
        stem = f"B{book['number']}-C{int(chapter):02d}-{title}"
    elif reading.get("provider_reading"):
        stem = f"R{reading['provider_reading']}-{title}"
    else:
        stem = title
    return stem + ".html"


def output_path(pack: dict, root: pathlib.Path = ROOT) -> pathlib.Path:
    folder = pack["reading"].get("output") or pack["reading"]["key"]
    return root / "outputs" / folder / output_name(pack)


def build_one(pack_path: pathlib.Path, out_dir: pathlib.Path | None) -> tuple[pathlib.Path, str, dict]:
    rep = validate(pack_path)
    if rep.errors:
        print(f"  build refused — {len(rep.errors)} validation error(s)")
        return (pack_path, "", {"errors": rep.errors})
    pack = json.loads(read(pack_path))
    html = render(pack, pack_path)
    folder = pack["reading"].get("output") or pack["reading"]["key"]
    target_dir = out_dir or (ROOT / "outputs" / folder)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / output_name(pack)
    target.write_text(html, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
    return (target, digest, {"pack": pack})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack")
    ap.add_argument("--out")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    packs = []
    if args.all:
        packs = sorted((ROOT / "chapters").glob("*/pack.json"))
    elif args.pack:
        packs = [pathlib.Path(args.pack)]
    else:
        ap.print_help()
        return 2

    if args.check:
        bad = 0
        for p in packs:
            rep = validate(p)
            print(f"\nPACK  {p}")
            for line in rep.info:
                print(f"  · {line}")
            for line in rep.factual:
                print(f"  ! {line}")
            for line in rep.warnings:
                print(f"  ~ {line}")
            for line in rep.errors:
                print(f"  x {line}")
            if rep.errors:
                bad += 1
        print(f"\n{len(packs) - bad}/{len(packs)} packs valid")
        return 1 if bad else 0

    rc = 0
    for p in packs:
        target, digest, meta = build_one(p, pathlib.Path(args.out) if args.out else None)
        if meta.get("errors"):
            rc = 1
            print(f"\nFAILED {p}")
            for e in meta["errors"][:8]:
                print(f"  x {e}")
            continue
        pack = meta["pack"]
        rel = target.relative_to(ROOT) if str(target).startswith(str(ROOT)) else target
        print(f"\nbuilt {rel}")
        print(f"  {pack['reading']['title']} · {pack['curriculum']['exam_year']}")
        print(f"  objectives {len(pack['objectives'])} · items {len(pack['items'])} · "
              f"chunks {len(pack['chunks'])} · stages {','.join(s['id'] for s in pack['stages'])}")
        print(f"  sha256 {digest}")
        print(f"  {target.stat().st_size:,} bytes")
    return rc


if __name__ == "__main__":
    sys.exit(main())
