"""Build the versioned, app-facing corpus from crawled raw documents."""

from __future__ import annotations

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "documents.jsonl"
OUT = ROOT / "data" / "corpus.jsonl"


def main() -> None:
    rows: list[dict] = []
    for line in RAW.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    by_url: dict[str, dict] = {}
    by_title: dict[str, dict] = {}
    dropped: list[str] = []
    for rec in rows:
        url = str(rec.get("url", ""))
        title = str(rec.get("title", "")).strip()
        text = str(rec.get("text", "")).strip()
        if not url or not title or len(text) < 120:
            continue
        if title == "西北农林科技大学":
            dropped.append(title)
            continue
        if title in {"中心简介"} and len(text) < 250:
            dropped.append(title)
            continue
        # Do not index student-level lists, result pages or documents that
        # explicitly prohibit reproduction.
        if re.search(r"名单|结果|公示|拟推荐|候选|获奖|录取", title):
            dropped.append(title)
            continue
        if re.search(r"仅供校内|未经允许不得转载|不得转载", text):
            dropped.append(title)
            continue
        if len(text) > 60000 or ("LaTeX" in title and text):
            dropped.append(title)
            continue
        # Drop explicitly superseded admission brochures kept from older years.
        if re.search(r"20(1\d|2[0-2])年.*招生章程", title):
            dropped.append(title)
            continue
        rec = dict(rec)
        rec["title"] = title
        rec["text"] = text
        if url in by_url:
            continue
        # If the same document was found via two official mirrors, keep the longer copy.
        if title in by_title and len(text) <= len(by_title[title].get("text", "")):
            continue
        by_url[url] = rec
        if title not in by_title or len(text) > len(by_title[title].get("text", "")):
            by_title[title] = rec

    final = list(by_title.values())
    final.sort(key=lambda r: (r.get("source", ""), r.get("section", ""), r.get("title", "")))
    OUT.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in final) + "\n",
        encoding="utf-8",
    )
    print(f"raw rows: {len(rows)}; corpus docs: {len(final)}; dropped: {len(dropped)}")
    for name in dropped:
        print("  dropped:", name[:80])
    by_source: dict[str, int] = {}
    for r in final:
        by_source[r.get("source", "")] = by_source.get(r.get("source", ""), 0) + 1
    print("by source:", by_source)


if __name__ == "__main__":
    main()
