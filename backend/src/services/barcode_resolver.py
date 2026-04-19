from __future__ import annotations

from typing import Any

from .medication_normalizer import MedicationNormalizationService


ONE_D_MEDICATION_SYMBOLOGIES = {
    "EAN13",
    "EAN8",
    "UPCE",
    "UPCA",
    "Code128",
    "Code39",
}


class MedicationBarcodeResolverService:
    def __init__(self, normalizer: MedicationNormalizationService) -> None:
        self.normalizer = normalizer

    def resolve_many(self, codes: list[dict[str, Any]]) -> dict[str, Any]:
        resolved_codes = [self.resolve(code) for code in codes]
        matched_ndcs = [
            code["matched_ndc"]
            for code in resolved_codes
            if code.get("matched_ndc")
        ]
        barcode_hint_text = self._build_hint_text(resolved_codes)
        return {
            "resolved_codes": resolved_codes,
            "matched_ndcs": list(dict.fromkeys(matched_ndcs)),
            "barcode_hint_text": barcode_hint_text,
        }

    def resolve(self, code: dict[str, Any]) -> dict[str, Any]:
        payload = str(code.get("payload") or "").strip()
        symbology = str(code.get("symbology") or "").strip()
        page_index = int(code.get("page_index") or 0)
        ndc_candidates = self._extract_ndc_candidates(payload, symbology)
        warnings: list[str] = []

        normalized: dict[str, Any] | None = None
        matched_ndc: str | None = None
        for ndc_candidate in ndc_candidates:
            candidate_match = self.normalizer.normalize_name(None, ndc=ndc_candidate)
            if candidate_match.get("drug_name_normalized"):
                normalized = candidate_match
                matched_ndc = candidate_match.get("matched_ndc") or ndc_candidate
                break

        barcode_kind = "medication_1d_barcode" if self._is_medication_barcode(symbology) else "non_medication_code"
        if ndc_candidates and not normalized:
            warnings.append("Barcode looked like an NDC but could not be matched through RxNorm.")

        return {
            "page_index": page_index,
            "payload": payload,
            "symbology": symbology or None,
            "barcode_kind": barcode_kind,
            "ndc_raw": ndc_candidates[0] if ndc_candidates else None,
            "matched_ndc": matched_ndc,
            "drug_name_normalized": normalized.get("drug_name_normalized") if normalized else None,
            "generic_name": normalized.get("generic_name") if normalized else None,
            "brand_name": normalized.get("brand_name") if normalized else None,
            "normalization_source": normalized.get("normalization_source") if normalized else None,
            "normalization_identifier": normalized.get("normalization_identifier") if normalized else None,
            "normalization_match_type": normalized.get("normalization_match_type") if normalized else None,
            "normalization_hook": normalized.get("normalization_hook") if normalized else None,
            "warnings": warnings,
            "hint_text": self._build_code_hint(normalized, matched_ndc) if normalized else None,
        }

    def _is_medication_barcode(self, symbology: str) -> bool:
        return symbology in ONE_D_MEDICATION_SYMBOLOGIES

    def _extract_ndc_candidates(self, payload: str, symbology: str) -> list[str]:
        digits = "".join(ch for ch in payload if ch.isdigit())
        candidates: list[str] = []

        if len(digits) in {10, 11}:
            candidates.append(digits)

        # UPC-style medication barcodes commonly start with 3 and embed the
        # 11-digit NDC in the remaining digits.
        if self._is_medication_barcode(symbology) and len(digits) == 12 and digits.startswith("3"):
            candidates.append(digits[1:12])

        # EAN13 may wrap UPC-A with a leading zero.
        if self._is_medication_barcode(symbology) and len(digits) == 13 and digits.startswith("03"):
            candidates.append(digits[2:13])

        return list(dict.fromkeys(candidate for candidate in candidates if candidate))

    def _build_code_hint(self, normalized: dict[str, Any], matched_ndc: str | None) -> str:
        lines = []
        if normalized.get("drug_name_normalized"):
            lines.append(f"Medication: {normalized['drug_name_normalized']}")
        if normalized.get("generic_name"):
            lines.append(f"Generic name: {normalized['generic_name']}")
        if matched_ndc:
            lines.append(f"NDC: {matched_ndc}")
        return "\n".join(lines)

    def _build_hint_text(self, resolved_codes: list[dict[str, Any]]) -> str:
        page_lines: list[str] = []
        for code in resolved_codes:
            hint_text = code.get("hint_text")
            if not hint_text:
                continue
            page_lines.append(f"Barcode match (page {int(code.get('page_index') or 0) + 1}):")
            page_lines.append(hint_text)
        return "\n".join(page_lines)
