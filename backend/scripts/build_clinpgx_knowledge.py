#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
WORKSPACE_ROOT = ROOT.parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.clinpgx_service import ClinPgxService


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def combine_jsonl(base_path: Path, extra_path: Path, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as out_handle:
        if base_path.exists():
            out_handle.write(base_path.read_text(encoding="utf-8"))
            if base_path.stat().st_size > 0 and not base_path.read_text(encoding="utf-8").endswith("\n"):
                out_handle.write("\n")
        if extra_path.exists():
            extra_text = extra_path.read_text(encoding="utf-8")
            out_handle.write(extra_text)
            if extra_text and not extra_text.endswith("\n"):
                out_handle.write("\n")


def main() -> int:
    service = ClinPgxService()
    snapshot_path = WORKSPACE_ROOT / "data" / "processed" / "clinpgx_guidelines.json"
    pack_path = ROOT / "data" / "knowledge_packs" / "clinpgx_guidelines_pack_v1.jsonl"
    training_path = WORKSPACE_ROOT / "data" / "processed" / "training_data_clinpgx_guidelines.jsonl"
    combined_training_path = WORKSPACE_ROOT / "data" / "processed" / "training_data_comprehensive_plus_clinpgx.jsonl"
    comprehensive_training_path = WORKSPACE_ROOT / "data" / "processed" / "training_data_comprehensive.jsonl"

    snapshot_path = service.export_snapshot(snapshot_path)
    pack_rows = service.build_knowledge_pack_records(include_provisional=True)
    training_rows = service.build_training_samples(include_provisional=True)

    write_jsonl(pack_path, pack_rows)
    write_jsonl(training_path, training_rows)
    combine_jsonl(comprehensive_training_path, training_path, combined_training_path)

    status = service.status()
    print("ClinPGx build complete")
    print(f"Snapshot: {snapshot_path}")
    print(f"Knowledge pack: {pack_path}")
    print(f"Training JSONL: {training_path}")
    print(f"Combined training JSONL: {combined_training_path}")
    print(
        "Counts:",
        json.dumps(
            {
                "entry_count": status["entry_count"],
                "published_count": status["published_count"],
                "provisional_count": status["provisional_count"],
                "knowledge_pack_rows": len(pack_rows),
                "training_rows": len(training_rows),
            },
            indent=2,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
