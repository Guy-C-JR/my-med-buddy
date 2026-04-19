from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .knowledge_base_service import KnowledgeBaseService


ROUTE_PATTERNS: list[tuple[str, str]] = [
    (r"\b(po|by mouth|oral(?:ly)?)\b", "PO"),
    (r"\b(iv|intravenous(?:ly)?)\b", "IV"),
    (r"\b(im|intramuscular(?:ly)?)\b", "IM"),
    (r"\b(sc|sq|subcut(?:aneous|aneously)?)\b", "SC"),
    (r"\b(inhale|inhaled|inhalation)\b", "inhaled"),
    (r"\b(topical(?:ly)?|apply)\b", "topical"),
    (r"\b(ophthalmic|eye)\b", "ophthalmic"),
    (r"\b(otic|ear)\b", "otic"),
    (r"\b(nasal)\b", "nasal"),
    (r"\b(transdermal|patch)\b", "transdermal"),
]

DOSAGE_FORM_PATTERNS: list[tuple[str, str]] = [
    (r"\btablets?\b", "tablet"),
    (r"\bcapsules?\b", "capsule"),
    (r"\bsolution\b", "solution"),
    (r"\bsuspension\b", "suspension"),
    (r"\binjection\b", "injection"),
    (r"\bcream\b", "cream"),
    (r"\bointment\b", "ointment"),
    (r"\binhaler\b", "inhaler"),
    (r"\bpatch\b", "patch"),
    (r"\bdrops?\b", "drops"),
    (r"\bgel\b", "gel"),
    (r"\bspray\b", "spray"),
]

FREQUENCY_PATTERNS: list[tuple[str, str]] = [
    (r"\b(qid|4 times daily|four times daily)\b", "four_times_daily"),
    (r"\b(tid|3 times daily|three times daily)\b", "three_times_daily"),
    (r"\b(bid|2 times daily|twice daily)\b", "twice_daily"),
    (r"\b(qhs|nightly|at bedtime|every night)\b", "nightly"),
    (r"\b(qam|every morning|in the morning)\b", "every_morning"),
    (r"\b(daily|once daily|every day|qd)\b", "daily"),
    (r"\b(q4h|every 4 hours)\b", "every_4_hours"),
    (r"\b(q6h|every 6 hours)\b", "every_6_hours"),
    (r"\b(q8h|every 8 hours)\b", "every_8_hours"),
    (r"\b(q12h|every 12 hours)\b", "every_12_hours"),
    (r"\b(weekly|once weekly)\b", "weekly"),
    (r"\b(prn|as needed)\b", "as_needed"),
]

MED_CLASS_HINTS: list[tuple[str, str]] = [
    (r"statin", "statin"),
    (r"metformin", "biguanide"),
    (r"lisinopril|pril\b", "ACE inhibitor"),
    (r"losartan|valsartan|sartan\b", "ARB"),
    (r"metoprolol|atenolol|carvedilol|olol\b", "beta blocker"),
    (r"amphetamine|dextroamphetamine|methylphenidate|lisdexamfetamine", "stimulant"),
    (r"sertraline|fluoxetine|citalopram|escitalopram|paroxetine", "SSRI"),
    (r"omeprazole|pantoprazole|esomeprazole", "PPI"),
]

WORD_NUMBER_MAP: dict[str, str] = {
    "half": "0.5",
    "one-half": "0.5",
    "a half": "0.5",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
}


@dataclass
class SigParseResult:
    sig_raw: str | None
    frequency: str | None
    route: str | None
    timing_instructions: str | None
    dose_amount: str | None
    dose_unit: str | None
    prn: bool | None
    taper_schedule: str | None
    food_instructions: str | None
    max_daily_dose: str | None
    leftovers: str | None
    warnings: list[str]


