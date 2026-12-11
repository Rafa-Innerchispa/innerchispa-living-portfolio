"""Atomic Astro build, strict exit-code/hash/sanitization verification, staging publish & rollback."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sanitize_public import verify_directory_clean


def _dir_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(root))
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return manifest


def _find_npm() -> str:
    for cand in ("/home/rlopez/.local/node24/bin/npm", shutil.which("npm") or ""):
        if cand and Path(cand).exists():
            return cand
    raise FileNotFoundError("npm binary not found")


def build_and_publish_atomic(repo_root: Path, staging_base: Path) -> dict[str, Any]:
    npm_bin = _find_npm()
    env = dict(os.environ)
    npm_dir = str(Path(npm_bin).parent)
    env["PATH"] = f"{npm_dir}:{env.get('PATH', '')}"
    env.setdefault("ASTRO_SITE", "https://lab.innerchispa.us")

    # 1. Strict build (never discard stderr or ignore exit code!)
    proc = subprocess.run(
        [npm_bin, "run", "build"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Astro build failed (rc={proc.returncode}): {proc.stderr[-600:] or proc.stdout[-600:]}")

    dist_dir = repo_root / "dist"
    if not (dist_dir / "index.html").is_file():
        raise RuntimeError("Astro build produced no dist/index.html")

    # 2. Strict public sanitization gate on built output
    verify_directory_clean(dist_dir)

    # 3. Manifest & atomic release copy
    manifest = _dir_manifest(dist_dir)
    manifest_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:12]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    releases_dir = staging_base / "releases"
    releases_dir.mkdir(parents=True, exist_ok=True)
    target = releases_dir / f"{stamp}_{manifest_sha}"
    shutil.copytree(dist_dir, target)
    (target / "release_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # 4. Atomic symlink swap (preserve previous_target for instant rollback)
    current_link = staging_base / "current"
    prev_link = staging_base / "previous"
    if current_link.is_symlink():
        old_target = current_link.resolve()
        tmp_prev = staging_base / ".previous_tmp"
        if tmp_prev.exists() or tmp_prev.is_symlink():
            tmp_prev.unlink()
        tmp_prev.symlink_to(old_target)
        tmp_prev.replace(prev_link)

    tmp_cur = staging_base / ".current_tmp"
    if tmp_cur.exists() or tmp_cur.is_symlink():
        tmp_cur.unlink()
    tmp_cur.symlink_to(target)
    tmp_cur.replace(current_link)

    return {
        "ok": True,
        "release_dir": str(target),
        "current_symlink": str(current_link),
        "file_count": len(manifest),
        "manifest_sha256": manifest_sha,
    }


def rollback_atomic(staging_base: Path) -> dict[str, Any]:
    current_link = staging_base / "current"
    prev_link = staging_base / "previous"
    if not prev_link.is_symlink():
        raise RuntimeError("No previous release available for rollback")
    prev_target = prev_link.resolve()
    if not (prev_target / "index.html").is_file():
        raise RuntimeError(f"Previous release invalid: {prev_target}")
    tmp_cur = staging_base / ".current_tmp"
    if tmp_cur.exists() or tmp_cur.is_symlink():
        tmp_cur.unlink()
    tmp_cur.symlink_to(prev_target)
    tmp_cur.replace(current_link)
    return {"ok": True, "rolled_back_to": str(prev_target)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--staging-base", default="/home/rlopez/projects/innerchispa-living-portfolio/var/staging")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    base = Path(args.staging_base)
    if args.rollback:
        print(json.dumps(rollback_atomic(base), indent=2))
    else:
        print(json.dumps(build_and_publish_atomic(root, base), indent=2))
