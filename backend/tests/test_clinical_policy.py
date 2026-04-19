from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from safety.clinical_policy import (
    CLINICAL_SAFE_REFUSAL,
    NO_EVIDENCE_SENTINEL,
    build_evidence_prefix,
    enforce_reference_gate,
    is_clinical_query,
)


def test_is_clinical_query_detects_med_variant_treatment() -> None:
    assert is_clinical_query("What is the dose of metformin?")
    assert is_clinical_query("Explain c.1012C>T and p.Arg338Cys")
    assert is_clinical_query("Create a treatment plan for this diagnosis")


def test_build_evidence_prefix_returns_refusal_sentinel_without_evidence() -> None:
    out = build_evidence_prefix("Should I take warfarin with aspirin?", {})
    assert out == NO_EVIDENCE_SENTINEL


def test_build_evidence_prefix_includes_evidence_instructions() -> None:
    out = build_evidence_prefix(
        "Should I take warfarin with aspirin?",
        {
            "evidence_text": "Warfarin and aspirin increase bleeding risk.",
            "evidence_sources": ["Guideline-1"],
        },
    )
    assert out != NO_EVIDENCE_SENTINEL
    assert "Clinical Evidence Mode" in out
    assert "Use ONLY the evidence provided below." in out
    assert "Warfarin and aspirin increase bleeding risk." in out
    assert "[Source:" in out or "[KB:" in out


def test_enforce_reference_gate_blocks_without_citations() -> None:
    text, meta = enforce_reference_gate(
        "Warfarin and aspirin have interaction risk.",
        {"_clinical_query": True, "_clinical_evidence_present": True},
    )
    assert text == CLINICAL_SAFE_REFUSAL
    assert meta["refused_no_citation"] is True
    assert meta["policy_refusal"] == "no_citation"


def test_enforce_reference_gate_allows_answer_with_citation() -> None:
    answer = "Use caution with bleeding risk [Source: Guideline-1]."
    text, meta = enforce_reference_gate(
        answer,
        {"_clinical_query": True, "_clinical_evidence_present": True},
    )
    assert text == answer
    assert meta["refused_no_citation"] is False


def test_non_clinical_prompts_not_forced_to_refusal() -> None:
    prompt = "Write a two-line poem about healthy habits."
    assert build_evidence_prefix(prompt, {}) == prompt
    text, meta = enforce_reference_gate(
        "Hydration and sleep improve wellness.",
        {"_clinical_query": False, "_clinical_evidence_present": False},
    )
    assert text == "Hydration and sleep improve wellness."
    assert meta["refused_no_citation"] is False


def test_benign_educational_queries_not_marked_clinical() -> None:
    assert is_clinical_query("Explain in plain language what medication adherence means.") is False
    assert is_clinical_query("What does ClinGen Definitive mean in simple terms?") is False