class MedicationNormalizationService:
    def __init__(self, knowledge_base_service: KnowledgeBaseService | None = None) -> None:
        self.kb = knowledge_base_service or KnowledgeBaseService()

    def normalize_name(self, raw_name: str | None, ndc: str | None = None) -> dict[str, Any]:
        cleaned = self._clean_name(raw_name)
        ndc_cleaned = self._clean_ndc(ndc)
        if not cleaned:
            if ndc_cleaned and getattr(self.kb, "rxnorm", None) and hasattr(self.kb.rxnorm, "normalize_ndc"):
                ndc_match = self.kb.rxnorm.normalize_ndc(ndc_cleaned)
                if ndc_match:
                    return self._build_normalized_payload(
                        raw_name=raw_name,
                        cleaned_name=cleaned,
                        rxnorm_match=ndc_match,
                        kb_results=[],
                    )
            return {
                "drug_name_raw": raw_name,
                "drug_name_normalized": None,
                "brand_name": None,
                "generic_name": None,
                "medication_class": None,
                "confidence_bonus": 0.0,
                "warnings": ["Medication name could not be confidently extracted."],
            }

        rxnorm_source = getattr(self.kb, "rxnorm", None)
        rxnorm_match = None
        if ndc_cleaned and rxnorm_source and hasattr(rxnorm_source, "normalize_ndc"):
            rxnorm_match = rxnorm_source.normalize_ndc(ndc_cleaned)
        if not rxnorm_match and rxnorm_source and hasattr(rxnorm_source, "normalize_drug_name"):
            rxnorm_match = rxnorm_source.normalize_drug_name(cleaned)

        return self._build_normalized_payload(
            raw_name=raw_name,
            cleaned_name=cleaned,
            rxnorm_match=rxnorm_match,
            kb_results=self.kb.search_drugs(
                (
                    rxnorm_match.get("generic_name")
                    or rxnorm_match.get("name")
                    or cleaned
                ) if rxnorm_match else cleaned,
                limit=5,
            ).get("results", []),
            ndc=ndc_cleaned,
        )

    def _build_normalized_payload(
        self,
        *,
        raw_name: str | None,
        cleaned_name: str | None,
        rxnorm_match: dict[str, Any] | None,
        kb_results: list[dict[str, Any]],
        ndc: str | None = None,
    ) -> dict[str, Any]:
        cleaned = cleaned_name or raw_name or ""
        warnings: list[str] = []

        if rxnorm_match and self._should_preserve_combination_name(cleaned, rxnorm_match):
            warnings.append(
                "Combination medication name was only partially matched through RxNorm. Preserving the printed combination name for review."
            )
            rxnorm_match = None

        lookup_term = (
            rxnorm_match.get("generic_name")
            or rxnorm_match.get("name")
            or cleaned
        ) if rxnorm_match else cleaned
        generic_name = None
        brand_name = None
        medication_class = self._detect_medication_class(cleaned)
        normalized = cleaned
        confidence_bonus = 0.0
        best: dict[str, Any] | None = None
        normalization_id: str | None = rxnorm_match.get("rxcui") if rxnorm_match else None
        normalization_source = "rxnorm" if rxnorm_match else "free_text_unmatched"
        normalization_match_type = rxnorm_match.get("match_type") if rxnorm_match else None
        normalization_hook = None

        if rxnorm_match:
            rxnorm_display_name = rxnorm_match.get("name") or cleaned
            generic_name = rxnorm_match.get("generic_name") or rxnorm_display_name
            normalized = generic_name or rxnorm_display_name
            tty = str(rxnorm_match.get("tty") or "").upper()
            if tty and tty.startswith("BN"):
                brand_name = rxnorm_display_name
                generic_name = rxnorm_match.get("generic_name") or generic_name
                normalized = generic_name or rxnorm_display_name
            elif (
                generic_name
                and rxnorm_match.get("search_strategy") != "getNDCStatus"
                and self._strip_form_terms(cleaned).lower() != generic_name.lower()
                and self._strip_form_terms(cleaned).lower() != normalized.lower()
            ):
                brand_name = cleaned

            confidence_bonus = 0.24 if rxnorm_match.get("match_type") == "exact" else 0.16
            normalization_hook = (
                "rxnorm_ndc_status"
                if rxnorm_match.get("search_strategy") == "getNDCStatus"
                else "rxnorm_find_rxcui_by_string"
                if rxnorm_match.get("search_strategy") == "findRxcuiByString"
                else "rxnorm_approximate_term"
            )
            approximate_score = rxnorm_match.get("approximate_score")
            if rxnorm_match.get("match_type") == "approximate" and approximate_score is not None and approximate_score < 70:
                warnings.append("Medication name was only weakly matched through RxNorm. Review before import.")

        if kb_results:
            best = kb_results[0]
            if not rxnorm_match:
                normalized = best.get("name") or cleaned
                confidence_bonus = 0.18
            match_type = str(best.get("match_type") or "").lower()
            matched_name = best.get("matched_name")
            if not rxnorm_match:
                normalization_id = best.get("pharmgkb_id")
                normalization_source = "kb_sqlite"
                normalization_match_type = best.get("match_type")
                normalization_hook = "equivalent_drug_index"
                if match_type == "generic" and matched_name:
                    generic_name = matched_name
                elif normalized:
                    generic_name = normalized
                if generic_name and cleaned.lower() != generic_name.lower() and cleaned.lower() != normalized.lower():
                    brand_name = cleaned
                elif normalized.lower() != cleaned.lower():
                    brand_name = cleaned
                    generic_name = generic_name or normalized
            else:
                normalization_source = "rxnorm+kb_sqlite"
                medication_class = medication_class or self._detect_medication_class(best.get("name") or lookup_term)
        elif not rxnorm_match:
            generic_name = cleaned
            warnings.append("Medication name was not matched to the internal medication database.")
            normalization_id = None
            normalization_hook = "free_text_fallback"
        else:
            normalization_source = "rxnorm"

        if not normalization_hook:
            normalization_hook = "free_text_fallback"

        return {
            "drug_name_raw": raw_name,
            "drug_name_normalized": normalized,
            "brand_name": brand_name,
            "generic_name": generic_name or normalized,
            "medication_class": medication_class,
            "confidence_bonus": confidence_bonus,
            "warnings": warnings,
            "normalization_source": normalization_source,
            "normalization_identifier": normalization_id,
            "normalization_match_type": normalization_match_type,
            "normalization_hook": normalization_hook,
            "rxnorm_available": self.kb.rxnorm.enabled,
            "matched_ndc": rxnorm_match.get("matched_ndc") if rxnorm_match else ndc,
        }

    def parse_strength(self, text: str) -> dict[str, str | None]:
        match = re.search(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|units?)\b", text, re.IGNORECASE)
        if not match:
            return {"strength_value": None, "strength_unit": None}
        return {
            "strength_value": match.group(1),
            "strength_unit": match.group(2).lower(),
        }

    def detect_dosage_form(self, text: str) -> str | None:
        for pattern, form in DOSAGE_FORM_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return form
        return None

    def detect_route(self, text: str) -> str | None:
        for pattern, route in ROUTE_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return route
        return None

    def parse_sig(self, sig_raw: str | None) -> SigParseResult:
        if not sig_raw:
            return SigParseResult(None, None, None, None, None, None, None, None, None, None, None, ["No SIG instructions were found."])

        text = " ".join(sig_raw.split())
        lower = text.lower()
        warnings: list[str] = []

        frequency = None
        for pattern, value in FREQUENCY_PATTERNS:
            if re.search(pattern, lower):
                frequency = value
                break

        route = self.detect_route(text)
        prn = True if re.search(r"\b(prn|as needed)\b", lower) else False

        dose_amount = None
        dose_unit = None
        dose_match = re.search(
            r"\b(?:take|inhale|inject|apply|use)?\s*(\d+(?:\.\d+)?)\s*(tablets?|tabs?|capsules?|caps?|puffs?|patch(?:es)?|units?|ml|drops?)\b",
            lower,
        )
        if dose_match:
            dose_amount = dose_match.group(1)
            raw_unit = dose_match.group(2)
            unit_map = {
                "tab": "tablet",
                "tabs": "tablet",
                "tablet": "tablet",
                "tablets": "tablet",
                "cap": "capsule",
                "caps": "capsule",
                "capsule": "capsule",
                "capsules": "capsule",
                "puff": "puff",
                "puffs": "puff",
                "patch": "patch",
                "patches": "patch",
                "unit": "unit",
                "units": "unit",
                "ml": "mL",
                "drop": "drop",
                "drops": "drop",
            }
            dose_unit = unit_map.get(raw_unit, raw_unit)
        else:
            word_dose_match = re.search(
                r"\b(?:take|inhale|inject|apply|use)\s+(one-half|a half|half|one|two|three|four|five|six|seven|eight|nine|ten)\s+(tablets?|tabs?|capsules?|caps?|puffs?|patch(?:es)?|units?|ml|drops?)\b",
                lower,
            )
            if word_dose_match:
                dose_amount = WORD_NUMBER_MAP.get(word_dose_match.group(1), word_dose_match.group(1))
                raw_unit = word_dose_match.group(2)
                unit_map = {
                    "tab": "tablet",
                    "tabs": "tablet",
                    "tablet": "tablet",
                    "tablets": "tablet",
                    "cap": "capsule",
                    "caps": "capsule",
                    "capsule": "capsule",
                    "capsules": "capsule",
                    "puff": "puff",
                    "puffs": "puff",
                    "patch": "patch",
                    "patches": "patch",
                    "unit": "unit",
                    "units": "unit",
                    "ml": "mL",
                    "drop": "drop",
                    "drops": "drop",
                }
                dose_unit = unit_map.get(raw_unit, raw_unit)

        timing_bits: list[str] = []
        for token, label in [
            ("morning", "morning"),
            ("bedtime", "bedtime"),
            ("nightly", "nightly"),
            ("with food", "with food"),
            ("with meals", "with meals"),
            ("before meals", "before meals"),
            ("before breakfast", "before breakfast"),
            ("after meals", "after meals"),
        ]:
            if token in lower:
                timing_bits.append(label)

        timing_instructions = ", ".join(dict.fromkeys(timing_bits)) or None
        taper_schedule = text if re.search(r"\bthen\b", lower) and re.search(r"\bfor\s+\d+\s+days\b", lower) else None
        if taper_schedule:
            warnings.append("Taper schedule detected. Preserve raw instructions and review before finalizing reminders.")

        food_instructions = None
        if "with food" in lower or "with meals" in lower:
            food_instructions = "Take with food."
        elif "before meals" in lower or "before breakfast" in lower:
            food_instructions = "Take before meals."

        max_daily_dose = None
        max_match = re.search(r"(?:max(?:imum)?\s+daily\s+dose[:\s]*)?(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|tablets?|capsules?|puffs?|units?)\s*(?:per\s+day|daily)", lower)
        if max_match:
            max_daily_dose = f"{max_match.group(1)} {max_match.group(2)}"

        leftovers = text
        if not frequency:
            warnings.append("Frequency could not be normalized from the printed instructions.")
        if not route:
            warnings.append("Route was not explicit in the printed instructions.")
        if not dose_amount:
            warnings.append("Dose amount could not be confidently parsed from the printed instructions.")

        return SigParseResult(
            sig_raw=text,
            frequency=frequency,
            route=route,
            timing_instructions=timing_instructions,
            dose_amount=dose_amount,
            dose_unit=dose_unit,
            prn=prn,
            taper_schedule=taper_schedule,
            food_instructions=food_instructions,
            max_daily_dose=max_daily_dose,
            leftovers=leftovers,
            warnings=warnings,
        )

    def parse_quantity(self, text: str) -> str | None:
        match = re.search(r"\b(?:qty|quantity)\s*[:#-]?\s*(\d+(?:\.\d+)?)\b", text, re.IGNORECASE)
        return match.group(1) if match else None

    def parse_days_supply(self, text: str) -> str | None:
        match = re.search(r"\b(?:days?\s*supply)\s*[:#-]?\s*(\d+)\b", text, re.IGNORECASE)
        return match.group(1) if match else None

    def parse_refill_count(self, text: str) -> str | None:
        if re.search(r"\bno refills?\b", text, re.IGNORECASE):
            return "0"
        match = re.search(r"\b(?:refills?|refill(?:s)? remaining)\s*[:#-]?\s*(\d+)\b", text, re.IGNORECASE)
        if not match:
            match = re.search(r"\b(\d+)\s+refills?\b", text, re.IGNORECASE)
        return match.group(1) if match else None

    def parse_dates(self, text: str) -> dict[str, str | None]:
        date_patterns = {
            "fill_date": r"\b(?:fill date|filled|date filled)\s*[:#-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})",
            "expiration_date": r"\b(?:exp(?:iration)? date|discard after|expires?|use before)\s*[:#-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})",
        }
        parsed: dict[str, str | None] = {}
        for key, pattern in date_patterns.items():
            match = re.search(pattern, text, re.IGNORECASE)
            parsed[key] = match.group(1) if match else None
        if not parsed["fill_date"]:
            generic_date_match = re.search(r"\bdate\s*[:#-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})", text, re.IGNORECASE)
            if generic_date_match:
                parsed["fill_date"] = generic_date_match.group(1)
        return parsed

    def _clean_name(self, raw_name: str | None) -> str | None:
        if not raw_name:
            return None
        value = re.sub(r"\b(rx|prescription|medication|drug)\b[:\s-]*", "", raw_name, flags=re.IGNORECASE)
        value = re.sub(r"\b\d+(?:\.\d+)?\s*(mg|mcg|g|ml|units?)\b", "", value, flags=re.IGNORECASE)
        value = self._expand_known_label_aliases(value)
        value = re.sub(r"\s+", " ", value).strip(" -:\n\t")
        return value or None

    def _clean_ndc(self, raw_ndc: str | None) -> str | None:
        if not raw_ndc:
            return None
        digits = "".join(ch for ch in str(raw_ndc) if ch.isdigit())
        if len(digits) not in {10, 11}:
            return None
        return digits

    def _strip_form_terms(self, value: str) -> str:
        cleaned = re.sub(
            r"\b(oral|tablet|tablets|capsule|capsules|solution|suspension|injection|cream|ointment|patch|patches|drops|spray|inhaler|product|pill)\b",
            " ",
            value,
            flags=re.IGNORECASE,
        )
        return re.sub(r"\s+", " ", cleaned).strip()

    def _detect_medication_class(self, value: str) -> str | None:
        for pattern, med_class in MED_CLASS_HINTS:
            if re.search(pattern, value, re.IGNORECASE):
                return med_class
        return None

    def _expand_known_label_aliases(self, value: str) -> str:
        expanded = value
        replacements = [
            (r"\bamphet\s*/\s*dextr\b", "Amphetamine/Dextroamphetamine"),
            (r"\ber\s*24hr\b", "ER"),
            (r"\bxr\s*24hr\b", "XR"),
        ]
        for pattern, replacement in replacements:
            expanded = re.sub(pattern, replacement, expanded, flags=re.IGNORECASE)
        return expanded

    def _should_preserve_combination_name(self, cleaned: str, rxnorm_match: dict[str, Any]) -> bool:
        if rxnorm_match.get("match_type") != "approximate":
            return False
        if "/" not in cleaned and " and " not in cleaned.lower():
            return False

        normalized_rxnorm = str(
            rxnorm_match.get("generic_name")
            or rxnorm_match.get("name")
            or ""
        ).lower()
        lowered_cleaned = cleaned.lower()
        combo_tokens = [
            token.strip()
            for token in re.split(r"/|\band\b", lowered_cleaned)
            if token.strip()
        ]
        if len(combo_tokens) < 2:
            return False

        matched_tokens = sum(1 for token in combo_tokens if token in normalized_rxnorm)
        return matched_tokens < 2
