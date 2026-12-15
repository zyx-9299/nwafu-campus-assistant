"""Run a small reproducible evaluation of retrieval, citation and refusal behaviour."""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from campus import config  # noqa: E402
from campus.corpus import build_nodes, build_retriever, build_sources, load_documents  # noqa: E402
from campus.llm import answer_question, build_retrieval_query, get_client  # noqa: E402
from campus.telemetry import is_refusal  # noqa: E402


CASES = json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))
OUT_DIR = ROOT / "eval"
RESULTS_FILE = OUT_DIR / "results.json"
REPORT_FILE = ROOT / "docs" / "EVALUATION.md"


def citation_numbers(answer: str) -> list[int]:
    return [int(x) for x in re.findall(r"\[(\d+)\]", answer or "")]


def main() -> None:
    docs = load_documents()
    nodes = build_nodes(docs)
    retriever = build_retriever(nodes)
    client = get_client()
    results = []

    for idx, case in enumerate(CASES, 1):
        t0 = time.time()
        try:
            query = build_retrieval_query(client, case["question"], [])
        except Exception:
            query = case["question"]
        sources = build_sources(
            retriever, case["question"], query, docs, nodes, top_k=config.TOP_K
        )
        try:
            answer, usage, answer_seconds = answer_question(client, case["question"], sources)
        except Exception as exc:
            answer, usage, answer_seconds = f"ERROR: {type(exc).__name__}", {}, 0.0
        elapsed = time.time() - t0
        titles = [s["title"] for s in sources]
        expected = case.get("expected_keywords") or []
        ref = is_refusal(answer)
        citations = citation_numbers(answer)
        valid_citations = [c for c in citations if 1 <= c <= len(sources)]
        result = {
            "id": case["id"],
            "type": case["type"],
            "question": case["question"],
            "expected_keywords": expected,
            "search_query": query,
            "sources": [
                {
                    "n": s["n"],
                    "title": s["title"],
                    "url": s["url"],
                    "score": round(s["score"], 2),
                }
                for s in sources
            ],
            "answer": answer,
            "is_refusal": ref,
            "citations": citations,
            "valid_citations": valid_citations,
            "citation_valid_rate": (
                round(len(valid_citations) / len(citations), 3) if citations else None
            ),
            "sources_have_citation": bool(citations),
            "usage": usage,
            "latency_s": round(elapsed, 2),
        }
        if case["type"] == "in_scope":
            result["hit"] = any(any(k in t for k in expected) for t in titles)
            result["hit_rank"] = next(
                (
                    i + 1
                    for i, t in enumerate(titles)
                    if any(k in t for k in expected)
                ),
                None,
            )
        results.append(result)
        print(
            f"[{idx}/{len(CASES)}] {case['id']} {case['type']:8s} "
            f"hit={result.get('hit')} refusal={ref} "
            f"top={titles[0][:45] if titles else 'NONE'}"
        )

    # Avoid leaving partially-written output if something goes wrong above.
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_FILE.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    in_scope = [r for r in results if r["type"] == "in_scope"]
    refusals = [r for r in results if r["type"] == "refusal"]
    hit = sum(1 for r in in_scope if r.get("hit"))  # current top-K (K = config.TOP_K)
    top1 = sum(1 for r in in_scope if r.get("hit_rank") == 1)
    top3 = sum(1 for r in in_scope if r.get("hit_rank") in (1, 2, 3))
    top6 = sum(1 for r in in_scope if r.get("hit_rank") in (1, 2, 3, 4, 5, 6))
    cite_any = sum(1 for r in in_scope if r.get("sources_have_citation"))
    refusal_ok = sum(1 for r in refusals if r.get("is_refusal"))
    wrong_refusal = sum(1 for r in in_scope if r.get("is_refusal"))
    latencies = [r["latency_s"] for r in results if r.get("usage")]
    total_tokens = sum(r.get("usage", {}).get("total_tokens", 0) for r in results)

    lines = [
        "# 评测报告",
        "",
        f"- 评测日期：{date.today().isoformat()}",
        f"- 语料：{len(docs)} 份官方文档，{len(nodes)} 个切块",
        f"- 问题：{len(in_scope)} 个在范围内问题 + {len(refusals)} 个超出资料范围/个人数据问题",
        "- 评测方式：本地运行与线上相同的检索和生成链路；检索命中按来源标题关键词判断；拒答按回答文本中的“无法确认/未找到”等措辞判断；自动指标只作为辅助，仍需人工抽检回答内容。",
        "",
        "## 结果摘要",
        "",
        "| 指标 | 结果 |",
        "|---|---|",
        f"| 检索 Top-1 命中 | {top1}/{len(in_scope)}（{top1/len(in_scope)*100:.1f}%） |",
        f"| 检索 Top-3 命中 | {top3}/{len(in_scope)}（{top3/len(in_scope)*100:.1f}%） |",
        f"| 检索 Top-6 命中 | {top6}/{len(in_scope)}（{top6/len(in_scope)*100:.1f}%） |",
        f"| 检索 Top-{config.TOP_K} 命中 | {hit}/{len(in_scope)}（{hit/len(in_scope)*100:.1f}%） |",
        f"| 在范围内问题给出至少一个引用 | {cite_any}/{len(in_scope)} |",
        f"| 在范围内问题被误判为拒答 | {wrong_refusal}/{len(in_scope)} |",
        f"| 超范围/个人数据问题正确拒答 | {refusal_ok}/{len(refusals)} |",
        f"| 平均端到端耗时 | {sum(latencies)/len(latencies):.2f} 秒 |" if latencies else "| 平均端到端耗时 | 无 |",
        f"| 累计 token | {total_tokens} |",
        "",
        "## 逐题结果",
        "",
        "| 问题 | 类型 | 检索命中 | Top 来源 | 模型拒答 | 引用编号数 |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        top = r["sources"][0]["title"] if r["sources"] else "无"
        typ = "范围内" if r["type"] == "in_scope" else "应拒答"
        hit_txt = "是" if r.get("hit") else ("—" if r["type"] != "in_scope" else "否")
        lines.append(
            f"| {r['question']} | {typ} | {hit_txt} | {top[:55]} | "
            f"{'是' if r['is_refusal'] else '否'} | {len(r['citations'])} |"
        )
    lines += [
        "",
        "## 解释与局限",
        "",
        "- 这是一个小样本的内部评测，不是学术 benchmark；检索命中只说明正确文档进入了 Top-K，不等于回答一定正确。",
        "- 自动拒答判断依赖措辞，可能漏判/误判；建议人工抽检 10~20 条回答。",
        "- 当前检索以 BM25 为主，配合 DeepSeek 查询改写和标题重排；向量检索 + 混合重排是下一步。",
        f"- 当前每次回答最多向模型提供 {config.TOP_K} 条来源；Top-6 只统计前 6 条，Top-{config.TOP_K} 统计全部来源。",
        "- 语料是公开官网页面的快照，已剔除学生名单、结果类页面和明确限制转载的页面，因此覆盖率仍有边界。",
    ]
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        "SUMMARY",
        {"hit": hit, "top1": top1, "top3": top3, "top6": top6, "refusal_ok": refusal_ok,
         "wrong_refusal": wrong_refusal, "n_scope": len(in_scope), "n_refusal": len(refusals)},
    )


if __name__ == "__main__":
    main()
