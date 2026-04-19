#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
WORKSPACE_ROOT = ROOT.parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.external_drug_sources import PubChemSource


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')


def combine_jsonl(paths: list[Path], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open('w', encoding='utf-8') as out_handle:
        wrote_any = False
        for path in paths:
            if not path.exists():
                continue
            for line in path.read_text(encoding='utf-8').splitlines():
                payload = line.strip()
                if not payload:
                    continue
                out_handle.write(payload + '\n')
                wrote_any = True
        if not wrote_any:
            out_handle.write('')


def load_queries_from_db(db_path: Path) -> list[str]:
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute('SELECT name FROM drugs WHERE name IS NOT NULL AND trim(name) <> "" ORDER BY name ASC').fetchall()
    return [str(row[0]).strip() for row in rows if str(row[0]).strip()]


def load_queries_from_manifest(path: Path) -> list[str]:
    if not path.exists():
        return []

    suffix = path.suffix.lower()
    queries: list[str] = []
    if suffix == '.jsonl':
        with path.open('r', encoding='utf-8') as handle:
            for line in handle:
                payload = line.strip()
                if not payload:
                    continue
                obj = json.loads(payload)
                query = str(obj.get('query') or obj.get('name') or obj.get('compound') or '').strip()
                if query:
                    queries.append(query)
        return queries

    if suffix in {'.txt', '.list'}:
        return [line.strip() for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]

    if suffix in {'.tsv', '.csv'}:
        delimiter = '\t' if suffix == '.tsv' else ','
        with path.open('r', encoding='utf-8') as handle:
            header = handle.readline().rstrip('\n').split(delimiter)
            lowered = [column.strip().lower() for column in header]
            query_idx = next((idx for idx, column in enumerate(lowered) if column in {'query', 'name', 'compound'}), 0)
            for line in handle:
                parts = line.rstrip('\n').split(delimiter)
                if query_idx < len(parts):
                    query = parts[query_idx].strip()
                    if query:
                        queries.append(query)
        return queries

    raise ValueError(f'Unsupported manifest format: {path}')


def normalize_query(value: str) -> str:
    return ' '.join(str(value or '').strip().split())


def dedupe_queries(queries: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for query in queries:
        cleaned = normalize_query(query)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(cleaned)
    return deduped


def build_knowledge_pack_records(snapshot: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for entry in snapshot:
        title = str(entry.get('title') or '').strip()
        cid = entry.get('cid')
        formula = str(entry.get('molecular_formula') or '').strip()
        molecular_weight = entry.get('molecular_weight')
        iupac_name = str(entry.get('iupac_name') or '').strip()
        canonical_smiles = str(entry.get('canonical_smiles') or '').strip()
        synonyms = [str(value).strip() for value in entry.get('synonyms', []) if str(value).strip()]
        parts = [f'PubChem compound record for {title} (CID {cid}).']
        if formula:
            parts.append(f'Molecular formula: {formula}.')
        if molecular_weight is not None:
            parts.append(f'Molecular weight: {molecular_weight}.')
        if iupac_name:
            parts.append(f'IUPAC name: {iupac_name}.')
        if canonical_smiles:
            parts.append(f'Canonical SMILES: {canonical_smiles}.')
        if synonyms:
            parts.append(f'Synonyms: {", ".join(synonyms[:8])}.')
        parts.append('Use this for compound identity and chemistry context; combine with clinical evidence before making medication decisions.')
        rows.append(
            {
                'source_id': f"pubchem/compound/{cid}",
                'title': f"{title} (CID {cid})",
                'text': ' '.join(parts),
                'tags': [
                    title.lower(),
                    f'cid:{cid}',
                    'pubchem',
                    'chemistry',
                ] + [syn.lower() for syn in synonyms[:4]],
            }
        )
    return rows


def build_training_samples(snapshot: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for entry in snapshot:
        title = str(entry.get('title') or '').strip()
        cid = entry.get('cid')
        formula = str(entry.get('molecular_formula') or '').strip() or 'not listed'
        molecular_weight = entry.get('molecular_weight')
        weight_text = str(molecular_weight) if molecular_weight is not None else 'not listed'
        iupac_name = str(entry.get('iupac_name') or '').strip() or 'not listed'
        canonical_smiles = str(entry.get('canonical_smiles') or '').strip() or 'not listed'
        synonyms = [str(value).strip() for value in entry.get('synonyms', []) if str(value).strip()]
        synonym_text = ', '.join(synonyms[:5]) if synonyms else 'not listed'

        profile_output = (
            f'{title} is a PubChem compound with CID {cid}. '
            f'Molecular formula: {formula}. Molecular weight: {weight_text}. '
            f'IUPAC name: {iupac_name}. Canonical SMILES: {canonical_smiles}. '
            f'Common synonyms: {synonym_text}. '
            'This is compound identity and chemistry reference data, not individualized prescribing guidance.'
        )
        rows.append(
            {
                'instruction': f'What is the PubChem compound profile for {title}?',
                'input': '',
                'output': profile_output,
            }
        )
        rows.append(
            {
                'instruction': f'What chemistry identifiers are listed in PubChem for {title}?',
                'input': '',
                'output': (
                    f'PubChem lists {title} as CID {cid}. IUPAC name: {iupac_name}. '
                    f'Canonical SMILES: {canonical_smiles}. Common synonyms: {synonym_text}. '
                    'Use this as chemistry reference data and pair it with clinical evidence for medication safety questions.'
                ),
            }
        )
        rows.append(
            {
                'instruction': f'What does PubChem CID {cid} refer to?',
                'input': '',
                'output': profile_output,
            }
        )
    return rows


async def fetch_snapshot(queries: list[str], concurrency: int, log_every: int = 100) -> list[dict[str, Any]]:
    source = PubChemSource()
    if not source.enabled:
        raise RuntimeError('PubChem source is disabled. Set PUBCHEM_API_ENABLED=true to build the snapshot.')

    results: list[dict[str, Any]] = []
    seen_cids: set[int] = set()

    async def fetch_one(query: str) -> dict[str, Any] | None:
        try:
            return await source.get_compound(query)
        except Exception:
            return None

    chunk_size = max(1, concurrency)
    for start in range(0, len(queries), chunk_size):
        chunk = queries[start : start + chunk_size]
        compounds = await asyncio.gather(*(fetch_one(query) for query in chunk))
        for query, compound in zip(chunk, compounds):
            if not compound:
                continue
            cid = int(compound.get('cid') or 0)
            if not cid or cid in seen_cids:
                continue
            seen_cids.add(cid)
            compound['seed_query'] = query
            results.append(compound)
        processed = min(start + len(chunk), len(queries))
        if processed == len(queries) or processed % max(1, log_every) == 0:
            print(
                f'[PubChem] processed {processed}/{len(queries)} seed queries; '
                f'resolved {len(results)} unique compounds so far',
                flush=True,
            )
    return results


def export_seed_manifest(path: Path, queries: list[str]) -> None:
    rows = [{'query': query, 'source': 'medbuddy_kb'} for query in queries]
    write_jsonl(path, rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Build PubChem knowledge, snapshots, and training data for MedBuddy.')
    parser.add_argument(
        '--db-path',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'medbuddy_knowledge.db'),
        help='SQLite KB path used for default compound seed extraction.',
    )
    parser.add_argument(
        '--seed-manifest',
        default='',
        help='Optional JSONL/TXT/TSV/CSV manifest of compound queries. Defaults to KB drug names.',
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=0,
        help='Optional cap on the number of seed compounds to resolve.',
    )
    parser.add_argument('--concurrency', type=int, default=4, help='Concurrent PubChem requests.')
    parser.add_argument('--log-every', type=int, default=100, help='Progress log cadence in processed seed queries.')
    parser.add_argument(
        '--seed-output',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'pubchem_seed_manifest.jsonl'),
        help='Where to write the deduped seed manifest.',
    )
    parser.add_argument(
        '--snapshot-output',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'pubchem_compounds_snapshot.json'),
        help='Where to write the PubChem snapshot JSON.',
    )
    parser.add_argument(
        '--knowledge-pack-output',
        default=str(ROOT / 'data' / 'knowledge_packs' / 'pubchem_compounds_pack_v1.jsonl'),
        help='Where to write the PubChem knowledge pack JSONL.',
    )
    parser.add_argument(
        '--training-output',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'training_data_pubchem_compounds.jsonl'),
        help='Where to write PubChem training JSONL.',
    )
    parser.add_argument(
        '--combined-output',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'training_data_comprehensive_plus_clinpgx_plus_pubchem.jsonl'),
        help='Where to write the combined supervised dataset.',
    )
    parser.add_argument(
        '--base-training-path',
        default=str(WORKSPACE_ROOT / 'data' / 'processed' / 'training_data_comprehensive_plus_clinpgx.jsonl'),
        help='Base training JSONL to append PubChem samples to.',
    )
    parser.add_argument('--extra-query', action='append', default=[], help='Additional compound query to include.')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    db_path = Path(args.db_path)
    seed_manifest = Path(args.seed_manifest) if args.seed_manifest else None
    seed_output = Path(args.seed_output)
    snapshot_output = Path(args.snapshot_output)
    knowledge_pack_output = Path(args.knowledge_pack_output)
    training_output = Path(args.training_output)
    combined_output = Path(args.combined_output)
    base_training_path = Path(args.base_training_path)

    queries: list[str] = []
    if seed_manifest:
        queries.extend(load_queries_from_manifest(seed_manifest))
    else:
        queries.extend(load_queries_from_db(db_path))
    queries.extend(args.extra_query)
    queries = dedupe_queries(queries)
    all_queries = list(queries)

    if args.limit and args.limit > 0:
        queries = queries[: args.limit]

    if not queries:
        raise RuntimeError('No PubChem seed queries were found.')

    export_seed_manifest(seed_output, all_queries)
    snapshot = asyncio.run(
        fetch_snapshot(
            queries,
            concurrency=max(1, args.concurrency),
            log_every=max(1, args.log_every),
        )
    )

    snapshot_output.parent.mkdir(parents=True, exist_ok=True)
    snapshot_output.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding='utf-8')

    knowledge_rows = build_knowledge_pack_records(snapshot)
    training_rows = build_training_samples(snapshot)
    write_jsonl(knowledge_pack_output, knowledge_rows)
    write_jsonl(training_output, training_rows)
    combine_jsonl([base_training_path, training_output], combined_output)

    print('PubChem build complete')
    print(f'Seed manifest: {seed_output}')
    print(f'Snapshot: {snapshot_output}')
    print(f'Knowledge pack: {knowledge_pack_output}')
    print(f'Training JSONL: {training_output}')
    print(f'Combined training JSONL: {combined_output}')
    print(
        json.dumps(
            {
                'seed_queries_total': len(all_queries),
                'seed_queries_built': len(queries),
                'resolved_compounds': len(snapshot),
                'knowledge_rows': len(knowledge_rows),
                'training_rows': len(training_rows),
            },
            indent=2,
        )
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
