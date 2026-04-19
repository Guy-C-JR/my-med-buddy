from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


class MedicationImportService:
    def __init__(self, data_root: str | None = None) -> None:
        if data_root:
            self.data_root = Path(data_root)
        else:
            self.data_root = Path(__file__).resolve().parents[2] / "data"
        self.scanned_documents_root = self.data_root / "scanned_documents"
        self.audit_path = self.data_root / "medication_import_audit.jsonl"
        self.scanned_documents_root.mkdir(parents=True, exist_ok=True)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)

    def persist_document(
        self,
        *,
        document_id: str,
        user_id: str | None,
        pages: list[dict[str, Any]],
        source_text_raw: str,
        qr_codes: list[dict[str, Any]],
        extraction_warnings: list[str],
        store_source_images: bool = True,
    ) -> dict[str, Any]:
        doc_dir = self.scanned_documents_root / document_id
        doc_dir.mkdir(parents=True, exist_ok=True)

        image_paths: list[str] = []
        if store_source_images:
            for page in pages:
                page_index = int(page.get("page_index") or 0)
                image_base64 = page.get("image_base64")
                if not image_base64:
                    continue
                image_bytes = self._decode_image(image_base64)
                if not image_bytes:
                    continue
                output_path = doc_dir / f"page_{page_index + 1}.jpg"
                output_path.write_bytes(image_bytes)
                image_paths.append(str(output_path))

        metadata = {
            "document_id": document_id,
            "user_hash": self._hash_user_id(user_id),
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "page_count": len(pages),
            "page_image_paths": image_paths,
            "source_text_raw": source_text_raw,
            "qr_codes": qr_codes,
            "extraction_warnings": extraction_warnings,
        }
        (doc_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return metadata

    def detect_duplicate(
        self,
        candidate: dict[str, Any],
        current_medications: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        candidate_name = str(
            candidate.get("drug_name_normalized")
            or candidate.get("generic_name")
            or candidate.get("drug_name_raw")
            or ""
        ).strip().lower()
        candidate_strength = str(candidate.get("strength_value") or "").strip().lower()
        candidate_route = str(candidate.get("route_of_administration") or "").strip().lower()
        if not candidate_name:
            return None

        for medication in current_medications:
            existing_name = str(medication.get("generic_name") or medication.get("name") or "").strip().lower()
            existing_strength = str(medication.get("dosage") or "").strip().lower()
            existing_route = str(medication.get("route") or "").strip().lower()
            if candidate_name != existing_name:
                continue
            if candidate_strength and existing_strength and candidate_strength != existing_strength:
                continue
            summary = "This may already be in your chart. Update it?"
            if candidate_route and existing_route and candidate_route != existing_route:
                summary = "This medication may already be in your chart with a different route. Update it?"
            return {
                "summary": summary,
                "existing_medication_name": medication.get("name"),
                "existing_route": medication.get("route"),
            }
        return None

    def build_import_payload(self, candidate: dict[str, Any]) -> dict[str, Any]:
        source_document_id = str(candidate.get("source_document_id") or "").strip()
        source_text_raw = str(candidate.get("source_text_raw") or "").strip()
        normalization_source = str(candidate.get("normalization_source") or "").strip()
        normalization_hook = str(candidate.get("normalization_hook") or "").strip()
        if not source_document_id:
            raise ValueError("Scan imports require a source_document_id for provenance.")
        if not source_text_raw:
            raise ValueError("Scan imports require source_text_raw for audit provenance.")
        if not normalization_source or not normalization_hook:
            raise ValueError("Scan imports require normalization provenance before import.")

        provenance = {
            "source": "scanned_document",
            "source_document_id": source_document_id,
            "ndc": candidate.get("ndc"),
            "matched_ndc": candidate.get("matched_ndc") or candidate.get("ndc"),
            "scan_confidence": candidate.get("scan_confidence"),
            "source_qr_urls": candidate.get("source_qr_urls", []),
            "extraction_warnings": candidate.get("extraction_warnings", []),
            "normalization_source": normalization_source,
            "normalization_identifier": candidate.get("normalization_identifier"),
            "normalization_match_type": candidate.get("normalization_match_type"),
            "normalization_hook": normalization_hook,
        }
        return {
            "id": f"scan_import_{uuid4().hex}",
            "name": candidate.get("drug_name_normalized") or candidate.get("drug_name_raw"),
            "generic_name": candidate.get("generic_name"),
            "brand_names": [candidate.get("brand_name")] if candidate.get("brand_name") else [],
            "drug_class": candidate.get("medication_class"),
            "dosage": candidate.get("strength_value") or candidate.get("dose_amount") or "1",
            "dosage_unit": candidate.get("strength_unit") or candidate.get("dose_unit") or "mg",
            "frequency": candidate.get("frequency") or "daily",
            "route": candidate.get("route_of_administration") or "PO",
            "indication": candidate.get("indication"),
            "prescribed_by": candidate.get("prescriber_name"),
            "pharmacy": candidate.get("pharmacy_name"),
            "refills_remaining": candidate.get("refill_count"),
            "expiration_date": candidate.get("expiration_date"),
            "source": "scanned_document",
            "source_document_id": source_document_id,
            "scan_confidence": candidate.get("scan_confidence"),
            "extraction_warnings": candidate.get("extraction_warnings", []),
            "source_text_raw": source_text_raw,
            "source_qr_urls": candidate.get("source_qr_urls", []),
            "import_status": "imported_from_scan",
            "imported_at": datetime.now(timezone.utc).isoformat(),
            "import_audit_required": True,
            "normalization_source": normalization_source,
            "normalization_identifier": candidate.get("normalization_identifier"),
            "normalization_match_type": candidate.get("normalization_match_type"),
            "normalization_hook": normalization_hook,
            "matched_ndc": candidate.get("matched_ndc") or candidate.get("ndc"),
            "provenance": provenance,
        }

    def write_import_audit(
        self,
        *,
        user_id: str | None,
        candidate: dict[str, Any],
        imported: bool,
        duplicate_summary: str | None = None,
        reminder_requested: bool = False,
        interaction_check_requested: bool = False,
    ) -> str:
        audit_id = f"audit_{uuid4().hex}"
        record = {
            "audit_id": audit_id,
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "user_hash": self._hash_user_id(user_id),
            "candidate": candidate,
            "imported": imported,
            "duplicate_summary": duplicate_summary,
            "reminder_requested": reminder_requested,
            "interaction_check_requested": interaction_check_requested,
        }
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return audit_id

    def _hash_user_id(self, user_id: str | None) -> str | None:
        if not user_id:
            return None
        return hashlib.sha256(user_id.encode("utf-8")).hexdigest()

    def _decode_image(self, raw_value: str) -> bytes | None:
        try:
            payload = raw_value.split(",", 1)[-1]
            return base64.b64decode(payload)
        except Exception:
            return None
