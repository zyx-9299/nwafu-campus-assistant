from __future__ import annotations

import time
from datetime import date
from typing import Any

from openai import OpenAI

from . import config


def get_client() -> OpenAI:
    key = config.get_env("DEEPSEEK_API_KEY")
    if not key or key.startswith("请把") or len(key) < 12:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY")
    base_url = config.get_env("DEEPSEEK_BASE_URL", config.DEFAULT_BASE_URL) or config.DEFAULT_BASE_URL
    return OpenAI(api_key=key, base_url=base_url, timeout=60)


def get_model() -> str:
    return config.get_env("DEEPSEEK_MODEL", config.DEFAULT_MODEL) or config.DEFAULT_MODEL


def _usage_dict(resp: Any) -> dict[str, int]:
    usage = getattr(resp, "usage", None)
    if usage is None:
        return {}
    out: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        val = getattr(usage, key, None)
        if val is not None:
            out[key] = int(val)
    return out


def build_retrieval_query(
    client: OpenAI, question: str, history: list[dict[str, Any]]
) -> str:
    """Resolve follow-ups and add search terms for the official-document index."""
    relevant = [m for m in history if m.get("role") in {"user", "assistant"}][-4:]
    convo: list[str] = []
    for m in relevant:
        content = str(m.get("content", ""))
        if m.get("role") == "assistant":
            content = content[:800]
        convo.append(f"{'用户' if m['role'] == 'user' else '助手'}：{content}")
    prompt = (
        "你是校园政策检索助手。请结合对话历史，把用户问题改写成一行适合检索学校官网制度文件的查询词组合。\n"
        "要求：保留问题中的核心实体和限定词（如奖助项目名、学籍、转专业、学院、本/硕层次、年份）；"
        "补充可能出现在制度文件标题里的关键词，如“实施办法”“管理办法”“流程”“条件”“通知”；"
        "不要回答问题，不要编造；只输出一行查询词，关键词之间用空格分隔，总长度不超过 40 个汉字。\n\n"
        + ("对话历史：\n" + "\n".join(convo) + "\n\n" if convo else "")
        + f"新问题：{question}\n检索查询："
    )
    try:
        resp = client.chat.completions.create(
            model=get_model(),
            messages=[
                {"role": "system", "content": "你只负责生成检索查询词，不回答问题。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=70,
        )
        out = (resp.choices[0].message.content or "").strip()
        out = out.splitlines()[0].strip().strip("\"'“”")
        return out or question
    except Exception:
        return question


def _sources_text(sources: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for s in sources:
        limit = int(s.get("max_chars", config.MAX_CHARS_PER_SOURCE))
        text = str(s.get("text", ""))[:limit]
        parts.append(
            f"[{s['n']}] 标题：{s.get('title','')}\n"
            f"来源：{s.get('source','')} | 发布日期：{s.get('published_at') or '未知'}\n"
            f"链接：{s.get('url','')}\n"
            f"正文：{text}"
        )
    return "\n\n".join(parts)


def answer_question(
    client: OpenAI, question: str, sources: list[dict[str, Any]]
) -> tuple[str, dict[str, int], float]:
    if not sources:
        return (
            "根据目前收录的官方公开资料，我没有找到与这个问题直接相关的信息，因此无法确认。请查看对应部门的官网通知，或以学校最新文件为准。",
            {},
            0.0,
        )
    today = date.today().isoformat()
    system_prompt = (
        "你是“西农校园政策助手”，一个非官方的学生作品，帮助西北农林科技大学的学生查找公开的校园政策与办事信息。"
        "你必须严格遵守以下规则：\n"
        "1. 只能根据【官方资料】中提供的内容回答，不使用资料之外的知识，不猜测、不编造。\n"
        "2. 每个关键结论后用 [1]、[2] 这样的编号标注来源，编号必须对应资料列表。\n"
        "3. 如果资料不足以回答，或者问题涉及个人成绩/学籍/录取状态查询，明确说“根据目前收录的资料无法确认”，并建议用户查看对应官网或通过学校官方系统办理。\n"
        "4. 不要承诺办理结果，不要给出个人化的政策适用判断；提醒用户以学校官网最新通知为准。\n"
        "5. 用中文回答，先给简明结论，再分点说明依据；不要复述整个资料。\n"
        "6. 如果多份资料内容不一致或年份不同，以发布日期更新的资料为准，并在回答中说明依据的年份；不要把旧通知当作当前安排。\n"
        f"7. 今天是 {today}。\n"
    )
    user_prompt = (
        f"【学生问题】\n{question}\n\n"
        f"【官方资料】\n{_sources_text(sources)}\n\n"
        "请回答学生的问题，并在关键结论后标注来源编号。"
    )
    t0 = time.time()
    resp = client.chat.completions.create(
        model=get_model(),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.15,
        max_tokens=800,
    )
    elapsed = time.time() - t0
    answer = (resp.choices[0].message.content or "").strip()
    return answer, _usage_dict(resp), elapsed
