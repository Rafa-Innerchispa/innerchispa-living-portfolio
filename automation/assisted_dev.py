#!/usr/bin/env python3
"""Assisted development CLI for Living Lab & pending web pages (Qwen AMD first, OpenAI Responses API escalation)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PLATFORM_PATH = "/home/rlopez/inneros/inneros_core/var/local_execution/worktrees/Rafa-Innerchispa__innerops-agentic-platform/antigravity__openai-responses-dev-20261211/platform"
if PLATFORM_PATH not in sys.path:
    sys.path.insert(0, PLATFORM_PATH)

from inneros_core_runtime.openai_responses_provider import assist_dev


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--project", default="living-lab")
    parser.add_argument("--escalate", action="store_true")
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-output-tokens", type=int, default=256)
    args = parser.parse_args()

    res = assist_dev(
        args.prompt,
        project=args.project,
        escalate=args.escalate,
        openai_model=args.model,
        max_output_tokens=args.max_output_tokens,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
