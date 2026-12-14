from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from llama_index.core.schema import TextNode
from llama_index.retrievers.bm25 import BM25Retriever

from . import config


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def load_documents(path: Path | None = None) -> list[dict[str, Any]]:
    """Load cleaned official documents, falling back to the raw crawl output."""
    candidates = [path] if path else [config.CORPUS_FILE, config.RAW_DOCS_FILE]
    for p in candidates:
        if p and p.exists():
            docs = []
            seen: set[str] = set()
            for rec in _read_jsonl(p):
                url = str(rec.get("url", "")).strip()
                text = str(rec.get("text", "")).strip()
                title = str(rec.get("title", "")).strip()
                if not url or not text or not title or len(text) < 100 or url in seen:
                    continue
                seen.add(url)
                rec["text"] = text
                rec["title"] = title
                docs.append(rec)
            return docs
    return []


def split_text(
    text: str,
    max_chars: int = config.MAX_CHUNK_CHARS,
    overlap: int = config.CHUNK_OVERLAP_CHARS,
) -> list[str]:
    """Split Chinese policy text into paragraph/sentence-aware chunks."""
    text = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    for para in re.split(r"\n+", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            pieces.append(para)
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[。！？；!?])", para) if s.strip()]
        if not sentences:
            sentences = [para]
        for s in sentences:
            if len(s) <= max_chars:
                pieces.append(s)
            else:
                for i in range(0, len(s), max_chars):
                    pieces.append(s[i : i + max_chars])

    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + len(p) + 1 > max_chars:
            chunks.append(cur)
            tail = cur[-overlap:].strip() if overlap else ""
            cur = (tail + "\n" + p).strip() if tail else p
        else:
            cur = (cur + "\n" + p).strip() if cur else p
    if cur:
        chunks.append(cur)
    return chunks


def build_nodes(docs: list[dict[str, Any]]) -> list[TextNode]:
    nodes: list[TextNode] = []
    for doc in docs:
        doc_id = str(doc.get("id") or abs(hash(doc.get("url", ""))))
        for i, chunk in enumerate(split_text(doc["text"])):
            node_text = f"{doc['title']}\n{chunk}"
            metadata = {
                "doc_id": doc_id,
                "chunk_index": i,
                "title": doc["title"],
                "url": doc["url"],
                "source": doc.get("source", ""),
                "section": doc.get("section", ""),
                "published_at": doc.get("published_at") or "",
                "fetched_at": doc.get("fetched_at") or "",
            }
            nodes.append(
                TextNode(
                    text=node_text,
                    metadata=metadata,
                    id_=f"{doc_id}-{i}",
                )
            )
    return nodes


def build_retriever(
    nodes: list[TextNode],
    similarity_top_k: int = config.RETRIEVE_CANDIDATES,
) -> BM25Retriever:
    return BM25Retriever.from_defaults(
        nodes=nodes,
        similarity_top_k=similarity_top_k,
        token_pattern=r"[\u4e00-\u9fff]|[A-Za-z0-9]+",
        skip_stemming=True,
        language="en",
    )


GENERIC_QUERY_TERMS = {
    "通知", "公告", "实施办法", "管理办法", "办法", "规定", "细则", "条例",
    "条件", "流程", "要求", "申请", "办理", "如何", "怎么", "需要", "什么",
    "是否", "可以", "最新", "关于", "事项", "相关", "工作", "同学", "请问",
}

TITLE_GLOSSARY = [
    "转专业", "辅修", "学分认定", "学籍异动", "学籍清理", "学籍", "休学", "复学",
    "退学", "学士学位", "推免", "保研", "免试", "国家奖学金", "国家励志奖学金",
    "国家助学金", "助学贷款", "困难认定", "勤工助学", "奖学金", "助学金", "资助",
    "开题", "中期考核", "答辩", "学位", "选课", "四六级", "考试", "成绩",
    "学业预警", "毕业论文", "毕业", "就业手续", "三方协议", "档案", "选调",
    "西部计划", "三支一扶", "特岗教师", "应征入伍", "征兵", "研究生证", "退宿",
    "请假", "国际交流", "联合培养", "课程考核", "培养方案", "专业分流",
    "创新创业", "第二课堂", "违纪处分", "申诉", "本科考试", "图像信息采集",
]


def _query_terms(query: str, original: str = "") -> list[str]:
    text = f"{query} {original}"
    terms: set[str] = set()
    for part in re.split(r"[\s,，。；;、:：？?()（）]+", query):
        part = part.strip()
        if 2 <= len(part) <= 12 and part not in GENERIC_QUERY_TERMS:
            terms.add(part)
    for term in TITLE_GLOSSARY:
        if term in text:
            terms.add(term)
    return sorted(terms, key=len, reverse=True)


def retrieve_sources(
    retriever: BM25Retriever,
    query: str,
    original_question: str = "",
    top_k: int = config.TOP_K,
) -> list[dict[str, Any]]:
    """Hybrid-style retrieval: BM25 on expanded + original query, then a title rerank."""
    queries = [query]
    if original_question and original_question.strip() and original_question.strip() != query.strip():
        queries.append(original_question.strip())

    best: dict[str, dict[str, Any]] = {}
    for q in queries:
        try:
            got = retriever.retrieve(q)
        except Exception:
            continue
        for item in got:
            node = item.node
            meta = node.metadata or {}
            url = meta.get("url", "")
            raw = float(item.score or 0.0)
            if raw <= 0 or not url:
                continue
            key = node.node_id
            if key not in best or raw > best[key]["raw_score"]:
                best[key] = {
                    "raw_score": raw,
                    "node": node,
                    "meta": meta,
                    "url": url,
                }

    terms = _query_terms(query, original_question)
    ranked: list[dict[str, Any]] = []
    for rec in best.values():
        meta = rec["meta"]
        title = str(meta.get("title", ""))
        bonus = 0.0
        for term in terms:
            if term in title:
                bonus += 1.5 + min(len(term), 6) * 0.5
        rec["score"] = rec["raw_score"] + bonus
        ranked.append(rec)
    ranked.sort(key=lambda x: x["score"], reverse=True)

    sources: list[dict[str, Any]] = []
    per_doc: dict[str, int] = {}
    for rec in ranked:
        url = rec["url"]
        if per_doc.get(url, 0) >= 2:
            continue
        meta = rec["meta"]
        per_doc[url] = per_doc.get(url, 0) + 1
        sources.append(
            {
                "n": len(sources) + 1,
                "title": meta.get("title", ""),
                "url": url,
                "source": meta.get("source", ""),
                "section": meta.get("section", ""),
                "published_at": meta.get("published_at", ""),
                "fetched_at": meta.get("fetched_at", ""),
                "score": rec["score"],
                "text": rec["node"].get_content(),
            }
        )
        if len(sources) >= top_k:
            break
    return sources
