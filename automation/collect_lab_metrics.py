"""Deterministic live lab telemetry collector (zero LLM calls, strictly sanitized)."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sanitize_public import verify_directory_clean


def _fetch_json(url: str, timeout: int = 5) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def collect_snapshot(out_file: Path) -> dict[str, Any]:
    evo = _fetch_json("https://evolution.creatorcore.ai/api/release")
    alife_health = _fetch_json("http://127.0.0.1:8785/health")
    alife_worlds = _fetch_json("http://127.0.0.1:8785/api/public/worlds")

    worlds_summary = []
    if alife_worlds and isinstance(alife_worlds.get("worlds"), list):
        for w in alife_worlds["worlds"]:
            if w.get("active"):
                worlds_summary.append(
                    {
                        "world_id": w.get("world_id"),
                        "name": w.get("name"),
                        "tick": w.get("tick"),
                        "population": w.get("population"),
                        "max_generation": w.get("max_generation"),
                    }
                )

    snapshot = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "labs": [
            {
                "id": "inneros-evolution",
                "name": "InnerOS Evolution",
                "public_url": "https://evolution.creatorcore.ai/",
                "status": "online" if (evo and evo.get("ok")) else "offline",
                "source_sha": (evo or {}).get("source_sha", "unknown")[:12],
                "bedrock_mode": ((evo or {}).get("bedrock") or {}).get("display_mode", "STATIC"),
            },
            {
                "id": "innerspark-artificial-life-lab",
                "name": "InnerSpark Artificial Life Lab",
                "public_url": "https://lab.innerchispa.us/labs/artificial-life",
                "status": "online" if (alife_health and alife_health.get("ok")) else "static_fallback",
                "total_worlds_configured": (alife_health or {}).get("total_worlds_configured", 12),
                "total_ticks_executed": (alife_health or {}).get("total_ticks_executed", 0),
                "active_worlds": worlds_summary,
            },
            {
                "id": "creatorcore-studio",
                "name": "CreatorCore Production Studio",
                "public_url": "https://studio-privado.creatorcore.ai/",
                "status": "online_private_sso",
            },
        ],
    }

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return snapshot


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    snap = collect_snapshot(root / "src" / "data" / "live_labs_snapshot.json")
    verify_directory_clean(root / "src" / "data")
    print(json.dumps({"ok": True, "labs": len(snap["labs"])}))
