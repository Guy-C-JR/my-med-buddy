#!/usr/bin/env python3
"""
Export pill scan telemetry events from secure_pipeline.db into dataset-ready records.

This converts app ingestion events into normalized pill metadata rows that can be
fed into backend/scripts/pill_dataset_builder.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


DEFAULT_DB_URL = "sqlite:///backend/data/secure_pipeline.db"
DEFAULT_EVENT_TYPES = (
    "pill_scan_result",
    "medication_bottle_scan_result",
    "barcode_scan_result",
)


@dataclass
class ExportStats:
    scanned_rows: int = 0
    kept_rows: int = 0
    skipped_missing_required: int = 0
    skipped_json_errors: int = 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export pill scan events to dataset records")
    parser.add_argument(
        "--db-url",
        default=os.getenv("MEDBUDDY_PIPELINE_DB_URL", DEFAULT_DB_URL),
        help="Database URL (sqlite:///... supported)",
    )
    parser.add_argument(
        "--event-type",
        action="append",
        dest="event_types",
        help="Event type(s) to include (can be repeated)",
    )
    parser.add_argument(
        "--output",
        default="backend/data/pills/scan_events_compiled.json",
        help="Output JSON file path",
    )
    return parser.parse_args()


def sqlite_path_from_url(database_url: str) -> str:
    if database_url.startswith("sqlite:///"):
        return database_url.replace("sqlite:///", "", 1)
    if database_url.startswith("sqlite://"):
        return database_url.replace("sqlite://", "", 1)
    return database_url


def load_rows(db_path: str, event_types: Iterable[str]) -> List[Tuple[str, str, Any, str]]:
    placeholders = ",".join("?" for _ in event_types)
    query = f"""
    SELECT id, event_type, payload, created_at
    FROM app_data_events
    WHERE event_type IN ({placeholders})
    ORDER BY created_at DESC
    """

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(query, tuple(event_types))
        return cursor.fetchall()


def parse_payload(raw_payload: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw_payload, dict):
        return raw_payload
    if isinstance(raw_payload, str):
        try:
            parsed = json.loads(raw_payload)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def to_dataset_record(
    event_id: str,
    event_type: str,
    payload: Dict[str, Any],
    created_at: str,
) -> Optional[Dict[str, Any]]:
    medication = payload.get("medication") if isinstance(payload.get("medication"), dict) else {}
    characteristics = (
        payload.get("pill_characteristics") if isinstance(payload.get("pill_characteristics"), dict) else {}
    )

    drug_name = str(medication.get("name") or payload.get("medication_name") or "").strip()
    primary_color = str(characteristics.get("primary_color") or "").strip().lower()
    shape = str(characteristics.get("shape") or "").strip().lower()

    size_value = characteristics.get("size_mm")
    size_mm: Optional[float] = None
    if size_value is not None:
        try:
            size_mm = float(size_value)
        except Exception:
            size_mm = None

    if not drug_name or not primary_color or not shape or size_mm is None:
        return None

    record: Dict[str, Any] = {
        "ndc_code": str(medication.get("ndc_code") or "").strip(),
        "drug_name": drug_name,
        "generic_name": str(medication.get("generic_name") or "").strip(),
        "manufacturer": str(medication.get("manufacturer") or "").strip(),
        "strength": str(medication.get("strength") or "").strip(),
        "imprint": str(characteristics.get("imprint_front") or "").strip(),
        "primary_color": primary_color,
        "secondary_color": str(characteristics.get("secondary_color") or "").strip().lower(),
        "shape": shape,
        "size_mm": round(size_mm, 1),
        "image_sha256": str(payload.get("image_sha256") or "").strip(),
        "source": "ios_scan_event",
        "event_type": event_type,
        "event_id": event_id,
        "captured_at": str(payload.get("timestamp") or created_at),
    }

    if not record["imprint"]:
        record["imprint"] = str(characteristics.get("imprint_back") or "").strip()

    return record


def main() -> int:
    args = parse_args()
    event_types = tuple(args.event_types or DEFAULT_EVENT_TYPES)
    db_path = sqlite_path_from_url(args.db_url)

    if not Path(db_path).exists():
        raise SystemExit(f"Database not found: {db_path}")

    rows = load_rows(db_path=db_path, event_types=event_types)

    stats = ExportStats()
    records: List[Dict[str, Any]] = []

    for event_id, event_type, raw_payload, created_at in rows:
        stats.scanned_rows += 1
        payload = parse_payload(raw_payload)
        if payload is None:
            stats.skipped_json_errors += 1
            continue

        dataset_record = to_dataset_record(
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            created_at=created_at,
        )
        if dataset_record is None:
            stats.skipped_missing_required += 1
            continue

        records.append(dataset_record)
        stats.kept_rows += 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(records, fh, indent=2)

    summary = {
        "db_path": str(Path(db_path).resolve()),
        "output": str(output_path.resolve()),
        "event_types": list(event_types),
        "scanned_rows": stats.scanned_rows,
        "kept_rows": stats.kept_rows,
        "skipped_missing_required": stats.skipped_missing_required,
        "skipped_json_errors": stats.skipped_json_errors,
    }
    print(json.dumps(summary, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
