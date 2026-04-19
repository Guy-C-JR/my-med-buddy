from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.external_drug_sources import PubChemSource


@pytest.mark.parametrize('query', ['aspirin', '2244'])
def test_pubchem_source_normalizes_compound_payload(monkeypatch, query: str) -> None:
    monkeypatch.setenv('PUBCHEM_API_ENABLED', 'true')
    source = PubChemSource()

    async def fake_get_json(url: str):
        if url.endswith('/compound/name/aspirin/cids/JSON'):
            return {'IdentifierList': {'CID': [2244]}}
        if '/property/' in url:
            return {
                'PropertyTable': {
                    'Properties': [
                        {
                            'CID': 2244,
                            'Title': 'aspirin',
                            'IUPACName': '2-acetyloxybenzoic acid',
                            'MolecularFormula': 'C9H8O4',
                            'MolecularWeight': 180.16,
                            'CanonicalSMILES': 'CC(=O)OC1=CC=CC=C1C(=O)O',
                            'IsomericSMILES': 'CC(=O)OC1=CC=CC=C1C(=O)O',
                            'InChI': 'InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)9(11)12/h2-5H,1H3,(H,11,12)',
                            'InChIKey': 'BSYNRYMUTXBXSQ-UHFFFAOYSA-N',
                            'XLogP': 1.2,
                            'TPSA': 63.6,
                            'HBondDonorCount': 1,
                            'HBondAcceptorCount': 4,
                            'RotatableBondCount': 3,
                        }
                    ]
                }
            }
        if url.endswith('/compound/cid/2244/synonyms/JSON'):
            return {'InformationList': {'Information': [{'CID': 2244, 'Synonym': ['Aspirin', 'Acetylsalicylic acid', 'Aspirin']} ]}}
        raise AssertionError(f'Unexpected URL: {url}')

    monkeypatch.setattr(source, '_get_json', fake_get_json)

    result = asyncio.run(source.get_compound(query))
    assert result is not None
    assert result['cid'] == 2244
    assert result['title'] == 'aspirin'
    assert result['molecular_formula'] == 'C9H8O4'
    assert result['molecular_weight'] == 180.16
    assert result['synonyms'][:2] == ['Aspirin', 'Acetylsalicylic acid']
    assert result['pubchem_url'].endswith('/2244')


def test_pubchem_source_search_returns_multiple_rows(monkeypatch) -> None:
    monkeypatch.setenv('PUBCHEM_API_ENABLED', 'true')
    source = PubChemSource()

    async def fake_get_json(url: str):
        if url.endswith('/compound/name/warfarin/cids/JSON'):
            return {'IdentifierList': {'CID': [54678486, 66907]}}
        if '/property/' in url:
            return {
                'PropertyTable': {
                    'Properties': [
                        {'CID': 54678486, 'Title': 'warfarin', 'MolecularFormula': 'C19H16O4', 'MolecularWeight': 308.33},
                        {'CID': 66907, 'Title': 'warfarin sodium', 'MolecularFormula': 'C19H15NaO4', 'MolecularWeight': 330.31},
                    ]
                }
            }
        raise AssertionError(f'Unexpected URL: {url}')

    monkeypatch.setattr(source, '_get_json', fake_get_json)

    result = asyncio.run(source.search_compounds('warfarin', limit=2))
    assert len(result) == 2
    assert result[0]['cid'] == 54678486
    assert result[1]['cid'] == 66907
