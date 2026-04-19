from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.barcode_resolver import MedicationBarcodeResolverService


class FakeNormalizer:
    def normalize_name(self, raw_name: str | None, ndc: str | None = None):
        if ndc == "00071015723":
            return {
                "drug_name_raw": raw_name,
                "drug_name_normalized": "atorvastatin",
                "brand_name": None,
                "generic_name": "atorvastatin",
                "medication_class": "statin",
                "confidence_bonus": 0.16,
                "warnings": [],
                "normalization_source": "rxnorm",
                "normalization_identifier": "617320",
                "normalization_match_type": "ndc_exact",
                "normalization_hook": "rxnorm_ndc_status",
                "rxnorm_available": True,
                "matched_ndc": "00071015723",
            }
        return {
            "drug_name_raw": raw_name,
            "drug_name_normalized": None,
            "brand_name": None,
            "generic_name": None,
            "medication_class": None,
            "confidence_bonus": 0.0,
            "warnings": [],
            "normalization_source": "free_text_unmatched",
            "normalization_identifier": None,
            "normalization_match_type": None,
            "normalization_hook": "free_text_fallback",
            "rxnorm_available": True,
            "matched_ndc": None,
        }


def test_barcode_resolver_matches_upc_style_ndc() -> None:
    resolver = MedicationBarcodeResolverService(FakeNormalizer())  # type: ignore[arg-type]

    result = resolver.resolve(
        {
            "page_index": 0,
            "payload": "300071015723",
            "symbology": "UPCA",
        }
    )

    assert result["matched_ndc"] == "00071015723"
    assert result["drug_name_normalized"] == "atorvastatin"
    assert result["normalization_hook"] == "rxnorm_ndc_status"


def test_barcode_resolver_builds_hint_text() -> None:
    resolver = MedicationBarcodeResolverService(FakeNormalizer())  # type: ignore[arg-type]

    response = resolver.resolve_many(
        [
            {
                "page_index": 0,
                "payload": "300071015723",
                "symbology": "UPCA",
            }
        ]
    )

    assert response["matched_ndcs"] == ["00071015723"]
    assert "Medication: atorvastatin" in response["barcode_hint_text"]
    assert "NDC: 00071015723" in response["barcode_hint_text"]
