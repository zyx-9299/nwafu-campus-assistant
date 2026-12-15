from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DOCS_FILE = DATA_DIR / "raw" / "documents.jsonl"
CORPUS_FILE = DATA_DIR / "corpus.jsonl"
LOG_DIR = DATA_DIR / "logs"
EVENTS_FILE = LOG_DIR / "events.jsonl"
FEEDBACK_FILE = LOG_DIR / "feedback.jsonl"

APP_VERSION = "0.1.2"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"

MAX_QUESTION_CHARS = 500
TOP_K = 8
RETRIEVE_CANDIDATES = 40
MAX_CHUNK_CHARS = 700
CHUNK_OVERLAP_CHARS = 90
MAX_CHARS_PER_SOURCE = 1200


def get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()
