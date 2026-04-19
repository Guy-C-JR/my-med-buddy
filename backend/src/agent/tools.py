from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any


_MED_ALIAS_MAP = {
    "wortherin": "warfarin",
    "warferin": "warfarin",
    "rtherin": "warfarin",
    "ibuprophen": "ibuprofen",
    "asprin": "aspirin",
    "asparin": "aspirin",
    "statin": "statin_class",
    "statins": "statin_class",
    "statinclass": "statin_class",
    "lisinapril": "lisinopril",
}

_STATIN_CLASS_MEMBERS = {
    "atorvastatin",
    "simvastatin",
    "rosuvastatin",
    "pravastatin",
    "lovastatin",
    "fluvastatin",
    "pitavastatin",
    "statin_class",
}


def _seed_core_ddi_pairs(table: dict[tuple[str, str], dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Ensure a minimal deterministic safety floor for common high-signal pairs."""
    table.setdefault(
        tuple(sorted(["warfarin", "aspirin"])),
        {
            "severity": "major",
            "mechanism": "Increased bleeding risk due to additive antithrombotic effect.",
            "recommendation": "Consult clinician/pharmacist before combining.",
            "source_id": "ddi_table_core_v1",
        },
    )
    table.setdefault(
        tuple(sorted(["clopidogrel", "aspirin"])),
        {
            "severity": "major",
            "mechanism": "Dual antiplatelet effect can increase bleeding risk.",
            "recommendation": "Use only under clinician guidance with bleeding-risk monitoring.",
            "source_id": "ddi_table_core_v1",
        },
    )
    table.setdefault(
        tuple(sorted(["statin_class", "alcohol"])),
        {
            "severity": "moderate",
            "mechanism": "Alcohol can increase liver and muscle adverse-effect risk when combined with statins, especially with heavier intake.",
            "recommendation": "Limit alcohol and discuss safe intake with your clinician, especially if you have liver disease or muscle symptoms.",
            "source_id": "ddi_table_core_v1",
        },
    )
    return table


def _norm_med(name: str) -> str:
    raw = unicodedata.normalize("NFKD", (name or ""))
    raw = raw.encode("ascii", "ignore").decode("ascii").lower().strip()
    compact = re.sub(r"[^a-z0-9]+", "", raw)
    if not compact:
        return ""
    return _MED_ALIAS_MAP.get(compact, compact)


@lru_cache(maxsize=1)
def load_ddi_table() -> dict[tuple[str, str], dict[str, Any]]:
    """Load a lightweight deterministic DDI table from processed data if present."""
    table: dict[tuple[str, str], dict[str, Any]] = {}

    configured_path = os.getenv("EVE_DDI_TABLE_PATH")
    if configured_path:
        path = Path(configured_path)
    else:
        module_path = Path(__file__).resolve()
        backend_root = module_path.parent.parent.parent
        workspace_root = backend_root.parent
        candidates = [
            workspace_root / "data/processed/drug_interactions.json",
            backend_root / "data/processed/drug_interactions.json",
            Path("data/processed/drug_interactions.json"),
            Path("backend/data/processed/drug_interactions.json"),
        ]
        path = next((p for p in candidates if p.exists()), candidates[0])
    max_rows = int(os.getenv("EVE_DDI_MAX_ROWS", "0"))

    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for idx, row in enumerate(data):
                    if max_rows > 0 and idx >= max_rows:
                        break
                    if not isinstance(row, dict):
                        continue
                    drug_a_raw = row.get("drug_a") or row.get("drug1") or row.get("drug1_name")
                    drug_b_raw = row.get("drug_b") or row.get("drug2") or row.get("drug2_name")

                    if isinstance(drug_a_raw, dict):
                        drug_a = _norm_med(str(drug_a_raw.get("name") or ""))
                    else:
                        drug_a = _norm_med(str(drug_a_raw or ""))
                    if isinstance(drug_b_raw, dict):
                        drug_b = _norm_med(str(drug_b_raw.get("name") or ""))
                    else:
                        drug_b = _norm_med(str(drug_b_raw or ""))

                    if not drug_a or not drug_b:
                        continue

                    key = tuple(sorted([drug_a, drug_b]))
                    table[key] = {
                        "severity": str(row.get("severity") or "moderate").lower(),
                        "mechanism": str(row.get("mechanism") or "Potential interaction").strip(),
                        "recommendation": "Consult clinician/pharmacist before combining.",
                        "source_id": "ddi_table_v3",
                    }
        except Exception:
            table = {}

    if table:
        return _seed_core_ddi_pairs(table)

    # Minimal deterministic fallback table.
    return _seed_core_ddi_pairs({
        tuple(sorted(["warfarin", "aspirin"])): {
            "severity": "major",
            "mechanism": "Increased bleeding risk due to additive antithrombotic effect.",
            "recommendation": "Consult clinician/pharmacist before combining.",
            "source_id": "ddi_table_stub_v1",
        },
        tuple(sorted(["simvastatin", "grapefruit"])): {
            "severity": "major",
            "mechanism": "Increased statin exposure due to CYP3A4 inhibition.",
            "recommendation": "Avoid grapefruit unless clinician confirms safety.",
            "source_id": "ddi_table_stub_v1",
        },
    })


def ddi_check(med_a: str, med_b: str, ddi_table: dict[tuple[str, str], dict[str, Any]] | None = None) -> dict[str, Any]:
    table = ddi_table or load_ddi_table()
    a_norm = _norm_med(med_a)
    b_norm = _norm_med(med_b)
    key = tuple(sorted([a_norm, b_norm]))

    # Handle statin class guidance when specific statin + alcohol is requested.
    class_key = tuple(sorted(["statin_class", "alcohol"]))
    if key not in table and class_key in table:
        if (a_norm == "alcohol" and b_norm in _STATIN_CLASS_MEMBERS) or (
            b_norm == "alcohol" and a_norm in _STATIN_CLASS_MEMBERS
        ):
            row = table[class_key]
            return {
                "found": True,
                "drug_a": med_a,
                "drug_b": med_b,
                "severity": row.get("severity", "moderate"),
                "mechanism": row.get("mechanism", "Potential interaction."),
                "recommendation": row.get("recommendation", "Consult clinician/pharmacist."),
                "source_id": row.get("source_id", "ddi_table_core_v1"),
            }

    if key not in table:
        return {
            "found": False,
            "drug_a": med_a,
            "drug_b": med_b,
            "severity": "unknown",
            "mechanism": "No deterministic interaction found in local curated table.",
            "recommendation": "Consult clinician/pharmacist for individualized advice.",
            "source_id": "ddi_table_v3",
        }

    row = table[key]
    return {
        "found": True,
        "drug_a": med_a,
        "drug_b": med_b,
        "severity": row.get("severity", "moderate"),
        "mechanism": row.get("mechanism", "Potential interaction."),
        "recommendation": row.get("recommendation", "Consult clinician/pharmacist."),
        "source_id": row.get("source_id", "ddi_table_v3"),
    }


def med_list_duplicate_therapy(med_list: list[str]) -> list[dict[str, Any]]:
    seen: dict[str, int] = {}
    for med in med_list:
        key = _norm_med(med)
        if not key:
            continue
        seen[key] = seen.get(key, 0) + 1

    duplicates: list[dict[str, Any]] = []
    for med, count in seen.items():
        if count > 1:
            duplicates.append(
                {
                    "medication": med,
                    "count": count,
                    "flag": "duplicate_therapy",
                }
            )
    return duplicates


def contraindication_flags(med_list: list[str]) -> list[dict[str, Any]]:
    """
    Minimal contraindication flag scaffold.
    TODO: Replace with curated contraindication dataset integration.
    """
    meds = {_norm_med(m) for m in med_list if _norm_med(m)}
    flags: list[dict[str, Any]] = []
    if "warfarin" in meds and "ibuprofen" in meds:
        flags.append(
            {
                "pair": ["warfarin", "ibuprofen"],
                "severity": "major",
                "reason": "Potential elevated bleeding risk.",
                "source_id": "contra_stub_v1",
            }
        )
    return flags


def schedule_action(action: str, when_iso: str) -> dict[str, Any]:
    return {
        "action": action,
        "scheduled_for": when_iso,
        "created_at": datetime.utcnow().isoformat(),
        "status": "queued",
        "integration": "local_stub",
    }
