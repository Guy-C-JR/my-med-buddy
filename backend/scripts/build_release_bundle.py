#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Artifact:
    src: Path
    dst_rel: Path
    required: bool


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Package release verification artifacts.")
    parser.add_argument(
        "--bundle-root",
        default="release_bundles",
        help="Directory under backend root where bundles are created.",
    )
    parser.add_argument(
        "--name",
        default=f"release_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
        help="Bundle folder name.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    backend_root = Path(__file__).resolve().parents[1]
    project_root = backend_root.parent
    bundle_dir = backend_root / args.bundle_root / args.name

    if bundle_dir.exists():
        print(f"[ERROR] Bundle path already exists: {bundle_dir}", file=sys.stderr)
        sys.exit(2)

    artifacts: list[Artifact] = [
        Artifact(backend_root / "eval_results/release_eve_smoke.json", Path("backend/eval_results/release_eve_smoke.json"), True),
        Artifact(backend_root / "eval_results/release_eve_smoke_layman.json", Path("backend/eval_results/release_eve_smoke_layman.json"), True),
        Artifact(backend_root / "eval_results/release_eve_eval.json", Path("backend/eval_results/release_eve_eval.json"), True),
        Artifact(backend_root / "eval_results/release_eve_eval_summary.json", Path("backend/eval_results/release_eve_eval_summary.json"), True),
        Artifact(backend_root / "eval/eve_clinical_smoketests.jsonl", Path("backend/eval/eve_clinical_smoketests.jsonl"), True),
        Artifact(backend_root / "eval/eve_eval.jsonl", Path("backend/eval/eve_eval.jsonl"), True),
        Artifact(backend_root / "scripts/run_release_verification.py", Path("backend/scripts/run_release_verification.py"), True),
        Artifact(backend_root / "scripts/run_eve_clinical_smoketests.py", Path("backend/scripts/run_eve_clinical_smoketests.py"), True),
        Artifact(backend_root / "scripts/run_eve_eval.py", Path("backend/scripts/run_eve_eval.py"), True),
        Artifact(backend_root / "src/agent/eve_agent.py", Path("backend/src/agent/eve_agent.py"), True),
        Artifact(backend_root / "src/safety/clinical_policy.py", Path("backend/src/safety/clinical_policy.py"), True),
        Artifact(backend_root / "Makefile", Path("backend/Makefile"), True),
        Artifact(project_root / "docs/WHY_EVE_AND_RETRAINING.md", Path("docs/WHY_EVE_AND_RETRAINING.md"), True),
        Artifact(project_root / "docs/TESTING_EVE_QUICKSTART.md", Path("docs/TESTING_EVE_QUICKSTART.md"), True),
        Artifact(backend_root / "eval_results/eve_clinical_smoketests.json", Path("backend/eval_results/eve_clinical_smoketests.json"), False),
        Artifact(backend_root / "eval_results/eve_clinical_smoketests_layman.json", Path("backend/eval_results/eve_clinical_smoketests_layman.json"), False),
        Artifact(backend_root / "eval_results/eve_baseline_after_patch.json", Path("backend/eval_results/eve_baseline_after_patch.json"), False),
        Artifact(backend_root / "eval_results/eve_baseline_after_patch_summary.json", Path("backend/eval_results/eve_baseline_after_patch_summary.json"), False),
    ]

    missing_required = [str(a.src) for a in artifacts if a.required and not a.src.exists()]
    if missing_required:
        print("[ERROR] Missing required release artifacts:", file=sys.stderr)
        for item in missing_required:
            print(f"  - {item}", file=sys.stderr)
        print("[HINT] Run: make release-verify", file=sys.stderr)
        sys.exit(1)

    manifest_items: list[dict[str, object]] = []
    copied = 0
    skipped_optional = 0

    for artifact in artifacts:
        if not artifact.src.exists():
            skipped_optional += 1
            continue
        dst = bundle_dir / artifact.dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(artifact.src, dst)
        copied += 1
        manifest_items.append(
            {
                "source": str(artifact.src),
                "bundle_path": str(artifact.dst_rel),
                "bytes": dst.stat().st_size,
                "sha256": sha256_file(dst),
            }
        )

    summary = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "bundle_dir": str(bundle_dir),
        "copied_files": copied,
        "skipped_optional_files": skipped_optional,
        "artifacts": manifest_items,
    }
    summary_path = bundle_dir / "BUNDLE_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(f"Bundle created: {bundle_dir}")
    print(f"Summary: {summary_path}")
    print(f"Files copied: {copied} (optional skipped: {skipped_optional})")


if __name__ == "__main__":
    main()
