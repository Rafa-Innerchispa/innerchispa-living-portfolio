"""Bridge real InnerOS/Temporal project closure checkpoints into LivingLabQueue."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from living_lab_queue import LivingLabQueue
from sanitize_public import redact_text

DEFAULT_HANDOFF_DIRS = (
    Path("/home/rlopez/data/ai_coordination/antigravity/handoff"),
    Path("/home/rlopez/data/ai_coordination/codex/handoff"),
)


def parse_handoff_markdown(path: Path) -> dict[str, Any] | None:
    text = path.read_text(encoding="utf-8", errors="ignore")
    status_m = re.search(r"^- status:\s*(\S+)", text, re.MULTILINE)
    project_m = re.search(r"^- project_id:\s*(\S+)", text, re.MULTILINE)
    task_m = re.search(r"^- task_id:\s*(\S+)", text, re.MULTILINE)
    cp_m = re.search(r"^- checkpoint_id:\s*(\S+)", text, re.MULTILINE)
    repo_m = re.search(r"^- repo:\s*(\S+)", text, re.MULTILINE)
    if not status_m or status_m.group(1).lower() not in ("completed", "done"):
        return None
    slug = (project_m.group(1) if project_m else path.stem).lower().replace("_", "-")
    # Never ingest commercial/client projects into Living Lab public queue
    if any(blocked in slug for blocked in ("commerce", "stripe", "bellini", "thships", "servifran")):
        return None
    notes_m = re.search(r"## notes\s*\n(.+?)(?:\n## |\Z)", text, re.DOTALL)
    notes = redact_text((notes_m.group(1) if notes_m else "").strip())[:500]
    repo = repo_m.group(1) if repo_m else ""
    public_url = f"https://github.com/{repo}" if "/" in repo else "https://lab.innerchispa.us/"
    return {
        "slug": slug,
        "task_id": task_m.group(1) if task_m else "",
        "checkpoint_id": cp_m.group(1) if cp_m else path.stem,
        "title": slug.replace("-", " ").title(),
        "summary": notes or f"Completed InnerOS project milestone {slug}.",
        "family": "inneros-evolution-msp" if "autonomous-msp" in slug or "evolution" in slug else "inneros-core-platform",
        "public_url": public_url,
    }


def ingest_inneros_closures(
    queue: LivingLabQueue,
    handoff_dirs: tuple[Path, ...] = DEFAULT_HANDOFF_DIRS,
) -> dict[str, Any]:
    enqueued = 0
    scanned = 0
    for d in handoff_dirs:
        if not d.is_dir():
            continue
        for md in sorted(d.glob("*.md")):
            scanned += 1
            parsed = parse_handoff_markdown(md)
            if not parsed:
                continue
            res = queue.enqueue(
                event_type="project_closed",
                project_slug=parsed["slug"],
                payload=parsed,
                dedupe_key=f"inneros_close:{parsed['slug']}:{parsed['checkpoint_id']}",
            )
            if not res["deduplicated"]:
                enqueued += 1
    return {"ok": True, "scanned": scanned, "enqueued": enqueued}
