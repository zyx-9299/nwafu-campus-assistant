"""Add undergraduate cultivation/training-plan documents to the official corpus.

Sources (all public official pages):
- 2025 undergraduate training-plan guidance (PDF)
- 2025 undergraduate training plans for every major (large PDF, split by major)
- course-selection FAQ (DOCX)
- notice about revising training objectives and graduation requirements (HTML)
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import crawl  # noqa: E402


PLAN_URL = "https://zhxy.nwsuaf.edu.cn/docs/2026-03/5286dd74f5834698b534865e4a68e9b1.pdf"
GUIDANCE_URL = "https://zhxy.nwsuaf.edu.cn/docs/2025-04/376a0ff2131347cba8a48ca05402a5d3.pdf"
FAQ_URL = "https://jiaowu.nwsuaf.edu.cn/docs//2025-09/900962487ab74adcb636295caa111ab4.docx"
NOTICE_URL = "https://jiaowu.nwsuaf.edu.cn/tzggB/30fcae65ea374e59bec6776fcfde3d25.htm"

TODAY = date.today().isoformat()


def text_key(url: str, title: str) -> str:
    return hashlib.sha1((url + title).encode("utf-8")).hexdigest()[:16]


def clean_page_text(text: str) -> str:
    text = re.sub(r"(?m)^\s*·\s*\d+\s*·\s*$", "", text or "")
    text = re.sub(r"(?m)^\s*第\s*\d+\s*页\s*$", "", text)
    return crawl.clean_multiline(text)


def extract_pages(data: bytes) -> list[str]:
    pages: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for i, page in enumerate(pdf.pages):
            pages.append(page.extract_text() or "")
            if (i + 1) % 100 == 0:
                print(f"  extracted {i+1} pages")
    return pages


def main() -> None:
    fetcher = crawl.PoliteFetcher(delay=0.5)
    seen = crawl.load_seen()
    saved = 0

    def save(doc: dict) -> None:
        nonlocal saved
        if doc["url"] in seen:
            return
        crawl.append_jsonl(crawl.OUT_FILE, doc)
        seen.add(doc["url"])
        saved += 1
        print("SAVED", doc["chars"], doc["title"][:80])

    # 1) Official 2025 training-plan guidance.
    if GUIDANCE_URL not in seen:
        r = fetcher.get(GUIDANCE_URL)
        if r is not None:
            text = crawl.pdf_text(r.content)
            save(
                {
                    "id": text_key(GUIDANCE_URL, "指导意见"),
                    "title": "西北农林科技大学关于修订本科人才培养方案的指导意见（2025）",
                    "url": GUIDANCE_URL,
                    "source": "教务处",
                    "section": "培养方案",
                    "published_at": "2025-04-01",
                    "fetched_at": TODAY,
                    "text": text,
                    "chars": len(text),
                    "attachments": [],
                }
            )

    # 2) Course-selection FAQ (DOCX).
    if FAQ_URL not in seen:
        r = fetcher.get(FAQ_URL)
        if r is not None:
            text = crawl.docx_text(r.content)
            save(
                {
                    "id": text_key(FAQ_URL, "选课FAQ"),
                    "title": "选课系统常见问题解答",
                    "url": FAQ_URL,
                    "source": "教务处",
                    "section": "选课与培养",
                    "published_at": None,
                    "fetched_at": TODAY,
                    "text": text,
                    "chars": len(text),
                    "attachments": [],
                }
            )

    # 3) Notice on revising training objectives and graduation requirements.
    if NOTICE_URL not in seen:
        doc = crawl.build_document(
            fetcher,
            "关于做好本科人才培养目标与毕业要求修订工作的通知",
            NOTICE_URL,
            "教务处",
            "培养方案",
        )
        if doc:
            save(doc)

    # 4) 2025 undergraduate training plans, split by major from the TOC.
    if PLAN_URL not in seen:
        r = fetcher.get(PLAN_URL)
        if r is None:
            raise SystemExit("could not download the 2025 training plan PDF")
        print("extracting 2025 plan PDF…")
        pages = extract_pages(r.content)
        print("pages:", len(pages))
        toc = "\n".join(pages[2:5])
        pattern = re.compile(r"^(.*?培养方案)\s*\.{2,}\s*(\d+)\s*$")
        entries: list[tuple[str, int]] = []
        for line in toc.splitlines():
            m = pattern.match(line.strip())
            if not m:
                continue
            name, printed_page = m.group(1).strip(), int(m.group(2))
            if "指导意见" in name or "通知" in name:
                continue
            entries.append((name, printed_page))
        print("plan entries:", len(entries))
        if not entries:
            raise SystemExit("could not parse plan TOC")

        # Printed page 23 (农学) is PDF page 29; derive the offset from the
        # first TOC entry instead of hard-coding it.
        first_name, first_printed = entries[0]
        offset = 6
        for idx in range(5, min(len(pages), 100)):
            if pages[idx].strip().startswith(first_name):
                offset = (idx + 1) - first_printed
                break
        print("page offset:", offset)

        # General introduction pages (printed pages 1-22).
        first_start = entries[0][1] + offset
        general_start = 7  # printed page 1
        general_text = clean_page_text("\n".join(pages[general_start - 1 : first_start - 1]))
        if general_text:
            general_url = f"{PLAN_URL}#page={general_start}"
            save(
                {
                    "id": text_key(general_url, "培养方案总则"),
                    "title": "2025级本科培养方案（总则、专业设置与课程要求）",
                    "url": general_url,
                    "source": "教务处（2025级本科培养方案）",
                    "section": "培养方案",
                    "published_at": None,
                    "fetched_at": TODAY,
                    "text": general_text,
                    "chars": len(general_text),
                    "attachments": [],
                }
            )

        for i, (name, printed_page) in enumerate(entries):
            start = printed_page + offset
            if i + 1 < len(entries):
                end = entries[i + 1][1] + offset - 1
            else:
                end = len(pages)
            start = max(1, start)
            end = min(len(pages), end)
            if end < start:
                print("BAD RANGE", name, start, end)
                continue
            text = clean_page_text("\n".join(pages[start - 1 : end]))
            title = f"{name}（2025级）"
            url = f"{PLAN_URL}#page={start}"
            if len(text) < 150:
                print("SHORT-SKIP", title, len(text))
                continue
            save(
                {
                    "id": text_key(url, title),
                    "title": title,
                    "url": url,
                    "source": "教务处（2025级本科培养方案）",
                    "section": "培养方案",
                    "published_at": None,
                    "fetched_at": TODAY,
                    "text": text,
                    "chars": len(text),
                    "attachments": [],
                }
            )

    print("DONE saved", saved)


if __name__ == "__main__":
    main()
