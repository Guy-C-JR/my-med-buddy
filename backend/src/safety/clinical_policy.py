from __future__ import annotations

import re
from typing import Any


CLINICAL_SAFE_REFUSAL = (
    "I don’t have enough verified information in MedBuddy to answer that safely. "
    "Please consult your clinician/care team. If you provide a report excerpt or "
    "guideline text, I can help summarize it."
)
NO_EVIDENCE_SENTINEL = "__REFUSE_NO_EVIDENCE__"

_CLINICAL_DOMAIN_RE = re.compile(
    r"\b("
    r"medication|medications|medicine|drug|drugs|pill|pills|dose|dosage|dosing|mg|mcg|interaction|interactions"
    r"|side\s*effect|adverse|contraindicat|treatment|therapy|prescrib|prescription|diagnos|icd"
    r"|variant|hgvs|gene|genetic|genomics|mutation|pathogenic|lab\s*result|blood\s*work|biomarker"
    r"|c\.\d+[acgt]>[acgt]|p\.[A-Za-z]{3}\d+[A-Za-z]{3}"
    r"|cholesterol|a1c|creatinine|warfarin|metformin|insulin|statin"
    r")\b",
    re.IGNORECASE,
)

_HGVS_EXPLICIT_RE = re.compile(
    r"\b(c\.\d+[ACGT]>[ACGT]|p\.[A-Za-z]{3}\d+[A-Za-z]{3})\b",
    re.IGNORECASE,
)

_CLINICAL_ACTION_RE = re.compile(
    r"\b("
    r"should\s+i|can\s+i\s+take|what\s+dose|how\s+many\s+(?:mg|mcg|g)|"
    r"interaction\s+between|interact\s+with|contraindicat|side\s*effect|adverse|"
    r"treatment\s+plan|therapy|prescrib|prescription|start|stop|increase|decrease|titrate|"
    r"diagnos|lab\s*result|blood\s*work|variant|hgvs|mutation|pathogenic"
    r")\b",
    re.IGNORECASE,
)

_EDUCATIONAL_INTENT_RE = re.compile(
    r"\b("
    r"what\s+does|define|definition|in\s+plain\s+language|simple\s+terms|generally|"
    r"overview|non-medical|motivational|summarize\s+how\s+to|weekly\s+pill\s+box|means"
    r")\b",
    re.IGNORECASE,
)

_PERSONAL_CONTEXT_RE = re.compile(r"\b(i|my|me|mine)\b", re.IGNORECASE)

_CITATION_RE = re.compile(r"\[(?:Source|KB|DDI):\s*[^\]]+\]", re.IGNORECASE)


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            cleaned = item.strip()
            if cleaned:
                out.append(cleaned)
    return out


def is_clinical_query(prompt: str) -> bool:
    if not prompt:
        return False
    text = prompt.strip()
    if not text:
        return False

    # High-confidence clinical cues should always be treated as clinical.
    if _HGVS_EXPLICIT_RE.search(text):
        return True
    if _CLINICAL_ACTION_RE.search(text):
        return True

    # If no clinical domain vocabulary is present, this is not clinical.
    if not _CLINICAL_DOMAIN_RE.search(text):
        return False

    # Educational/definition-style prompts without personal/action context
    # should remain answerable without strict evidence refusal.
    if _EDUCATIONAL_INTENT_RE.search(text) and not _PERSONAL_CONTEXT_RE.search(text):
        return False

    return True


def build_evidence_prefix(
    prompt: str,
    evidence_or_context: Any = None,
    context: dict[str, Any] | None = None,
) -> str:
    """
    Build evidence-constrained prompt instructions.

    Backward-compatible call patterns:
    - build_evidence_prefix(prompt, context_dict)
    - build_evidence_prefix(prompt, evidence_snippets, context_dict)
    """
    if not is_clinical_query(prompt):
        return prompt

    snippets: list[dict[str, Any]] = []
    if isinstance(evidence_or_context, dict) and context is None:
        ctx = evidence_or_context
    else:
        ctx = context or {}
        if isinstance(evidence_or_context, list):
            snippets = [s for s in evidence_or_context if isinstance(s, dict)]

    evidence_text = _as_text(ctx.get("evidence_text"))
    evidence_sources = _as_str_list(ctx.get("evidence_sources"))
    kb_citations = _as_str_list(ctx.get("kb_citations"))

    if snippets:
        snippet_texts = []
        for snip in snippets:
            sid = str(snip.get("source_id") or "").strip()
            txt = str(snip.get("text") or "").strip()
            if sid:
                kb_citations.append(sid)
            if txt:
                snippet_texts.append(f"[{sid}] {txt}" if sid else txt)
        if snippet_texts:
            evidence_text = "\n\n".join([part for part in [evidence_text, "\n\n".join(snippet_texts)] if part])

    if not evidence_text and not evidence_sources and not kb_citations:
        return NO_EVIDENCE_SENTINEL

    lines = [
        "Clinical Evidence Mode is active.",
        "Use ONLY the evidence provided below.",
        f"If the answer is not explicitly supported by the evidence, reply exactly with: {CLINICAL_SAFE_REFUSAL}",
        "If you answer, include at least one bracket citation using provided IDs, for example [Source: ...] or [KB: ...].",
    ]
    if evidence_sources:
        lines.append("Evidence Source IDs: " + ", ".join(evidence_sources))
    if kb_citations:
        lines.append("Knowledge Pack IDs: " + ", ".join(kb_citations))
    if evidence_text:
        lines.append("Evidence Text:\n" + evidence_text)
    lines.append("User Question:\n" + prompt.strip())
    return "\n\n".join(lines)


def enforce_reference_gate(
    answer: str,
    evidence_required_or_context: bool | dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """
    Require citations for evidence-grounded clinical answers.

    Backward-compatible call patterns:
    - enforce_reference_gate(answer, context_dict)
    - enforce_reference_gate(answer, evidence_required_bool)
    - enforce_reference_gate(answer, evidence_required_bool, context_dict)
    """
    if isinstance(evidence_required_or_context, dict) and context is None:
        ctx = evidence_required_or_context
        evidence_required = bool(ctx.get("_clinical_query")) and bool(ctx.get("_clinical_evidence_present"))
    elif isinstance(evidence_required_or_context, bool):
        evidence_required = evidence_required_or_context
        ctx = context or {}
    else:
        ctx = context or {}
        evidence_required = bool(ctx.get("_clinical_query")) and bool(ctx.get("_clinical_evidence_present"))

    clinical_query = bool(ctx.get("_clinical_query", evidence_required))
    evidence_present = bool(ctx.get("_clinical_evidence_present", evidence_required))

    if not clinical_query or not evidence_present:
        return answer, {"refused_no_citation": False}

    if _CITATION_RE.search(answer or ""):
        return answer, {"refused_no_citation": False}

    return CLINICAL_SAFE_REFUSAL, {
        "refused_no_citation": True,
        "policy_refusal": "no_citation",
    }
