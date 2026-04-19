from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.medication_importer import MedicationImportService


def test_duplicate_detection_flags_matching_medication(tmp_path: Path) -> None:
    service = MedicationImportService(data_root=str(tmp_path))
    candidate = {
        'drug_name_normalized': 'Lisinopril',
        'generic_name': 'Lisinopril',
        'strength_value': '10',
        'route_of_administration': 'PO',
    }
    current = [
        {'name': 'Lisinopril', 'generic_name': 'Lisinopril', 'dosage': '10', 'route': 'PO', 'is_active': True}
    ]

    duplicate = service.detect_duplicate(candidate, current)

    assert duplicate is not None
    assert 'already be in your chart' in duplicate['summary']


def test_import_confirmation_builds_scanned_document_payload(tmp_path: Path) -> None:
    service = MedicationImportService(data_root=str(tmp_path))
    candidate = {
        'source_document_id': 'scan_123',
        'drug_name_normalized': 'Metformin',
        'drug_name_raw': 'METFORMIN',
        'generic_name': 'Metformin',
        'ndc': '00071015723',
        'matched_ndc': '00071015723',
        'normalization_source': 'kb_sqlite',
        'normalization_identifier': 'PA123',
        'normalization_match_type': 'generic',
        'normalization_hook': 'equivalent_drug_index',
        'strength_value': '500',
        'strength_unit': 'mg',
        'frequency': 'twice_daily',
        'route_of_administration': 'PO',
        'scan_confidence': 0.91,
        'extraction_warnings': ['Review refill count manually.'],
        'source_text_raw': 'METFORMIN 500 mg tablet',
        'source_qr_urls': ['https://www.fda.gov/example'],
    }

    payload = service.build_import_payload(candidate)

    assert payload['source'] == 'scanned_document'
    assert payload['source_document_id'] == 'scan_123'
    assert payload['scan_confidence'] == 0.91
    assert payload['import_status'] == 'imported_from_scan'
    assert payload['normalization_source'] == 'kb_sqlite'
    assert payload['provenance']['source_document_id'] == 'scan_123'
    assert payload['provenance']['matched_ndc'] == '00071015723'


def test_import_payload_requires_provenance_and_normalization(tmp_path: Path) -> None:
    service = MedicationImportService(data_root=str(tmp_path))
    candidate = {
        'drug_name_normalized': 'Metformin',
        'source_document_id': '',
        'source_text_raw': 'METFORMIN 500 mg tablet',
        'normalization_source': '',
        'normalization_hook': '',
    }

    try:
        service.build_import_payload(candidate)
    except ValueError as exc:
        assert 'source_document_id' in str(exc) or 'normalization provenance' in str(exc)
    else:
        raise AssertionError('Expected provenance validation failure')


def test_import_audit_is_written(tmp_path: Path) -> None:
    service = MedicationImportService(data_root=str(tmp_path))
    candidate = {'drug_name_normalized': 'Atorvastatin', 'candidate_id': 'cand_1'}

    audit_id = service.write_import_audit(user_id='user-1', candidate=candidate, imported=True)

    lines = (tmp_path / 'medication_import_audit.jsonl').read_text(encoding='utf-8').splitlines()
    assert lines
    parsed = json.loads(lines[0])
    assert parsed['audit_id'] == audit_id
    assert parsed['imported'] is True
    assert parsed['candidate']['candidate_id'] == 'cand_1'
