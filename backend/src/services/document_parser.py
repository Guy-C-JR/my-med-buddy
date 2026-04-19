from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .knowledge_base_service import KnowledgeBaseService
from .medication_normalizer import MedicationNormalizationService
from .qr_resolver import QRCodeResolverService


BLOCKED_NAME_TOKENS = {
    "take",
    "directions",
    "instructions",
    "warning",
    "warnings",
    "pharmacy",
    "prescriber",
    "patient",
    "qty",
    "quantity",
    "refill",
    "refills",
    "sig",
    "medication guide",
}

NOISE_INDICATION_PHRASES = {
    "medication information",
    "prescription and refill status",
    "real reminders",
    "appointments and more",
    "patient notes",
    "questions",
    "printed copy",
}

NON_CLINICAL_NOVELTY_PHRASES = {
    "nursing school",
    "school of medicine",
    "medical degree",
    "nursing degree",
    "licensing test score",
    "celebratory mood",
    "sugar cravings",
    "congratulate the hard working graduate",
    "delicious euphoria",
    "sugar addiction",
}


@dataclass
class ParseBundle:
    document: dict[str, Any]
    candidates: list[dict[str, Any]]
    extraction_warnings: list[str]
    qr_codes_found: list[dict[str, Any]]
    duplicate_candidates: list[dict[str, Any]]
    suggested_prompts: list[dict[str, Any]]


