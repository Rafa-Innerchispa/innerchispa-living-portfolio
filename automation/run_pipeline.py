"""End-to-end Living Lab pipeline: reconcile -> Qwen on-demand -> atomic Astro build & staging publish."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from publish_atomic import build_and_publish_atomic
from reconcile_nightly import reconcile_once


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-qwen", action="store_true")
    parser.add_argument("--no-github", action="store_true")
    parser.add_argument("--max-process", type=int, default=25)
    parser.add_argument("--staging-base", default="/home/rlopez/projects/innerchispa-living-portfolio/var/staging")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    rec = reconcile_once(
        root,
        use_qwen=not args.no_qwen,
        fetch_github=not args.no_github,
        max_process=args.max_process,
    )
    pub = build_and_publish_atomic(root, Path(args.staging_base))
    print(json.dumps({"ok": True, "reconcile": rec, "publish": pub}, indent=2))


if __name__ == "__main__":
    main()
