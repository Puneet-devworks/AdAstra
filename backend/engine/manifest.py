"""Deterministic SHA-256 dataset, code, and configuration manifest for resume invalidation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


ENGINE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ENGINE_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
DATASET_DIR = REPO_ROOT / "demo"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_dataset_and_code_manifest(
    dataset_dir: Path | None = None,
    code_dir: Path | None = None,
) -> dict[str, Any]:
    """Compute SHA-256 fingerprints once per execution using stable relative paths.

    Excludes generated outputs, caches, traces, credentials, timestamps, and absolute paths.
    """
    ds_dir = dataset_dir or DATASET_DIR
    cd_dir = code_dir or ENGINE_DIR

    files: dict[str, str] = {}

    # 1. Dataset inputs (CSVs, briefs, SQLite DBs, media assets)
    for rel_glob in (
        "marketing_requests.csv",
        "sample_marketing_requests.csv",
        "output_json.md",
        "campaign_briefs/*.md",
        "*.sqlite",
        "media/**/*",
    ):
        for p in sorted(ds_dir.glob(rel_glob)):
            if p.is_file():
                rel = f"dataset/{p.relative_to(ds_dir).as_posix()}"
                files[rel] = _sha256_file(p)

    # 2. Code, prompts, schemas, and dependencies (exclude .env, cache, traces, __pycache__, tests)
    for rel_glob in ("*.py", "evaluation/*.py", "requirements.txt"):
        for p in sorted(cd_dir.glob(rel_glob)):
            if p.is_file() and p.name != ".env":
                rel = f"code/{p.relative_to(cd_dir).as_posix()}"
                files[rel] = _sha256_file(p)

    h = hashlib.sha256()
    for rel in sorted(files.keys()):
        h.update(rel.encode("utf-8"))
        h.update(b":")
        h.update(files[rel].encode("utf-8"))
        h.update(b"\n")

    return {
        "manifest_sha256": h.hexdigest(),
        "file_count": len(files),
        "files": files,
    }


def compute_dataset_sha256(dataset_dir: Path | None = None) -> str:
    """Compute SHA-256 digest over dataset/ files only, to verify dataset immutability across code versions."""
    ds_dir = dataset_dir or DATASET_DIR
    ds_files: dict[str, str] = {}
    for rel_glob in (
        "marketing_requests.csv",
        "sample_marketing_requests.csv",
        "output_json.md",
        "campaign_briefs/*.md",
        "*.sqlite",
        "media/**/*",
    ):
        for p in sorted(ds_dir.glob(rel_glob)):
            if p.is_file():
                rel = f"dataset/{p.relative_to(ds_dir).as_posix()}"
                ds_files[rel] = _sha256_file(p)
    h = hashlib.sha256()
    for rel in sorted(ds_files):
        h.update(f"{rel}:{ds_files[rel]}\n".encode("utf-8"))
    return h.hexdigest()
