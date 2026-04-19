#!/usr/bin/env python3
"""
Pipeline bootstrap utility for MedBuddy backend.

Usage examples:
  python backend/scripts/pipeline_bootstrap.py init-db
  python backend/scripts/pipeline_bootstrap.py ingest-sample
  python backend/scripts/pipeline_bootstrap.py export-training --output backend/data/training_queue.jsonl
  python backend/scripts/pipeline_bootstrap.py check-foundation
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path


def _bootstrap_imports() -> None:
    src_root = Path(__file__).resolve().parents[1] / "src"
    sys.path.insert(0, str(src_root))


def _cmd_init_db() -> None:
    from services.secure_data_pipeline import SecureDataPipeline

    pipeline = SecureDataPipeline(database_url=os.getenv("MEDBUDDY_PIPELINE_DB_URL"))
    pipeline.initialize()
    print("Secure pipeline database initialized.")


def _cmd_ingest_sample() -> None:
    from services.secure_data_pipeline import SecureDataPipeline

    pipeline = SecureDataPipeline(database_url=os.getenv("MEDBUDDY_PIPELINE_DB_URL"))
    result = pipeline.ingest_app_event(
        user_id="demo-user-001",
        event_type="medication_log_submitted",
        payload={
            "medication_id": "med-abc",
            "status": "taken",
            "scheduled_time": "2026-02-22T09:00:00Z",
            "actual_time": "2026-02-22T09:01:10Z",
            "adherence_score": 0.98,
        },
        source="ios-app",
        schema_version="1.0",
    )
    print(json.dumps(result, indent=2))


def _cmd_export_training(output_path: str, limit: int) -> None:
    from services.secure_data_pipeline import SecureDataPipeline

    pipeline = SecureDataPipeline(database_url=os.getenv("MEDBUDDY_PIPELINE_DB_URL"))
    result = pipeline.export_training_queue(output_path=output_path, limit=limit)
    print(json.dumps(result, indent=2))


async def _cmd_check_foundation_async() -> None:
    from services.model_gateway import FoundationModelGateway

    gateway = FoundationModelGateway()
    status = await gateway.health()
    print(json.dumps(status, indent=2))


def _cmd_check_foundation() -> None:
    asyncio.run(_cmd_check_foundation_async())


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MedBuddy pipeline bootstrap tool")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create secure pipeline tables")
    sub.add_parser("ingest-sample", help="Insert a sample app event into secure storage")

    export = sub.add_parser("export-training", help="Export app events to JSONL training queue")
    export.add_argument("--output", default="backend/data/training_queue.jsonl")
    export.add_argument("--limit", type=int, default=1000)

    sub.add_parser("check-foundation", help="Check foundation model gateway health")
    return parser.parse_args()


def main() -> None:
    _bootstrap_imports()
    args = parse_args()

    if args.command == "init-db":
        _cmd_init_db()
        return
    if args.command == "ingest-sample":
        _cmd_ingest_sample()
        return
    if args.command == "export-training":
        _cmd_export_training(output_path=args.output, limit=args.limit)
        return
    if args.command == "check-foundation":
        _cmd_check_foundation()
        return

    raise SystemExit(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
