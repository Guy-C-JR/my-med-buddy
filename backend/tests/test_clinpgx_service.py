from __future__ import annotations

import asyncio
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.clinpgx_service import ClinPgxService


def test_clinpgx_service_parses_local_tsvs_and_builds_outputs(tmp_path: Path) -> None:
    published_tsv = tmp_path / "cpic-genes-drugs.tsv"
    provisional_tsv = tmp_path / "cpic-provisional-genes-drugs.tsv"
    published_tsv.write_text(
        "\t".join(
            [
                "Drug",
                "Gene",
                "Guideline",
                "CPIC Level",
                "ClinPGx Level of Evidence",
                "PGx on FDA Label",
                "CPIC Publications (PMID)",
            ]
        )
        + "\n"
        + "\t".join(
            [
                "warfarin",
                "CYP2C9",
                "https://www.clinpgx.org/guideline/PA166104949",
                "A",
                "1A",
                "Actionable PGx",
                "21900891,24258010",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    provisional_tsv.write_text(
        "\t".join(
            [
                "Drug",
                "Gene",
                "CPIC Level",
                "ClinPGx Level of Evidence",
                "PGx on FDA Label",
            ]
        )
        + "\n"
        + "\t".join(
            [
                "pitolisant",
                "CYP2D6",
                "A",
                "",
                "Actionable PGx",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    service = ClinPgxService(
        published_tsv_path=published_tsv,
        provisional_tsv_path=provisional_tsv,
        processed_snapshot_path=tmp_path / "clinpgx_guidelines.json",
    )

    search = service.search_local_guidelines(drug_name="warfarin", gene_symbol="CYP2C9")
    assert search["total"] == 1
    assert search["results"][0]["cpic_level"] == "A"
    assert search["results"][0]["guideline_id"] == "PA166104949"

    summary = asyncio.run(
        service.get_guidance_summary(
            drug_name="warfarin",
            gene_symbol="CYP2C9",
            include_provisional=True,
            include_live=False,
        )
    )
    assert summary is not None
    assert summary["has_actionable_guidance"] is True
    assert len(summary["published_matches"]) == 1
    assert summary["live_annotations"]["count"] == 0

    knowledge_rows = service.build_knowledge_pack_records()
    assert any("warfarin" in row["title"].lower() for row in knowledge_rows)

    training_rows = service.build_training_samples()
    assert any("warfarin and CYP2C9" in row["instruction"] for row in training_rows)

    snapshot_path = service.export_snapshot()
    assert snapshot_path.exists()
    assert snapshot_path.read_text(encoding="utf-8")
