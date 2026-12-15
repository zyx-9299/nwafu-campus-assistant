from __future__ import annotations

import os
import re
import time
import uuid
from collections import Counter
from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="西农校园政策助手",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="collapsed",
)

ROOT = Path(__file__).resolve().parent
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except Exception:
    pass


def _secret(name: str, default: str = "") -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.getenv(name, default)


for _name in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "ADMIN_CODE"):
    _val = _secret(_name)
    if _val:
        os.environ[_name] = _val

from campus import config  # noqa: E402
from campus import __version__ as app_version  # noqa: E402
from campus.corpus import (  # noqa: E402
    build_nodes,
    build_retriever,
    build_sources,
    load_documents,
)
from campus.llm import answer_question, build_retrieval_query, get_client  # noqa: E402
from campus.telemetry import (  # noqa: E402
    is_refusal,
    jsonl_bytes,
    log_event,
    log_feedback,
    now_iso,
    read_events,
    read_feedback,
    redact_pii,
)


st.markdown(
    """
    <style>
    .block-container { padding-top: 2rem; padding-bottom: 4rem; }
    .hero-sub { color: #64748b; font-size: 0.95rem; }
    .source-note { color: #64748b; font-size: 0.85rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def corpus_signature() -> str:
    """Include the data-file fingerprint in the cache key so a deploy that
    replaces corpus.jsonl cannot keep serving an older cached knowledge base."""
    for path in (config.CORPUS_FILE, config.RAW_DOCS_FILE):
        if path.exists():
            stat = path.stat()
            return f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}"
    return "missing"


@st.cache_resource(show_spinner="正在加载校园知识库…")
def load_knowledge(signature: str):
    docs = load_documents()
    if not docs:
        return [], [], None
    nodes = build_nodes(docs)
    retriever = build_retriever(nodes) if nodes else None
    return docs, nodes, retriever


def md_escape(text: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+\-.!])", r"\\\1", str(text))


def render_sources(sources: list[dict], heading: str = "参考来源（来自学校官网公开资料）") -> None:
    if not sources:
        return
    with st.expander(f"📚 {heading} · {len(sources)} 条"):
        for s in sources:
            date = s.get("published_at") or "页面未标注日期"
            title = md_escape(s.get("title", "未命名文档"))
            url = s.get("url", "")
            st.markdown(f"**[{s.get('n', '')}] [{title}]({url})**")
            st.caption(f"{s.get('source', '')} · {date} · 抓取于 {s.get('fetched_at', '')}")


def queue_question(q: str) -> None:
    st.session_state["pending_question"] = q


SUGGESTED_QUESTIONS = [
    "本科生转专业需要满足什么条件？",
    "农学专业2025级培养方案有哪些课程？",
    "国家奖学金和国家励志奖学金可以同时获得吗？",
    "校园地国家助学贷款怎么申请？",
    "本科生免试攻读硕士研究生（推免）需要什么条件？",
    "研究生学位论文答辩和学位授予流程是什么？",
    "2026-2027学年什么时候放寒假？",
    "校车/校园公交怎么坐？",
    "期末考试安排在什么时候？",
]

api_key = config.get_env("DEEPSEEK_API_KEY")
api_key_ok = bool(api_key) and not api_key.startswith("请把") and len(api_key) >= 12

docs, nodes, retriever = load_knowledge(corpus_signature())

if "messages" not in st.session_state:
    st.session_state.messages = []
if "session_id" not in st.session_state:
    st.session_state.session_id = uuid.uuid4().hex[:8]
if "feedback_thanks" not in st.session_state:
    st.session_state.feedback_thanks = False

ADMIN_CODE = config.get_env("ADMIN_CODE")

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 🎓 西农校园政策助手")
    st.caption("非官方学生作品 · 信息来自学校官网公开页面")
    st.divider()
    if docs:
        sections = Counter(d.get("section", "未分类") for d in docs)
        st.markdown(f"**当前知识库**：{len(docs)} 份官方文档 / {len(nodes)} 个检索片段")
        for name, count in sections.most_common():
            st.caption(f"· {name}：{count}")
        latest_fetch = sorted({d.get("fetched_at", "") for d in docs if d.get("fetched_at")})[-1:]
        if latest_fetch:
            st.caption(f"数据抓取日期：{latest_fetch[0]}")
    else:
        st.warning("知识库为空：请先完成官网资料抓取。")

    st.divider()
    record_consent = st.checkbox(
        "允许匿名记录我的提问与回答，用于改进产品",
        value=True,
        key="record_consent",
        help="只记录问题/回答文本和匿名会话编号，用于分析未覆盖问题和改进检索；关闭后不会记录问题文本。",
    )
    if st.button("清空当前对话", use_container_width=True, key="clear_chat"):
        st.session_state.messages = []
        st.session_state.pop("pending_question", None)
        st.rerun()

    with st.expander("隐私与使用说明"):
        st.markdown(
            "1. 本工具是**非官方学生作品**，不隶属于西北农林科技大学任何部门，不查询个人成绩、学籍、录取结果，也不办理任何正式业务。\n"
            "2. 你的问题和检索到的资料片段会发送给 DeepSeek API 用于生成本次回答；请勿输入姓名、学号、身份证号、手机号等个人信息。\n"
            "3. 若你允许匿名记录，本工具会保存问题、回答和来源信息用于改进产品；否则只保存匿名的性能统计。\n"
            "4. 所有政策信息请以学校官网最新通知为准。"
        )

    st.divider()
    if ADMIN_CODE and ADMIN_CODE not in {"", "change-me"}:
        with st.expander("开发者入口（内测数据）"):
            entered = st.text_input("管理员密码", type="password", key="admin_pw_input")
            if entered:
                if entered != ADMIN_CODE:
                    st.error("密码不正确")
                else:
                    events = read_events()
                    fb = read_feedback()
                    sessions = len({e.get("session_id") for e in events if e.get("session_id")})
                    ok_events = [e for e in events if e.get("ok")]
                    refusals = sum(1 for e in ok_events if e.get("is_refusal"))
                    latencies = [float(e.get("latency_s", 0)) for e in ok_events if e.get("latency_s")]
                    total_tokens = sum(
                        int(e.get("usage", {}).get("total_tokens", 0)) for e in events
                    )
                    st.markdown(
                        f"**问答事件**：{len(events)} 次 · 独立会话 {sessions} 个\n\n"
                        f"成功 {len(ok_events)} 次 · 含无法确认/拒答 {refusals} 次"
                    )
                    if latencies:
                        st.caption(
                            f"平均响应耗时：{sum(latencies)/len(latencies):.1f} 秒 · "
                            f"累计 token：{total_tokens}"
                        )
                    if fb:
                        sat = [f.get("satisfaction") for f in fb if f.get("satisfaction")]
                        rec = [f.get("recommend") for f in fb if f.get("recommend") is not None]
                        st.markdown(
                            f"**反馈**：{len(fb)} 份"
                            + (f" · 满意度均值 {sum(sat)/len(sat):.2f}/5" if sat else "")
                            + (f" · 推荐意愿均值 {sum(rec)/len(rec):.2f}/10" if rec else "")
                        )
                    st.download_button(
                        "下载问答日志 (JSONL)",
                        data=jsonl_bytes(events),
                        file_name="events.jsonl",
                        mime="application/x-ndjson",
                        key="dl_events",
                    )
                    st.download_button(
                        "下载反馈 (JSONL)",
                        data=jsonl_bytes(fb),
                        file_name="feedback.jsonl",
                        mime="application/x-ndjson",
                        key="dl_feedback",
                    )
                    st.caption("日志保存在运行容器本地，重启/重新部署可能丢失，请及时下载。")
    st.caption(f"v{app_version} · 问题与政策以官网最新通知为准")


# ---------------------------------------------------------------------------
# Main content
# ---------------------------------------------------------------------------
st.title("🎓 西农校园政策助手")
st.markdown(
    '<div class="hero-sub">把转专业、专业培养方案、选课、学籍、奖助、校历放假、校车、期末考试、就业、研究生培养等校园信息，变成有官网来源的回答。</div>',
    unsafe_allow_html=True,
)
st.info(
    "非官方学生作品，不隶属于学校任何部门；只基于公开的学校官网资料回答，不查询个人成绩/学籍。"
    "涉及具体办理和个人情况，请以学校官网和辅导员通知为准。"
)
if not api_key_ok:
    st.error(
        "尚未配置 DeepSeek API Key。请在本地 `.env` 文件中填写 `DEEPSEEK_API_KEY`，"
        "或在 Streamlit Cloud 的 Secrets 中配置后重新部署。"
    )
if not docs or retriever is None:
    st.error("知识库尚未准备好：请先运行官网资料抓取并生成 `data/raw/documents.jsonl`。")
    st.stop()

# Render history.
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            if msg.get("sources"):
                render_sources(msg["sources"])
            st.caption("以上为由 AI 基于公开资料生成的参考信息，政策以学校官网最新通知为准。")

# Suggested questions before the first conversation.
if not st.session_state.messages:
    st.markdown("### 你可以先这样问")
    cols = st.columns(2)
    for i, q in enumerate(SUGGESTED_QUESTIONS):
        with cols[i % 2]:
            st.button(
                q,
                key=f"suggested_{i}",
                use_container_width=True,
                on_click=queue_question,
                args=(q,),
                disabled=not api_key_ok,
            )
    st.caption("也可以直接输入你自己的问题；问培养方案时带上专业名，例如“园艺专业培养方案有哪些课程？”")

pending_question = st.session_state.pop("pending_question", None)
prompt = st.chat_input(
    "输入你的校园政策问题，例如：转专业需要什么条件？",
    disabled=not api_key_ok,
)
question = (prompt or pending_question or "").strip()
if question:
    if len(question) > config.MAX_QUESTION_CHARS:
        st.warning(f"问题太长了，请控制在 {config.MAX_QUESTION_CHARS} 字以内。")
        question = ""
    user_count = sum(1 for m in st.session_state.messages if m["role"] == "user")
    if user_count >= 30:
        st.warning("本次会话提问次数已达上限，请清空对话后继续。")
        question = ""

if question:
    history = list(st.session_state.messages)
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    t_start = time.time()
    sources: list[dict] = []
    answer = ""
    usage: dict = {}
    rewrite_s = 0.0
    search_query = question
    ok = True
    error_type = ""
    try:
        client = get_client()
        t0 = time.time()
        search_query = build_retrieval_query(client, question, history)
        rewrite_s = time.time() - t0
        sources = build_sources(
            retriever,
            question,
            search_query,
            docs,
            nodes,
            top_k=config.TOP_K,
        )
        with st.chat_message("assistant"):
            with st.spinner("正在查阅官网资料并整理回答……"):
                answer, usage, _ = answer_question(client, question, sources)
            st.markdown(answer)
            if sources:
                render_sources(sources)
            st.caption("以上为由 AI 基于公开资料生成的参考信息，政策以学校官网最新通知为准。")
    except Exception as exc:
        ok = False
        error_type = type(exc).__name__
        answer = "抱歉，生成回答时出了点问题，请稍后再试；如果持续失败，可以查看官网原文或换一个问题。"
        with st.chat_message("assistant"):
            st.error(answer)

    latency = time.time() - t_start
    assistant_msg = {
        "role": "assistant",
        "content": answer,
        "sources": [
            {
                "n": s.get("n"),
                "title": s.get("title", ""),
                "url": s.get("url", ""),
                "source": s.get("source", ""),
                "published_at": s.get("published_at", ""),
                "fetched_at": s.get("fetched_at", ""),
            }
            for s in sources
        ],
    }
    st.session_state.messages.append(assistant_msg)

    consent = bool(st.session_state.get("record_consent", False))
    event = {
        "ts": now_iso(),
        "session_id": st.session_state.session_id,
        "version": app_version,
        "record_consent": consent,
        "question": redact_pii(question) if consent else None,
        "search_query": redact_pii(search_query) if consent else None,
        "answer": redact_pii(answer) if consent else None,
        "sources": [
            {
                "n": s.get("n"),
                "title": s.get("title", ""),
                "url": s.get("url", ""),
                "source": s.get("source", ""),
                "published_at": s.get("published_at", ""),
                "score": round(float(s.get("score", 0)), 3),
            }
            for s in sources
        ],
        "latency_s": round(latency, 2),
        "rewrite_s": round(rewrite_s, 2),
        "usage": usage,
        "top_score": round(max((float(s.get("score", 0)) for s in sources), default=0), 3),
        "num_sources": len(sources),
        "is_refusal": is_refusal(answer) if ok else None,
        "ok": ok,
        "error": error_type or None,
    }
    log_event(event)


# ---------------------------------------------------------------------------
# Feedback form
# ---------------------------------------------------------------------------
if st.session_state.messages:
    st.divider()
    with st.expander("📝 内测反馈（1 分钟）", expanded=not st.session_state.feedback_thanks):
        if st.session_state.feedback_thanks:
            st.success("感谢你的反馈！它会被用于改进这个学生作品。")
        with st.form("feedback_form", clear_on_submit=False):
            st.caption("反馈会匿名记录；请不要写姓名、学号、手机号等个人信息。")
            c1, c2, c3 = st.columns(3)
            grade = c1.selectbox("年级", ["大一", "大二", "大三", "大四", "研一", "研二", "研三", "其他"], index=4)
            major = c2.selectbox("专业大类", ["未填写", "理工", "经管", "人文社科", "艺术设计", "其他"], index=0)
            used_for_real = c3.selectbox("问的是自己的真实问题吗", ["是", "部分", "不是"], index=0)
            satisfaction = st.slider("这个助手对你有帮助吗？", 1, 5, 4)
            trust = st.slider("你相信它给出的答案吗？", 1, 5, 4)
            recommend = st.slider("你愿意推荐给同学吗？", 0, 10, 7)
            most_useful = st.text_area("最有用的地方", height=70, max_chars=300)
            improve = st.text_area("最需要改进的地方", height=70, max_chars=300)
            allow_quote = st.checkbox("允许在项目展示中匿名引用我的反馈", value=False)
            submitted = st.form_submit_button("提交反馈")
            if submitted:
                fb_record = {
                    "ts": now_iso(),
                    "session_id": st.session_state.session_id,
                    "version": app_version,
                    "grade": grade,
                    "major": major,
                    "used_for_real": used_for_real,
                    "satisfaction": int(satisfaction),
                    "trust": int(trust),
                    "recommend": int(recommend),
                    "most_useful": redact_pii(most_useful.strip()),
                    "improve": redact_pii(improve.strip()),
                    "allow_quote": bool(allow_quote),
                }
                log_feedback(fb_record)
                st.session_state.feedback_thanks = True
                st.success("反馈已提交，感谢你的帮助！")