class MedicationDocumentParser:
    def __init__(
        self,
        knowledge_base_service: KnowledgeBaseService | None = None,
        normalizer: MedicationNormalizationService | None = None,
        qr_resolver: QRCodeResolverService | None = None,
    ) -> None:
        self.kb = knowledge_base_service or KnowledgeBaseService()
        self.normalizer = normalizer or MedicationNormalizationService(self.kb)
        self.qr_resolver = qr_resolver or QRCodeResolverService()

    def parse_document(
        self,
        *,
        pages: list[dict[str, Any]],
        qr_codes: list[dict[str, Any]] | None = None,
        current_medications: list[dict[str, Any]] | None = None,
        source_document_id: str | None = None,
        user_id: str | None = None,
        source_text_raw: str | None = None,
        follow_qr_links: bool = True,
    ) -> ParseBundle:
        document_id = source_document_id or f"scan_{uuid4().hex}"
        current_medications = current_medications or []
        raw_qr_codes = qr_codes or []
        resolved_qr_codes = self.qr_resolver.resolve_many(raw_qr_codes, follow_links=follow_qr_links)

        page_texts = [str(page.get("ocr_text") or "").strip() for page in pages]
        full_text = source_text_raw or "\n\n".join(text for text in page_texts if text.strip())
        lines = [
            line.strip()
            for line in full_text.splitlines()
            if line and line.strip()
        ]
        lowered = full_text.lower()

        extraction_warnings: list[str] = []
        if not full_text.strip():
            extraction_warnings.append("No OCR text was available for document parsing.")

        document_type = self._classify_document(lowered, lines)
        if document_type == "non_clinical_novelty_label":
            extraction_warnings.append(
                "This scan appears to be a novelty or non-clinical label. No medication was imported."
            )
            document = {
                "source_document_id": document_id,
                "user_id": user_id,
                "created_at": datetime.now(timezone.utc),
                "page_count": len(pages),
                "source": "scanned_document",
                "source_text_raw": full_text,
                "page_image_paths": [],
                "qr_codes_found": resolved_qr_codes,
                "document_type": document_type,
                "scan_confidence": 0.05,
                "extraction_warnings": extraction_warnings,
            }
            return ParseBundle(
                document=document,
                candidates=[],
                extraction_warnings=extraction_warnings,
                qr_codes_found=resolved_qr_codes,
                duplicate_candidates=[],
                suggested_prompts=[],
            )
        patient_specific = self._has_patient_specific_signals(lowered, lines)
        if not patient_specific:
            extraction_warnings.append(
                "This scan looks more like general medication information than a patient-specific prescription."
            )

        candidate_blocks = self._build_candidate_blocks(lines)
        if not candidate_blocks and lines:
            candidate_blocks = [lines[:]]
            extraction_warnings.append(
                "Medication-specific blocks were not obvious. A conservative single-pass parse was used."
            )

        supplemental_text = "\n".join(
            snippet for snippet in (qr.get("snippet") for qr in resolved_qr_codes) if snippet
        )
        candidates = [
            candidate
            for block_index, block in enumerate(candidate_blocks)
            if (candidate := self._parse_candidate_block(
                block=block,
                block_index=block_index,
                document_id=document_id,
                document_type=document_type,
                full_text=full_text,
                qr_codes=resolved_qr_codes,
                supplemental_text=supplemental_text,
                patient_specific=patient_specific,
            ))
        ]

        duplicate_candidates = [
            duplicate
            for candidate in candidates
            if (duplicate := self._detect_duplicate(candidate, current_medications))
        ]
        prompts = self._build_suggested_prompts(candidates)

        document = {
            "source_document_id": document_id,
            "user_id": user_id,
            "created_at": datetime.now(timezone.utc),
            "page_count": len(pages),
            "source": "scanned_document",
            "source_text_raw": full_text,
            "page_image_paths": [],
            "qr_codes_found": resolved_qr_codes,
            "document_type": document_type,
            "scan_confidence": self._document_confidence(candidates, patient_specific),
            "extraction_warnings": extraction_warnings,
        }

        return ParseBundle(
            document=document,
            candidates=candidates,
            extraction_warnings=extraction_warnings,
            qr_codes_found=resolved_qr_codes,
            duplicate_candidates=duplicate_candidates,
            suggested_prompts=prompts,
        )

    def _build_candidate_blocks(self, lines: list[str]) -> list[list[str]]:
        blocks: list[list[str]] = []
        current: list[str] = []

        for line in lines:
            if self._looks_like_new_medication_line(line) and current:
                if self._block_has_primary_medication_marker(current):
                    blocks.append(current)
                    current = [line]
                    continue
            current.append(line)

        if current:
            blocks.append(current)

        return [block for block in blocks if self._block_mentions_medication(block)]

    def _block_mentions_medication(self, block: list[str]) -> bool:
        text = " ".join(block)
        if re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", text, re.IGNORECASE):
            return True
        if any(re.search(r"\b(take|sig|directions?|inhale|inject|apply|use)\b", line, re.IGNORECASE) for line in block):
            return True
        if self.normalizer.detect_dosage_form(text) and any(self._extract_name_candidate(line) for line in block):
            return True
        return False

    def _looks_like_new_medication_line(self, line: str) -> bool:
        lower = line.lower()
        if any(lower.startswith(f"{prefix}:") for prefix in ("medication", "drug", "prescription")):
            return True
        if re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", line, re.IGNORECASE):
            return not any(token in lower for token in ("take", "directions", "warning", "qty", "refill"))
        return False

    def _block_has_primary_medication_marker(self, block: list[str]) -> bool:
        for line in block:
            lower = line.lower()
            if any(token in lower for token in ("take", "directions", "warning", "qty", "refill", "patient", "pharmacy")):
                continue
            if re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", line, re.IGNORECASE):
                return True
            if self.normalizer.detect_dosage_form(line) and self._extract_name_candidate(line):
                return True
        return False

    def _parse_candidate_block(
        self,
        *,
        block: list[str],
        block_index: int,
        document_id: str,
        document_type: str,
        full_text: str,
        qr_codes: list[dict[str, Any]],
        supplemental_text: str,
        patient_specific: bool,
    ) -> dict[str, Any] | None:
        block_text = "\n".join(block)
        searchable_text = f"{block_text}\n{full_text}".strip()
        name_candidate = self._extract_name_candidate_from_block(block) or self._extract_name_candidate(block_text)
        sig_raw = self._extract_sig(block)
        ndc = self._extract_ndc(searchable_text)
        normalized = self.normalizer.normalize_name(name_candidate, ndc=ndc)

        if not normalized.get("drug_name_normalized") and not name_candidate:
            return None

        strength = self.normalizer.parse_strength(block_text)
        sig = self.normalizer.parse_sig(sig_raw)
        if not normalized.get("drug_name_normalized") and not strength.get("strength_value") and not sig_raw:
            return None
        dates = self.normalizer.parse_dates(searchable_text)

        rx_number = self._extract_with_patterns(
            searchable_text,
            [
                r"\b(?:rx number|prescription number)\s*[:#-]?\s*([A-Z0-9-]{4,})",
                r"\b(?:rx#)\s*[:#-]?\s*([A-Z0-9-]{4,})",
                r"\brx\s*[:#-]?\s*([A-Z0-9-]{4,})",
            ],
        )
        full_lines = full_text.splitlines()
        prescriber_name = (
            self._extract_named_field(block, ("prescriber", "provider", "doctor", "dr"))
            or self._extract_named_field(full_lines, ("prescriber", "provider", "doctor", "dr"))
            or self._extract_unlabeled_prescriber_name(block)
            or self._extract_unlabeled_prescriber_name(full_lines)
        )
        pharmacy_name = self._extract_named_field(block, ("pharmacy",)) or self._extract_named_field(full_lines, ("pharmacy",)) or self._extract_known_pharmacy_name(full_lines)
        pharmacy_phone = self._extract_with_patterns(
            searchable_text,
            [r"(\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})"],
        )
        patient_name = self._extract_named_field(block, ("patient", "pt")) or self._extract_named_field(full_lines, ("patient", "pt")) or self._extract_unlabeled_patient_name(full_lines)
        patient_dob = self._extract_with_patterns(
            searchable_text,
            [r"\b(?:dob|date of birth)\s*[:#-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"],
        )
        insurance_bin = self._extract_with_patterns(searchable_text, [r"\bBIN\s*[:#-]?\s*(\d{6})\b"])
        insurance_pcn = self._extract_with_patterns(searchable_text, [r"\bPCN\s*[:#-]?\s*([A-Z0-9-]+)\b"])
        insurance_group = self._extract_with_patterns(searchable_text, [r"\bGROUP\s*[:#-]?\s*([A-Z0-9-]+)\b"])
        quantity = self.normalizer.parse_quantity(searchable_text)
        days_supply = self.normalizer.parse_days_supply(searchable_text)
        refill_count = self.normalizer.parse_refill_count(searchable_text)
        dosage_form = self.normalizer.detect_dosage_form(block_text)
        route = sig.route or self.normalizer.detect_route(block_text)
        warnings = self._collect_warning_lines(block) + normalized.get("warnings", []) + sig.warnings
        food_instructions = sig.food_instructions or self._extract_food_instruction(block_text)
        taper_schedule = sig.taper_schedule
        medication_class = normalized.get("medication_class")
        if not medication_class and normalized.get("drug_name_normalized"):
            medication_class = self.normalizer._detect_medication_class(normalized["drug_name_normalized"])

        controlled = bool(re.search(r"\b(cii|ciii|civ|cv|controlled substance)\b", block_text, re.IGNORECASE))
        provenance = {
            "parser": "medication_document_parser_v1",
            "document_type": document_type,
            "patient_specific_document": "true" if patient_specific else "false",
            "block_index": str(block_index),
            "qr_titles": " | ".join(str(qr.get("title")) for qr in qr_codes if qr.get("title")),
            "normalization_source": str(normalized.get("normalization_source") or ""),
            "normalization_identifier": str(normalized.get("normalization_identifier") or ""),
            "normalization_match_type": str(normalized.get("normalization_match_type") or ""),
            "normalization_hook": str(normalized.get("normalization_hook") or ""),
            "rxnorm_available": "true" if normalized.get("rxnorm_available") else "false",
            "matched_ndc": str(normalized.get("matched_ndc") or ndc or ""),
        }

        confidence = self._candidate_confidence(
            normalized_name=normalized.get("drug_name_normalized"),
            strength_value=strength.get("strength_value"),
            sig_raw=sig_raw,
            frequency=sig.frequency,
            route=route,
            rx_number=rx_number,
            patient_specific=patient_specific,
            bonus=float(normalized.get("confidence_bonus") or 0.0),
        )

        source_qr_urls = [
            qr.get("final_url") or qr.get("resolved_url")
            for qr in qr_codes
            if qr.get("resolved_url")
        ]

        return {
            "candidate_id": f"{document_id}_candidate_{block_index + 1}",
            "drug_name_raw": normalized.get("drug_name_raw") or name_candidate,
            "drug_name_normalized": normalized.get("drug_name_normalized"),
            "brand_name": normalized.get("brand_name"),
            "generic_name": normalized.get("generic_name"),
            "normalization_source": normalized.get("normalization_source"),
            "normalization_identifier": normalized.get("normalization_identifier"),
            "normalization_match_type": normalized.get("normalization_match_type"),
            "normalization_hook": normalized.get("normalization_hook"),
            "strength_value": strength.get("strength_value"),
            "strength_unit": strength.get("strength_unit"),
            "dosage_form": dosage_form,
            "route_of_administration": route,
            "sig_raw": sig_raw,
            "frequency": sig.frequency,
            "timing_instructions": sig.timing_instructions,
            "dose_amount": sig.dose_amount,
            "dose_unit": sig.dose_unit,
            "quantity": quantity,
            "days_supply": days_supply,
            "refill_count": refill_count,
            "rx_number": rx_number,
            "ndc": ndc,
            "prescriber_name": prescriber_name,
            "pharmacy_name": pharmacy_name,
            "fill_date": dates.get("fill_date"),
            "expiration_date": dates.get("expiration_date"),
            "indication": self._extract_indication(block_text),
            "warnings_cautions": self._collect_warning_lines(block),
            "scan_confidence": confidence,
            "extraction_warnings": self._dedupe(warnings),
            "source_document_id": document_id,
            "source_qr_urls": [url for url in source_qr_urls if url],
            "source_text_raw": block_text,
            "manufacturer": self._extract_named_field(block, ("manufacturer",)) or self._extract_named_field(full_lines, ("manufacturer",)),
            "lot_number": self._extract_with_patterns(searchable_text, [r"\b(?:lot|lot#)\s*[:#-]?\s*([A-Z0-9-]+)\b"]),
            "pharmacy_phone": pharmacy_phone,
            "pharmacy_address": self._extract_address(block) or self._extract_address(full_lines),
            "substitution_allowed": self._extract_substitution(searchable_text),
            "patient_name": patient_name,
            "patient_dob": patient_dob,
            "insurance_bin": insurance_bin,
            "insurance_pcn": insurance_pcn,
            "insurance_group": insurance_group,
            "medication_class": medication_class,
            "prn": sig.prn,
            "max_daily_dose": sig.max_daily_dose,
            "taper_schedule": taper_schedule,
            "duplicate_therapy_signal": False,
            "controlled_substance_flag": controlled,
            "special_storage_instructions": self._extract_storage(searchable_text),
            "food_instructions": food_instructions,
            "provenance": provenance,
        }

    def _extract_name_candidate(self, text: str | None) -> str | None:
        if not text:
            return None
        cleaned = re.sub(r"\b(?:medication|drug|prescription|rx)\s*[:#-]?\s*", "", text, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b(?:take|directions?|instructions?)\b.*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b.*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:\n\t")
        if not cleaned or cleaned.lower() in BLOCKED_NAME_TOKENS:
            return None
        if re.search(r"\b(qty|refill|pharmacy|prescriber|patient|warning)\b", cleaned, re.IGNORECASE):
            return None
        return cleaned[:120]

    def _extract_name_candidate_from_block(self, block: list[str]) -> str | None:
        preferred_lines: list[str] = []
        fallback_lines: list[str] = []
        for line in block:
            lower = line.lower()
            if any(token in lower for token in ("take", "directions", "warning", "qty", "refill", "patient", "pharmacy", "date")):
                continue
            fallback_lines.append(line)
            if re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", line, re.IGNORECASE) or self.normalizer.detect_dosage_form(line):
                preferred_lines.append(line)

        for line in preferred_lines + fallback_lines:
            candidate = self._extract_name_candidate(line)
            if candidate:
                return candidate
        return None

    def _extract_sig(self, block: list[str]) -> str | None:
        for line in block:
            if re.search(r"\b(take|sig|directions?|inhale|inject|apply|use)\b", line, re.IGNORECASE):
                return re.sub(r"^(sig|directions?)\s*[:#-]?\s*", "", line, flags=re.IGNORECASE)
        return None

    def _extract_named_field(self, block: list[str], prefixes: tuple[str, ...]) -> str | None:
        for line in block:
            lower = line.lower()
            for prefix in prefixes:
                if lower.startswith(f"{prefix}:"):
                    return line.split(":", 1)[1].strip() or None
        return None

    def _extract_with_patterns(self, text: str, patterns: list[str]) -> str | None:
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None

    def _extract_ndc(self, text: str) -> str | None:
        match = re.search(r"\b(?:ndc)\s*[:#-]?\s*(\d{4,5}-\d{3,4}-\d{1,2}|\d{10,11})\b", text, re.IGNORECASE)
        return match.group(1) if match else None

    def _extract_indication(self, text: str) -> str | None:
        indication = self._extract_with_patterns(
            text,
            [
                r"\b(?:indication|for)\s*[:#-]?\s*([A-Za-z ,/-]{4,80})",
            ],
        )
        if not indication:
            return None
        cleaned = " ".join(indication.split()).strip(" .,-").lower()
        if any(phrase in cleaned for phrase in NOISE_INDICATION_PHRASES):
            return None
        if cleaned.startswith("scan ") or cleaned.startswith("visit "):
            return None
        return indication.strip()

    def _collect_warning_lines(self, block: list[str]) -> list[str]:
        warnings = [
            line.strip()
            for line in block
            if re.search(r"\b(warning|caution|avoid|do not|black box|boxed warning)\b", line, re.IGNORECASE)
        ]
        return self._dedupe(warnings)

    def _extract_storage(self, text: str) -> str | None:
        return self._extract_with_patterns(
            text,
            [
                r"\b(store[^.]{0,80})",
                r"\b(refrigerate[^.]{0,80})",
            ],
        )

    def _extract_substitution(self, text: str) -> str | None:
        if re.search(r"\bdispense as written\b", text, re.IGNORECASE):
            return "dispense_as_written"
        if re.search(r"\bgeneric substitution allowed\b", text, re.IGNORECASE):
            return "generic_substitution_allowed"
        return None

    def _extract_address(self, block: list[str]) -> str | None:
        for line in block:
            if re.search(r"\d{1,5}\s+\w+", line) and re.search(r"\b(st|ave|rd|blvd|drive|dr)\b", line, re.IGNORECASE):
                return line.strip()
        return None

    def _extract_known_pharmacy_name(self, lines: list[str]) -> str | None:
        for line in lines:
            stripped = line.strip()
            if re.search(r"\blocal pharmacy\b", stripped, re.IGNORECASE):
                return "Local Pharmacy"
            if re.search(r"\bmeijer\b", stripped, re.IGNORECASE):
                return "Meijer"
            if re.search(r"\bcvs\b", stripped, re.IGNORECASE):
                return "CVS Pharmacy"
            if re.search(r"\bwalgreens\b", stripped, re.IGNORECASE):
                return "Walgreens"
            if re.search(r"\bkroger\b", stripped, re.IGNORECASE):
                return "Kroger Pharmacy"
            if re.search(r"\brite aid\b", stripped, re.IGNORECASE):
                return "Rite Aid"
        return None

    def _extract_unlabeled_patient_name(self, lines: list[str]) -> str | None:
        for line in lines:
            stripped = line.strip()
            if re.fullmatch(r"[A-Za-z' -]{2,40},\s*[A-Za-z' -]{2,40}", stripped):
                return stripped
            if re.fullmatch(r"[A-Z][A-Za-z' -]{1,30}\s+[A-Z][A-Za-z' -]{1,30}", stripped):
                if not re.search(r"\b(pharmacy|doctor|prescriber|warning|directions|quantity|date)\b", stripped, re.IGNORECASE):
                    return stripped
        return None

    def _extract_unlabeled_prescriber_name(self, lines: list[str]) -> str | None:
        for line in lines:
            stripped = " ".join(line.split()).strip()
            if re.fullmatch(r"dr\.?\s+[A-Z][A-Za-z' -]{1,30}(?:\s+[A-Z][A-Za-z' -]{1,30})?", stripped, re.IGNORECASE):
                return stripped
        return None

    def _extract_food_instruction(self, text: str) -> str | None:
        lowered = text.lower()
        if "with food" in lowered or "with meals" in lowered:
            return "Take with food."
        if "before meals" in lowered or "before breakfast" in lowered:
            return "Take before meals."
        return None

    def _classify_document(self, lowered: str, lines: list[str]) -> str:
        if any(phrase in lowered for phrase in NON_CLINICAL_NOVELTY_PHRASES):
            return "non_clinical_novelty_label"
        if "after visit" in lowered or "visit summary" in lowered:
            return "after_visit_summary"
        if "medication guide" in lowered or "important safety information" in lowered:
            return "medication_guide"
        if "prescription notes" in lowered:
            return "prescription_printout"
        if sum(1 for line in lines if re.search(r"\b(rx|qty|refill|filled|pharmacy)\b", line, re.IGNORECASE)) >= 2:
            return "prescription_printout"
        if len([line for line in lines if re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", line, re.IGNORECASE)]) > 1:
            return "pharmacy_summary_sheet"
        return "pharmacy_document"

    def _has_patient_specific_signals(self, lowered: str, lines: list[str]) -> bool:
        signals = [
            "rx",
            "qty",
            "refill",
            "filled",
            "pharmacy",
            "prescriber",
            "patient",
            "days supply",
        ]
        if sum(1 for signal in signals if signal in lowered) >= 2:
            return True

        has_strength = bool(re.search(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", lowered, re.IGNORECASE))
        has_sig = bool(re.search(r"\b(take|sig|directions?|inhale|inject|apply|use)\b", lowered, re.IGNORECASE))
        has_quantity = "qty" in lowered or "quantity" in lowered
        has_unlabeled_patient_name = any(
            re.fullmatch(r"[A-Za-z' -]{2,40},\s*[A-Za-z' -]{2,40}", line.strip())
            for line in lines
        )
        return (has_strength and has_sig and has_quantity) or (has_unlabeled_patient_name and has_strength and has_sig)

    def _candidate_confidence(
        self,
        *,
        normalized_name: str | None,
        strength_value: str | None,
        sig_raw: str | None,
        frequency: str | None,
        route: str | None,
        rx_number: str | None,
        patient_specific: bool,
        bonus: float,
    ) -> float:
        confidence = 0.22
        if normalized_name:
            confidence += 0.28
        if strength_value:
            confidence += 0.10
        if sig_raw:
            confidence += 0.15
        if frequency:
            confidence += 0.08
        if route:
            confidence += 0.06
        if rx_number:
            confidence += 0.05
        if patient_specific:
            confidence += 0.08
        confidence += bonus
        return round(max(0.05, min(confidence, 0.99)), 2)

    def _document_confidence(self, candidates: list[dict[str, Any]], patient_specific: bool) -> float:
        if not candidates:
            return 0.15
        average = sum(float(candidate.get("scan_confidence") or 0.0) for candidate in candidates) / len(candidates)
        if patient_specific:
            average += 0.05
        return round(min(average, 0.99), 2)

    def _detect_duplicate(self, candidate: dict[str, Any], current_medications: list[dict[str, Any]]) -> dict[str, Any] | None:
        candidate_name = str(candidate.get("drug_name_normalized") or candidate.get("generic_name") or candidate.get("drug_name_raw") or "").strip().lower()
        candidate_strength = str(candidate.get("strength_value") or "").strip().lower()
        candidate_route = str(candidate.get("route_of_administration") or "").strip().lower()
        if not candidate_name:
            return None

        for current in current_medications:
            current_name = str(current.get("generic_name") or current.get("name") or "").strip().lower()
            current_strength = str(current.get("dosage") or "").strip().lower()
            current_route = str(current.get("route") or "").strip().lower()
            if candidate_name == current_name and (not candidate_strength or not current_strength or candidate_strength == current_strength):
                return {
                    "candidate_id": candidate["candidate_id"],
                    "existing_medication_name": current.get("name"),
                    "summary": "This may already be in the chart. Same medication name was found in the current profile.",
                    "route_matches": not candidate_route or not current_route or candidate_route == current_route,
                }
        return None

    def _build_suggested_prompts(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prompts: list[dict[str, Any]] = []
        for candidate in candidates:
            display_name = candidate.get("drug_name_normalized") or candidate.get("drug_name_raw") or "this medication"
            strength = " ".join(
                part for part in [candidate.get("strength_value"), candidate.get("strength_unit"), candidate.get("dosage_form")] if part
            ).strip()
            descriptor = f"{display_name} {strength}".strip()
            prompts.extend(
                [
                    {
                        "kind": "add_to_chart",
                        "prompt": f"I found {descriptor}. Add this to your chart?",
                        "yes_label": "Yes",
                        "no_label": "No",
                        "candidate_id": candidate["candidate_id"],
                    },
                    {
                        "kind": "setup_reminder",
                        "prompt": "Would you like a reminder for this medication?",
                        "yes_label": "Yes",
                        "no_label": "No",
                        "candidate_id": candidate["candidate_id"],
                    },
                    {
                        "kind": "check_interactions",
                        "prompt": "Would you like me to compare this against your current medications for possible concerns or interactions?",
                        "yes_label": "Yes",
                        "no_label": "No",
                        "candidate_id": candidate["candidate_id"],
                    },
                ]
            )
        return prompts

    def _dedupe(self, values: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            cleaned = str(value).strip()
            if not cleaned:
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(cleaned)
        return result
