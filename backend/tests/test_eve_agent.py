from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agent.eve_agent import EVEAgent
from agent.kb import KnowledgeSnippet
from safety.clinical_policy import CLINICAL_SAFE_REFUSAL


class FakeGateway:
    def __init__(self) -> None:
        self.called = False

    async def query(self, prompt: str, user_id: str | None = None, context: dict | None = None) -> dict:
        self.called = True
        return {
            "interaction_id": "int_1",
            "text": "Evidence-grounded answer [Source: user_report_v1]",
            "confidence": 0.9,
            "source": "jarvis_runtime",
            "used_gateway": True,
            "safety": {"blocked": False, "trimmed": False},
        }


class FakeKBService:
    async def check_interactions(self, medications, include_external=False):
        if len(medications) >= 2 and medications[0].lower().startswith("warfarin"):
            return [
                {
                    "drug_a": medications[0],
                    "drug_b": medications[1],
                    "severity": "major",
                    "mechanism": "Additive anticoagulant effect",
                    "management": "Consult clinician/pharmacist before combining.",
                }
            ]
        return []

    def get_all_gene_terms(self):
        return [
            ("CYP2C9", "CYP2C9"),
            ("cytochrome p450 family 2 subfamily c member 9", "CYP2C9"),
        ]

    async def get_clinpgx_guidance(
        self,
        *,
        drug_name=None,
        gene_symbol=None,
        include_provisional=True,
        include_live=True,
        limit=8,
    ):
        if (drug_name or "").lower() == "warfarin" and (gene_symbol or "").upper() == "CYP2C9":
            return {
                "drug_name": "warfarin",
                "gene_symbol": "CYP2C9",
                "published_matches": [
                    {
                        "drug_name": "warfarin",
                        "gene_symbol": "CYP2C9",
                        "cpic_level": "A",
                        "clinpgx_level_of_evidence": "1A",
                        "fda_label_pgx": "Actionable PGx",
                        "guideline_url": "https://www.clinpgx.org/guideline/example",
                        "publication_pmids": ["12345678"],
                        "status": "published",
                    }
                ],
                "provisional_matches": [],
                "live_annotations": {
                    "count": 2,
                    "results": [
                        {
                            "evidence_level": "1A",
                            "related_guidelines": ["Annotation of CPIC Guideline for warfarin and CYP2C9"],
                        }
                    ],
                },
                "has_actionable_guidance": True,
                "evidence_ids": ["clinpgx_local_cpic_pairs_v1", "clinpgx_live_clinical_annotation_v1"],
            }
        return None

    async def get_pubchem_compound(self, query: str):
        if str(query).lower() == "caffeine":
            return {
                "cid": 2519,
                "title": "caffeine",
                "molecular_formula": "C8H10N4O2",
                "molecular_weight": 194.19,
                "iupac_name": "1,3,7-trimethylpurine-2,6-dione",
                "canonical_smiles": "Cn1cnc2n(C)c(=O)n(C)c(=O)c12",
                "synonyms": ["caffeine", "1,3,7-Trimethylxanthine"],
            }
        return None


class FakeKBStore:
    def __init__(self, snippets=None):
        self._snippets = snippets or []

    def search(self, query: str, top_k: int = 5):
        return self._snippets[:top_k]


def test_clinical_query_without_evidence_refuses_without_model_call() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="What dose of warfarin should I take?",
            user_id="u1",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["text"] == CLINICAL_SAFE_REFUSAL
    assert result["eve"]["refused_reason"] == "no_evidence"


def test_clinical_query_with_evidence_returns_citations() -> None:
    gateway = FakeGateway()
    snippets = [
        KnowledgeSnippet(
            source_id="clingen/AARS1_pack_v1",
            title="AARS1",
            text="AARS1 clinical evidence snippet",
            tags=["aars1", "gene"],
        )
    ]
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore(snippets),
    )

    result = asyncio.run(
        eve.handle(
            query="Summarize AARS1 genetics evidence.",
            user_id="u2",
            context={"evidence_mode": "strict", "evidence_text": "User provided report text."},
        )
    )

    assert gateway.called is True
    assert "[Source:" in result["text"] or "[KB:" in result["text"] or "[DDI:" in result["text"]
    assert result["eve"]["evidence_used_ids"]


def test_ddi_intent_uses_deterministic_tool_path() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="Is there an interaction between warfarin and aspirin?",
            user_id="u3",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_tooling"
    assert "ddi_check" in result["eve"]["tools_called"]
    assert "[DDI:" in result["text"]


def test_ddi_voice_transcription_noise_is_normalized() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="Check interaction between Wörtherin and Ibu Profen.",
            user_id="u4",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_tooling"
    assert "warfarin" in result["text"].lower()
    assert "ibuprofen" in result["text"].lower()


def test_ddi_class_level_heart_medication_requests_clarification() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="Is my heart medication safe with alcohol?",
            user_id="u5",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_policy_clarify"
    assert result["eve"]["refused_reason"] == "needs_medication_clarification"
    assert result["clarification"]["needs_clarification"] is True
    assert result["clarification"]["clarification_type"] == "medication_class"
    option_values = {opt["value"] for opt in result["clarification"]["options"]}
    assert "statin_class" in option_values
    assert "beta_blocker_class" in option_values
    lowered = result["text"].lower()
    assert "statin" in lowered
    assert "beta blocker" in lowered


def test_ddi_class_level_antidepressant_requests_clarification() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="Can I combine antidepressants with ibuprofen?",
            user_id="u6",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_policy_clarify"
    assert result["eve"]["refused_reason"] == "needs_medication_clarification"
    assert result["clarification"]["needs_clarification"] is True
    assert result["clarification"]["clarification_type"] == "medication_class"
    option_values = {opt["value"] for opt in result["clarification"]["options"]}
    assert "ssri_class" in option_values
    assert "snri_class" in option_values
    lowered = result["text"].lower()
    assert "ssri" in lowered
    assert "snri" in lowered


def test_ddi_supported_class_pair_uses_tooling() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="Are there interactions between statins and alcohol?",
            user_id="u7",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_tooling"
    assert result.get("clarification") is None
    assert "[DDI:" in result["text"]
    assert "statins" in result["text"].lower()
    assert "statin_class" not in result["text"].lower()


def test_pgx_query_uses_clinpgx_guidance_tooling() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="What CPIC guidance exists for warfarin and CYP2C9?",
            user_id="u8",
            context={"evidence_mode": "strict"},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_tooling"
    assert "kb_clinpgx_guidance" in result["eve"]["tools_called"]


def test_pubchem_query_uses_pubchem_tooling() -> None:
    gateway = FakeGateway()
    eve = EVEAgent(
        model_gateway=gateway,  # type: ignore[arg-type]
        knowledge_base_service=FakeKBService(),  # type: ignore[arg-type]
        kb_store=FakeKBStore([]),
    )

    result = asyncio.run(
        eve.handle(
            query="What is the molecular formula of caffeine?",
            user_id="u8",
            context={},
        )
    )

    assert gateway.called is False
    assert result["source"] == "eve_tooling"
    assert "kb_pubchem_compound" in result["eve"]["tools_called"]
    assert "C8H10N4O2" in result["text"]
