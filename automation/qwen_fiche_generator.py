"""On-demand Qwen AMD bilingual project fiche generator (never uses external paid LLMs)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


class QwenUnavailableError(RuntimeError):
    """Raised when local Qwen AMD endpoint is unreachable; caller defers event without failing."""


def generate_bilingual_fiche(
    *,
    slug: str,
    title: str,
    raw_summary: str,
    family: str,
    qwen_url: str | None = None,
    model: str | None = None,
    timeout: int = 25,
) -> dict[str, str]:
    endpoint = (qwen_url or os.environ.get("INNEROS_QWEN_URL", "http://127.0.0.1:18000/v1/chat/completions")).strip()
    model_id = (model or os.environ.get("INNEROS_QWEN_MODEL", "QuantTrio/Qwen3-Coder-30B-A3B-Instruct-AWQ")).strip()

    prompt = (
        "Return ONLY valid JSON with keys: title_en, title_es, summary_en, summary_es. "
        "Keep each summary concise (1-2 sentences), technical, factual, and free of private IPs or credentials.\n"
        f"Slug: {slug}\nFamily: {family}\nTitle: {title}\nNotes: {raw_summary}"
    )
    body = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": "You are a bilingual technical editor for InnerChispa Living Lab. Output strict JSON only."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 260,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise QwenUnavailableError(f"Qwen AMD unavailable at {endpoint}: {exc}") from exc

    content = data["choices"][0]["message"]["content"].strip()
    if content.startswith("```"):
        content = content.strip("`").lstrip("json").strip()
    parsed = json.loads(content)
    return {
        "title_en": str(parsed.get("title_en") or title),
        "title_es": str(parsed.get("title_es") or title),
        "summary_en": str(parsed.get("summary_en") or raw_summary),
        "summary_es": str(parsed.get("summary_es") or raw_summary),
    }
