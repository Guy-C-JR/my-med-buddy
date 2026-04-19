from __future__ import annotations

import csv
import json
import logging
import os
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx


logger = logging.getLogger(__name__)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _normalize_symbol(value: str) -> str:
    return str(value or "").strip().upper()


def _extract_guideline_id(guideline_url: str) -> str | None:
    match = re.search(r"/guideline/([^/?#]+)", str(guideline_url or "").strip())
    return match.group(1) if match else None


@dataclass
class ClinPgxGuidelineEntry:
    drug_name: str
    gene_symbol: str
    cpic_level: str
    clinpgx_level_of_evidence: str
    fda_label_pgx: str
    guideline_url: str | None = None
    guideline_id: str | None = None
    publication_pmids: list[str] = field(default_factory=list)
    status: str = "published"
    drug_pharmgkb_id: str | None = None
    gene_pharmgkb_id: str | None = None

    @property
    def drug_name_normalized(self) -> str:
        return _normalize_text(self.drug_name)

    @property
    def gene_symbol_normalized(self) -> str:
        return _normalize_symbol(self.gene_symbol)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ClinPgxService:
    """Local CPIC/ClinPGx pair knowledge plus best-effort live API enrichment."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        processed_snapshot_path: str | Path | None = None,
        published_tsv_path: str | Path | None = None,
        provisional_tsv_path: str | Path | None = None,
    ) -> None:
        service_path = Path(__file__).resolve()
        self.backend_root = service_path.parents[2]
        self.workspace_root = self.backend_root.parent
        self.db_path = Path(db_path) if db_path else self._resolve_default_db_path()
        self.processed_snapshot_path = Path(
            processed_snapshot_path
            or os.getenv("CLINPGX_PROCESSED_SNAPSHOT_PATH")
            or self.workspace_root / "data" / "processed" / "clinpgx_guidelines.json"
        )
        self.published_tsv_path = self._first_existing_path(
            [
                published_tsv_path,
                os.getenv("CLINPGX_CPIC_TSV_PATH"),
                self.workspace_root / "data" / "reference" / "cpic-genes-drugs.tsv",
                Path.home() / "Downloads" / "cpic-genes-drugs.tsv",
            ]
        )
        self.provisional_tsv_path = self._first_existing_path(
            [
                provisional_tsv_path,
                os.getenv("CLINPGX_CPIC_PROVISIONAL_TSV_PATH"),
                self.workspace_root / "data" / "reference" / "cpic-provisional-genes-drugs.tsv",
                Path.home() / "Downloads" / "cpic-provisional-genes-drugs.tsv",
            ]
        )
        self.api_base_url = os.getenv("CLINPGX_API_BASE_URL", "https://api.clinpgx.org/v1").rstrip("/")
        self.api_enabled = os.getenv("CLINPGX_API_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
        self.api_timeout_seconds = float(os.getenv("CLINPGX_API_TIMEOUT_SECONDS", "10"))
        self._entries: list[ClinPgxGuidelineEntry] | None = None
        self._drug_id_cache: dict[str, str | None] = {}
        self._gene_id_cache: dict[str, str | None] = {}

    def status(self) -> dict[str, Any]:
        entries = self._load_entries()
        published_count = sum(1 for entry in entries if entry.status == "published")
        provisional_count = sum(1 for entry in entries if entry.status == "provisional")
        return {
            "ready": bool(entries),
            "entry_count": len(entries),
            "published_count": published_count,
            "provisional_count": provisional_count,
            "processed_snapshot_path": str(self.processed_snapshot_path),
            "processed_snapshot_exists": self.processed_snapshot_path.exists(),
            "published_tsv_path": str(self.published_tsv_path) if self.published_tsv_path else None,
            "published_tsv_exists": bool(self.published_tsv_path and self.published_tsv_path.exists()),
            "provisional_tsv_path": str(self.provisional_tsv_path) if self.provisional_tsv_path else None,
            "provisional_tsv_exists": bool(self.provisional_tsv_path and self.provisional_tsv_path.exists()),
            "api_enabled": self.api_enabled,
            "api_base_url": self.api_base_url,
            "db_ready": self._is_db_ready(),
        }

    def export_snapshot(self, output_path: str | Path | None = None) -> Path:
        entries = self._load_entries()
        destination = Path(output_path or self.processed_snapshot_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = [entry.to_dict() for entry in entries]
        destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return destination

    def search_local_guidelines(
        self,
        *,
        drug_name: str | None = None,
        gene_symbol: str | None = None,
        include_provisional: bool = True,
        limit: int = 10,
    ) -> dict[str, Any]:
        drug_norm = _normalize_text(drug_name or "")
        gene_norm = _normalize_symbol(gene_symbol or "")
        entries = self._load_entries()

        scored: list[tuple[int, ClinPgxGuidelineEntry]] = []
        for entry in entries:
            if not include_provisional and entry.status == "provisional":
                continue

            score = 0
            if drug_norm:
                entry_drug = entry.drug_name_normalized
                if entry_drug == drug_norm:
                    score += 10
                elif drug_norm in entry_drug or entry_drug in drug_norm:
                    score += 3
                else:
                    continue
            if gene_norm:
                entry_gene = entry.gene_symbol_normalized
                if entry_gene == gene_norm:
                    score += 10
                elif gene_norm in entry_gene:
                    score += 3
                else:
                    continue
            if not drug_norm and not gene_norm:
                score = 1
            if entry.status == "published":
                score += 2
            if entry.cpic_level:
                score += 1
            scored.append((score, entry))

        scored.sort(
            key=lambda item: (
                item[0],
                1 if item[1].status == "published" else 0,
                item[1].clinpgx_level_of_evidence,
                item[1].drug_name.lower(),
                item[1].gene_symbol.upper(),
            ),
            reverse=True,
        )
        matches = [entry for _, entry in scored[: max(1, min(limit, 100))]]

        return {
            "query": {
                "drug_name": drug_name,
                "gene_symbol": gene_symbol,
                "include_provisional": include_provisional,
            },
            "total": len(matches),
            "published_count": sum(1 for entry in matches if entry.status == "published"),
            "provisional_count": sum(1 for entry in matches if entry.status == "provisional"),
            "results": [entry.to_dict() for entry in matches],
            "source": "clinpgx_local_snapshot",
        }

    async def get_guidance_summary(
        self,
        *,
        drug_name: str | None = None,
        gene_symbol: str | None = None,
        include_provisional: bool = True,
        include_live: bool = True,
        limit: int = 8,
    ) -> dict[str, Any] | None:
        local = self.search_local_guidelines(
            drug_name=drug_name,
            gene_symbol=gene_symbol,
            include_provisional=include_provisional,
            limit=limit,
        )
        local_results = local["results"]
        if not local_results and not (drug_name or gene_symbol):
            return None

        published_matches = [row for row in local_results if row.get("status") == "published"]
        provisional_matches = [row for row in local_results if row.get("status") == "provisional"]
        live_annotations: dict[str, Any] | None = None

        if include_live and drug_name and gene_symbol:
            live_annotations = await self.fetch_live_pair_annotations(drug_name=drug_name, gene_symbol=gene_symbol)

        evidence_ids = ["clinpgx_local_cpic_pairs_v1"] if local_results else []
        if live_annotations and live_annotations.get("count", 0) > 0:
            evidence_ids.append("clinpgx_live_clinical_annotation_v1")

        drug_display = None
        gene_display = None
        if local_results:
            drug_display = local_results[0].get("drug_name")
            gene_display = local_results[0].get("gene_symbol")
        if drug_name and not drug_display:
            drug_display = drug_name
        if gene_symbol and not gene_display:
            gene_display = gene_symbol

        return {
            "query": {
                "drug_name": drug_name,
                "gene_symbol": gene_symbol,
                "include_provisional": include_provisional,
                "include_live": include_live,
            },
            "drug_name": drug_display,
            "gene_symbol": gene_display,
            "match_count": len(local_results),
            "published_matches": published_matches,
            "provisional_matches": provisional_matches,
            "live_annotations": live_annotations or {"count": 0, "results": [], "source": "clinpgx_api"},
            "has_actionable_guidance": bool(local_results or (live_annotations and live_annotations.get("count"))),
            "source": "clinpgx_local_snapshot+api" if live_annotations else "clinpgx_local_snapshot",
            "evidence_ids": evidence_ids,
        }

    async def fetch_live_pair_annotations(self, *, drug_name: str, gene_symbol: str, limit: int = 5) -> dict[str, Any]:
        if not self.api_enabled:
            return {
                "count": 0,
                "results": [],
                "source": "clinpgx_api",
                "status": "api_disabled",
            }

        drug_id = self._resolve_drug_id(drug_name)
        gene_id = self._resolve_gene_id(gene_symbol)
        if not drug_id or not gene_id:
            return {
                "count": 0,
                "results": [],
                "source": "clinpgx_api",
                "status": "pair_resolution_failed",
                "drug_name": drug_name,
                "gene_symbol": gene_symbol,
            }

        url = f"{self.api_base_url}/report/pair/{drug_id}/{gene_id}/clinicalAnnotation"
        headers = {
            "User-Agent": "MedBuddy/1.0",
            "Accept": "application/json",
        }
        params = {"view": "max"}
        try:
            async with httpx.AsyncClient(timeout=self.api_timeout_seconds, headers=headers) as client:
                resp = await client.get(url, params=params)
                if resp.status_code in {403, 404}:
                    return {
                        "count": 0,
                        "results": [],
                        "source": "clinpgx_api",
                        "status": f"http_{resp.status_code}",
                        "drug_pharmgkb_id": drug_id,
                        "gene_pharmgkb_id": gene_id,
                    }
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            logger.warning("ClinPgx API clinical annotation lookup failed: %s", exc)
            return {
                "count": 0,
                "results": [],
                "source": "clinpgx_api",
                "status": "request_failed",
                "error": str(exc),
                "drug_pharmgkb_id": drug_id,
                "gene_pharmgkb_id": gene_id,
            }

        results: list[dict[str, Any]] = []
        all_rows = payload if isinstance(payload, list) else []
        for item in all_rows[: max(1, min(limit, 20))]:
            location = item.get("location") or {}
            evidence = item.get("levelOfEvidence") or {}
            guideline_refs = item.get("relatedGuidelines") or []
            label_refs = item.get("relatedLabels") or []
            results.append(
                {
                    "annotation_id": str(item.get("accessionId") or item.get("id") or "").strip(),
                    "title": str(item.get("name") or "").strip(),
                    "evidence_level": str(evidence.get("term") or "").strip(),
                    "annotation_types": [str(t).strip() for t in (item.get("types") or []) if str(t).strip()],
                    "location_display": str(location.get("displayName") or "").strip(),
                    "related_guidelines": [
                        str(ref.get("name") or "").strip()
                        for ref in guideline_refs
                        if str(ref.get("name") or "").strip()
                    ],
                    "related_labels": [
                        str(ref.get("name") or "").strip()
                        for ref in label_refs
                        if str(ref.get("name") or "").strip()
                    ],
                }
            )

        return {
            "count": len(all_rows),
            "results": results,
            "source": "clinpgx_api",
            "status": "ok",
            "drug_pharmgkb_id": drug_id,
            "gene_pharmgkb_id": gene_id,
        }

    def build_knowledge_pack_records(self, *, include_provisional: bool = True) -> list[dict[str, Any]]:
        entries = self._load_entries()
        records: list[dict[str, Any]] = []
        for entry in entries:
            if not include_provisional and entry.status == "provisional":
                continue
            descriptor = "Published CPIC guideline" if entry.status == "published" else "Provisional CPIC guideline"
            parts = [
                f"{descriptor} for {entry.drug_name} and {entry.gene_symbol}.",
                f"CPIC level: {entry.cpic_level or 'not listed'}.",
                f"ClinPGx level of evidence: {entry.clinpgx_level_of_evidence or 'not listed'}.",
                f"FDA label PGx status: {entry.fda_label_pgx or 'not listed'}.",
            ]
            if entry.guideline_url:
                parts.append(f"Guideline link: {entry.guideline_url}.")
            if entry.publication_pmids:
                parts.append(f"Supporting PMIDs: {', '.join(entry.publication_pmids)}.")
            parts.append(
                "Use genotype or phenotype details plus the full guideline before making patient-specific prescribing changes."
            )
            records.append(
                {
                    "source_id": f"clinpgx/{entry.status}/{entry.drug_name_normalized.replace(' ', '_')}/{entry.gene_symbol_normalized}",
                    "title": f"{entry.drug_name} + {entry.gene_symbol} ({entry.status})",
                    "text": " ".join(parts),
                    "tags": [
                        entry.drug_name.lower(),
                        entry.gene_symbol.lower(),
                        "clinpgx",
                        "cpic",
                        entry.status,
                    ],
                }
            )
        return records

    def build_training_samples(self, *, include_provisional: bool = True) -> list[dict[str, str]]:
        entries = self._load_entries()
        pair_samples: list[dict[str, str]] = []
        grouped_by_drug: dict[str, list[ClinPgxGuidelineEntry]] = {}
        grouped_by_gene: dict[str, list[ClinPgxGuidelineEntry]] = {}

        for entry in entries:
            if not include_provisional and entry.status == "provisional":
                continue
            grouped_by_drug.setdefault(entry.drug_name, []).append(entry)
            grouped_by_gene.setdefault(entry.gene_symbol, []).append(entry)

            status_text = "published" if entry.status == "published" else "provisional"
            output = (
                f"Yes. A {status_text} ClinPGx/CPIC pharmacogenomic guidance record exists for "
                f"{entry.drug_name} and {entry.gene_symbol}. "
                f"CPIC level: {entry.cpic_level or 'not listed'}. "
                f"ClinPGx level of evidence: {entry.clinpgx_level_of_evidence or 'not listed'}. "
                f"FDA label PGx status: {entry.fda_label_pgx or 'not listed'}."
            )
            if entry.guideline_url:
                output += f" Guideline reference: {entry.guideline_url}."
            if entry.publication_pmids:
                output += f" Supporting PMIDs: {', '.join(entry.publication_pmids)}."
            output += (
                " This means pharmacogenomic guidance exists, but patient-specific dosing or prescribing decisions "
                "still depend on genotype or phenotype details and clinician review of the full guideline."
            )
            pair_samples.append(
                {
                    "instruction": f"Is there CPIC or ClinPGx guidance for {entry.drug_name} and {entry.gene_symbol}?",
                    "input": "",
                    "output": output,
                }
            )
            pair_samples.append(
                {
                    "instruction": f"What pharmacogenomic evidence is listed for {entry.drug_name} and {entry.gene_symbol}?",
                    "input": "",
                    "output": output,
                }
            )

        grouped_samples: list[dict[str, str]] = []
        for drug_name, rows in grouped_by_drug.items():
            ordered_rows = sorted(rows, key=lambda row: (0 if row.status == "published" else 1, row.gene_symbol))
            genes = [f"{row.gene_symbol} ({row.status})" for row in ordered_rows[:8]]
            grouped_samples.append(
                {
                    "instruction": f"Which genes have ClinPGx or CPIC guidance related to {drug_name}?",
                    "input": "",
                    "output": (
                        f"ClinPGx/CPIC guidance entries related to {drug_name} include: {', '.join(genes)}. "
                        "Use the corresponding guideline plus patient-specific genotype or phenotype information "
                        "before making medication changes."
                    ),
                }
            )

        for gene_symbol, rows in grouped_by_gene.items():
            ordered_rows = sorted(rows, key=lambda row: (0 if row.status == "published" else 1, row.drug_name.lower()))
            drugs = [f"{row.drug_name} ({row.status})" for row in ordered_rows[:8]]
            grouped_samples.append(
                {
                    "instruction": f"Which medications have ClinPGx or CPIC guidance related to {gene_symbol}?",
                    "input": "",
                    "output": (
                        f"ClinPGx/CPIC guidance entries related to {gene_symbol} include: {', '.join(drugs)}. "
                        "This signals pharmacogenomic actionability, but the exact recommendation still depends on "
                        "the patient's genotype or phenotype and the full guideline."
                    ),
                }
            )

        return pair_samples + grouped_samples

    def _load_entries(self) -> list[ClinPgxGuidelineEntry]:
        if self._entries is not None:
            return self._entries

        entries: list[ClinPgxGuidelineEntry] = []
        if self.processed_snapshot_path.exists():
            try:
                payload = json.loads(self.processed_snapshot_path.read_text(encoding="utf-8"))
                if isinstance(payload, list):
                    entries = [ClinPgxGuidelineEntry(**row) for row in payload if isinstance(row, dict)]
            except Exception as exc:
                logger.warning("Failed to load ClinPgx snapshot %s: %s", self.processed_snapshot_path, exc)

        if not entries:
            entries.extend(self._parse_tsv(self.published_tsv_path, status="published"))
            entries.extend(self._parse_tsv(self.provisional_tsv_path, status="provisional"))

        deduped: dict[tuple[str, str, str], ClinPgxGuidelineEntry] = {}
        for entry in entries:
            key = (entry.drug_name_normalized, entry.gene_symbol_normalized, entry.status)
            if key not in deduped:
                deduped[key] = entry
        self._entries = sorted(
            deduped.values(),
            key=lambda entry: (entry.drug_name.lower(), entry.gene_symbol.upper(), entry.status),
        )
        return self._entries

    def _parse_tsv(self, path: Path | None, *, status: str) -> list[ClinPgxGuidelineEntry]:
        if not path or not path.exists():
            return []

        entries: list[ClinPgxGuidelineEntry] = []
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            for row in reader:
                drug_name = str(row.get("Drug") or "").strip()
                gene_symbol = str(row.get("Gene") or "").strip().upper()
                if not drug_name or not gene_symbol:
                    continue
                guideline_url = str(row.get("Guideline") or "").strip() or None
                pmids = [
                    pmid.strip()
                    for pmid in str(row.get("CPIC Publications (PMID)") or "").split(",")
                    if pmid.strip()
                ]
                entry = ClinPgxGuidelineEntry(
                    drug_name=drug_name,
                    gene_symbol=gene_symbol,
                    cpic_level=str(row.get("CPIC Level") or "").strip(),
                    clinpgx_level_of_evidence=str(row.get("ClinPGx Level of Evidence") or "").strip(),
                    fda_label_pgx=str(row.get("PGx on FDA Label") or "").strip(),
                    guideline_url=guideline_url,
                    guideline_id=_extract_guideline_id(guideline_url or ""),
                    publication_pmids=pmids,
                    status=status,
                    drug_pharmgkb_id=self._resolve_drug_id(drug_name),
                    gene_pharmgkb_id=self._resolve_gene_id(gene_symbol),
                )
                entries.append(entry)
        return entries

    def _resolve_default_db_path(self) -> Path | None:
        candidates = [
            self.workspace_root / "data" / "processed" / "medbuddy_knowledge.db",
            self.workspace_root / "data" / "processed" / "drugs.db",
            self.backend_root / "data" / "medbuddy_knowledge.db",
            self.backend_root / "data" / "drugs.db",
        ]
        for candidate in candidates:
            if candidate.exists() and candidate.stat().st_size > 0:
                return candidate
        return candidates[0]

    @staticmethod
    def _first_existing_path(candidates: list[str | Path | None]) -> Path | None:
        for candidate in candidates:
            if not candidate:
                continue
            path = Path(candidate)
            if path.exists():
                return path
        return None

    def _is_db_ready(self) -> bool:
        if not self.db_path or not self.db_path.exists() or self.db_path.stat().st_size == 0:
            return False
        try:
            with sqlite3.connect(self.db_path) as conn:
                return conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='drugs'"
                ).fetchone() is not None
        except Exception:
            return False

    def _resolve_drug_id(self, drug_name: str) -> str | None:
        key = _normalize_text(drug_name)
        if key in self._drug_id_cache:
            return self._drug_id_cache[key]

        resolved: str | None = None
        if self._is_db_ready():
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    """
                    SELECT pharmgkb_id
                    FROM drugs
                    WHERE lower(name) = ?
                    LIMIT 1
                    """,
                    (key,),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        """
                        SELECT d.pharmgkb_id
                        FROM drug_names n
                        JOIN drugs d ON d.pharmgkb_id = n.drug_id
                        WHERE lower(n.name) = ?
                        ORDER BY n.name_type ASC
                        LIMIT 1
                        """,
                        (key,),
                    ).fetchone()
                if row:
                    resolved = str(row["pharmgkb_id"] or "").strip() or None

        self._drug_id_cache[key] = resolved
        return resolved

    def _resolve_gene_id(self, gene_symbol: str) -> str | None:
        key = _normalize_symbol(gene_symbol)
        if key in self._gene_id_cache:
            return self._gene_id_cache[key]

        resolved: str | None = None
        if self._is_db_ready():
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    """
                    SELECT pharmgkb_id
                    FROM genes
                    WHERE upper(symbol) = ?
                    LIMIT 1
                    """,
                    (key,),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        """
                        SELECT pharmgkb_id
                        FROM genes
                        WHERE lower(name) = ?
                        LIMIT 1
                        """,
                        (key.lower(),),
                    ).fetchone()
                if row:
                    resolved = str(row["pharmgkb_id"] or "").strip() or None

        self._gene_id_cache[key] = resolved
        return resolved
