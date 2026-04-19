from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.document_parser import MedicationDocumentParser
from services.medication_normalizer import MedicationNormalizationService

FIXTURES = json.loads((Path(__file__).parent / 'fixtures' / 'pharmacy_document_samples.json').read_text())


class FakeKB:
    class _RxNorm:
        enabled = False

        def normalize_ndc(self, ndc: str):
            if ndc != '00071015723':
                return None
            return {
                'rxcui': '617320',
                'name': 'atorvastatin 40 MG Oral Tablet [Lipitor]',
                'generic_name': 'atorvastatin',
                'tty': 'SBD',
                'match_type': 'ndc_exact',
                'search_strategy': 'getNDCStatus',
                'approximate_score': None,
                'matched_ndc': ndc,
            }

    rxnorm = _RxNorm()

    def search_drugs(self, query: str, limit: int = 5):
        mapping = {
            'lisinopril': {'name': 'Lisinopril', 'matched_name': 'Lisinopril', 'match_type': 'canonical', 'pharmgkb_id': 'PA1'},
            'metformin': {'name': 'Metformin', 'matched_name': 'Metformin', 'match_type': 'canonical', 'pharmgkb_id': 'PA2'},
            'atorvastatin': {'name': 'Atorvastatin', 'matched_name': 'Atorvastatin', 'match_type': 'canonical', 'pharmgkb_id': 'PA3'},
            'metoprolol tartrate': {'name': 'Metoprolol Tartrate', 'matched_name': 'Metoprolol Tartrate', 'match_type': 'canonical', 'pharmgkb_id': 'PA4'},
            'amphetamine/dextroamphetamine er': {'name': 'Amphetamine/Dextroamphetamine ER', 'matched_name': 'Amphetamine/Dextroamphetamine ER', 'match_type': 'canonical', 'pharmgkb_id': 'PA5'},
            'amoxicillin': {'name': 'Amoxicillin', 'matched_name': 'Amoxicillin', 'match_type': 'canonical', 'pharmgkb_id': 'PA6'},
            'alprazolam': {'name': 'Alprazolam', 'matched_name': 'Alprazolam', 'match_type': 'canonical', 'pharmgkb_id': 'PA7'},
            'dexamethasone': {'name': 'Dexamethasone', 'matched_name': 'Dexamethasone', 'match_type': 'canonical', 'pharmgkb_id': 'PA8'},
        }
        cleaned = query.strip().lower()
        if cleaned in mapping:
            return {'results': [mapping[cleaned]]}
        return {'results': []}

    def get_drug_info(self, drug_name: str):
        return {
            'generic_name': drug_name,
            'drug_class': 'Test Drug Class',
        }


parser = MedicationDocumentParser(
    knowledge_base_service=FakeKB(),  # type: ignore[arg-type]
    normalizer=MedicationNormalizationService(FakeKB()),  # type: ignore[arg-type]
)


def _pages(text: str):
    return [{'page_index': 0, 'ocr_text': text}]


def test_standard_outpatient_document_extracts_patient_specific_medication() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['standard_outpatient']['text']))

    assert bundle.document['document_type'] == 'prescription_printout'
    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['drug_name_normalized'] == 'Lisinopril'
    assert candidate['strength_value'] == '10'
    assert candidate['strength_unit'] == 'mg'
    assert candidate['frequency'] == 'daily'
    assert candidate['route_of_administration'] == 'PO'
    assert candidate['quantity'] == '30'
    assert candidate['refill_count'] == '2'
    assert candidate['rx_number'] == 'RX-123456'
    assert candidate['prescriber_name'] == 'Dr. Smith'
    assert candidate['patient_name'] == 'John Doe'
    assert candidate['normalization_source'] == 'kb_sqlite'
    assert candidate['normalization_hook'] == 'equivalent_drug_index'


def test_multi_med_summary_extracts_multiple_medications() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['multi_med_summary']['text']))

    names = {candidate['drug_name_normalized'] for candidate in bundle.candidates}
    assert 'Metformin' in names
    assert 'Atorvastatin' in names
    assert len(bundle.candidates) >= 2


def test_sig_normalization_handles_shorthand() -> None:
    normalizer = MedicationNormalizationService(FakeKB())  # type: ignore[arg-type]
    parsed = normalizer.parse_sig('1 tab PO BID')

    assert parsed.dose_amount == '1'
    assert parsed.dose_unit == 'tablet'
    assert parsed.route == 'PO'
    assert parsed.frequency == 'twice_daily'


