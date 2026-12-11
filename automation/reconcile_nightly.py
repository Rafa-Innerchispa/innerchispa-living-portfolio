"""Incremental GitHub + InnerOS closure reconciliation, on-demand Qwen AMD synthesis, and Astro data export."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collect_lab_metrics import collect_snapshot
from inneros_event_bridge import ingest_inneros_closures
from living_lab_queue import LivingLabQueue
from qwen_fiche_generator import QwenUnavailableError, generate_bilingual_fiche
from sanitize_public import redact_text, verify_directory_clean


def classify_family(name: str) -> str:
    n = name.lower()
    if "alexa" in n:
        return "inneros-voice-alexa"
    if "hyperloom" in n:
        return "hyperloom-r9700"
    if "autonomous-msp" in n or "evolution" in n:
        return "inneros-evolution-msp"
    if "living-portfolio" in n or "creatorcore-website" in n or "innerchispa-linkedin" in n:
        return "innerchispa-living-lab"
    if "local-studio" in n:
        return "creatorcore-studio"
    if "buildings" in n or "bellini" in n:
        return "inneros-buildings-access-one"
    if "physical-guardian" in n or "nebius" in n or "ambient-guardian" in n:
        return "physical-guardian-ai"
    if "voiceops" in n:
        return "inneros-voiceops"
    if "personal-brain" in n or "second-brain" in n:
        return "inneros-personal-brain"
    if "agentic-platform" in n or "ralphiia" in n or "ralfi" in n or "swarm" in n or "a2a" in n or "sovereign" in n:
        return "inneros-core-platform"
    if "vigilos" in n or "aegis" in n or "forensic" in n or "webmcp" in n or "gitlab" in n or "uipath" in n:
        return "inneros-governance-ops"
    return "hackathons-and-labs"


def fetch_github_repos_incremental(queue: LivingLabQueue, owner: str = "Rafa-Innerchispa") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Query GitHub API/CLI live and return (all_repos, changed_repos_since_last_cursor)."""
    raw = subprocess.check_output(
        [
            "gh", "repo", "list", owner, "--limit", "100",
            "--json", "name,description,isArchived,updatedAt,pushedAt,url,primaryLanguage,latestRelease",
        ],
        text=True,
        timeout=30,
    )
    repos = json.loads(raw)
    last_cursor = queue.get_sync_cursor(f"github:{owner}") or ""
    changed = [
        r for r in repos
        if max(r.get("updatedAt") or "", r.get("pushedAt") or "") > last_cursor
    ]
    max_ts = max(
        [max(r.get("updatedAt") or "", r.get("pushedAt") or "") for r in repos] or [last_cursor]
    )
    if max_ts > last_cursor:
        queue.set_sync_cursor(f"github:{owner}", max_ts)
    return repos, changed


def reconcile_once(
    repo_root: Path,
    *,
    use_qwen: bool = True,
    fetch_github: bool = True,
    max_process: int = 25,
) -> dict[str, Any]:
    queue = LivingLabQueue(repo_root / "var" / "living_lab_automation.db")
    snap = collect_snapshot(repo_root / "src" / "data" / "live_labs_snapshot.json")

    inv_path = repo_root / "src" / "data" / "living_lab_inventory.json"
    gh_changed: list[dict[str, Any]] = []
    if fetch_github:
        try:
            all_repos, gh_changed = fetch_github_repos_incremental(queue)
            families: dict[str, list[dict[str, Any]]] = {}
            for r in all_repos:
                fam = classify_family(r["name"])
                families.setdefault(fam, []).append({
                    "name": r["name"],
                    "url": r["url"],
                    "archived": r["isArchived"],
                    "updated_at": r["updatedAt"],
                    "pushed_at": r.get("pushedAt"),
                    "latest_release": (r.get("latestRelease") or {}).get("tagName"),
                    "language": (r.get("primaryLanguage") or {}).get("name"),
                    "description": redact_text(r.get("description") or ""),
                })
            inv = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "total_github_repos": len(all_repos),
                "family_count": len(families),
                "families": {k: sorted(v, key=lambda x: x["updated_at"], reverse=True) for k, v in sorted(families.items())},
            }
            inv_path.write_text(json.dumps(inv, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception:
            inv = json.loads(inv_path.read_text(encoding="utf-8"))
    else:
        inv = json.loads(inv_path.read_text(encoding="utf-8"))

    enqueued = 0
    # 1. Enqueue real InnerOS closure checkpoints
    bridge_res = ingest_inneros_closures(queue)
    enqueued += bridge_res["enqueued"]

    # 2. Enqueue every individual project (not just families) when new or changed
    changed_names = {r["name"].lower() for r in gh_changed}
    for fam, repos in inv.get("families", {}).items():
        for repo in repos:
            slug = repo["name"].lower().replace("_", "-")
            stamp = repo.get("pushed_at") or repo.get("updated_at") or ""
            rel = repo.get("latest_release") or ""
            existing = queue.get_published_page(slug)
            if existing and slug not in changed_names and not rel:
                continue
            payload = {
                "title": repo["name"],
                "summary": redact_text(repo.get("description") or f"InnerChispa project in family {fam}."),
                "family": fam,
                "public_url": repo["url"],
                "latest_release": rel,
            }
            res = queue.enqueue(
                event_type="release" if rel else "repo_sync",
                project_slug=slug,
                payload=payload,
                dedupe_key=f"project:{slug}:{stamp}:{rel}",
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
        content_hash = hashlib.sha256(
            json.dumps({"title": title, "summary": raw_sum, "family": family, "url": public_url}, sort_keys=True).encode()
        ).hexdigest()

        existing = queue.get_published_page(slug)
        if existing and existing["content_sha256"] == content_hash:
            return {"ok": True, "changed": False, "slug": slug, "qwen_skipped": True}

        if use_qwen:
            fiche = generate_bilingual_fiche(slug=slug, title=title, raw_summary=raw_sum, family=family)
        else:
            fiche = {"title_en": title, "title_es": title, "summary_en": raw_sum, "summary_es": raw_sum}

        return queue.upsert_published_page(
            slug=slug,
            content_sha256=content_hash,
            title_en=fiche["title_en"],
            title_es=fiche["title_es"],
            summary_en=fiche["summary_en"],
            summary_es=fiche["summary_es"],
            family=family,
            public_url=public_url,
        )

    while processed < max_process and queue.list_actionable(limit=1):
        res = queue.process_next(handle_event, defer_exceptions=(QwenUnavailableError,))
        if res.get("ok"):
            processed += 1
        elif res.get("status") == "deferred_qwen_offline":
            deferred += 1
            break
        else:
            break

    pages = queue.list_published_pages()
    out_json = repo_root / "src" / "data" / "living_lab_pages.json"
    out_json.write_text(json.dumps(pages, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    verify_directory_clean(repo_root / "src" / "data")

    return {
        "ok": True,
        "labs_count": len(snap["labs"]),
        "github_changed": len(gh_changed),
        "inneros_closures_enqueued": bridge_res["enqueued"],
        "enqueued_total": enqueued,
        "processed": processed,
        "deferred_qwen_offline": deferred,
        "published_pages_total": len(pages),
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    print(json.dumps(reconcile_once(root), indent=2))
