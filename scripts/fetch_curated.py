"""Fetch a small, high-value set of official policy documents.

This is a faster complement to crawl.py for the first MVP: it uses the
candidate list produced by ``crawl.py --list-only`` and selects the core
policies/procedures that students ask about most often.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import crawl  # noqa: E402


CANDIDATES = json.loads((ROOT / "data" / "raw" / "candidates.json").read_text(encoding="utf-8"))

JWC_RULE_KEYWORDS = [
    "本科生学籍管理办法", "学士学位授予实施细则", "辅修学士学位授予实施细则",
    "辅修专业管理办法", "本科生学分认定管理办法", "MOOC学分认定办法",
    "推荐优秀应届本科毕业生免试", "学术特长生免试", "学生违纪处分规定",
    "学生申诉处理工作办法", "大类招生、培养专业分流", "本科考试工作条例",
    "学业预警工作实施办法", "创新创业与素质教育学分管理办法",
    "大学生创新创业训练计划项目管理办法", "本科毕业论文（设计）管理办法",
    "本科生学业导师制暂行办法", "延长学习年限本科生管理", "学位证书制发和管理办法",
    "学科竞赛管理办法", "第二课堂成绩单", "创新实验学院学生学业分流",
]

JWC_EXTRA_URLS = [
    (
        "教务处",
        "规章制度",
        "西北农林科技大学本科生转专业实施办法（2025版）",
        "https://jiaowu.nwsuaf.edu.cn/gzzdB/xxB/xjglB/de347dfd42b94a7b9a81070540060dac.htm",
    ),
]

YJS_NOTICE_PATTERN = re.compile(r"学籍|选课|注册|毕业|预毕业|图像|人像|学信网")
YJS_NOTICE_EXCLUDE = re.compile(r"采购|公示|大赛|竞赛|项目|培训|论坛|讲座|招聘|交流|案例|教学任务|课表|导师")


def _by_source(source: str, section: str) -> list[dict]:
    return [x for x in CANDIDATES if x.get("source") == source and x.get("section") == section]


def _job_service_items(fetcher: crawl.PoliteFetcher) -> list[tuple[str, str, str, str]]:
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin

    out: list[tuple[str, str, str, str]] = []
    for page, base in [
        (
            "https://job.nwsuaf.edu.cn/xsfw/qyfw/index.htm",
            "签约服务",
        ),
    ]:
        r = fetcher.get(page)
        if r is None:
            continue
        soup = BeautifulSoup(crawl.decode_response(r), "html.parser")
        for a in soup.find_all("a", href=True):
            title = crawl.clean_inline(a.get_text(" ", strip=True))
            if not title or not any(k in title for k in ("三方协议", "网络签约")):
                continue
            href = urljoin(page, a["href"].strip())
            if not href.endswith(".htm"):
                continue
            out.append(("就业指导中心", base, title, href))
    # Deduplicate by URL.
    uniq: dict[str, tuple[str, str, str, str]] = {}
    for item in out:
        uniq[item[3]] = item
    return list(uniq.values())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", default="jwc,yjs,job,aid")
    parser.add_argument("--delay", type=float, default=0.8)
    args = parser.parse_args()

    groups = {g.strip() for g in args.groups.split(",") if g.strip()}
    fetcher = crawl.PoliteFetcher(delay=args.delay)
    seen = crawl.load_seen()
    crawl.RAW_DIR.mkdir(parents=True, exist_ok=True)
    selected: list[tuple[str, str, str, str]] = []

    if "jwc" in groups:
        rules = _by_source("教务处", "规章制度")
        matched = [
            x for x in rules
            if any(k in x["title"] for k in JWC_RULE_KEYWORDS)
        ]
        for x in matched[:40]:
            selected.append((x["source"], x["section"], x["title"], x["url"]))
        selected.extend(JWC_EXTRA_URLS)

    if "yjs" in groups:
        for x in _by_source("研究生院", "制度与流程")[:60]:
            selected.append((x["source"], x["section"], x["title"], x["url"]))
        notices = [
            x for x in _by_source("研究生院", "通知公告")
            if YJS_NOTICE_PATTERN.search(x["title"]) and not YJS_NOTICE_EXCLUDE.search(x["title"])
        ]
        for x in notices[:30]:
            selected.append((x["source"], x["section"], x["title"], x["url"]))

    if "job" in groups:
        for x in _by_source("就业指导中心", "就业政策"):
            selected.append((x["source"], x["section"], x["title"], x["url"]))
        for x in _by_source("就业指导中心", "通知公告"):
            if "高校毕业生等青年就业创业政策汇编" in x["title"]:
                selected.append((x["source"], x["section"], x["title"], x["url"]))
        selected.extend(_job_service_items(fetcher))

    if "aid" in groups:
        selected.extend(crawl.EXTRA_PAGES)

    uniq: dict[str, tuple[str, str, str, str]] = {}
    for item in selected:
        uniq[item[3]] = item

    print(f"selected {len(uniq)} documents; already seen {sum(1 for u in uniq if u in seen)}")
    saved = 0
    for i, (source, section, title, url) in enumerate(uniq.values(), start=1):
        if url in seen:
            continue
        doc = crawl.build_document(fetcher, title, url, source, section)
        if doc:
            crawl.append_jsonl(crawl.OUT_FILE, doc)
            seen.add(url)
            saved += 1
            print(f"[{i}/{len(uniq)}] SAVED {doc['chars']:>5} {doc['title'][:60]}")
        else:
            print(f"[{i}/{len(uniq)}] SKIP  {url}")
    print(f"DONE saved {saved}")


if __name__ == "__main__":
    main()
