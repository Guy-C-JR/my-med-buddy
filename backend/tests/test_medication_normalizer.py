from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.medication_normalizer import MedicationNormalizationService


class RxNormEnabledKB:
    class _RxNorm:
        enabled = True

        def normalize_drug_name(self, query: str):
            lowered = query.lower()
            if lowered == "lipitor":
                return {
                    "rxcui": "83367",
                    "name": "Lipitor",
                    "generic_name": "Atorvastatin",
                    "tty": "BN",
                    "match_type": "exact",
                    "search_strategy": "findRxcuiByString",
                    "approximate_score": None,
                }
            if lowered == "amphetamine/dextroamphetamine er":
                return {
                    "rxcui": "203188",
                    "name": "dextroamphetamine extended release",
                    "generic_name": "dextroamphetamine",
                    "tty": "IN",
                    "match_type": "approximate",
                    "search_strategy": "approximateTerm",
                    "approximate_score": 54,
                }
                return None
            return None

        def normalize_ndc(self, ndc: str):
            if ndc != "00071015723":
                return None
            return {
                "rxcui": "617320",
                "name": "atorvastatin 40 MG Oral Tablet [Lipitor]",
                "generic_name": "atorvastatin",
                "tty": "SBD",
                "match_type": "ndc_exact",
                "search_strategy": "getNDCStatus",
                "approximate_score": None,
                "matched_ndc": ndc,
            }

    rxnorm = _RxNorm()

    def search_drugs(self, query: str, limit: int = 5):
        if query.lower() == "atorvastatin":
            return {
                "results": [
                    {
                        "pharmgkb_id": "PA3",
                        "name": "Atorvastatin",
                        "matched_name": "Atorvastatin",
                        "match_type": "canonical",
                    }
                ]
            }
        if query.lower() == "amphetamine/dextroamphetamine er":
            return {"results": []}
        return {"results": []}


def test_normalize_name_prefers_rxnorm_when_available() -> None:
    normalizer = MedicationNormalizationService(RxNormEnabledKB())  # type: ignore[arg-type]

    result = normalizer.normalize_name("Lipitor")

    assert result["drug_name_normalized"] == "Atorvastatin"
    assert result["generic_name"] == "Atorvastatin"
    assert result["brand_name"] == "Lipitor"
    assert result["normalization_source"] == "rxnorm+kb_sqlite"
    assert result["normalization_identifier"] == "83367"
    assert result["normalization_hook"] == "rxnorm_find_rxcui_by_string"
    assert result["rxnorm_available"] is True


def test_normalize_name_prefers_ndc_when_present() -> None:
    normalizer = MedicationNormalizationService(RxNormEnabledKB())  # type: ignore[arg-type]

    result = normalizer.normalize_name("Unreadable OCR", ndc="00071-0157-23")

    assert result["drug_name_normalized"] == "atorvastatin"
    assert result["generic_name"] == "atorvastatin"
    assert result["normalization_source"] == "rxnorm+kb_sqlite"
    assert result["normalization_identifier"] == "617320"
    assert result["normalization_match_type"] == "ndc_exact"
    assert result["normalization_hook"] == "rxnorm_ndc_status"
    assert result["matched_ndc"] == "00071015723"


def test_combination_label_preserves_combo_when_rxnorm_only_partially_matches() -> None:
    normalizer = MedicationNormalizationService(RxNormEnabledKB())  # type: ignore[arg-type]

    result = normalizer.normalize_name("AMPHET/DEXTR ER 24HR")

    assert result["drug_name_normalized"] == "Amphetamine/Dextroamphetamine ER"
    assert result["generic_name"] == "Amphetamine/Dextroamphetamine ER"
    assert result["medication_class"] == "stimulant"
    assert result["normalization_hook"] == "free_text_fallback"
    assert any("Combination medication name was only partially matched through RxNorm" in warning for warning in result["warnings"])


def test_parse_sig_handles_word_number_dose() -> None:
    normalizer = MedicationNormalizationService(RxNormEnabledKB())  # type: ignore[arg-type]

    parsed = normalizer.parse_sig("Take one capsule by mouth three times daily for 10 days until all taken")

    assert parsed.dose_amount == "1"
    assert parsed.dose_unit == "capsule"
    assert parsed.route == "PO"
    assert parsed.frequency == "three_times_daily"


def test_parse_refills_and_dates_handles_no_refills_and_use_before() -> None:
    normalizer = MedicationNormalizationService(RxNormEnabledKB())  # type: ignore[arg-type]

    refill_count = normalizer.parse_refill_count("NO REFILLS - DR. AUTHORIZATION REQUIRED")
    parsed_dates = normalizer.parse_dates("DATE 06/23/09\nUSE BEFORE 06/23/12")

    assert refill_count == "0"
    assert parsed_dates["fill_date"] == "06/23/09"
    assert parsed_dates["expiration_date"] == "06/23/12"
