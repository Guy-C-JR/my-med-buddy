"""
External drug data source adapters.

These adapters are intentionally optional and fail-safe:
- Each source can be toggled via environment variable
- Network/API errors do not crash API requests
- Results are normalized to a small internal schema
"""

from __future__ import annotations

import asyncio
import os
from typing import Any
from urllib.parse import quote

import httpx


class ExternalSourceBase:
    def __init__(self, enabled_env_var: str, *, default_enabled: bool = False) -> None:
        default_value = "true" if default_enabled else "false"
        self.enabled = os.getenv(enabled_env_var, default_value).lower() in {"1", "true", "yes", "on"}
        self.timeout_seconds = float(os.getenv("EXTERNAL_SOURCE_TIMEOUT_SECONDS", "6"))


class RxNormSource(ExternalSourceBase):
    """RxNorm adapter for optional DDI enrichment."""

    def __init__(self) -> None:
        super().__init__("RXNORM_API_ENABLED", default_enabled=True)
        self.base_url = os.getenv("RXNORM_BASE_URL", "https://rxnav.nlm.nih.gov/REST").rstrip("/")
        self.user_agent = "MyMedBuddy/1.0"

    def normalize_drug_name(self, drug_name: str) -> dict[str, Any] | None:
        """
        Normalize a medication name to an RxNorm concept when possible.

        Preferred order:
        1. findRxcuiByString for an exact/prescribable match
        2. approximateTerm for fuzzy OCR recovery
        3. generic translation for branded concepts
        """
        if not self.enabled or not drug_name or not drug_name.strip():
            return None

        exact = self._find_rxcui_by_string(drug_name)
        if exact:
            concept = self._build_concept_payload(
                rxcui=exact,
                original_query=drug_name,
                search_strategy="findRxcuiByString",
                match_type="exact",
                approximate_score=None,
            )
            if concept:
                return concept

        approximate = self._approximate_match(drug_name)
        if not approximate:
            return None

        concept = self._build_concept_payload(
            rxcui=approximate["rxcui"],
            original_query=drug_name,
            search_strategy="approximateTerm",
            match_type="approximate",
            approximate_score=approximate.get("score"),
        )
        if concept and approximate.get("candidate"):
            concept["approximate_candidate"] = approximate["candidate"]
        return concept

    def normalize_ndc(self, ndc: str) -> dict[str, Any] | None:
        """
        Resolve an NDC to an active RxNorm concept when possible.
        """
        normalized_ndc = self._normalize_ndc_digits(ndc)
        if not self.enabled or not normalized_ndc:
            return None

        payload = self._sync_get_json("/ndcstatus.json", {"ndc": normalized_ndc})
        status = payload.get("ndcStatus") if payload else None
        if not isinstance(status, dict):
            return None

        rxcui = status.get("rxcui")
        if not rxcui:
            return None

        concept = self._build_concept_payload(
            rxcui=rxcui,
            original_query=normalized_ndc,
            search_strategy="getNDCStatus",
            match_type="ndc_exact",
            approximate_score=None,
        )
        if not concept:
            return None

        concept["matched_ndc"] = normalized_ndc
        concept["ndc_status"] = status.get("status")
        concept["ndc_active"] = status.get("active")
        concept["ndc_concept_name"] = status.get("conceptName")
        return concept

    async def resolve_rxcui(self, drug_name: str) -> str | None:
        if not self.enabled or not drug_name:
            return None

        url = f"{self.base_url}/Prescribe/rxcui.json"
        params = {"name": drug_name, "search": "2"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, headers={"User-Agent": self.user_agent}) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
                ids = payload.get("idGroup", {}).get("rxnormId", [])
                return ids[0] if ids else None
        except Exception:
            return None

    def resolve_rxcui_sync(self, drug_name: str) -> str | None:
        if not self.enabled or not drug_name:
            return None
        return self._find_rxcui_by_string(drug_name)

    async def pair_interaction(self, drug_a: str, drug_b: str) -> dict[str, Any] | None:
        """
        Query RxNorm interaction list for a specific pair.

        Returns a normalized interaction dict if a match is found, else None.
        """
        if not self.enabled:
            return None

        rxcui_a = await self.resolve_rxcui(drug_a)
        rxcui_b = await self.resolve_rxcui(drug_b)
        if not rxcui_a or not rxcui_b:
            return None

        url = f"{self.base_url}/interaction/list.json"
        params = {"rxcuis": f"{rxcui_a}+{rxcui_b}"}

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, headers={"User-Agent": self.user_agent}) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
        except Exception:
            return None

        groups = payload.get("fullInteractionTypeGroup", [])
        for group in groups:
            for interaction_type in group.get("fullInteractionType", []):
                for pair in interaction_type.get("interactionPair", []):
                    concepts = pair.get("interactionConcept", [])
                    if len(concepts) < 2:
                        continue

                    c1 = concepts[0].get("minConceptItem", {})
                    c2 = concepts[1].get("minConceptItem", {})
                    name1 = (c1.get("name") or "").lower()
                    name2 = (c2.get("name") or "").lower()

                    a_norm = drug_a.lower().strip()
                    b_norm = drug_b.lower().strip()
                    if not (
                        (a_norm in name1 and b_norm in name2)
                        or (a_norm in name2 and b_norm in name1)
                    ):
                        continue

                    description = pair.get("description") or "Potential interaction identified by RxNorm."
                    return {
                        "drug_a": drug_a,
                        "drug_b": drug_b,
                        "severity": self._normalize_severity(pair.get("severity")),
                        "description": description,
                        "mechanism": interaction_type.get("comment") or "RxNorm interaction",
                        "clinical_effects": description,
                        "management": "Consult clinician/pharmacist before combining.",
                        "source": "rxnorm",
                        "evidence_level": "1B",
                    }

        return None

    @staticmethod
    def _normalize_severity(raw: Any) -> str:
        value = str(raw or "").lower()
        if "contra" in value:
            return "contraindicated"
        if any(token in value for token in {"major", "high", "severe"}):
            return "major"
        if any(token in value for token in {"moderate", "medium"}):
            return "moderate"
        if any(token in value for token in {"minor", "low"}):
            return "minor"
        return "moderate"

    def _find_rxcui_by_string(self, drug_name: str) -> str | None:
        payload = self._sync_get_json("/Prescribe/rxcui.json", {"name": drug_name, "search": "2"})
        if not payload:
            return None
        ids = payload.get("idGroup", {}).get("rxnormId", [])
        return ids[0] if ids else None

    def _approximate_match(self, drug_name: str) -> dict[str, Any] | None:
        payload = self._sync_get_json(
            "/Prescribe/approximateTerm.json",
            {"term": drug_name, "maxEntries": "5", "option": "1"},
        )
        candidates = payload.get("approximateGroup", {}).get("candidate", []) if payload else []
        if not candidates:
            return None

        best = candidates[0]
        rxcui = best.get("rxcui")
        if not rxcui:
            return None
        return {
            "rxcui": rxcui,
            "score": self._safe_int(best.get("score")),
            "rank": self._safe_int(best.get("rank")),
            "candidate": best.get("rxstring"),
        }

    def _build_concept_payload(
        self,
        *,
        rxcui: str,
        original_query: str,
        search_strategy: str,
        match_type: str,
        approximate_score: int | None,
    ) -> dict[str, Any] | None:
        properties = self._get_properties(rxcui)
        if not properties:
            return None

        tty = properties.get("tty")
        name = properties.get("name")
        synonym = properties.get("synonym")
        generic_rxcui = self._get_generic_product_rxcui(rxcui)
        ingredient_rxcui = self._get_related_ingredient_rxcui(rxcui)
        preferred_generic_rxcui = ingredient_rxcui or generic_rxcui
        generic_properties = (
            self._get_properties(preferred_generic_rxcui)
            if preferred_generic_rxcui and preferred_generic_rxcui != rxcui
            else None
        )

        generic_name = None
        if generic_properties:
            generic_name = generic_properties.get("name") or generic_properties.get("synonym")
        elif tty and tty.upper().startswith("IN"):
            generic_name = name

        return {
            "rxcui": rxcui,
            "name": name,
            "synonym": synonym,
            "tty": tty,
            "generic_rxcui": preferred_generic_rxcui,
            "generic_name": generic_name or name,
            "match_type": match_type,
            "search_strategy": search_strategy,
            "approximate_score": approximate_score,
            "query": original_query,
        }

    def _get_properties(self, rxcui: str | None) -> dict[str, Any] | None:
        if not rxcui:
            return None
        payload = self._sync_get_json(f"/Prescribe/rxcui/{quote(str(rxcui))}/properties.json")
        properties = payload.get("properties") if payload else None
        return properties if isinstance(properties, dict) else None

    def _get_generic_product_rxcui(self, rxcui: str | None) -> str | None:
        if not rxcui:
            return None
        payload = self._sync_get_json(f"/Prescribe/rxcui/{quote(str(rxcui))}/generic.json")
        if not payload:
            return None
        generic_group = payload.get("genericGroup") or payload.get("minConceptGroup") or {}
        if generic_group.get("rxcui"):
            return generic_group.get("rxcui")
        concept = generic_group.get("conceptProperties") or generic_group.get("minConcept")
        if isinstance(concept, dict):
            return concept.get("rxcui")
        concepts = generic_group.get("conceptProperties") or generic_group.get("minConcept") or []
        if isinstance(concepts, list) and concepts:
            return concepts[0].get("rxcui")
        return None

    def _get_related_ingredient_rxcui(self, rxcui: str | None) -> str | None:
        if not rxcui:
            return None
        payload = self._sync_get_json(f"/Prescribe/rxcui/{quote(str(rxcui))}/allrelated.json")
        groups = payload.get("allRelatedGroup", {}).get("conceptGroup", []) if payload else []
        preferred_ttys = ("IN", "PIN", "MIN")
        for tty in preferred_ttys:
            for group in groups:
                if group.get("tty") != tty:
                    continue
                concepts = group.get("conceptProperties", [])
                if concepts:
                    return concepts[0].get("rxcui")
        return None

    def _sync_get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        try:
            with httpx.Client(timeout=self.timeout_seconds, headers={"User-Agent": self.user_agent}) as client:
                response = client.get(f"{self.base_url}{path}", params=params)
                response.raise_for_status()
                payload = response.json()
                return payload if isinstance(payload, dict) else None
        except Exception:
            return None

    @staticmethod
    def _safe_int(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _normalize_ndc_digits(value: str | None) -> str | None:
        if not value:
            return None
        digits = "".join(ch for ch in str(value) if ch.isdigit())
        if len(digits) not in {10, 11}:
            return None
        return digits


class OpenFDASource(ExternalSourceBase):
    """OpenFDA label adapter for warnings and usage text."""

    def __init__(self) -> None:
        super().__init__("OPENFDA_API_ENABLED")
        self.base_url = os.getenv("OPENFDA_BASE_URL", "https://api.fda.gov/drug/label.json")

    async def get_label_summary(self, drug_name: str) -> dict[str, Any] | None:
        if not self.enabled or not drug_name:
            return None

        safe_name = drug_name.strip().replace('"', "")
        search_variants = [
            f'openfda.generic_name:"{safe_name}"',
            f'openfda.brand_name:"{safe_name}"',
        ]

        for search in search_variants:
            params = {"search": search, "limit": 1}
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.get(self.base_url, params=params)
                    response.raise_for_status()
                    payload = response.json()
            except Exception:
                continue

            results = payload.get("results", [])
            if not results:
                continue

            label = results[0]
            warnings = self._collect_text(label, ["boxed_warning", "warnings", "warnings_and_cautions"])
            interactions = self._collect_text(label, ["drug_interactions"])
            contraindications = self._collect_text(label, ["contraindications"])
            indications = self._collect_text(label, ["indications_and_usage"])

            return {
                "source": "openfda",
                "warnings": warnings,
                "drug_interactions": interactions,
                "contraindications": contraindications,
                "indications": indications,
            }

        return None

    @staticmethod
    def _collect_text(label: dict[str, Any], keys: list[str]) -> list[str]:
        collected: list[str] = []
        for key in keys:
            values = label.get(key, [])
            if isinstance(values, list):
                collected.extend([str(v).strip() for v in values if str(v).strip()])
            elif isinstance(values, str):
                cleaned = values.strip()
                if cleaned:
                    collected.append(cleaned)
        return collected


class ClinicalTrialsSource(ExternalSourceBase):
    """ClinicalTrials.gov adapter for investigational-drug visibility."""

    def __init__(self) -> None:
        super().__init__("CLINICAL_TRIALS_API_ENABLED")
        self.base_url = os.getenv("CLINICAL_TRIALS_BASE_URL", "https://clinicaltrials.gov/api/v2/studies")

    async def search_studies(self, drug_name: str, limit: int = 5) -> list[dict[str, Any]]:
        if not self.enabled or not drug_name:
            return []

        params = {
            "query.term": drug_name,
            "pageSize": max(1, min(limit, 20)),
            "format": "json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(self.base_url, params=params)
                response.raise_for_status()
                payload = response.json()
        except Exception:
            return []

        studies = payload.get("studies", [])
        normalized: list[dict[str, Any]] = []
        for study in studies[:limit]:
            protocol = study.get("protocolSection", {})
            ident = protocol.get("identificationModule", {})
            status = protocol.get("statusModule", {})
            conditions = protocol.get("conditionsModule", {})
            design = protocol.get("designModule", {})

            normalized.append(
                {
                    "nct_id": ident.get("nctId"),
                    "title": ident.get("briefTitle") or ident.get("officialTitle"),
                    "overall_status": status.get("overallStatus"),
                    "phase": (design.get("phases") or [None])[0],
                    "conditions": conditions.get("conditions", []),
                    "source": "clinicaltrials.gov",
                }
            )

        return normalized


class PubChemSource(ExternalSourceBase):
    """PubChem PUG REST adapter for compound identity and chemistry lookups."""

    PROPERTY_FIELDS = [
        "Title",
        "IUPACName",
        "MolecularFormula",
        "MolecularWeight",
        "CanonicalSMILES",
        "IsomericSMILES",
        "InChI",
        "InChIKey",
        "XLogP",
        "TPSA",
        "HBondDonorCount",
        "HBondAcceptorCount",
        "RotatableBondCount",
    ]

    def __init__(self) -> None:
        super().__init__("PUBCHEM_API_ENABLED", default_enabled=True)
        self.base_url = os.getenv(
            "PUBCHEM_PUG_REST_BASE_URL",
            "https://pubchem.ncbi.nlm.nih.gov/rest/pug",
        ).rstrip("/")
        self.max_synonyms = max(1, int(os.getenv("PUBCHEM_MAX_SYNONYMS", "12")))
        self.max_retries = max(1, int(os.getenv("PUBCHEM_MAX_RETRIES", "5")))
        self.retry_backoff_seconds = float(os.getenv("PUBCHEM_RETRY_BACKOFF_SECONDS", "1.0"))
        self._compound_cache: dict[tuple[str, bool], dict[str, Any] | None] = {}
        self._search_cache: dict[tuple[str, int], list[dict[str, Any]]] = {}

    async def search_compounds(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if not self.enabled or not query.strip():
            return []

        key = (query.strip().lower(), max(1, min(limit, 10)))
        if key in self._search_cache:
            return list(self._search_cache[key])

        cids = await self._resolve_cids(query)
        if not cids:
            self._search_cache[key] = []
            return []

        compounds = await self._fetch_compounds(cids[: key[1]], query=query, include_synonyms=False)
        self._search_cache[key] = list(compounds)
        return compounds

    async def get_compound(self, query: str, *, include_synonyms: bool = True) -> dict[str, Any] | None:
        cleaned = query.strip()
        if not self.enabled or not cleaned:
            return None

        key = (cleaned.lower(), include_synonyms)
        if key in self._compound_cache:
            cached = self._compound_cache[key]
            return dict(cached) if cached else None

        if cleaned.isdigit():
            compounds = await self._fetch_compounds([int(cleaned)], query=cleaned, include_synonyms=include_synonyms)
        else:
            cids = await self._resolve_cids(cleaned)
            if not cids:
                self._compound_cache[key] = None
                return None
            compounds = await self._fetch_compounds(cids[:1], query=cleaned, include_synonyms=include_synonyms)

        compound = dict(compounds[0]) if compounds else None
        self._compound_cache[key] = dict(compound) if compound else None
        return compound

    async def _resolve_cids(self, query: str) -> list[int]:
        encoded = quote(query.strip(), safe="")
        url = f"{self.base_url}/compound/name/{encoded}/cids/JSON"
        payload = await self._get_json(url)
        if not payload:
            return []
        cids = payload.get("IdentifierList", {}).get("CID", [])
        return [int(cid) for cid in cids if str(cid).isdigit()]

    async def _fetch_compounds(
        self,
        cids: list[int],
        *,
        query: str | None = None,
        include_synonyms: bool,
    ) -> list[dict[str, Any]]:
        unique_cids = [cid for cid in dict.fromkeys(cids) if cid]
        if not unique_cids:
            return []

        cid_csv = ",".join(str(cid) for cid in unique_cids)
        property_url = (
            f"{self.base_url}/compound/cid/{cid_csv}/property/"
            f"{','.join(self.PROPERTY_FIELDS)}/JSON"
        )
        payload = await self._get_json(property_url)
        if not payload:
            return []

        property_rows = payload.get("PropertyTable", {}).get("Properties", [])
        synonym_map: dict[int, list[str]] = {}
        if include_synonyms:
            for cid in unique_cids:
                synonym_map[cid] = await self._fetch_synonyms(cid)

        normalized: list[dict[str, Any]] = []
        for row in property_rows:
            cid = int(row.get("CID") or 0)
            if not cid:
                continue
            synonyms = synonym_map.get(cid, [])
            title = str(row.get("Title") or "").strip() or (query or f"CID {cid}")
            normalized.append(
                {
                    "cid": cid,
                    "query": query or title,
                    "title": title,
                    "iupac_name": str(row.get("IUPACName") or "").strip(),
                    "molecular_formula": str(row.get("MolecularFormula") or "").strip(),
                    "molecular_weight": self._to_float(row.get("MolecularWeight")),
                    "canonical_smiles": str(row.get("CanonicalSMILES") or "").strip(),
                    "isomeric_smiles": str(row.get("IsomericSMILES") or "").strip(),
                    "inchi": str(row.get("InChI") or "").strip(),
                    "inchikey": str(row.get("InChIKey") or "").strip(),
                    "xlogp": self._to_float(row.get("XLogP")),
                    "tpsa": self._to_float(row.get("TPSA")),
                    "hbond_donor_count": self._to_int(row.get("HBondDonorCount")),
                    "hbond_acceptor_count": self._to_int(row.get("HBondAcceptorCount")),
                    "rotatable_bond_count": self._to_int(row.get("RotatableBondCount")),
                    "synonyms": synonyms[: self.max_synonyms],
                    "pubchem_url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
                    "source": "pubchem",
                }
            )

        return normalized

    async def _fetch_synonyms(self, cid: int) -> list[str]:
        url = f"{self.base_url}/compound/cid/{cid}/synonyms/JSON"
        payload = await self._get_json(url)
        if not payload:
            return []
        rows = payload.get("InformationList", {}).get("Information", [])
        if not rows:
            return []
        synonyms = rows[0].get("Synonym", [])
        cleaned: list[str] = []
        seen: set[str] = set()
        for synonym in synonyms:
            value = str(synonym or "").strip()
            if not value:
                continue
            lowered = value.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            cleaned.append(value)
        return cleaned

    async def _get_json(self, url: str) -> dict[str, Any] | None:
        headers = {
            "Accept": "application/json",
            "User-Agent": "MedBuddy/1.0 (PubChem PUG REST client)",
        }
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for attempt in range(1, self.max_retries + 1):
                try:
                    response = await client.get(url, headers=headers)
                    response.raise_for_status()
                    return response.json()
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code
                    if status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                        await asyncio.sleep(self.retry_backoff_seconds * attempt)
                        continue
                    return None
                except (httpx.TimeoutException, httpx.NetworkError):
                    if attempt < self.max_retries:
                        await asyncio.sleep(self.retry_backoff_seconds * attempt)
                        continue
                    return None
                except Exception:
                    return None
        return None

    @staticmethod
    def _to_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_int(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
