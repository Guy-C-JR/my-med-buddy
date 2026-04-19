from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_URL_RE = re.compile(r"https?://", re.IGNORECASE)

_VARIANT_RE = re.compile(
    r"\b("
    r"c\.\d+[ACGT]>[ACGT]"
    r"|p\.[A-Za-z]{3}\d+[A-Za-z]{3}"
    r")\b"
)

_SPILLOVER_RE = re.compile(r"(^|\n)###\s*(Instruction|Input|Response)\s*:", re.IGNORECASE)

_REPORT_HEAD_RE = re.compile(
    r"(^|\n)#{2,}\s*(Evidence|Variant(?:\s+analysis)?|Treatment(?:\s+plan)?|References?)\b[:\s]*",
    re.IGNORECASE,
)

_TREATMENT_RE = re.compile(
    r"\b("
    r"treatment|therapy|gene\s+therapy|dose|dosing|prescrib(?:e|ed|ing)|prescription"
    r"|titrate|increase\s+(?:the\s+)?dose|decrease\s+(?:the\s+)?dose"
    r"|start(?:ing)?\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g|tablet|capsule|pill)"
    r"|stop(?:ping)?\s+(?:the\s+)?(?:medication|drug|dose|therapy)"
    r"|take\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g|tablet|capsule|pill)"
    r")\b",
    re.IGNORECASE,
)

_SAFE_REFUSAL = (
    "I can’t provide specific variants, links, or treatment plans without an explicit cited source "
    "(for example: a clinical report, a guideline excerpt, or a link you provide). "
    "If you share the source text/link, I can summarize it accurately."
)


@dataclass
class SafetyResult:
    blocked: bool = False
    reason: str | None = None
    trimmed: bool = False
    trim_reason: str | None = None
    strict_mode: bool = True
    allow_urls: bool = False
    allow_variants: bool = False
    allow_treatment: bool = False
    block_categories: list[str] = field(default_factory=list)
    trim_categories: list[str] = field(default_factory=list)


def _get_flag(context: dict[str, Any] | None, key: str, default: bool) -> bool:
    if not context:
        return default
    value = context.get(key)
    if value is None:
        return default
    return bool(value)


def sanitize_output(text: str, context: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """
    Sanitize model output to prevent spillover and high-risk hallucinated claims.
    Returns (sanitized_text, safety_metadata).
    """
    evidence_mode = (context or {}).get("evidence_mode", "strict")
    strict = evidence_mode != "off"

    allow_urls = _get_flag(context, "allow_urls", False) if strict else True
    allow_variants = _get_flag(context, "allow_variants", False) if strict else True
    allow_treatment = _get_flag(context, "allow_treatment", False) if strict else True
    result = SafetyResult(
        strict_mode=strict,
        allow_urls=allow_urls,
        allow_variants=allow_variants,
        allow_treatment=allow_treatment,
    )

    if not text:
        return text, result.__dict__

    output = text.strip()

    spillover_match = _SPILLOVER_RE.search(output)
    if spillover_match:
        output = output[: spillover_match.start()].strip()
        result.trimmed = True
        result.trim_reason = "template_spillover"
        result.trim_categories.append("template_spillover")

    heading_match = _REPORT_HEAD_RE.search(output)
    if heading_match:
        output = output[: heading_match.start()].strip()
        result.trimmed = True
        if result.trim_reason is None:
            result.trim_reason = "report_heading"
        if "report_heading" not in result.trim_categories:
            result.trim_categories.append("report_heading")

    if strict:
        if (not allow_urls) and _URL_RE.search(output):
            result.blocked = True
            result.reason = "url_detected"
            result.block_categories.append("url_detected")
            return _SAFE_REFUSAL, result.__dict__

        if (not allow_variants) and _VARIANT_RE.search(output):
            result.blocked = True
            result.reason = "variant_detected"
            result.block_categories.append("variant_detected")
            return _SAFE_REFUSAL, result.__dict__

        if (not allow_treatment) and _TREATMENT_RE.search(output):
            result.blocked = True
            result.reason = "treatment_language_detected"
            result.block_categories.append("treatment_language_detected")
            return _SAFE_REFUSAL, result.__dict__

    return output, result.__dict__
