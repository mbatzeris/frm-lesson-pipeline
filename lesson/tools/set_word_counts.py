#!/usr/bin/env python3
"""Fill each chunk's declared word count from its own blocks.

    python lesson/tools/set_word_counts.py chapters/<slug>/pack.json

Run this after editing teaching copy. The validator fails a chunk whose declared
count drifts more than 20% from the text, which is what keeps the 80–150 word
target honest.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys


def words_in(blocks: list) -> int:
    parts = []
    for b in blocks:
        if isinstance(b.get("html"), str):
            parts.append(re.sub(r"<[^>]+>", " ", b["html"]))
        if isinstance(b.get("items"), list):
            parts.extend(re.sub(r"<[^>]+>", " ", str(x)) for x in b["items"])
    return len(" ".join(parts).split())


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: set_word_counts.py <pack.json> [pack.json ...]")
        return 2
    for arg in argv[1:]:
        path = pathlib.Path(arg)
        pack = json.loads(path.read_text(encoding="utf-8"))
        rows = []
        for ch in pack.get("chunks", []):
            actual = words_in(ch.get("blocks", []))
            before = ch.get("words")
            ch["words"] = actual
            rows.append((ch["id"], before, actual))
        path.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for cid, before, actual in rows:
            flag = "" if 80 <= actual <= 150 else "  <- outside 80-150"
            print(f"  {cid:<14} {str(before):>4} -> {actual:>4}{flag}")
        print(f"{path}: {len(rows)} chunk(s) updated")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
