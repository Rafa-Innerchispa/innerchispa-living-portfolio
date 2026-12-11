"""Public sanitization gate for InnerChispa Living Lab static artifacts."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

PRIVATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_ip_192", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
    ("private_ip_10", re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")),
    ("tailscale_ip_100", re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b")),
    ("tailscale_domain", re.compile(r"[a-zA-Z0-9-]+\.ts\.net\b")),
    ("secret_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("secret_ghp", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
    ("secret_akia", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("admin_endpoint", re.compile(r"/api/(?:commerce/admin|editorial/admin|internal)/")),
)

TEXT_SUFFIXES = {".html", ".json", ".js", ".mjs", ".css", ".txt", ".xml", ".md", ".svg"}


class PublicSanitizationError(RuntimeError):
    """Raised when public build output contains forbidden private IPs, secrets, or admin paths."""


def scan_text(text: str, source_name: str = "<memory>") -> list[str]:
    findings: list[str] = []
    for label, pattern in PRIVATE_PATTERNS:
        for match in pattern.finditer(text):
            findings.append(f"{source_name}: {label} -> {match.group(0)}")
    return findings


def redact_text(text: str) -> str:
    out = text
    out = re.sub(r"https?://(?:192\.168|10|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?::\d+)?", "https://lab.innerchispa.us", out)
    out = re.sub(r"https?://[a-zA-Z0-9-]+\.ts\.net(?::\d+)?", "https://lab.innerchispa.us", out)
    out = re.sub(r"\b(?:192\.168|10|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?::\d+)?\b", "[private-node]", out)
    return out


def verify_directory_clean(root: Path, *, ignore_dirs: Iterable[str] = (".git", "node_modules")) -> None:
    ignore = set(ignore_dirs)
    all_findings: list[str] = []
    for path in root.rglob("*"):
        if any(part in ignore for part in path.parts):
            continue
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        all_findings.extend(scan_text(content, str(path.relative_to(root))))
    if all_findings:
        preview = "; ".join(all_findings[:10])
        raise PublicSanitizationError(f"Forbidden private/secret content in public output ({len(all_findings)} hits): {preview}")
