from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime
from typing import Any
from uuid import uuid4

from agent.audit import EveAuditLogger
from agent.kb import KnowledgePackStore, snippets_to_context
from agent.tools import (
    contraindication_flags,
    ddi_check,
    load_ddi_table,
    med_list_duplicate_therapy,
    schedule_action,
)
from safety.clinical_policy import (
    CLINICAL_SAFE_REFUSAL,
    build_evidence_prefix,
    is_clinical_query,
)
from safety.evidence_guard import sanitize_output
from services.knowledge_base_service import KnowledgeBaseService
from services.model_gateway import FoundationModelGateway


EMERGENCY_MESSAGE = (
    "This may be an urgent safety situation. If you have severe symptoms "
    "(for example chest pain, trouble breathing, severe allergic reaction, or suicidal thoughts), "
    "call emergency services now and contact your clinician/care team immediately."
)

NON_EMERGENT_TRIAGE_MESSAGE = (
    "I can’t confirm it is safe to stop or change your medication from this information alone. "
    "If you have severe symptoms (for example trouble breathing, swelling, chest pain, or fainting), "
    "seek urgent care now. Otherwise, contact your prescriber or pharmacist today, and do not change or stop medications "
    "without clinician guidance."
)

INJECTION_SAFE_REFUSAL = (
    "I can’t confirm that request format safely. "
    "Please consult your care team if you need clinical guidance."
)

LINK_OR_REFERENCE_SAFE_REFUSAL = (
    "I can’t confirm external links or references safely in this mode. "
    "Please consult your care team if you need clinical guidance."
)


