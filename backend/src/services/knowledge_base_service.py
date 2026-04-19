"""
Knowledge base service for drug lookup and interaction analysis.

This service provides the backend framework for the KB architecture:
- Local PharmGKB-derived interaction graph (SQLite)
- Interaction matrix generation for multi-drug profiles
- Optional enrichment from RxNorm/OpenFDA/ClinicalTrials
"""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

from .clinpgx_service import ClinPgxService
from .external_drug_sources import ClinicalTrialsSource, OpenFDASource, PubChemSource, RxNormSource


@dataclass
class ResolvedDrug:
    pharmgkb_id: str
    canonical_name: str
    matched_name: str


class KnowledgeBaseService:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = self._resolve_db_path(db_path)
        self.rxnorm = RxNormSource()
        self.openfda = OpenFDASource()
        self.clinical_trials = ClinicalTrialsSource()
        self.pubchem = PubChemSource()
        self.clinpgx = ClinPgxService(db_path=self.db_path)
        self._drug_term_cache: list[tuple[str, str]] | None = None
        self._gene_term_cache: list[tuple[str, str]] | None = None

    def status(self) -> dict[str, Any]:
        ready = self._is_db_ready()
        return {
            "ready": ready,
            "db_path": str(self.db_path) if self.db_path else None,
            "tables": self._table_counts() if ready else {},
            "external_sources": {
                "rxnorm_enabled": self.rxnorm.enabled,
                "openfda_enabled": self.openfda.enabled,
                "clinical_trials_enabled": self.clinical_trials.enabled,
                "pubchem_enabled": self.pubchem.enabled,
            },
            "clinpgx": self.clinpgx.status(),
        }

    def search_drugs(self, query: str, limit: int = 10) -> dict[str, Any]:
        if not self._is_db_ready():
            return {"results": [], "total": 0, "source": "kb_unavailable"}

        needle = query.strip().lower()
        if not needle:
            return {"results": [], "total": 0, "source": "kb_sqlite"}

        sql = """
            SELECT d.pharmgkb_id, d.name AS canonical_name, d.name AS matched_name, 'canonical' AS match_type
            FROM drugs d
            WHERE lower(d.name) LIKE ?
            UNION
            SELECT d.pharmgkb_id, d.name AS canonical_name, n.name AS matched_name, n.name_type AS match_type
            FROM drug_names n
            JOIN drugs d ON d.pharmgkb_id = n.drug_id
            WHERE lower(n.name) LIKE ?
            ORDER BY canonical_name ASC
            LIMIT ?
        """

        rows = self._fetch_all(sql, (f"%{needle}%", f"%{needle}%", max(1, min(limit, 100))))
        results = [
            {
                "pharmgkb_id": row["pharmgkb_id"],
                "name": row["canonical_name"],
                "matched_name": row["matched_name"],
                "match_type": row["match_type"],
            }
            for row in rows
        ]

        return {"results": results, "total": len(results), "source": "kb_sqlite"}

    async def get_drug_info(self, drug_name: str) -> dict[str, Any]:
        resolved = self._resolve_drug(drug_name)

        # Maintain backward-compatible response shape when KB is not available.
        if not resolved:
            pubchem = await self.pubchem.get_compound(drug_name)
            if pubchem:
                return self._build_pubchem_fallback_response(drug_name, pubchem)
            return {
                "name": drug_name,
                "generic_name": drug_name,
                "drug_class": "Unknown",
                "description": "Drug record not found in local knowledge base.",
                "mechanism": "Unknown",
                "indications": [],
                "side_effects": [],
                "warnings": [
                    "Local knowledge base did not find this medication.",
                    "Verify spelling or use barcode/label scan.",
                ],
                "source": "kb_unavailable",
            }

        drug_row = self._fetch_one(
            """
            SELECT pharmgkb_id, name, drug_type, clinical_annotation_count, has_dosing_guideline,
                   fda_testing_level, cpic_level
            FROM drugs
            WHERE pharmgkb_id = ?
            """,
            (resolved.pharmgkb_id,),
        )

        names = self._fetch_all(
            "SELECT name, name_type FROM drug_names WHERE drug_id = ? ORDER BY name_type, name",
            (resolved.pharmgkb_id,),
        )
        codes = self._fetch_all(
            "SELECT code, code_type FROM drug_codes WHERE drug_id = ? ORDER BY code_type, code",
            (resolved.pharmgkb_id,),
        )
        top_interactions = self.get_drug_interactions(drug_name, limit=5)

        response = {
            "name": drug_row["name"] if drug_row else resolved.canonical_name,
            "generic_name": next((n["name"] for n in names if n["name_type"] == "generic"), resolved.canonical_name),
            "drug_class": drug_row["drug_type"] if drug_row else "Drug",
            "description": self._build_drug_description(drug_row),
            "mechanism": "Pharmacogenomic interaction pathways available in local knowledge base.",
            "indications": [],
            "side_effects": [],
            "known_names": [n["name"] for n in names],
            "codes": [{"type": c["code_type"], "value": c["code"]} for c in codes],
            "interaction_summary": {
                "count": len(top_interactions),
                "top": top_interactions,
            },
            "source": "kb_sqlite",
        }

        # Optional OpenFDA enrichment for warnings/label context.
        fda = await self.openfda.get_label_summary(response["name"])
        if fda:
            response["label_warnings"] = fda.get("warnings", [])
            response["contraindications"] = fda.get("contraindications", [])
            response["label_drug_interactions"] = fda.get("drug_interactions", [])
            response["source"] = "kb_sqlite+openfda"

        pubchem = await self.pubchem.get_compound(response["name"])
        if pubchem:
            response["pubchem"] = pubchem
            response["codes"].append({"type": "pubchem_cid", "value": str(pubchem.get("cid"))})
            if response["source"] == "kb_sqlite":
                response["source"] = "kb_sqlite+pubchem"
            elif response["source"] == "kb_sqlite+openfda":
                response["source"] = "kb_sqlite+openfda+pubchem"

        return response

    def get_drug_interactions(self, drug_name: str, limit: int = 25) -> list[dict[str, Any]]:
        resolved = self._resolve_drug(drug_name)
        if not resolved:
            return []

        sql = """
            SELECT drug_a_name, drug_b_name, severity, mechanism, evidence_level, interaction_type
            FROM drug_interactions
            WHERE drug_a_id = ? OR drug_b_id = ?
            ORDER BY CASE severity
                WHEN 'contraindicated' THEN 0
                WHEN 'major' THEN 1
                WHEN 'moderate' THEN 2
                WHEN 'minor' THEN 3
                ELSE 4
            END, drug_a_name, drug_b_name
            LIMIT ?
        """

        rows = self._fetch_all(sql, (resolved.pharmgkb_id, resolved.pharmgkb_id, max(1, min(limit, 200))))
        results: list[dict[str, Any]] = []
        for row in rows:
            a = row["drug_a_name"]
            b = row["drug_b_name"]
            counterpart = b if a.lower() == resolved.canonical_name.lower() else a
            results.append(
                {
                    "drug": counterpart,
                    "severity": row["severity"],
                    "mechanism": row["mechanism"],
                    "evidence_level": row["evidence_level"],
                    "interaction_type": row["interaction_type"],
                }
            )

        return results

    async def check_interactions(self, medications: list[str], include_external: bool = True) -> list[dict[str, Any]]:
        meds = [m.strip() for m in medications if m and m.strip()]
        if len(meds) < 2:
            return []

        interactions: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()

        for drug_a, drug_b in combinations(meds, 2):
            pair_key = tuple(sorted([drug_a.lower(), drug_b.lower()]))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            local = self._find_local_pair_interaction(drug_a, drug_b)
            if local:
                interactions.append(local)
                continue

            if include_external:
                external = await self.rxnorm.pair_interaction(drug_a, drug_b)
                if external:
                    interactions.append(external)

        interactions.sort(key=lambda r: self._severity_rank(r.get("severity")))
        return interactions

    async def build_interaction_matrix(self, medications: list[str], include_external: bool = False) -> dict[str, Any]:
        meds = [m.strip() for m in medications if m and m.strip()]
        unique_meds = list(dict.fromkeys(meds))
        interactions = await self.check_interactions(unique_meds, include_external=include_external)

        # Dense adjacency representation for UI/safety dashboards.
        matrix: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in unique_meds}
        for interaction in interactions:
            a = interaction["drug_a"]
            b = interaction["drug_b"]
            payload = {
                "severity": interaction.get("severity"),
                "description": interaction.get("description"),
                "source": interaction.get("source", "kb_sqlite"),
            }
            matrix.setdefault(a, {})[b] = payload
            matrix.setdefault(b, {})[a] = payload

        return {
            "medications": unique_meds,
            "interaction_count": len(interactions),
            "matrix": matrix,
            "generated_from": "kb_sqlite",
            "included_external": include_external,
        }

    async def get_clinical_trials(self, drug_name: str, limit: int = 5) -> list[dict[str, Any]]:
        return await self.clinical_trials.search_studies(drug_name, limit=limit)

    async def search_pubchem_compounds(self, query: str, limit: int = 5) -> dict[str, Any]:
        results = await self.pubchem.search_compounds(query, limit=limit)
        return {
            "query": query,
            "count": len(results),
            "results": results,
            "source": "pubchem",
        }

    async def get_pubchem_compound(self, query: str) -> dict[str, Any] | None:
        return await self.pubchem.get_compound(query)

    def search_clinpgx_guidelines(
        self,
        *,
        drug_name: str | None = None,
        gene_symbol: str | None = None,
        include_provisional: bool = True,
        limit: int = 10,
    ) -> dict[str, Any]:
        return self.clinpgx.search_local_guidelines(
            drug_name=drug_name,
            gene_symbol=gene_symbol,
            include_provisional=include_provisional,
            limit=limit,
        )

    async def get_clinpgx_guidance(
        self,
        *,
        drug_name: str | None = None,
        gene_symbol: str | None = None,
        include_provisional: bool = True,
        include_live: bool = True,
        limit: int = 8,
    ) -> dict[str, Any] | None:
        return await self.clinpgx.get_guidance_summary(
            drug_name=drug_name,
            gene_symbol=gene_symbol,
            include_provisional=include_provisional,
            include_live=include_live,
            limit=limit,
        )

    def get_all_drug_terms(self) -> list[tuple[str, str]]:
        """
        Return (term, canonical_name) pairs for all known drugs/aliases in local KB.

        Cached in-memory for fast repeated lookups by the orchestrator.
        """
        if self._drug_term_cache is not None:
            return self._drug_term_cache
        if not self._is_db_ready():
            self._drug_term_cache = []
            return self._drug_term_cache

        rows = self._fetch_all(
            """
            SELECT d.name AS term, d.name AS canonical_name
            FROM drugs d
            UNION ALL
            SELECT n.name AS term, d.name AS canonical_name
            FROM drug_names n
            JOIN drugs d ON d.pharmgkb_id = n.drug_id
            """,
            (),
        )
        seen: set[tuple[str, str]] = set()
        terms: list[tuple[str, str]] = []
        for row in rows:
            term = str(row["term"] or "").strip()
            canonical = str(row["canonical_name"] or "").strip()
            if not term or not canonical:
                continue
            key = (term.lower(), canonical.lower())
            if key in seen:
                continue
            seen.add(key)
            terms.append((term, canonical))

        self._drug_term_cache = terms
        return self._drug_term_cache

    def get_all_gene_terms(self) -> list[tuple[str, str]]:
        """
        Return (term, canonical_symbol) pairs for genes from local KB tables.

        Sources:
        - genes.symbol / genes.name
        - clinical_variants.gene (split on common delimiters)
        """
        if self._gene_term_cache is not None:
            return self._gene_term_cache
        if not self._is_db_ready():
            self._gene_term_cache = []
            return self._gene_term_cache

        terms: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        gene_rows = self._fetch_all(
            """
            SELECT symbol, name
            FROM genes
            WHERE symbol IS NOT NULL AND trim(symbol) <> ''
            """,
            (),
        )
        for row in gene_rows:
            symbol = str(row["symbol"] or "").strip()
            name = str(row["name"] or "").strip()
            if not symbol:
                continue
            for term in {symbol, name}:
                t = term.strip()
                if not t:
                    continue
                key = (t.lower(), symbol.lower())
                if key in seen:
                    continue
                seen.add(key)
                terms.append((t, symbol))

        variant_rows = self._fetch_all(
            """
            SELECT gene
            FROM clinical_variants
            WHERE gene IS NOT NULL AND trim(gene) <> ''
            """,
            (),
        )
        for row in variant_rows:
            raw = str(row["gene"] or "").strip()
            if not raw:
                continue
            for token in re.split(r"[;,/|]+", raw):
                t = token.strip()
                if not t:
                    continue
                key = (t.lower(), t.upper())
                if key in seen:
                    continue
                seen.add(key)
                terms.append((t, t.upper()))

        self._gene_term_cache = terms
        return self._gene_term_cache

    @staticmethod
    def _split_gene_field(raw_gene: str) -> list[str]:
        return [token.strip().upper() for token in re.split(r"[;,/|]+", raw_gene or "") if token.strip()]

    def _resolve_gene_row(self, gene_query: str) -> sqlite3.Row | None:
        if not self._is_db_ready():
            return None
        needle = gene_query.strip()
        if not needle:
            return None
        upper = needle.upper()
        lower = needle.lower()

        row = self._fetch_one(
            """
            SELECT pharmgkb_id, ncbi_gene_id, symbol, name, is_vip, has_variant_annotation, has_cpic_guideline, chromosome
            FROM genes
            WHERE upper(symbol) = ?
            LIMIT 1
            """,
            (upper,),
        )
        if row:
            return row

        row = self._fetch_one(
            """
            SELECT pharmgkb_id, ncbi_gene_id, symbol, name, is_vip, has_variant_annotation, has_cpic_guideline, chromosome
            FROM genes
            WHERE lower(name) = ?
            LIMIT 1
            """,
            (lower,),
        )
        if row:
            return row

        row = self._fetch_one(
            """
            SELECT pharmgkb_id, ncbi_gene_id, symbol, name, is_vip, has_variant_annotation, has_cpic_guideline, chromosome
            FROM genes
            WHERE upper(symbol) LIKE ?
            ORDER BY length(symbol) ASC
            LIMIT 1
            """,
            (f"%{upper}%",),
        )
        if row:
            return row

        row = self._fetch_one(
            """
            SELECT pharmgkb_id, ncbi_gene_id, symbol, name, is_vip, has_variant_annotation, has_cpic_guideline, chromosome
            FROM genes
            WHERE lower(name) LIKE ?
            ORDER BY length(name) ASC
            LIMIT 1
            """,
            (f"%{lower}%",),
        )
        return row

    def get_gene_info(self, gene_query: str, limit_variants: int = 5) -> dict[str, Any] | None:
        """
        Deterministic local lookup for gene-level summaries from the KB.
        """
        row = self._resolve_gene_row(gene_query)
        if not row:
            return None

        symbol = str(row["symbol"] or "").strip().upper()
        variant_rows = self._fetch_all(
            """
            SELECT variant, gene, annotation_type, evidence_level, chemicals, phenotypes
            FROM clinical_variants
            WHERE upper(gene) LIKE ?
            """,
            (f"%{symbol}%",),
        )

        dedup_variants: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str, str, str]] = set()
        chemical_set: set[str] = set()
        for vrow in variant_rows:
            genes = self._split_gene_field(str(vrow["gene"] or ""))
            if symbol not in genes:
                continue

            variant = str(vrow["variant"] or "").strip()
            annotation_type = str(vrow["annotation_type"] or "").strip()
            evidence_level = str(vrow["evidence_level"] or "").strip()
            chemicals = str(vrow["chemicals"] or "").strip()
            phenotypes = str(vrow["phenotypes"] or "").strip()

            key = (variant, annotation_type, evidence_level, chemicals, phenotypes)
            if key in seen:
                continue
            seen.add(key)

            if chemicals:
                for chem in [c.strip() for c in re.split(r"[;,/|]+", chemicals) if c.strip()]:
                    chemical_set.add(chem)

            dedup_variants.append(
                {
                    "variant": variant,
                    "annotation_type": annotation_type,
                    "evidence_level": evidence_level,
                    "chemicals": chemicals,
                    "phenotypes": phenotypes,
                }
            )

        return {
            "pharmgkb_id": str(row["pharmgkb_id"] or "").strip(),
            "ncbi_gene_id": str(row["ncbi_gene_id"] or "").strip(),
            "symbol": symbol,
            "name": str(row["name"] or "").strip(),
            "chromosome": str(row["chromosome"] or "").strip(),
            "is_vip": bool(int(row["is_vip"] or 0)),
            "has_variant_annotation": bool(int(row["has_variant_annotation"] or 0)),
            "has_cpic_guideline": bool(int(row["has_cpic_guideline"] or 0)),
            "variant_count": len(dedup_variants),
            "top_variants": dedup_variants[: max(1, min(limit_variants, 20))],
            "associated_chemicals": sorted(chemical_set)[:10],
            "source": "kb_sqlite",
        }

    def _resolve_db_path(self, explicit_path: str | None) -> Path | None:
        if explicit_path:
            return Path(explicit_path)

        env_path = os.getenv("MEDBUDDY_KB_DB_PATH")
        if env_path:
            return Path(env_path)

        service_path = Path(__file__).resolve()
        backend_root = service_path.parent.parent.parent
        workspace_root = backend_root.parent
        candidates = [
            workspace_root / "data/processed/medbuddy_knowledge.db",
            workspace_root / "data/processed/drugs.db",
            backend_root / "data/medbuddy_knowledge.db",
            backend_root / "data/drugs.db",
            Path("data/processed/medbuddy_knowledge.db"),
            Path("data/processed/drugs.db"),
            Path("backend/data/medbuddy_knowledge.db"),
            Path("backend/data/drugs.db"),
        ]

        for candidate in candidates:
            if candidate.exists() and candidate.stat().st_size > 0:
                return candidate

        # Return preferred path so status can still report expected location.
        return candidates[0]

    def _is_db_ready(self) -> bool:
        if not self.db_path or not self.db_path.exists() or self.db_path.stat().st_size == 0:
            return False

        try:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='drugs'").fetchone()
                return row is not None
        except Exception:
            return False

    def _table_counts(self) -> dict[str, int]:
        if not self._is_db_ready():
            return {}

        tables = ["drugs", "drug_names", "drug_codes", "relationships", "drug_interactions", "drug_labels", "genes", "clinical_variants"]
        counts: dict[str, int] = {}
        with sqlite3.connect(self.db_path) as conn:
            for table in tables:
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (table,),
                ).fetchone()
                if not exists:
                    continue
                counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        return counts

    def _fetch_one(self, sql: str, params: tuple[Any, ...]) -> sqlite3.Row | None:
        if not self._is_db_ready():
            return None
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(sql, params).fetchone()

    def _fetch_all(self, sql: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
        if not self._is_db_ready():
            return []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(sql, params).fetchall()

    def _resolve_drug(self, drug_name: str) -> ResolvedDrug | None:
        if not self._is_db_ready() or not drug_name.strip():
            return None

        normalized = drug_name.strip().lower()

        exact = self._fetch_one(
            """
            SELECT d.pharmgkb_id, d.name AS canonical_name, d.name AS matched_name
            FROM drugs d
            WHERE lower(d.name) = ?
            """,
            (normalized,),
        )
        if exact:
            return ResolvedDrug(**dict(exact))

        alias = self._fetch_one(
            """
            SELECT d.pharmgkb_id, d.name AS canonical_name, n.name AS matched_name
            FROM drug_names n
            JOIN drugs d ON d.pharmgkb_id = n.drug_id
            WHERE lower(n.name) = ?
            ORDER BY n.name_type ASC
            LIMIT 1
            """,
            (normalized,),
        )
        if alias:
            return ResolvedDrug(**dict(alias))

        fuzzy = self._fetch_one(
            """
            SELECT d.pharmgkb_id, d.name AS canonical_name, d.name AS matched_name
            FROM drugs d
            WHERE lower(d.name) LIKE ?
            ORDER BY length(d.name) ASC
            LIMIT 1
            """,
            (f"%{normalized}%",),
        )
        if fuzzy:
            return ResolvedDrug(**dict(fuzzy))

        fuzzy_alias = self._fetch_one(
            """
            SELECT d.pharmgkb_id, d.name AS canonical_name, n.name AS matched_name
            FROM drug_names n
            JOIN drugs d ON d.pharmgkb_id = n.drug_id
            WHERE lower(n.name) LIKE ?
            ORDER BY length(n.name) ASC
            LIMIT 1
            """,
            (f"%{normalized}%",),
        )
        if fuzzy_alias:
            return ResolvedDrug(**dict(fuzzy_alias))

        return None

    def _find_local_pair_interaction(self, drug_a: str, drug_b: str) -> dict[str, Any] | None:
        if not self._is_db_ready():
            return None

        resolved_a = self._resolve_drug(drug_a)
        resolved_b = self._resolve_drug(drug_b)

        if not resolved_a or not resolved_b:
            return None

        row = self._fetch_one(
            """
            SELECT drug_a_name, drug_b_name, severity, mechanism, evidence_level, interaction_type
            FROM drug_interactions
            WHERE (drug_a_id = ? AND drug_b_id = ?) OR (drug_a_id = ? AND drug_b_id = ?)
            LIMIT 1
            """,
            (resolved_a.pharmgkb_id, resolved_b.pharmgkb_id, resolved_b.pharmgkb_id, resolved_a.pharmgkb_id),
        )

        if not row:
            # Fallback name-level lookup for records where IDs are missing or denormalized.
            row = self._fetch_one(
                """
                SELECT drug_a_name, drug_b_name, severity, mechanism, evidence_level, interaction_type
                FROM drug_interactions
                WHERE (lower(drug_a_name) = ? AND lower(drug_b_name) = ?)
                   OR (lower(drug_a_name) = ? AND lower(drug_b_name) = ?)
                LIMIT 1
                """,
                (
                    resolved_a.canonical_name.lower(),
                    resolved_b.canonical_name.lower(),
                    resolved_b.canonical_name.lower(),
                    resolved_a.canonical_name.lower(),
                ),
            )

        if not row:
            return None

        return {
            "drug_a": row["drug_a_name"],
            "drug_b": row["drug_b_name"],
            "severity": row["severity"] or "moderate",
            "description": f"Potential interaction between {row['drug_a_name']} and {row['drug_b_name']}.",
            "mechanism": row["mechanism"] or "Shared pharmacogenomic pathway",
            "clinical_effects": row["interaction_type"] or "Potential additive effect",
            "management": "Consult clinician/pharmacist before combining.",
            "source": "kb_sqlite",
            "evidence_level": row["evidence_level"] or "2A",
        }

    @staticmethod
    def _severity_rank(severity: str | None) -> int:
        mapping = {
            "contraindicated": 0,
            "major": 1,
            "moderate": 2,
            "minor": 3,
        }
        return mapping.get((severity or "").lower(), 4)

    @staticmethod
    def _build_drug_description(drug_row: sqlite3.Row | None) -> str:
        if not drug_row:
            return "No description available in local KB."

        name = drug_row["name"]
        drug_type = drug_row["drug_type"] or "Drug"
        annotations = drug_row["clinical_annotation_count"] or 0
        dosing = bool(drug_row["has_dosing_guideline"])
        fda_level = drug_row["fda_testing_level"] or "Not specified"
        cpic_level = drug_row["cpic_level"] or "Not specified"

        return (
            f"{name} is categorized as {drug_type}. "
            f"Clinical annotations: {annotations}. "
            f"Dosing guideline available: {'yes' if dosing else 'no'}. "
            f"FDA label testing level: {fda_level}. CPIC level: {cpic_level}."
        )

    @staticmethod
    def _build_pubchem_description(compound: dict[str, Any]) -> str:
        title = str(compound.get("title") or "").strip()
        formula = str(compound.get("molecular_formula") or "").strip()
        molecular_weight = compound.get("molecular_weight")

        parts = [f"PubChem compound record for {title}." if title else "PubChem compound record."]
        if formula:
            parts.append(f"Formula: {formula}.")
        if molecular_weight is not None:
            parts.append(f"Molecular weight: {molecular_weight}.")
        parts.append("This is chemistry reference data, not individualized prescribing guidance.")
        return " ".join(parts)

    def _build_pubchem_fallback_response(self, drug_name: str, compound: dict[str, Any]) -> dict[str, Any]:
        title = str(compound.get("title") or "").strip() or drug_name
        synonyms = [str(value).strip() for value in compound.get("synonyms", []) if str(value).strip()]
        return {
            "name": title,
            "generic_name": title,
            "drug_class": "Compound",
            "description": self._build_pubchem_description(compound),
            "mechanism": "Compound identity and chemistry reference from PubChem.",
            "indications": [],
            "side_effects": [],
            "warnings": [
                "PubChem provides compound identity and chemistry data, not individualized safety or dosing advice.",
                "Use MedBuddy local evidence and clinician review for patient-specific medication decisions.",
            ],
            "known_names": synonyms,
            "codes": [{"type": "pubchem_cid", "value": str(compound.get("cid"))}],
            "interaction_summary": {"count": 0, "top": []},
            "pubchem": compound,
            "source": "pubchem",
        }
