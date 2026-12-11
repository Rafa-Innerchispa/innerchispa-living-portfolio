# InnerChispa Living Lab — Autonomous Portfolio V2

**Branch:** `feat/living-lab-autonomous-v2`  
**Proposed Isolated Domain:** `https://lab.innerchispa.us/` (never touches `innerchispa.us` commercial / Commerce / Stripe).

## 1. Inventory & Canonical Families
- **83** GitHub repositories audited and grouped into **12** canonical families in `src/data/living_lab_inventory.json`.
- **Live Observatories integrated (read-only telemetry, zero simulation resets):**
  - `InnerOS Evolution` (`https://evolution.creatorcore.ai/`, local `:8786`)
  - `InnerSpark Artificial Life Lab` (local `:8785`, 12 worlds configured, >1.42M ticks)
  - `CreatorCore Production Studio` (`https://studio-privado.creatorcore.ai/`, local `:8767`)

## 2. Durable Automation & Sanitization
- `automation/living_lab_queue.py`: SQLite durable queue (`var/living_lab_automation.db`) with `dedupe_key` deduplication, bounded retries (`max_attempts=3`), and `audit_runs` traceability.
- `automation/qwen_fiche_generator.py`: On-demand bilingual (`en`/`es`) fiche generation via local Qwen AMD (`http://127.0.0.1:18000/v1/chat/completions`), invoked **only** when content hash changes; defers cleanly (`deferred_qwen_offline`) if Qwen is offline.
- `automation/collect_lab_metrics.py`: Deterministic telemetry collector (zero LLM calls).
- `automation/sanitize_public.py`: Blocks private IPs (`192.168.*`, `10.*`, `100.64-127.*`), `.ts.net` hostnames, secrets, and admin endpoints from `src/data/` and `dist/`.
- `automation/reconcile_nightly.py` + `deploy/systemd/living-lab-reconcile.timer`: Nightly reconciliation.

## 3. Atomic Build, Staging & Rollback
- `automation/publish_atomic.py`: Fixes the silent `DEVNULL` false positives from the legacy `web_content_manager.py` auto-rebuild by enforcing `returncode == 0`, public sanitization, SHA-256 `release_manifest.json`, atomic `current` / `previous` symlink swap, and `--rollback`.
- `deploy/systemd/living-lab-local.service`: Local static staging on `http://127.0.0.1:4321/`.
- `deploy/sftp_publish_lab.sh`: Isolated SFTP deploy/rollback to `public_html/lab.innerchispa.us` (pending DNS/owner authorization).

## 4. Handoff Scope for Codex
Codex should perform **visual polish only** on:
- `src/pages/laboratorios.astro`
- `src/components/LabCard.astro`
- `src/components/ProjectFamilyGrid.astro`
Do not alter `automation/`, `var/`, `deploy/sftp_publish_lab.sh`, or any commercial `innerchispa.us` files.