def test_ambiguous_medication_guide_stays_conservative() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['ambiguous_dose']['text']))

    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['strength_value'] is None
    assert any('Frequency could not be normalized' in warning or 'Dose amount could not be confidently parsed' in warning for warning in candidate['extraction_warnings'])
    assert candidate['scan_confidence'] < 0.8


def test_ndc_can_rescue_name_when_ocr_name_is_poor() -> None:
    text = """
    RX: unreadable
    NDC: 00071-0157-23
    SIG: Take 1 tablet by mouth daily
    QTY: 30
    REFILLS: 2
    """

    bundle = parser.parse_document(pages=_pages(text))

    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['ndc'] == '00071-0157-23'
    assert candidate['drug_name_normalized'] == 'atorvastatin'
    assert candidate['generic_name'] == 'atorvastatin'
    assert candidate['normalization_hook'] == 'rxnorm_ndc_status'
    assert candidate['provenance']['matched_ndc'] == '00071015723'


def test_real_world_meijer_style_printout_extracts_medication_conservatively() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['meijer_stimulant_printout']['text']))

    assert bundle.document['document_type'] == 'prescription_printout'
    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['drug_name_normalized'] == 'Amphetamine/Dextroamphetamine ER'
    assert candidate['strength_value'] == '30'
    assert candidate['strength_unit'] == 'mg'
    assert candidate['dosage_form'] == 'capsule'
    assert candidate['route_of_administration'] == 'PO'
    assert candidate['frequency'] == 'every_morning'
    assert candidate['quantity'] == '30'
    assert candidate['patient_name'] == 'Doe, Jamie'
    assert candidate['pharmacy_name'] == 'Meijer'
    assert candidate['indication'] is None
    assert candidate['medication_class'] == 'stimulant'
    assert candidate['scan_confidence'] >= 0.9
    assert bundle.extraction_warnings == []


def test_standard_bottle_label_extracts_sig_dates_and_refills() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['standard_bottle_label']['text']))

    assert bundle.document['document_type'] == 'prescription_printout'
    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['drug_name_normalized'] == 'Amoxicillin'
    assert candidate['strength_value'] == '500'
    assert candidate['strength_unit'] == 'mg'
    assert candidate['dosage_form'] == 'capsule'
    assert candidate['dose_amount'] == '1'
    assert candidate['dose_unit'] == 'capsule'
    assert candidate['route_of_administration'] == 'PO'
    assert candidate['frequency'] == 'three_times_daily'
    assert candidate['quantity'] == '30'
    assert candidate['refill_count'] == '0'
    assert candidate['fill_date'] == '06/23/09'
    assert candidate['expiration_date'] == '06/23/12'
    assert candidate['patient_name'] == 'JANE SMITH'
    assert candidate['prescriber_name'] == 'DR. C JONES'
    assert candidate['pharmacy_name'] == 'Local Pharmacy'
    assert candidate['pharmacy_phone'] == '(800) 555-5555'


def test_local_pharmacy_label_extracts_rx_number_and_no_refills() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['local_pharmacy_bottle_label']['text']))

    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['drug_name_normalized'] == 'Alprazolam'
    assert candidate['strength_value'] == '0.5'
    assert candidate['strength_unit'] == 'mg'
    assert candidate['dosage_form'] == 'tablet'
    assert candidate['dose_amount'] == '1'
    assert candidate['dose_unit'] == 'tablet'
    assert candidate['route_of_administration'] == 'PO'
    assert candidate['quantity'] == '90'
    assert candidate['refill_count'] == '0'
    assert candidate['rx_number'] == '0439567-64430'
    assert candidate['fill_date'] == '12/09/23'
    assert candidate['expiration_date'] == '12/09/24'


def test_embedded_warning_label_surfaces_food_instruction() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['embedded_warning_label']['text']))

    assert bundle.candidates
    candidate = bundle.candidates[0]
    assert candidate['drug_name_normalized'] == 'Dexamethasone'
    assert candidate['food_instructions'] == 'Take with food.'
    assert any('with food' in warning.lower() for warning in candidate['warnings_cautions'])
    assert candidate['rx_number'] == '9121241'
    assert candidate['refill_count'] == '2'


def test_novelty_graduation_label_is_rejected() -> None:
    bundle = parser.parse_document(pages=_pages(FIXTURES['novelty_graduation_label']['text']))

    assert bundle.document['document_type'] == 'non_clinical_novelty_label'
    assert bundle.candidates == []
    assert bundle.suggested_prompts == []
    assert any('novelty or non-clinical label' in warning.lower() for warning in bundle.extraction_warnings)
