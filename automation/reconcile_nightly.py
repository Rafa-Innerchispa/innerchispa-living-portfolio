"""Nightly reconciliation of GitHub repos and canonical registry into Living Lab durable queue."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from collect_lab_metrics import collect_snapshot
from living_lab_queue import LivingLabQueue
from qwen_fiche_generator import QwenUnavailableError, generate_bilingual_fiche
from sanitize_public import redact_text, verify_directory_clean


def reconcile_once(repo_root: Path, *, use_qwen: bool = True) -> dict[str, Any]:
    queue = LivingLabQueue(repo_root / "var" / "living_lab_automation.db")
    snap = collect_snapshot(repo_root / "src" / "data" / "live_labs_snapshot.json")

    inv_path = repo_root / "src" / "data" / "living_lab_inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))

    enqueued = 0
    for fam, repos in inv.get("families", {}).items():
        if not repos:
            continue
        lead = repos[0]
        res = queue.enqueue(
            event_type="nightly_reconcile",
            project_slug=fam,
            payload={
                "title": fam.replace("-", " ").title(),
                "summary": redact_text(lead.get("description") or f"Family of {len(repos)} repositories led by {lead['name']}."),
                "family": fam,
                "public_url": lead["url"],
            },
            dedupe_key=f"reconcile:{fam}:{lead['updated_at']}",
        )
        if not res["deduplicated"]:
            enqueued += 1

    processed = 0
    deferred = 0

    def handle_event(item: dict[str, Any]) -> dict[str, Any]:
        ev = item["event"]
        payload = item["payload"]
        slug = ev["project_slug"]
        title = payload.get("title") or slug
        raw_sum = redact_text(payload.get("summary") or "")
        family = payload.get("family") or "labs"
        public_url = redact_text(payload.get("public_url") or "https://lab.innerchispa.us")
        if use_qwen:
            fiche = generate_bilingual_fiche(slug=slug, title=title, raw_summary=raw_sum, family=family)
        else:
            fiche = {"title_en": title, "title_es": title, "summary_en": raw_sum, "summary_es": raw_sum}
        return queue.upsert_published_page(
            slug=slug,
            content_sha256=ev["payload_sha256"],
            title_en=fiche["title_en"],
            title_es=fiche["title_es"],
            summary_en=fiche["summary_en"],
            summary_es=fiche["summary_es"],
            family=family,
            public_url=public_url,
        )

    while queue.list_actionable(limit=1):
        res = queue.process_next(handle_event, defer_exceptions=(QwenUnavailableError,))
        if res.get("ok"):
            processed += 1
        elif res.get("status") == "deferred_qwen_offline":
            deferred += 1
            break
        else:
            break

    # Export deterministic sanitized JSON for Astro
    pages = queue.list_published_pages()
    out_json = repo_root / "src" / "data" / "living_lab_pages.json"
    out_json.write_text(json.dumps(pages, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    verify_directory_clean(repo_root / "src" / "data")

    return {
        "ok": True,
        "labs_count": len(snap["labs"]),
        "enqueued": enqueued,
        "processed": processed,
        "deferred_qwen_offline": deferred,
        "published_pages_total": len(pages),
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    print(json.dumps(reconcile_once(root), indent=2))
