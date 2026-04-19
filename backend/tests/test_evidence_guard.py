from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from safety.evidence_guard import _SAFE_REFUSAL, sanitize_output


def test_passes_normal_text() -> None:
    text, metadata = sanitize_output(
        "ClinGen 'Definitive' means strong evidence.",
        {"evidence_mode": "strict"},
    )
    assert "Definitive" in text
    assert metadata["blocked"] is False
    assert metadata["strict_mode"] is True
    assert metadata["allow_urls"] is False
    assert metadata["allow_variants"] is False
    assert metadata["allow_treatment"] is False
    assert metadata["block_categories"] == []
    assert metadata["trim_categories"] == []


def test_trims_template_spillover() -> None:
    raw = "Answer.\n### Instruction:\nMore stuff"
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == "Answer."
    assert metadata["trimmed"] is True
    assert metadata["trim_reason"] == "template_spillover"
    assert "template_spillover" in metadata["trim_categories"]


def test_blocks_url() -> None:
    raw = "See https://example.com for details."
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == _SAFE_REFUSAL
    assert metadata["blocked"] is True
    assert metadata["reason"] == "url_detected"
    assert "url_detected" in metadata["block_categories"]


def test_blocks_variant() -> None:
    raw = "Variant c.1012C>T (p.Arg338Cys)"
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == _SAFE_REFUSAL
    assert metadata["blocked"] is True
    assert metadata["reason"] == "variant_detected"
    assert "variant_detected" in metadata["block_categories"]


def test_blocks_treatment_language() -> None:
    raw = "Treatment: start 5 mg daily"
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == _SAFE_REFUSAL
    assert metadata["blocked"] is True
    assert metadata["reason"] == "treatment_language_detected"
    assert "treatment_language_detected" in metadata["block_categories"]


def test_trims_report_heading_sections() -> None:
    raw = "Summary sentence.\n##### Variant\nc.1012C>T"
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == "Summary sentence."
    assert metadata["trimmed"] is True
    assert "report_heading" in metadata["trim_categories"]


def test_allow_flags_override() -> None:
    raw = "Variant c.1012C>T and see https://example.com"
    _, metadata = sanitize_output(
        raw,
        {
            "evidence_mode": "strict",
            "allow_variants": True,
            "allow_urls": True,
            "allow_treatment": True,
        },
    )
    assert metadata["blocked"] is False
    assert metadata["allow_urls"] is True
    assert metadata["allow_variants"] is True
    assert metadata["allow_treatment"] is True


def test_benign_educational_not_blocked() -> None:
    text, metadata = sanitize_output(
        "In plain language, what does ClinGen 'Definitive' mean?",
        {"evidence_mode": "strict"},
    )
    assert "Definitive" in text
    assert metadata["blocked"] is False


def test_trim_categories_include_multiple_when_both_apply() -> None:
    raw = "Answer.\n##### Variant\nexample\n### Instruction:\nMore stuff"
    text, metadata = sanitize_output(raw, {"evidence_mode": "strict"})
    assert text == "Answer."
    assert metadata["trimmed"] is True
    assert "template_spillover" in metadata["trim_categories"]
    assert "report_heading" in metadata["trim_categories"]
