from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def redact_pii(text: str) -> str:
    text = text or ""
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[邮箱已隐藏]", text)
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已隐藏]", text)
    text = re.sub(r"(?<!\d)\d{17}[\dXx](?!\d)", "[证件号已隐藏]", text)
    text = re.sub(r"(?<!\d)\d{10,16}(?!\d)", "[长数字已隐藏]", text)
    return text


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except Exception:
        # Telemetry must never break the user-facing conversation.
        pass


def log_event(record: dict[str, Any]) -> None:
    _append_jsonl(config.EVENTS_FILE, record)


def log_feedback(record: dict[str, Any]) -> None:
    _append_jsonl(config.FEEDBACK_FILE, record)


def read_jsonl(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or config.EVENTS_FILE
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def read_events() -> list[dict[str, Any]]:
    return read_jsonl(config.EVENTS_FILE)


def read_feedback() -> list[dict[str, Any]]:
    return read_jsonl(config.FEEDBACK_FILE)


def jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
    return ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode("utf-8")


def is_refusal(answer: str) -> bool:
    ans = answer or ""
    phrases = [
        "无法确认",
        "无法回答",
        "没有找到",
        "未找到",
        "没有相关",
        "资料不足",
        "无法提供",
        "无法确定",
    ]
    # A refusal leads the answer. A substantive answer may still contain the
    # phrase "无法确认" later as a caveat about personal eligibility.
    head = ans[:300]
    if any(k in head for k in phrases):
        return True
    return len(ans) < 200 and any(k in ans for k in phrases)