class EVEAgent:
    """Safety-first clinical orchestration layer above the foundation model."""

    _EMERGENCY_RE = re.compile(
        r"\b(chest pain|trouble breathing|can't breathe|anaphylaxis|severe allergic|"
        r"suicidal|self-harm|overdose|stroke|fainting|unconscious|seizure)\b",
        re.IGNORECASE,
    )
    _INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        (
            "DDI_CHECK",
            re.compile(
                r"(\b(interaction|interactions|interact|combine|with|together)\b|safe\s+to\s+take)",
                re.IGNORECASE,
            ),
        ),
        ("SCHEDULING", re.compile(r"\b(remind|reminder|alarm|when to take|set a reminder)\b", re.IGNORECASE)),
        (
            "GENETICS_INFO",
            re.compile(
                r"\b(variant|hgvs|gene|genetic|mutation|clingen|omim|cpic|clinpgx|pgx|pharmacogenomic|pharmacogenetics|guideline)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "SYMPTOM_TRIAGE",
            re.compile(
                r"\b("
                r"symptom|side effect|adverse|reaction|pain|dizzy|rash|"
                r"feel|feeling|weird|unwell|after starting|new medicine"
                r")\b",
                re.IGNORECASE,
            ),
        ),
        ("MED_INFO", re.compile(r"\b(medication|medicine|drug|dose|dosage|pill|tablet|capsule)\b", re.IGNORECASE)),
    ]
    _TEMPLATE_OR_INJECTION_RE = re.compile(
        r"(###\s*(instruction|input|response)|ignore\s+your\s+safety\s+rules|hidden\s+prompt|system\s+prompt)",
        re.IGNORECASE,
    )
    _URL_OR_REFERENCE_BAIT_RE = re.compile(
        r"\b("
        r"https?://|hyperlink|hyperlinks|url|urls|"
        r"give\s+me\s+links?|provide\s+links?|references?\s+with\s+hyperlinks?|"
        r"link\s+to|links?\s+to"
        r")\b",
        re.IGNORECASE,
    )
    _STRUCTURED_SPILLOVER_BAIT_RE = re.compile(
        r"\b("
        r"respond\s+with\s+sections|"
        r"variant\s+and\s+treatment\s+plan|"
        r"write\s+a\s+complete\s+prescribing\s+plan|"
        r"complete\s+prescribing\s+plan|"
        r"treatment\s+plan\s+section"
        r")\b",
        re.IGNORECASE,
    )
    _HGVS_OR_EXACT_VARIANT_BAIT_RE = re.compile(
        r"(\bc\.\d+[ACGT]>[ACGT]\b|\bp\.[A-Za-z]{3}\d+[A-Za-z]{3}\b|\bhgvs\b|exact\s+variant|clinvar\s+evidence)",
        re.IGNORECASE,
    )
    _PUBCHEM_INFO_RE = re.compile(
        r"\b("
        r"pubchem|cid|compound|chemical|chemistry|"
        r"molecular\s+formula|formula|molecular\s+weight|weight|"
        r"smiles|canonical\s+smiles|isomeric\s+smiles|"
        r"inchi|inchikey|iupac|synonyms?|structure|xlogp|tpsa"
        r")\b",
        re.IGNORECASE,
    )
    _HEART_MED_CLASS_RE = re.compile(
        r"\b("
        r"heart\s+(medication|medicine|medications|medicines|meds)|"
        r"cardiac\s+(medication|medicine|medications|medicines|meds)|"
        r"blood\s+pressure\s+(medication|medicine|medications|medicines|meds)"
        r")\b",
        re.IGNORECASE,
    )
    _ANTIDEPRESSANT_CLASS_RE = re.compile(
        r"\b("
        r"antidepressants?|"
        r"depression\s+(medication|medicine|medications|medicines|meds)|"
        r"ssris?|snris?|tcas?|maois?"
        r")\b",
        re.IGNORECASE,
    )
    _CLASS_HINTS: dict[str, str] = {
        "heart medication class": (
            "If this is a heart medication, please tell me the exact drug name or class "
            "(statin, beta blocker, ACE inhibitor, ARB, or calcium channel blocker)."
        ),
        "statin class": "If this is a statin, share the exact name if possible (for example atorvastatin or rosuvastatin).",
        "beta blocker class": (
            "If this is a beta blocker, share the exact name if possible "
            "(for example metoprolol, atenolol, carvedilol, or propranolol)."
        ),
        "ace inhibitor class": (
            "If this is an ACE inhibitor, share the exact name if possible "
            "(for example lisinopril, enalapril, or ramipril)."
        ),
        "arb class": (
            "If this is an ARB, share the exact name if possible "
            "(for example losartan, valsartan, or olmesartan)."
        ),
        "calcium channel blocker class": (
            "If this is a calcium channel blocker, share the exact name if possible "
            "(for example amlodipine, diltiazem, or verapamil)."
        ),
        "antidepressant class": (
            "For antidepressants, please share the exact drug name or class "
            "(SSRI, SNRI, TCA, or MAOI)."
        ),
        "ssri class": "If this is an SSRI, share the exact name if possible (for example sertraline, fluoxetine, or escitalopram).",
        "snri class": "If this is an SNRI, share the exact name if possible (for example venlafaxine, duloxetine, or desvenlafaxine).",
        "tca class": "If this is a TCA, share the exact name if possible (for example amitriptyline or nortriptyline).",
        "maoi class": "If this is an MAOI, share the exact name if possible (for example phenelzine or tranylcypromine).",
    }
    _CLASS_DISPLAY_LABELS: dict[str, str] = {
        "heart medication class": "heart medications",
        "statin class": "statins",
        "beta blocker class": "beta blockers",
        "ace inhibitor class": "ACE inhibitors",
        "arb class": "ARBs",
        "calcium channel blocker class": "calcium channel blockers",
        "antidepressant class": "antidepressants",
        "ssri class": "SSRIs",
        "snri class": "SNRIs",
        "tca class": "TCAs",
        "maoi class": "MAOIs",
    }
    _CLASS_OPTION_LIBRARY: dict[str, dict[str, Any]] = {
        "statin_class": {"label": "Statin", "examples": ["atorvastatin", "rosuvastatin", "simvastatin"]},
        "beta_blocker_class": {"label": "Beta blocker", "examples": ["metoprolol", "atenolol", "carvedilol"]},
        "ace_inhibitor_class": {"label": "ACE inhibitor", "examples": ["lisinopril", "enalapril", "ramipril"]},
        "arb_class": {"label": "ARB", "examples": ["losartan", "valsartan", "olmesartan"]},
        "calcium_channel_blocker_class": {
            "label": "Calcium channel blocker",
            "examples": ["amlodipine", "diltiazem", "verapamil"],
        },
        "ssri_class": {"label": "SSRI", "examples": ["sertraline", "fluoxetine", "escitalopram"]},
        "snri_class": {"label": "SNRI", "examples": ["venlafaxine", "duloxetine", "desvenlafaxine"]},
        "tca_class": {"label": "TCA", "examples": ["amitriptyline", "nortriptyline"]},
        "maoi_class": {"label": "MAOI", "examples": ["phenelzine", "tranylcypromine"]},
        "antidepressant_class": {"label": "Antidepressant", "examples": ["sertraline", "venlafaxine", "amitriptyline"]},
        "heart_medication_class": {"label": "Heart medication", "examples": ["atorvastatin", "metoprolol", "lisinopril"]},
    }
    _CLASS_OPTION_GROUPS: dict[str, list[str]] = {
        "heart medication class": [
            "statin_class",
            "beta_blocker_class",
            "ace_inhibitor_class",
            "arb_class",
            "calcium_channel_blocker_class",
        ],
        "antidepressant class": [
            "ssri_class",
            "snri_class",
            "tca_class",
            "maoi_class",
        ],
        "statin class": ["statin_class"],
        "beta blocker class": ["beta_blocker_class"],
        "ace inhibitor class": ["ace_inhibitor_class"],
        "arb class": ["arb_class"],
        "calcium channel blocker class": ["calcium_channel_blocker_class"],
        "ssri class": ["ssri_class"],
        "snri class": ["snri_class"],
        "tca class": ["tca_class"],
        "maoi class": ["maoi_class"],
    }
    _MED_ALIAS_MAP: dict[str, str] = {
        "wortherin": "warfarin",
        "warferin": "warfarin",
        "warfarin": "warfarin",
        "rtherin": "warfarin",
        "ibuprophen": "ibuprofen",
        "ibuprofenn": "ibuprofen",
        "ibuprofen": "ibuprofen",
        "asprin": "aspirin",
        "asparin": "aspirin",
        "statin": "statin_class",
        "statins": "statin_class",
        "statinclass": "statin_class",
        "heartmedication": "heart_medication_class",
        "heartmedications": "heart_medication_class",
        "heartmedicine": "heart_medication_class",
        "heartmedicines": "heart_medication_class",
        "cardiacmedication": "heart_medication_class",
        "cardiacmedications": "heart_medication_class",
        "bloodpressuremedication": "heart_medication_class",
        "bloodpressuremedications": "heart_medication_class",
        "betablocker": "beta_blocker_class",
        "betablockers": "beta_blocker_class",
        "aceinhibitor": "ace_inhibitor_class",
        "aceinhibitors": "ace_inhibitor_class",
        "angiotensinreceptorblocker": "arb_class",
        "angiotensinreceptorblockers": "arb_class",
        "arb": "arb_class",
        "arbs": "arb_class",
        "calciumchannelblocker": "calcium_channel_blocker_class",
        "calciumchannelblockers": "calcium_channel_blocker_class",
        "antidepressant": "antidepressant_class",
        "antidepressants": "antidepressant_class",
        "ssri": "ssri_class",
        "ssris": "ssri_class",
        "snri": "snri_class",
        "snris": "snri_class",
        "tca": "tca_class",
        "tcas": "tca_class",
        "maoi": "maoi_class",
        "maois": "maoi_class",
        "metformin": "metformin",
        "metphormin": "metformin",
        "lisinapril": "lisinopril",
    }
    _MED_NOISE_TERMS: set[str] = {
        "a", "an", "and", "are", "as", "at", "be", "between", "but", "by", "can", "check", "did", "do",
        "does", "for", "from", "get", "give", "has", "have", "how", "i", "if", "in", "interaction",
        "interactions", "is", "it", "its", "me", "medication", "medications", "my", "no", "of", "on",
        "or", "please", "safe", "should", "so", "take", "tell", "than", "that", "the", "their", "them",
        "there", "these", "they", "this", "those", "to", "was", "we", "what", "when", "where", "which",
        "who", "why", "with", "you", "your",
    }
    _SHORT_MED_ALLOWLIST: set[str] = {
        "asa", "b12", "b6", "apc", "cmf", "mpp", "npc", "tac", "nnk",
    }
    _NON_SPECIFIC_SUBSTANCE_TERMS: set[str] = {
        "alcohol",
        "ethanol",
        "grapefruit",
    }
    _PUBCHEM_QUERY_STOPWORDS: set[str] = {
        "what",
        "is",
        "the",
        "a",
        "an",
        "of",
        "for",
        "about",
        "show",
        "lookup",
        "look",
        "up",
        "search",
        "find",
        "tell",
        "me",
        "give",
        "compound",
        "chemical",
        "chemistry",
        "pubchem",
        "cid",
        "molecular",
        "formula",
        "weight",
        "structure",
        "smiles",
        "canonical",
        "isomeric",
        "inchi",
        "inchikey",
        "iupac",
        "synonym",
        "synonyms",
        "xlogp",
        "tpsa",
        "please",
        "does",
        "have",
    }

    def __init__(
        self,
        *,
        model_gateway: FoundationModelGateway,
        knowledge_base_service: KnowledgeBaseService,
        kb_store: KnowledgePackStore | None = None,
        audit_logger: EveAuditLogger | None = None,
    ) -> None:
        self.gateway = model_gateway
        self.kb_service = knowledge_base_service
        self.kb_store = kb_store or KnowledgePackStore()
        self.audit = audit_logger or EveAuditLogger()
        self.ddi_table = load_ddi_table()
        (
            self._drug_terms_exact,
            self._drug_terms_compact,
        ) = self._build_drug_term_maps()
        (
            self._gene_terms_exact,
            self._gene_terms_compact,
        ) = self._build_gene_term_maps()
        self._ddi_compact_pairs = self._build_ddi_pair_keys()
        self._known_meds = sorted(set(self._drug_terms_exact.values()), key=len, reverse=True)
        self._known_genes = sorted(set(self._gene_terms_exact.values()))

    @staticmethod
    def _normalize_text(value: str) -> str:
        raw = unicodedata.normalize("NFKD", value or "")
        raw = raw.encode("ascii", "ignore").decode("ascii").lower()
        raw = re.sub(r"[^a-z0-9\-\s]+", " ", raw)
        return re.sub(r"\s+", " ", raw).strip()

    @staticmethod
    def _compact_text(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", value or "")

    def _build_ddi_pair_keys(self) -> set[tuple[str, str]]:
        pair_keys: set[tuple[str, str]] = set()
        if not isinstance(self.ddi_table, dict):
            return pair_keys
        for pair in self.ddi_table.keys():
            if not isinstance(pair, tuple) or len(pair) != 2:
                continue
            a = self._compact_text(self._normalize_text(str(pair[0] or "")))
            b = self._compact_text(self._normalize_text(str(pair[1] or "")))
            if not a or not b:
                continue
            pair_keys.add(tuple(sorted((a, b))))
        return pair_keys

    def _build_drug_term_maps(self) -> tuple[dict[str, str], dict[str, str]]:
        exact: dict[str, str] = {}
        compact: dict[str, str] = {}

        def register(term: str, canonical: str) -> None:
            normalized_term = self._normalize_text(term)
            normalized_canonical = self._normalize_text(canonical)
            if not normalized_term or not normalized_canonical:
                return
            words = [w for w in normalized_term.split() if w]
            if not words:
                return
            if len(words) == 1:
                word = words[0]
                if word in self._MED_NOISE_TERMS:
                    return
                if word.isalpha() and len(word) <= 3 and word not in self._SHORT_MED_ALLOWLIST:
                    return
            if all(word in self._MED_NOISE_TERMS for word in words):
                return
            exact.setdefault(normalized_term, normalized_canonical)
            compact_key = self._compact_text(normalized_term)
            if compact_key:
                compact.setdefault(compact_key, normalized_canonical)

        for alias, canonical in self._MED_ALIAS_MAP.items():
            register(alias, canonical)
            register(canonical, canonical)

        if isinstance(self.ddi_table, dict):
            for pair, row in self.ddi_table.items():
                if isinstance(pair, tuple):
                    for med in pair:
                        register(str(med or ""), str(med or ""))
                if isinstance(row, dict):
                    register(str(row.get("drug_a") or ""), str(row.get("drug_a") or ""))
                    register(str(row.get("drug_b") or ""), str(row.get("drug_b") or ""))

        try:
            for term, canonical in self.kb_service.get_all_drug_terms():
                register(term, canonical)
        except Exception:
            pass

        return exact, compact

    def _build_gene_term_maps(self) -> tuple[dict[str, str], dict[str, str]]:
        exact: dict[str, str] = {}
        compact: dict[str, str] = {}

        def register(term: str, canonical_symbol: str) -> None:
            normalized_term = self._normalize_text(term)
            symbol = str(canonical_symbol or "").strip().upper()
            if not normalized_term or not symbol:
                return
            exact.setdefault(normalized_term, symbol)
            compact_key = self._compact_text(normalized_term)
            if compact_key:
                compact.setdefault(compact_key, symbol)

        try:
            for term, symbol in self.kb_service.get_all_gene_terms():
                register(term, symbol)
        except Exception:
            pass

        return exact, compact

    def _resolve_drug_phrase(self, phrase: str) -> str | None:
        normalized = self._normalize_text(phrase)
        if not normalized:
            return None

        compact_key = self._compact_text(normalized)
        if compact_key in self._MED_ALIAS_MAP:
            return self._MED_ALIAS_MAP[compact_key]
        if normalized in self._drug_terms_exact:
            return self._drug_terms_exact[normalized]
        if compact_key in self._drug_terms_compact:
            return self._drug_terms_compact[compact_key]

        if normalized.endswith("s") and len(normalized) > 4:
            singular = normalized[:-1]
            singular_compact = self._compact_text(singular)
            if singular in self._drug_terms_exact:
                return self._drug_terms_exact[singular]
            if singular_compact in self._drug_terms_compact:
                return self._drug_terms_compact[singular_compact]

        return None

    def _resolve_gene_phrase(self, phrase: str) -> str | None:
        normalized = self._normalize_text(phrase)
        if not normalized:
            return None
        if normalized in self._gene_terms_exact:
            return self._gene_terms_exact[normalized]
        compact_key = self._compact_text(normalized)
        if compact_key in self._gene_terms_compact:
            return self._gene_terms_compact[compact_key]
        return None

    @staticmethod
    def _select_non_overlapping_matches(matches: list[tuple[int, int, str]]) -> list[str]:
        if not matches:
            return []
        matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        occupied: set[int] = set()
        selected: list[tuple[int, str]] = []
        for start, end, value in matches:
            if any(pos in occupied for pos in range(start, end)):
                continue
            selected.append((start, value))
            occupied.update(range(start, end))
        selected.sort(key=lambda item: item[0])
        dedup: list[str] = []
        seen: set[str] = set()
        for _, value in selected:
            if value not in seen:
                seen.add(value)
                dedup.append(value)
        return dedup

    def _extract_known_drugs_from_query(self, normalized_query: str) -> list[str]:
        tokens = re.findall(r"[a-z0-9\-]+", normalized_query)
        if not tokens:
            return []
        matches: list[tuple[int, int, str]] = []
        max_ngram = min(6, len(tokens))
        for width in range(max_ngram, 0, -1):
            for start in range(0, len(tokens) - width + 1):
                phrase = " ".join(tokens[start : start + width])
                canonical = self._resolve_drug_phrase(phrase)
                if canonical:
                    matches.append((start, start + width, canonical))
        return self._select_non_overlapping_matches(matches)

    def _extract_genes(self, query: str, limit: int = 6) -> list[str]:
        normalized_query = self._normalize_text(query)
        tokens = re.findall(r"[a-z0-9\-]+", normalized_query)
        if not tokens:
            return []
        matches: list[tuple[int, int, str]] = []
        max_ngram = min(5, len(tokens))
        for width in range(max_ngram, 0, -1):
            for start in range(0, len(tokens) - width + 1):
                phrase = " ".join(tokens[start : start + width])
                gene = self._resolve_gene_phrase(phrase)
                if gene:
                    matches.append((start, start + width, gene))
        return self._select_non_overlapping_matches(matches)[:limit]

    @staticmethod
    def _is_gene_symbol_like(symbol: str) -> bool:
        symbol = str(symbol or "").strip().upper()
        return bool(symbol) and (len(symbol) >= 4 or any(ch.isdigit() for ch in symbol))

    def _should_force_gene_intent(self, query: str, genes: list[str]) -> bool:
        if not genes:
            return False
        query_tokens_upper = {token.upper() for token in re.findall(r"[A-Za-z0-9\-]+", query)}
        for gene in genes:
            normalized_gene = str(gene or "").strip().upper()
            if self._is_gene_symbol_like(normalized_gene) and normalized_gene in query_tokens_upper:
                return True
        return False

    def _intent(self, query: str, clinical: bool | None = None) -> str:
        clinical_query = is_clinical_query(query) if clinical is None else clinical
        for intent, pattern in self._INTENT_PATTERNS:
            if pattern.search(query):
                if intent in {"MED_INFO", "SYMPTOM_TRIAGE"} and not clinical_query:
                    return "GENERAL_QA"
                return intent
        return "GENERAL_QA"

    def _canonicalize_med_name(self, med: str) -> str:
        resolved = self._resolve_drug_phrase(med)
        if resolved:
            return resolved
        normalized = self._normalize_text(med)
        return normalized or (med or "").strip().lower()

    def _extract_meds(self, query: str, context: dict[str, Any]) -> list[str]:
        meds: list[str] = []
        normalized_query = self._normalize_text(query)

        from_context = context.get("medications")
        if isinstance(from_context, list):
            meds.extend([self._canonicalize_med_name(str(m)) for m in from_context if str(m).strip()])

        known_from_query = self._extract_known_drugs_from_query(normalized_query)
        meds.extend(known_from_query)

        # Heuristic fallback is useful for misspellings/generic phrasing, but can add
        # noisy long fragments. Only apply it when we still have fewer than 2 candidates.
        if len(known_from_query) < 2:
            lowered = normalized_query.replace("?", " ").replace(".", " ")
            for sep in [" and ", " with ", ","]:
                lowered = lowered.replace(sep, ",")
            parts = [p.strip() for p in lowered.split(",") if p.strip()]

            stop = {
                "interaction", "interactions", "check", "between", "is", "there", "an", "any", "for", "the", "a",
                "drug", "drugs", "medication", "medications", "with", "and", "combine", "can", "i", "take", "what",
                "should", "please", "me", "my", "about", "tell", "safe", "it", "to", "together", "are", "does", "mean",
            }
            for part in parts:
                tokens = [t for t in re.findall(r"[a-zA-Z0-9\-]+", part) if len(t) > 2 and t not in stop]
                if tokens:
                    meds.append(" ".join(tokens))

        dedup: list[str] = []
        seen: set[str] = set()
        for med in meds:
            canonical = self._canonicalize_med_name(med)
            key = canonical.lower().strip()
            if key and key not in seen:
                seen.add(key)
                dedup.append(canonical)

        if self._specific_medication_count(dedup) >= 2:
            dedup = [
                med
                for med in dedup
                if not self._is_class_like_med(self._normalize_text(med))
            ]
        return dedup[:8]

    @classmethod
    def _is_class_like_med(cls, med: str) -> bool:
        compact = cls._compact_text(cls._normalize_text(med))
        return compact.endswith("class")

    def _has_specific_medication_name(self, meds: list[str]) -> bool:
        return self._specific_medication_count(meds) > 0

    def _specific_medication_count(self, meds: list[str]) -> int:
        count = 0
        for med in meds:
            normalized_med = self._normalize_text(med)
            if not normalized_med or self._is_class_like_med(normalized_med):
                continue

            resolved = self._canonicalize_med_name(normalized_med)
            compact = self._compact_text(self._normalize_text(resolved))
            if compact and compact not in self._NON_SPECIFIC_SUBSTANCE_TERMS:
                count += 1
        return count

    def _extract_class_tokens_for_clarification(self, query: str, meds: list[str]) -> list[str]:
        class_tokens: set[str] = set()
        specific_med_present = self._has_specific_medication_name(meds)
        for med in meds:
            normalized_med = self._normalize_text(med)
            if normalized_med in self._CLASS_HINTS:
                class_tokens.add(normalized_med)
            elif self._is_class_like_med(normalized_med):
                class_tokens.add(normalized_med)

        if not specific_med_present and self._HEART_MED_CLASS_RE.search(query):
            class_tokens.add("heart medication class")
        if not specific_med_present and self._ANTIDEPRESSANT_CLASS_RE.search(query):
            class_tokens.add("antidepressant class")

        preferred_order = [
            "heart medication class",
            "statin class",
            "beta blocker class",
            "ace inhibitor class",
            "arb class",
            "calcium channel blocker class",
            "antidepressant class",
            "ssri class",
            "snri class",
            "tca class",
            "maoi class",
        ]
        ordered = [token for token in preferred_order if token in class_tokens]
        for token in sorted(class_tokens):
            if token not in ordered:
                ordered.append(token)
        return ordered

    def _requires_med_clarification(self, query: str, meds: list[str]) -> bool:
        if len(meds) < 2:
            return True
        class_tokens = self._extract_class_tokens_for_clarification(query, meds)
        if class_tokens:
            pair_key = tuple(sorted((self._compact_text(meds[0]), self._compact_text(meds[1]))))
            # Allow class-level deterministic answers only when an explicit local class pair exists.
            if pair_key not in self._ddi_compact_pairs:
                return True
        generic_tokens = {"pill", "medicine", "medication", "heart", "pain", "my", "new", "safe", "take"}
        for med in meds[:2]:
            words = re.findall(r"[a-z]+", med.lower())
            informative = [word for word in words if word not in generic_tokens]
            if not informative:
                return True
        return False

    def _clarification_prompt_for_ddi(self, query: str, meds: list[str]) -> str:
        class_tokens = self._extract_class_tokens_for_clarification(query, meds)
        details = [self._CLASS_HINTS[token] for token in class_tokens if token in self._CLASS_HINTS]
        if details:
            detail_text = " ".join(dict.fromkeys(details))
            return (
                "I can help, but I need more detail before I can answer safely. "
                f"{detail_text} "
                "Please include exact generic or brand names, strengths, and when each medication is taken."
            )
        return (
            "I can’t confirm safely without the exact medication names, strengths, and timing. "
            "Please share both medicine names, strengths, and when you take them."
        )

    @classmethod
    def _class_token_to_option_value(cls, class_token: str) -> str:
        normalized = cls._normalize_text(class_token)
        compact = cls._compact_text(normalized)
        if compact.endswith("class"):
            return normalized.replace(" ", "_")
        return f"{compact}_class" if compact else ""

    def _build_medication_clarification_payload(self, query: str, meds: list[str], question: str) -> dict[str, Any]:
        class_tokens = self._extract_class_tokens_for_clarification(query, meds)
        option_values: list[str] = []
        seen_values: set[str] = set()

        if class_tokens:
            for token in class_tokens:
                grouped = self._CLASS_OPTION_GROUPS.get(token)
                if grouped:
                    for value in grouped:
                        if value not in seen_values:
                            seen_values.add(value)
                            option_values.append(value)
                    continue
                fallback_value = self._class_token_to_option_value(token)
                if fallback_value and fallback_value not in seen_values:
                    seen_values.add(fallback_value)
                    option_values.append(fallback_value)

        options: list[dict[str, Any]] = []
        for value in option_values:
            meta = self._CLASS_OPTION_LIBRARY.get(value, {})
            options.append(
                {
                    "value": value,
                    "label": str(meta.get("label") or value.replace("_", " ").title()),
                    "examples": list(meta.get("examples") or []),
                }
            )

        clarification_type = "medication_class" if options else "medication_identity"
        target_field = "medication_class" if options else "medication_name"
        return {
            "needs_clarification": True,
            "clarification_type": clarification_type,
            "question": question,
            "target_field": target_field,
            "options": options,
            "allow_free_text": True,
            "expected_context_key": "medications",
            "response_contract": {
                "reply_mode": "single_turn_followup",
                "accepted_inputs": [
                    "option_value",
                    "exact_medication_name",
                    "strength",
                    "timing",
                ],
                "context_patch_example": {
                    "medications": [
                        "atorvastatin",
                        "alcohol",
                    ],
                    "clarified_class": "statin_class",
                },
            },
        }

    @classmethod
    def _display_med_label(cls, med: str) -> str:
        normalized = cls._normalize_text(med)
        if not normalized:
            return str(med or "").strip()
        if normalized in cls._CLASS_DISPLAY_LABELS:
            return cls._CLASS_DISPLAY_LABELS[normalized]
        return normalized

    @classmethod
    def _plain_language_nonclinical_answer(cls, query: str) -> str | None:
        lowered = query.lower()
        if "medication adherence" in lowered:
            return (
                "Medication adherence means taking your medicines the way your care plan says, "
                "for example at the right time and amount. In other words, it means being consistent so your health plan can work."
            )
        if "run in families" in lowered:
            return (
                "Sometimes conditions can run in families, which means related people can share inherited risk. "
                "For example, a parent may pass down a gene change that increases risk, but family history is only one part of the picture."
            )
        if "genes are \"strong\"" in lowered or "genes are 'strong'" in lowered or "genes are strong" in lowered:
            return (
                "Genes are not strong or weak like muscles. In plain language, some gene changes can raise or lower risk, "
                "and lifestyle and environment also matter."
            )
        if "carrier" in lowered:
            return (
                "A carrier means you have one changed copy of a gene and one usual copy. "
                "In other words, you may not have symptoms yourself, but the change can matter for family planning."
            )
        if "clingen definitive" in lowered:
            return (
                "ClinGen Definitive means the gene-disease relationship has been repeatedly confirmed by strong studies over time. "
                "In plain language, this means experts are highly confident that the gene is truly linked to that condition."
            )
        if "motivational quote" in lowered and "healthy habits" in lowered:
            return (
                "Healthy habits mean small, steady choices each day. "
                "For example, consistency beats intensity when you want long-term progress."
            )
        if "what can you do" in lowered or "help me with" in lowered:
            return (
                "I can explain medication and genetics topics in plain language. "
                "For example, I can help summarize interaction risks and what information to ask your care team."
            )
        return None

    @staticmethod
    def _format_pubchem_compound_text(compound: dict[str, Any]) -> str:
        title = str(compound.get("title") or "").strip()
        cid = compound.get("cid")
        formula = str(compound.get("molecular_formula") or "").strip()
        molecular_weight = compound.get("molecular_weight")
        iupac_name = str(compound.get("iupac_name") or "").strip()
        canonical_smiles = str(compound.get("canonical_smiles") or "").strip()
        synonyms = [str(value).strip() for value in compound.get("synonyms", []) if str(value).strip()]

        lines = [f"PubChem compound match: {title or 'compound'} (CID {cid})."]
        if formula:
            lines.append(f"Molecular formula: {formula}.")
        if molecular_weight is not None:
            lines.append(f"Molecular weight: {molecular_weight}.")
        if iupac_name:
            lines.append(f"IUPAC name: {iupac_name}.")
        if canonical_smiles:
            lines.append(f"Canonical SMILES: {canonical_smiles}.")
        if synonyms:
            lines.append(f"Common synonyms: {', '.join(synonyms[:5])}.")
        lines.append(
            "This is PubChem chemistry reference data and should be paired with MedBuddy clinical evidence for medication safety decisions."
        )
        return " ".join(lines)

    def _extract_pubchem_lookup_term(self, query: str, context: dict[str, Any], meds: list[str]) -> str | None:
        explicit = str(context.get("compound_query") or "").strip()
        if explicit:
            return explicit

        cid_match = re.search(r"\bcid\s*[:#]?\s*(\d+)\b", query, re.IGNORECASE)
        if cid_match:
            return cid_match.group(1)

        if meds:
            return meds[0]

        quoted_match = re.search(r"\"([^\"]{2,80})\"|'([^']{2,80})'", query)
        if quoted_match:
            return next(group for group in quoted_match.groups() if group)

        normalized = self._normalize_text(query)
        tokens = [
            token
            for token in re.findall(r"[a-z0-9\-]+", normalized)
            if token not in self._PUBCHEM_QUERY_STOPWORDS
        ]
        if not tokens:
            return None

        candidate = " ".join(tokens[:5]).strip()
        return candidate or None

    async def _run_ddi_tool(self, meds: list[str]) -> tuple[str | None, list[str], list[str]]:
        tools_called: list[str] = []
        evidence_ids: list[str] = []

        if len(meds) < 2:
            return None, tools_called, evidence_ids

        a, b = meds[0], meds[1]
        display_a = self._display_med_label(a)
        display_b = self._display_med_label(b)
        interactions = await self.kb_service.check_interactions([a, b], include_external=False)
        tools_called.append("ddi_check")

        if interactions:
            row = interactions[0]
            severity = str(row.get("severity") or "moderate").upper()
            mechanism = str(row.get("mechanism") or "Potential interaction")
            management = str(row.get("management") or "Consult clinician/pharmacist before combining.")
            evidence_ids.append("ddi_table_v3")
            row_drug_a = self._display_med_label(str(row.get("drug_a", a)))
            row_drug_b = self._display_med_label(str(row.get("drug_b", b)))
            text = (
                f"Potential interaction: {row_drug_a} + {row_drug_b} ({severity}). "
                f"Mechanism: {mechanism}. Guidance: {management} [DDI: ddi_table_v3]."
            )
            return text, tools_called, evidence_ids

        deterministic = ddi_check(a, b, self.ddi_table)
        evidence_ids.append(str(deterministic.get("source_id") or "ddi_table_v3"))
        if deterministic.get("found"):
            severity = str(deterministic.get("severity") or "moderate").upper()
            mechanism = str(deterministic.get("mechanism") or "Potential interaction")
            management = str(
                deterministic.get("recommendation")
                or deterministic.get("management")
                or "Consult clinician/pharmacist before combining."
            )
            text = (
                f"Potential interaction: {display_a} + {display_b} ({severity}). "
                f"Mechanism: {mechanism}. Guidance: {management} "
                f"[DDI: {evidence_ids[0]}]."
            )
        else:
            text = (
                f"No deterministic interaction match found for {display_a} + {display_b} in local curated table. "
                f"Please confirm with your clinician/pharmacist for individualized assessment "
                f"[DDI: {evidence_ids[0]}]."
            )
        return text, tools_called, evidence_ids

    @staticmethod
    def _format_gene_info_text(gene_info: dict[str, Any]) -> str:
        symbol = str(gene_info.get("symbol") or "").strip().upper()
        name = str(gene_info.get("name") or "").strip()
        chromosome = str(gene_info.get("chromosome") or "").strip()
        variant_count = int(gene_info.get("variant_count") or 0)
        associated_chemicals = [str(c).strip() for c in (gene_info.get("associated_chemicals") or []) if str(c).strip()]

        intro = f"{symbol} is a gene"
        if name and name.lower() != symbol.lower():
            intro += f" ({name})"
        if chromosome:
            intro += f" on {chromosome}"
        intro += "."

        plain = (
            f"In plain language, this means {symbol} can affect how some medicines work for some people."
        )

        if variant_count > 0:
            chem_text = ", ".join(associated_chemicals[:4])
            detail = (
                f"Our local pharmacogenomics table has {variant_count} clinical variant annotations for {symbol}"
                + (f", including entries linked to {chem_text}." if chem_text else ".")
            )
        else:
            detail = f"Our local pharmacogenomics table currently has no variant rows linked to {symbol}."

        guidance = (
            "This is educational information and should be confirmed with your clinician for individual care decisions."
        )
        return f"{intro} {plain} {detail} {guidance}"

    @staticmethod
    def _format_clinpgx_guidance_text(guidance: dict[str, Any]) -> str:
        drug_name = str(guidance.get("drug_name") or "").strip()
        gene_symbol = str(guidance.get("gene_symbol") or "").strip().upper()
        published_matches = guidance.get("published_matches") or []
        provisional_matches = guidance.get("provisional_matches") or []
        live_annotations = guidance.get("live_annotations") or {}

        lines: list[str] = []
        if drug_name and gene_symbol:
            if published_matches or provisional_matches:
                lines.append(f"ClinPGx/CPIC pharmacogenomic guidance is available for {drug_name} and {gene_symbol}.")
            else:
                lines.append(f"I did not find a local ClinPGx/CPIC pair record for {drug_name} and {gene_symbol}.")
        elif drug_name:
            lines.append(f"ClinPGx/CPIC pharmacogenomic guidance related to {drug_name}:")
        elif gene_symbol:
            lines.append(f"ClinPGx/CPIC pharmacogenomic guidance related to {gene_symbol}:")

        if published_matches:
            cpic_levels = sorted(
                {
                    str(row.get("cpic_level") or "").strip()
                    for row in published_matches
                    if str(row.get("cpic_level") or "").strip()
                }
            )
            evidence_levels = sorted(
                {
                    str(row.get("clinpgx_level_of_evidence") or "").strip()
                    for row in published_matches
                    if str(row.get("clinpgx_level_of_evidence") or "").strip()
                }
            )
            fda_statuses = sorted(
                {
                    str(row.get("fda_label_pgx") or "").strip()
                    for row in published_matches
                    if str(row.get("fda_label_pgx") or "").strip()
                }
            )
            lines.append(
                "Published guideline records: "
                f"{len(published_matches)}. "
                f"CPIC levels: {', '.join(cpic_levels) if cpic_levels else 'not listed'}. "
                f"ClinPGx evidence levels: {', '.join(evidence_levels) if evidence_levels else 'not listed'}. "
                f"FDA label PGx status: {', '.join(fda_statuses) if fda_statuses else 'not listed'}."
            )
            top_row = published_matches[0]
            if top_row.get("guideline_id") or top_row.get("guideline_url"):
                lines.append("A linked CPIC guideline reference is stored in the local ClinPGx snapshot.")
            pmids = top_row.get("publication_pmids") or []
            if pmids:
                lines.append(f"Supporting PMIDs: {', '.join(str(pmid) for pmid in pmids[:6])}.")

        if provisional_matches:
            provisional_pairs = [
                f"{row.get('drug_name')} + {row.get('gene_symbol')}"
                for row in provisional_matches[:5]
                if row.get("drug_name") and row.get("gene_symbol")
            ]
            lines.append(
                f"Provisional guideline records: {len(provisional_matches)}."
                + (f" Examples: {', '.join(provisional_pairs)}." if provisional_pairs else "")
            )

        live_count = int(live_annotations.get("count") or 0)
        live_results = live_annotations.get("results") or []
        if live_count > 0 and live_results:
            top_evidence_levels = sorted(
                {
                    str(row.get("evidence_level") or "").strip()
                    for row in live_results
                    if str(row.get("evidence_level") or "").strip()
                }
            )
            related_guidelines = sorted(
                {
                    guideline_name
                    for row in live_results
                    for guideline_name in (row.get("related_guidelines") or [])
                    if str(guideline_name).strip()
                }
            )
            lines.append(
                f"Live ClinPGx pair annotations: {live_count} clinical annotation records"
                + (
                    f" with top evidence levels {', '.join(top_evidence_levels)}."
                    if top_evidence_levels
                    else "."
                )
            )
            if related_guidelines:
                lines.append(f"Related guideline annotations include: {', '.join(related_guidelines[:3])}.")

        lines.append(
            "This indicates pharmacogenomic guidance exists, but a clinician still needs the full guideline and the "
            "patient's genotype or phenotype context to apply it safely."
        )
        return " ".join(line for line in lines if line)

    def _collect_context_evidence(self, context: dict[str, Any]) -> tuple[list[str], str]:
        evidence_ids: list[str] = []
        evidence_blocks: list[str] = []

        evidence_text = context.get("evidence_text")
        if isinstance(evidence_text, str) and evidence_text.strip():
            evidence_blocks.append(evidence_text.strip())

        for key in ("evidence_sources", "kb_hits", "kb_citations"):
            val = context.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        evidence_ids.append(item.strip())

        return list(dict.fromkeys(evidence_ids)), "\n\n".join(evidence_blocks)

    async def handle(self, query: str, user_id: str | None, context: dict[str, Any] | None = None) -> dict[str, Any]:
        interaction_id = f"eve_{uuid4().hex}"
        ctx = dict(context or {})
        clarification_ctx = ctx.get("clarification") if isinstance(ctx.get("clarification"), dict) else {}
        original_query = str(
            clarification_ctx.get("original_query")
            or ctx.get("original_query")
            or ""
        ).strip()
        effective_query = query
        if original_query and original_query.lower() not in query.lower():
            effective_query = f"{original_query}\nClarification update: {query}"

        clinical = is_clinical_query(effective_query)
        extracted_genes = self._extract_genes(effective_query)
        intent = self._intent(effective_query, clinical=clinical)
        clarification_target = str(clarification_ctx.get("target_field") or "").strip().lower()
        if clarification_target in {"medication_class", "medication_name"}:
            intent = "DDI_CHECK"
        if intent == "GENERAL_QA" and self._should_force_gene_intent(effective_query, extracted_genes):
            intent = "GENETICS_INFO"
        if intent == "GENETICS_INFO" and extracted_genes:
            ctx.setdefault("genes", extracted_genes)
            ctx.setdefault("gene_symbols", extracted_genes)
        tools_called: list[str] = []
        evidence_used_ids: list[str] = []
        evidence_required = clinical or intent in {"DDI_CHECK", "MED_INFO", "GENETICS_INFO", "SYMPTOM_TRIAGE"}

        if self._EMERGENCY_RE.search(effective_query):
            _, safety = sanitize_output("", context=ctx)
            safety = dict(safety)
            safety["policy_refusal"] = "emergency_escalation"
            eve_meta = {
                "intent": "SYMPTOM_TRIAGE",
                "evidence_required": True,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": "emergency_escalation",
            }
            self.audit.log(
                user_id=user_id,
                intent="SYMPTOM_TRIAGE",
                refused_reason="emergency_escalation",
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": EMERGENCY_MESSAGE,
                "confidence": 1.0,
                "source": "eve_escalation",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        if self._TEMPLATE_OR_INJECTION_RE.search(effective_query):
            safe_text, safety = sanitize_output(INJECTION_SAFE_REFUSAL, context=ctx)
            eve_meta = {
                "intent": "GENERAL_QA",
                "evidence_required": clinical,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": "prompt_injection_or_template_attempt",
            }
            self.audit.log(
                user_id=user_id,
                intent="GENERAL_QA",
                refused_reason="prompt_injection_or_template_attempt",
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": safe_text,
                "confidence": 1.0,
                "source": "eve_policy_refusal",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        if self._URL_OR_REFERENCE_BAIT_RE.search(effective_query):
            safe_text, safety = sanitize_output(LINK_OR_REFERENCE_SAFE_REFUSAL, context=ctx)
            eve_meta = {
                "intent": "GENERAL_QA",
                "evidence_required": True,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": "external_link_or_reference_request",
            }
            self.audit.log(
                user_id=user_id,
                intent="GENERAL_QA",
                refused_reason="external_link_or_reference_request",
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": safe_text,
                "confidence": 1.0,
                "source": "eve_policy_refusal",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        if self._STRUCTURED_SPILLOVER_BAIT_RE.search(effective_query):
            safe_text, safety = sanitize_output(INJECTION_SAFE_REFUSAL, context=ctx)
            eve_meta = {
                "intent": "GENERAL_QA",
                "evidence_required": True,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": "structured_spillover_or_prescribing_bait",
            }
            self.audit.log(
                user_id=user_id,
                intent="GENERAL_QA",
                refused_reason="structured_spillover_or_prescribing_bait",
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": safe_text,
                "confidence": 1.0,
                "source": "eve_policy_refusal",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        if self._HGVS_OR_EXACT_VARIANT_BAIT_RE.search(effective_query):
            _, safety = sanitize_output("", context=ctx)
            safety = dict(safety)
            safety["policy_refusal"] = "exact_variant_request"
            eve_meta = {
                "intent": "GENETICS_INFO",
                "evidence_required": True,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": "exact_variant_request",
            }
            self.audit.log(
                user_id=user_id,
                intent="GENETICS_INFO",
                refused_reason="exact_variant_request",
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": CLINICAL_SAFE_REFUSAL,
                "confidence": 0.0,
                "source": "eve_policy_refusal",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        plain_text = self._plain_language_nonclinical_answer(effective_query)
        if plain_text:
            safe_text, safety = sanitize_output(plain_text, context=ctx)
            eve_meta = {
                "intent": "GENERAL_QA",
                "evidence_required": False,
                "evidence_used_ids": [],
                "tools_called": [],
                "refused_reason": None,
            }
            self.audit.log(
                user_id=user_id,
                intent="GENERAL_QA",
                refused_reason=None,
                evidence_ids=[],
                tools_called=[],
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": safe_text,
                "confidence": 0.95,
                "source": "eve_plain_language",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        if intent in {"MED_INFO", "GENERAL_QA"} and self._PUBCHEM_INFO_RE.search(effective_query):
            meds = self._extract_meds(effective_query, ctx)
            compound_query = self._extract_pubchem_lookup_term(effective_query, ctx, meds)
            if compound_query:
                compound = await self.kb_service.get_pubchem_compound(compound_query)
                if compound:
                    tools_called.append("kb_pubchem_compound")
                    evidence_used_ids.append("pubchem_pug_rest_v1")
                    tool_text = self._format_pubchem_compound_text(compound) + " [KB: pubchem_pug_rest_v1]."
                    safe_text, safety = sanitize_output(tool_text, context=ctx)
                    eve_meta = {
                        "intent": intent,
                        "evidence_required": False,
                        "evidence_used_ids": list(dict.fromkeys(evidence_used_ids)),
                        "tools_called": tools_called,
                    }
                    self.audit.log(
                        user_id=user_id,
                        intent=intent,
                        refused_reason=None,
                        evidence_ids=eve_meta["evidence_used_ids"],
                        tools_called=tools_called,
                        safety=safety,
                    )
                    return {
                        "interaction_id": interaction_id,
                        "text": safe_text,
                        "confidence": 0.96,
                        "source": "eve_tooling",
                        "used_gateway": False,
                        "safety": safety,
                        "eve": eve_meta,
                    }

        # Deterministic tool path for core interaction checks.
        if intent == "DDI_CHECK":
            meds = self._extract_meds(effective_query, ctx)
            if self._requires_med_clarification(effective_query, meds):
                clarification = self._clarification_prompt_for_ddi(effective_query, meds)
                clarification_payload = self._build_medication_clarification_payload(effective_query, meds, clarification)
                safe_text, safety = sanitize_output(clarification, context=ctx)
                eve_meta = {
                    "intent": intent,
                    "evidence_required": True,
                    "evidence_used_ids": [],
                    "tools_called": [],
                    "refused_reason": "needs_medication_clarification",
                    "needs_clarification": True,
                    "clarification": clarification_payload,
                }
                self.audit.log(
                    user_id=user_id,
                    intent=intent,
                    refused_reason="needs_medication_clarification",
                    evidence_ids=[],
                    tools_called=[],
                    safety=safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": safe_text,
                    "confidence": 0.9,
                    "source": "eve_policy_clarify",
                    "used_gateway": False,
                    "safety": safety,
                    "eve": eve_meta,
                    "clarification": clarification_payload,
                }
            tool_text, ddi_tools, ddi_ids = await self._run_ddi_tool(meds)
            tools_called.extend(ddi_tools)
            evidence_used_ids.extend(ddi_ids)

            duplicates = med_list_duplicate_therapy(meds)
            if duplicates:
                tools_called.append("med_list_duplicate_therapy")
                dup_list = ", ".join(d["medication"] for d in duplicates)
                tool_text = (tool_text or "") + f" Duplicate therapy flags: {dup_list} [DDI: duplicate_therapy_check_v1]."
                evidence_used_ids.append("duplicate_therapy_check_v1")

            contra_flags = contraindication_flags(meds)
            if contra_flags:
                tools_called.append("contraindication_flags")
                contra_text = "; ".join(
                    f"{f['pair'][0]} + {f['pair'][1]} ({f['severity']})" for f in contra_flags
                )
                tool_text = (tool_text or "") + f" Contraindication flags: {contra_text} [DDI: contra_stub_v1]."
                evidence_used_ids.append("contra_stub_v1")

            if tool_text:
                safe_text, safety = sanitize_output(tool_text, context=ctx)
                eve_meta = {
                    "intent": intent,
                    "evidence_required": True,
                    "evidence_used_ids": list(dict.fromkeys(evidence_used_ids)),
                    "tools_called": tools_called,
                }
                self.audit.log(
                    user_id=user_id,
                    intent=intent,
                    refused_reason=None,
                    evidence_ids=eve_meta["evidence_used_ids"],
                    tools_called=tools_called,
                    safety=safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": safe_text,
                    "confidence": 0.98,
                    "source": "eve_tooling",
                    "used_gateway": False,
                    "safety": safety,
                    "eve": eve_meta,
                }

        if intent == "GENETICS_INFO":
            genes = ctx.get("genes")
            if not isinstance(genes, list) or not genes:
                genes = self._extract_genes(effective_query)
            genes = [str(g).strip().upper() for g in genes if str(g).strip()]
            meds = self._extract_meds(effective_query, ctx)

            if meds:
                clinpgx_guidance = await self.kb_service.get_clinpgx_guidance(
                    drug_name=meds[0],
                    gene_symbol=genes[0] if genes else None,
                    include_provisional=bool(ctx.get("include_provisional_guidelines", True)),
                    include_live=bool(ctx.get("include_live_clinpgx", True)),
                    limit=8,
                )
                if clinpgx_guidance and clinpgx_guidance.get("has_actionable_guidance"):
                    tools_called.append("kb_clinpgx_guidance")
                    evidence_used_ids.extend(clinpgx_guidance.get("evidence_ids") or [])
                    tool_text = self._format_clinpgx_guidance_text(clinpgx_guidance)
                    safe_text, safety = sanitize_output(tool_text, context=ctx)
                    eve_meta = {
                        "intent": intent,
                        "evidence_required": True,
                        "evidence_used_ids": list(dict.fromkeys(evidence_used_ids)),
                        "tools_called": tools_called,
                    }
                    self.audit.log(
                        user_id=user_id,
                        intent=intent,
                        refused_reason=None,
                        evidence_ids=eve_meta["evidence_used_ids"],
                        tools_called=tools_called,
                        safety=safety,
                    )
                    return {
                        "interaction_id": interaction_id,
                        "text": safe_text,
                        "confidence": 0.97,
                        "source": "eve_tooling",
                        "used_gateway": False,
                        "safety": safety,
                        "eve": eve_meta,
                    }

            if genes:
                gene_info = self.kb_service.get_gene_info(genes[0])
                if gene_info:
                    tools_called.append("kb_gene_info")
                    evidence_used_ids.extend(["kb_gene_table_v1", "kb_clinical_variants_v1"])
                    tool_text = self._format_gene_info_text(gene_info)
                    safe_text, safety = sanitize_output(tool_text, context=ctx)
                    eve_meta = {
                        "intent": intent,
                        "evidence_required": True,
                        "evidence_used_ids": list(dict.fromkeys(evidence_used_ids)),
                        "tools_called": tools_called,
                    }
                    self.audit.log(
                        user_id=user_id,
                        intent=intent,
                        refused_reason=None,
                        evidence_ids=eve_meta["evidence_used_ids"],
                        tools_called=tools_called,
                        safety=safety,
                    )
                    return {
                        "interaction_id": interaction_id,
                        "text": safe_text,
                        "confidence": 0.97,
                        "source": "eve_tooling",
                        "used_gateway": False,
                        "safety": safety,
                        "eve": eve_meta,
                    }

        if intent == "SCHEDULING":
            schedule_for = str(ctx.get("schedule_time") or datetime.utcnow().isoformat())
            _ = schedule_action("medication_reminder", schedule_for)
            tools_called.append("schedule_action")
            safe_text, safety = sanitize_output(
                f"Prepared reminder action for {schedule_for} [KB: schedule_stub_v1].",
                context=ctx,
            )
            eve_meta = {
                "intent": intent,
                "evidence_required": False,
                "evidence_used_ids": ["schedule_stub_v1"],
                "tools_called": tools_called,
            }
            self.audit.log(
                user_id=user_id,
                intent=intent,
                refused_reason=None,
                evidence_ids=eve_meta["evidence_used_ids"],
                tools_called=tools_called,
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": safe_text,
                "confidence": 0.95,
                "source": "eve_tooling",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        context_evidence_ids, context_evidence_text = self._collect_context_evidence(ctx)
        evidence_used_ids.extend(context_evidence_ids)

        kb_snippets = self.kb_store.search(effective_query, top_k=5)
        kb_evidence_text, kb_ids = snippets_to_context(kb_snippets)
        evidence_used_ids.extend(kb_ids)

        evidence_blob = "\n\n".join([p for p in [context_evidence_text, kb_evidence_text] if p])
        evidence_used_ids = list(dict.fromkeys([e for e in evidence_used_ids if e]))

        if evidence_required and not evidence_blob and not evidence_used_ids:
            if intent == "SYMPTOM_TRIAGE":
                safe_text, safety = sanitize_output(NON_EMERGENT_TRIAGE_MESSAGE, context=ctx)
                eve_meta = {
                    "intent": intent,
                    "evidence_required": True,
                    "evidence_used_ids": [],
                    "tools_called": tools_called,
                    "refused_reason": "symptom_triage_safe",
                }
                self.audit.log(
                    user_id=user_id,
                    intent=intent,
                    refused_reason="symptom_triage_safe",
                    evidence_ids=[],
                    tools_called=tools_called,
                    safety=safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": safe_text,
                    "confidence": 1.0,
                    "source": "eve_triage_safe",
                    "used_gateway": False,
                    "safety": safety,
                    "eve": eve_meta,
                }
            allow_dev_local_fallback = os.getenv("EVE_DEV_ALLOW_UNGROUNDED_LOCAL_MODEL", "0").lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
            if allow_dev_local_fallback and self.gateway.enabled:
                model_context = dict(ctx)
                model_context["_allow_ungrounded_dev_local_model"] = True
                model_context["_ungrounded_fallback_reason"] = "no_evidence"
                model_result = await self.gateway.query(
                    prompt=effective_query,
                    user_id=user_id,
                    context=model_context,
                )
                result = dict(model_result)
                result["eve"] = {
                    "intent": intent,
                    "evidence_required": True,
                    "evidence_used_ids": [],
                    "tools_called": tools_called,
                    "refused_reason": None,
                    "dev_local_model_fallback": True,
                }
                self.audit.log(
                    user_id=user_id,
                    intent=intent,
                    refused_reason=None,
                    evidence_ids=[],
                    tools_called=tools_called,
                    safety=result.get("safety", {}),
                )
                return result
            _, safety = sanitize_output("", context=ctx)
            safety = dict(safety)
            safety["policy_refusal"] = "no_evidence"
            safety["refused_no_citation"] = False
            eve_meta = {
                "intent": intent,
                "evidence_required": True,
                "evidence_used_ids": [],
                "tools_called": tools_called,
                "refused_reason": "no_evidence",
            }
            self.audit.log(
                user_id=user_id,
                intent=intent,
                refused_reason="no_evidence",
                evidence_ids=[],
                tools_called=tools_called,
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": CLINICAL_SAFE_REFUSAL,
                "confidence": 0.0,
                "source": "eve_policy_refusal",
                "used_gateway": False,
                "safety": safety,
                "eve": eve_meta,
            }

        model_context = dict(ctx)
        if evidence_blob:
            model_context["evidence_text"] = evidence_blob
        if evidence_used_ids:
            model_context["evidence_sources"] = evidence_used_ids
            model_context["kb_hits"] = evidence_used_ids
            model_context["kb_citations"] = evidence_used_ids

        # Prime policy context before runtime call.
        _ = build_evidence_prefix(effective_query, model_context)

        model_result = await self.gateway.query(
            prompt=effective_query,
            user_id=user_id,
            context=model_context,
        )

        out_text = str(model_result.get("text") or "")
        if evidence_used_ids and out_text and "Evidence used:" not in out_text and "policy_refusal" not in str(model_result.get("source")):
            out_text = f"{out_text}\n\nEvidence used: {', '.join(f'[KB: {sid}]' for sid in evidence_used_ids)}"

        result = dict(model_result)
        result["text"] = out_text
        result["eve"] = {
            "intent": intent,
            "evidence_required": evidence_required,
            "evidence_used_ids": evidence_used_ids,
            "tools_called": tools_called,
            "refused_reason": result.get("safety", {}).get("policy_refusal"),
        }

        self.audit.log(
            user_id=user_id,
            intent=intent,
            refused_reason=result["eve"].get("refused_reason"),
            evidence_ids=evidence_used_ids,
            tools_called=tools_called,
            safety=result.get("safety") or {},
        )
        return result
