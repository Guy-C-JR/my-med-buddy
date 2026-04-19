#!/usr/bin/env python3
"""
Build a unified pill-recognition dataset for MedBuddy.

This script compiles pill metadata from JSON/JSONL/CSV sources, normalizes fields,
deduplicates records, creates train/val/test splits, and emits a QA report.

Usage examples:
  python backend/scripts/pill_dataset_builder.py --include-service-sample
  python backend/scripts/pill_dataset_builder.py \
      --input backend/data/sources/pills_a.json \
      --input backend/data/sources/pills_b.csv \
      --output-dir backend/data/pills \
      --train-ratio 0.80 --val-ratio 0.10 --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


SCHEMA_VERSION = "1.0"

BOOTSTRAP_SAMPLE_ROWS: List[Dict[str, Any]] = [
    {
        "ndc_code": "00071-0155-23",
        "drug_name": "Lisinopril",
        "generic_name": "lisinopril",
        "manufacturer": "Pfizer",
        "strength": "10 mg",
        "primary_color": "pink",
        "shape": "round",
        "size_mm": 8.0,
        "imprint": "PD 155",
        "dea_schedule": None,
    },
    {
        "ndc_code": "00093-7180-01",
        "drug_name": "Metformin HCl",
        "generic_name": "metformin hydrochloride",
        "manufacturer": "Teva",
        "strength": "500 mg",
        "primary_color": "white",
        "shape": "round",
        "size_mm": 11.0,
        "imprint": "93 7180",
        "dea_schedule": None,
    },
    {
        "ndc_code": "00591-5660-01",
        "drug_name": "Atorvastatin Calcium",
        "generic_name": "atorvastatin",
        "manufacturer": "Watson",
        "strength": "20 mg",
        "primary_color": "white",
        "shape": "oval",
        "size_mm": 12.0,
        "imprint": "PD 156 20",
        "dea_schedule": None,
    },
    {
        "ndc_code": "00074-3799-13",
        "drug_name": "Norco",
        "generic_name": "hydrocodone bitartrate and acetaminophen",
        "manufacturer": "AbbVie",
        "strength": "5-325 mg",
        "primary_color": "white",
        "shape": "oblong",
        "size_mm": 14.0,
        "imprint": "M365",
        "dea_schedule": "II",
    },
    {
        "ndc_code": "00378-1800-01",
        "drug_name": "Alprazolam",
        "generic_name": "alprazolam",
        "manufacturer": "Mylan",
        "strength": "0.5 mg",
        "primary_color": "orange",
        "shape": "oval",
        "size_mm": 9.0,
        "imprint": "MYLAN A3",
        "dea_schedule": "IV",
    },
    {
        "ndc_code": "68180-0757-01",
        "drug_name": "Amlodipine Besylate",
        "generic_name": "amlodipine",
        "manufacturer": "Lupin",
        "strength": "5 mg",
        "primary_color": "white",
        "shape": "round",
        "size_mm": 7.0,
        "imprint": "LU E12",
        "dea_schedule": None,
    },
    {
        "ndc_code": "00093-5057-01",
        "drug_name": "Omeprazole",
        "generic_name": "omeprazole",
        "manufacturer": "Teva",
        "strength": "20 mg",
        "primary_color": "purple",
        "shape": "capsule",
        "size_mm": 19.0,
        "imprint": "TEVA 5057",
        "dea_schedule": None,
    },
    {
        "ndc_code": "00179-1123-20",
        "drug_name": "Levothyroxine Sodium",
        "generic_name": "levothyroxine",
        "manufacturer": "Kaiser",
        "strength": "50 mcg",
        "primary_color": "white",
        "shape": "round",
        "size_mm": 6.0,
        "imprint": "M L 5",
        "dea_schedule": None,
    },
    {
        "ndc_code": "68462-0254-29",
        "drug_name": "Gabapentin",
        "generic_name": "gabapentin",
        "manufacturer": "Glenmark",
        "strength": "300 mg",
        "primary_color": "yellow",
        "shape": "capsule",
        "size_mm": 21.0,
        "imprint": "IG321",
        "dea_schedule": None,
    },
    {
        "ndc_code": "31722-0210-10",
        "drug_name": "Clopidogrel",
        "generic_name": "clopidogrel",
        "manufacturer": "Camber",
        "strength": "75 mg",
        "primary_color": "pink",
        "shape": "round",
        "size_mm": 9.0,
        "imprint": "C 75",
        "dea_schedule": None,
    },
]

REQUIRED_FIELDS = ("drug_name", "primary_color", "shape", "size_mm")
OPTIONAL_FIELDS = (
    "ndc_code",
    "generic_name",
    "manufacturer",
    "strength",
    "imprint",
    "secondary_color",
    "image_url",
    "dea_schedule",
)

FIELD_ALIASES: Dict[str, Sequence[str]] = {
    "ndc_code": ("ndc_code", "ndc", "ndc11", "ndc_11"),
    "drug_name": ("drug_name", "name", "brand_name", "medication_name"),
    "generic_name": ("generic_name", "generic", "ingredient_name"),
    "manufacturer": ("manufacturer", "labeler", "maker"),
    "strength": ("strength", "dosage", "dose"),
    "imprint": ("imprint", "imprint_front", "imprint_code", "imprint_text"),
    "primary_color": ("primary_color", "color", "pill_color"),
    "secondary_color": ("secondary_color", "color_2", "secondaryColor"),
    "shape": ("shape", "pill_shape"),
    "size_mm": ("size_mm", "diameter_mm", "length_mm", "size"),
    "image_url": ("image_url", "image", "photo_url", "url"),
    "dea_schedule": ("dea_schedule", "schedule"),
}


def _bootstrap_imports() -> None:
    src_root = Path(__file__).resolve().parents[1] / "src"
    sys.path.insert(0, str(src_root))


def _pick(raw: Dict[str, Any], aliases: Sequence[str]) -> Optional[Any]:
    for key in aliases:
        if key in raw and raw[key] not in (None, ""):
            return raw[key]
    return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _text_lower(value: Any) -> str:
    return _text(value).lower()


def _parse_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        cleaned = _text(value).lower().replace("mm", "").strip()
        return round(float(cleaned), 1)
    except Exception:
        return None


def _imprint_key(value: str) -> str:
    return "".join(ch for ch in value.upper() if ch.isalnum())


def _record_quality(record: Dict[str, Any]) -> float:
    score = 0.0
    if record.get("imprint"):
        score += 3.0
    if record.get("ndc_code"):
        score += 2.0
    if record.get("strength"):
        score += 1.0
    if record.get("manufacturer"):
        score += 1.0
    if record.get("generic_name"):
        score += 1.0
    if record.get("image_url"):
        score += 2.0
    if record.get("secondary_color"):
        score += 0.5
    if record.get("dea_schedule"):
        score += 0.5
    return score


def _dedupe_key(record: Dict[str, Any]) -> str:
    return "|".join(
        [
            _text_lower(record.get("ndc_code")),
            _imprint_key(_text(record.get("imprint"))),
            _text_lower(record.get("shape")),
            _text_lower(record.get("primary_color")),
            f"{float(record.get('size_mm', 0.0)):.1f}",
            _text_lower(record.get("strength")),
            _text_lower(record.get("drug_name")),
        ]
    )


def _normalize_record(raw: Dict[str, Any], source_name: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    record: Dict[str, Any] = {
        "ndc_code": _text(_pick(raw, FIELD_ALIASES["ndc_code"])),
        "drug_name": _text(_pick(raw, FIELD_ALIASES["drug_name"])),
        "generic_name": _text(_pick(raw, FIELD_ALIASES["generic_name"])),
        "manufacturer": _text(_pick(raw, FIELD_ALIASES["manufacturer"])),
        "strength": _text(_pick(raw, FIELD_ALIASES["strength"])),
        "imprint": _text(_pick(raw, FIELD_ALIASES["imprint"])),
        "primary_color": _text_lower(_pick(raw, FIELD_ALIASES["primary_color"])),
        "secondary_color": _text_lower(_pick(raw, FIELD_ALIASES["secondary_color"])),
        "shape": _text_lower(_pick(raw, FIELD_ALIASES["shape"])),
        "image_url": _text(_pick(raw, FIELD_ALIASES["image_url"])),
        "dea_schedule": _text(_pick(raw, FIELD_ALIASES["dea_schedule"])),
        "source": source_name,
    }

    size_mm = _parse_float(_pick(raw, FIELD_ALIASES["size_mm"]))
    if size_mm is None:
        return None, "size_mm_missing_or_invalid"
    record["size_mm"] = size_mm

    missing_required: List[str] = []
    for field in REQUIRED_FIELDS:
        value = record.get(field)
        if value in ("", None):
            missing_required.append(field)
    if missing_required:
        return None, f"missing_required:{','.join(missing_required)}"

    if record["secondary_color"] == record["primary_color"]:
        record["secondary_color"] = ""

    record["quality_score"] = _record_quality(record)
    return record, None


def _load_json_records(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("pills", "records", "data", "items"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [item for item in candidate if isinstance(item, dict)]
    return []


def _load_jsonl_records(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                rows.append(parsed)
    return rows


def _load_csv_records(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(dict(row))
    return rows


def _load_records_from_path(path: Path) -> List[Dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _load_json_records(path)
    if suffix == ".jsonl":
        return _load_jsonl_records(path)
    if suffix == ".csv":
        return _load_csv_records(path)
    raise ValueError(f"Unsupported input format: {path}")


def _load_service_sample_records() -> List[Dict[str, Any]]:
    try:
        _bootstrap_imports()
        from services.pill_identification_service import PillDatabase

        # Uses embedded sample rows only as a dev bootstrap.
        return PillDatabase(database_path=None).pills
    except Exception as exc:
        print(
            f"[pill_dataset_builder] Falling back to embedded bootstrap rows "
            f"because service import failed: {exc}",
            file=sys.stderr,
        )
        return list(BOOTSTRAP_SAMPLE_ROWS)


def _make_manifest(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    manifest: List[Dict[str, Any]] = []
    for idx, record in enumerate(records):
        manifest.append(
            {
                "record_id": f"pill_{idx:07d}",
                "label": f"{record['drug_name']}|{record.get('strength', '')}".strip("|"),
                "imprint_normalized": _imprint_key(record.get("imprint", "")),
                **record,
            }
        )
    return manifest


def _split_records(
    records: List[Dict[str, Any]],
    train_ratio: float,
    val_ratio: float,
    seed: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    shuffled = list(records)
    random.Random(seed).shuffle(shuffled)

    n_total = len(shuffled)
    n_train = int(n_total * train_ratio)
    n_val = int(n_total * val_ratio)
    n_test = max(0, n_total - n_train - n_val)

    # Ensure all splits exist for non-trivial datasets.
    if n_total >= 3:
        if n_train == 0:
            n_train = 1
        if n_val == 0:
            n_val = 1
        n_test = max(1, n_total - n_train - n_val)
        if n_train + n_val + n_test > n_total:
            n_train = max(1, n_train - 1)

    train = shuffled[:n_train]
    val = shuffled[n_train:n_train + n_val]
    test = shuffled[n_train + n_val:n_train + n_val + n_test]
    return train, val, test


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=True)


def _write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build MedBuddy pill-recognition dataset")
    parser.add_argument("--input", action="append", default=[], help="Input JSON/JSONL/CSV file (repeatable)")
    parser.add_argument("--include-service-sample", action="store_true", help="Include embedded sample dataset")
    parser.add_argument("--output-dir", default="backend/data/pills", help="Output directory")
    parser.add_argument("--train-ratio", type=float, default=0.80, help="Train split ratio")
    parser.add_argument("--val-ratio", type=float, default=0.10, help="Validation split ratio")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for split")
    parser.add_argument("--min-quality", type=float, default=0.0, help="Drop rows below quality score")
    parser.add_argument("--strict", action="store_true", help="Fail on dropped/invalid records")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.train_ratio <= 0 or args.val_ratio < 0 or args.train_ratio + args.val_ratio >= 1.0:
        raise SystemExit("Invalid split ratios: require train_ratio > 0, val_ratio >= 0, and train+val < 1.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    raw_records: List[Tuple[Dict[str, Any], str]] = []
    source_files: List[str] = []

    for input_path in args.input:
        path = Path(input_path)
        if not path.exists():
            raise SystemExit(f"Input file not found: {path}")
        source_files.append(str(path))
        for record in _load_records_from_path(path):
            raw_records.append((record, str(path.name)))

    if args.include_service_sample:
        for record in _load_service_sample_records():
            raw_records.append((record, "embedded_service_sample"))
        source_files.append("embedded_service_sample")

    parse_errors = 0
    missing_required = 0
    dropped_low_quality = 0
    normalized: List[Dict[str, Any]] = []

    for raw, source_name in raw_records:
        normalized_record, error = _normalize_record(raw, source_name=source_name)
        if error:
            if error.startswith("missing_required"):
                missing_required += 1
            else:
                parse_errors += 1
            continue
        if float(normalized_record.get("quality_score", 0.0)) < args.min_quality:
            dropped_low_quality += 1
            continue
        normalized.append(normalized_record)

    # Deduplicate and keep highest-quality representation.
    deduped_by_key: Dict[str, Dict[str, Any]] = {}
    for record in normalized:
        key = _dedupe_key(record)
        existing = deduped_by_key.get(key)
        if existing is None or record["quality_score"] > existing["quality_score"]:
            deduped_by_key[key] = record

    deduped = list(deduped_by_key.values())
    deduped.sort(key=lambda row: (row["drug_name"].lower(), row["strength"].lower(), row["imprint"].lower()))
    duplicates_removed = len(normalized) - len(deduped)

    manifest = _make_manifest(deduped)
    train, val, test = _split_records(manifest, args.train_ratio, args.val_ratio, args.seed)

    generated_at = datetime.now(timezone.utc).isoformat()
    master_payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "pill_count": len(deduped),
        "pills": deduped,
    }
    _write_json(output_dir / "pills_master.json", master_payload)
    _write_jsonl(output_dir / "manifest.jsonl", manifest)
    _write_jsonl(output_dir / "splits" / "train.jsonl", train)
    _write_jsonl(output_dir / "splits" / "val.jsonl", val)
    _write_jsonl(output_dir / "splits" / "test.jsonl", test)

    color_distribution = Counter(row["primary_color"] for row in deduped if row["primary_color"])
    shape_distribution = Counter(row["shape"] for row in deduped if row["shape"])
    with_imprint = sum(1 for row in deduped if row.get("imprint"))
    with_image = sum(1 for row in deduped if row.get("image_url"))

    qa_report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "source_files": source_files,
        "input_record_count": len(raw_records),
        "normalized_record_count": len(normalized),
        "output_record_count": len(deduped),
        "duplicates_removed": duplicates_removed,
        "dropped_missing_required": missing_required,
        "dropped_parse_errors": parse_errors,
        "dropped_low_quality": dropped_low_quality,
        "coverage": {
            "imprint_coverage_pct": round((with_imprint / len(deduped) * 100.0), 2) if deduped else 0.0,
            "image_url_coverage_pct": round((with_image / len(deduped) * 100.0), 2) if deduped else 0.0,
        },
        "distribution": {
            "colors": dict(color_distribution.most_common()),
            "shapes": dict(shape_distribution.most_common()),
        },
        "splits": {
            "train": len(train),
            "val": len(val),
            "test": len(test),
        },
    }
    _write_json(output_dir / "qa_report.json", qa_report)

    print(json.dumps(qa_report, indent=2))

    if args.strict and (missing_required > 0 or parse_errors > 0):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
