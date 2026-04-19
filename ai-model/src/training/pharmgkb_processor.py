"""
PharmGKB Data Processor
Processes PharmGKB data files into a unified drug database for My Med Buddy.
"""

import os
import csv
import json
import sqlite3
import logging
import sys
from pathlib import Path

# Increase CSV field size limit for large PharmGKB fields
csv.field_size_limit(sys.maxsize)
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


@dataclass
class Drug:
    """Drug data structure."""
    pharmgkb_id: str
    name: str
    generic_names: List[str]
    trade_names: List[str]
    drug_type: str
    rxnorm_ids: List[str]
    ndc_codes: List[str]
    atc_codes: List[str]
    pubchem_ids: List[str]
    drugbank_id: Optional[str]
    smiles: Optional[str]
    inchi: Optional[str]
    clinical_annotation_count: int
    has_dosing_guideline: bool
    fda_label_testing_level: Optional[str]


@dataclass
class DrugGeneRelationship:
    """Drug-gene relationship for pharmacogenomics."""
    drug_id: str
    drug_name: str
    gene_id: str
    gene_symbol: str
    relationship_type: str
    evidence_level: str
    pmid_references: List[str]


@dataclass
class DrugInteraction:
    """Drug-drug interaction."""
    drug_a_id: str
    drug_a_name: str
    drug_b_id: str
    drug_b_name: str
    severity: str  # major, moderate, minor
    description: str
    mechanism: Optional[str]
    clinical_effects: Optional[str]
    management: Optional[str]
    source: str


class PharmGKBProcessor:
    """Process PharmGKB data files."""

    def __init__(self, data_dir: str):
        self.data_dir = Path(data_dir)
        self.drugs: Dict[str, Drug] = {}
        self.drug_gene_relationships: List[DrugGeneRelationship] = []
        self.drug_labels: Dict[str, dict] = {}
        self.genes: Dict[str, dict] = {}
        self.chemicals: Dict[str, dict] = {}

    def process_drugs_file(self, filepath: str = None) -> int:
        """Process drugs.tsv file."""
        if filepath is None:
            filepath = self.data_dir / "drugs.tsv"

        logger.info(f"Processing drugs file: {filepath}")
        count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')

            for row in reader:
                drug = self._parse_drug_row(row)
                if drug:
                    self.drugs[drug.pharmgkb_id] = drug
                    count += 1

        logger.info(f"Processed {count} drugs")
        return count

    def _parse_drug_row(self, row: dict) -> Optional[Drug]:
        """Parse a single drug row."""
        try:
            # Extract cross-references
            cross_refs = row.get('Cross-references', '')
            rxnorm_ids = self._extract_ids(cross_refs, 'RxNorm:')
            ndc_codes = self._extract_ids(cross_refs, 'NDC:')
            atc_codes = self._extract_ids(cross_refs, 'ATC:')
            pubchem_ids = self._extract_ids(cross_refs, 'PubChem Compound:')
            drugbank_id = self._extract_ids(cross_refs, 'DrugBank:')

            # Parse names
            generic_names = self._split_names(row.get('Generic Names', ''))
            trade_names = self._split_names(row.get('Trade Names', ''))

            return Drug(
                pharmgkb_id=row.get('PharmGKB Accession Id', ''),
                name=row.get('Name', ''),
                generic_names=generic_names,
                trade_names=trade_names,
                drug_type=row.get('Type', 'Drug'),
                rxnorm_ids=rxnorm_ids,
                ndc_codes=ndc_codes,
                atc_codes=atc_codes,
                pubchem_ids=pubchem_ids,
                drugbank_id=drugbank_id[0] if drugbank_id else None,
                smiles=row.get('SMILES') or None,
                inchi=row.get('InChI') or None,
                clinical_annotation_count=int(row.get('Clinical Annotation Count', 0) or 0),
                has_dosing_guideline=row.get('Dosing Guideline', '').lower() == 'yes',
                fda_label_testing_level=row.get('Top FDA Label Testing Level') or None
            )
        except Exception as e:
            logger.warning(f"Error parsing drug row: {e}")
            return None

    def _extract_ids(self, text: str, prefix: str) -> List[str]:
        """Extract IDs with a given prefix from cross-references."""
        ids = []
        for part in text.split(', '):
            if part.startswith(prefix):
                ids.append(part[len(prefix):])
        return ids

    def _split_names(self, text: str) -> List[str]:
        """Split comma-separated names."""
        if not text:
            return []
        return [n.strip() for n in text.split(', ') if n.strip()]

    def process_drug_labels(self, filepath: str = None) -> int:
        """Process drugLabels.tsv file."""
        if filepath is None:
            filepath = self.data_dir / "drugLabels.tsv"

        if not os.path.exists(filepath):
            logger.warning(f"Drug labels file not found: {filepath}")
            return 0

        logger.info(f"Processing drug labels: {filepath}")
        count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')

            for row in reader:
                label_id = row.get('PharmGKB ID', '')
                self.drug_labels[label_id] = {
                    'id': label_id,
                    'name': row.get('Name', ''),
                    'source': row.get('Source', ''),
                    'testing_level': row.get('Testing Level', ''),
                    'has_prescribing_info': bool(row.get('Has Prescribing Info', '')),
                    'has_dosing_info': bool(row.get('Has Dosing Info', '')),
                    'chemicals': row.get('Chemicals', '').split('; ') if row.get('Chemicals') else [],
                    'genes': row.get('Genes', '').split('; ') if row.get('Genes') else []
                }
                count += 1

        logger.info(f"Processed {count} drug labels")
        return count

    def process_relationships(self, filepath: str = None) -> int:
        """Process relationships.tsv file for drug-gene interactions."""
        if filepath is None:
            filepath = self.data_dir / "relationships.tsv"

        if not os.path.exists(filepath):
            logger.warning(f"Relationships file not found: {filepath}")
            return 0

        logger.info(f"Processing relationships: {filepath}")
        count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')

            for row in reader:
                # Only process drug-gene relationships
                entity1_type = row.get('Entity1_type', '')
                entity2_type = row.get('Entity2_type', '')

                if 'Chemical' in entity1_type and 'Gene' in entity2_type:
                    relationship = DrugGeneRelationship(
                        drug_id=row.get('Entity1_id', ''),
                        drug_name=row.get('Entity1_name', ''),
                        gene_id=row.get('Entity2_id', ''),
                        gene_symbol=row.get('Entity2_name', ''),
                        relationship_type=row.get('Association', ''),
                        evidence_level=row.get('Evidence', ''),
                        pmid_references=row.get('PMIDs', '').split(';') if row.get('PMIDs') else []
                    )
                    self.drug_gene_relationships.append(relationship)
                    count += 1

                elif 'Gene' in entity1_type and 'Chemical' in entity2_type:
                    relationship = DrugGeneRelationship(
                        drug_id=row.get('Entity2_id', ''),
                        drug_name=row.get('Entity2_name', ''),
                        gene_id=row.get('Entity1_id', ''),
                        gene_symbol=row.get('Entity1_name', ''),
                        relationship_type=row.get('Association', ''),
                        evidence_level=row.get('Evidence', ''),
                        pmid_references=row.get('PMIDs', '').split(';') if row.get('PMIDs') else []
                    )
                    self.drug_gene_relationships.append(relationship)
                    count += 1

        logger.info(f"Processed {count} drug-gene relationships")
        return count

    def process_clinical_variants(self, filepath: str = None) -> int:
        """Process clinicalVariants.tsv for clinical annotations."""
        if filepath is None:
            filepath = self.data_dir / "clinicalVariants.tsv"

        if not os.path.exists(filepath):
            logger.warning(f"Clinical variants file not found: {filepath}")
            return 0

        logger.info(f"Processing clinical variants: {filepath}")
        # Implementation for clinical variants
        return 0

    def export_to_sqlite(self, db_path: str = None) -> str:
        """Export processed data to SQLite database."""
        if db_path is None:
            db_path = self.data_dir.parent / "processed" / "drugs.db"

        os.makedirs(os.path.dirname(db_path), exist_ok=True)

        logger.info(f"Exporting to SQLite: {db_path}")

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Create tables
        cursor.executescript('''
            DROP TABLE IF EXISTS drugs;
            DROP TABLE IF EXISTS drug_names;
            DROP TABLE IF EXISTS drug_codes;
            DROP TABLE IF EXISTS drug_gene_relationships;
            DROP TABLE IF EXISTS drug_labels;

            CREATE TABLE drugs (
                pharmgkb_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                drug_type TEXT,
                drugbank_id TEXT,
                smiles TEXT,
                inchi TEXT,
                clinical_annotation_count INTEGER DEFAULT 0,
                has_dosing_guideline INTEGER DEFAULT 0,
                fda_label_testing_level TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE drug_names (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_id TEXT NOT NULL,
                name TEXT NOT NULL,
                name_type TEXT NOT NULL,
                FOREIGN KEY (drug_id) REFERENCES drugs(pharmgkb_id)
            );

            CREATE TABLE drug_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_id TEXT NOT NULL,
                code TEXT NOT NULL,
                code_type TEXT NOT NULL,
                FOREIGN KEY (drug_id) REFERENCES drugs(pharmgkb_id)
            );

            CREATE TABLE drug_gene_relationships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_id TEXT NOT NULL,
                drug_name TEXT,
                gene_id TEXT NOT NULL,
                gene_symbol TEXT,
                relationship_type TEXT,
                evidence_level TEXT
            );

            CREATE TABLE drug_labels (
                id TEXT PRIMARY KEY,
                name TEXT,
                source TEXT,
                testing_level TEXT,
                has_prescribing_info INTEGER DEFAULT 0,
                has_dosing_info INTEGER DEFAULT 0,
                chemicals TEXT,
                genes TEXT
            );

            CREATE INDEX idx_drug_names_name ON drug_names(name);
            CREATE INDEX idx_drug_codes_code ON drug_codes(code);
            CREATE INDEX idx_drug_gene_drug ON drug_gene_relationships(drug_id);
            CREATE INDEX idx_drug_gene_gene ON drug_gene_relationships(gene_symbol);
        ''')

        # Insert drugs
        for drug in self.drugs.values():
            cursor.execute('''
                INSERT INTO drugs (pharmgkb_id, name, drug_type, drugbank_id, smiles, inchi,
                                  clinical_annotation_count, has_dosing_guideline, fda_label_testing_level)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                drug.pharmgkb_id, drug.name, drug.drug_type, drug.drugbank_id,
                drug.smiles, drug.inchi, drug.clinical_annotation_count,
                1 if drug.has_dosing_guideline else 0, drug.fda_label_testing_level
            ))

            # Insert generic names
            for name in drug.generic_names:
                cursor.execute('''
                    INSERT INTO drug_names (drug_id, name, name_type) VALUES (?, ?, ?)
                ''', (drug.pharmgkb_id, name, 'generic'))

            # Insert trade names
            for name in drug.trade_names:
                cursor.execute('''
                    INSERT INTO drug_names (drug_id, name, name_type) VALUES (?, ?, ?)
                ''', (drug.pharmgkb_id, name, 'trade'))

            # Insert codes
            for code in drug.rxnorm_ids:
                cursor.execute('''
                    INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)
                ''', (drug.pharmgkb_id, code, 'rxnorm'))

            for code in drug.ndc_codes:
                cursor.execute('''
                    INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)
                ''', (drug.pharmgkb_id, code, 'ndc'))

            for code in drug.atc_codes:
                cursor.execute('''
                    INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)
                ''', (drug.pharmgkb_id, code, 'atc'))

        # Insert drug-gene relationships
        for rel in self.drug_gene_relationships:
            cursor.execute('''
                INSERT INTO drug_gene_relationships
                (drug_id, drug_name, gene_id, gene_symbol, relationship_type, evidence_level)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (rel.drug_id, rel.drug_name, rel.gene_id, rel.gene_symbol,
                  rel.relationship_type, rel.evidence_level))

        # Insert drug labels
        for label in self.drug_labels.values():
            cursor.execute('''
                INSERT INTO drug_labels (id, name, source, testing_level,
                                        has_prescribing_info, has_dosing_info, chemicals, genes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                label['id'], label['name'], label['source'], label['testing_level'],
                1 if label['has_prescribing_info'] else 0,
                1 if label['has_dosing_info'] else 0,
                '; '.join(label['chemicals']),
                '; '.join(label['genes'])
            ))

        conn.commit()
        conn.close()

        logger.info(f"Exported {len(self.drugs)} drugs, {len(self.drug_gene_relationships)} relationships, {len(self.drug_labels)} labels")
        return str(db_path)

    def export_to_json(self, output_dir: str = None) -> Dict[str, str]:
        """Export processed data to JSON files for RAG indexing."""
        if output_dir is None:
            output_dir = self.data_dir.parent / "processed"

        os.makedirs(output_dir, exist_ok=True)
        output_files = {}

        # Export drugs
        drugs_file = os.path.join(output_dir, "drugs.json")
        drugs_data = [asdict(drug) for drug in self.drugs.values()]
        with open(drugs_file, 'w') as f:
            json.dump(drugs_data, f, indent=2)
        output_files['drugs'] = drugs_file
        logger.info(f"Exported drugs to {drugs_file}")

        # Export drug-gene relationships
        relationships_file = os.path.join(output_dir, "drug_gene_relationships.json")
        relationships_data = [asdict(rel) for rel in self.drug_gene_relationships]
        with open(relationships_file, 'w') as f:
            json.dump(relationships_data, f, indent=2)
        output_files['relationships'] = relationships_file

        # Export drug labels
        labels_file = os.path.join(output_dir, "drug_labels.json")
        with open(labels_file, 'w') as f:
            json.dump(list(self.drug_labels.values()), f, indent=2)
        output_files['labels'] = labels_file

        return output_files

    def generate_training_data(self, output_file: str = None) -> int:
        """Generate training data for the LLM in instruction-following format."""
        if output_file is None:
            output_file = self.data_dir.parent / "processed" / "training_data.jsonl"

        os.makedirs(os.path.dirname(output_file), exist_ok=True)

        count = 0
        with open(output_file, 'w') as f:
            # Generate Q&A pairs for each drug
            for drug in self.drugs.values():
                # Basic drug info
                if drug.name:
                    qa = {
                        "instruction": f"What is {drug.name}?",
                        "input": "",
                        "output": self._generate_drug_description(drug)
                    }
                    f.write(json.dumps(qa) + '\n')
                    count += 1

                # Trade names
                if drug.trade_names:
                    qa = {
                        "instruction": f"What are the brand names for {drug.name}?",
                        "input": "",
                        "output": f"The brand names for {drug.name} include: {', '.join(drug.trade_names[:10])}."
                    }
                    f.write(json.dumps(qa) + '\n')
                    count += 1

                # Dosing guidelines
                if drug.has_dosing_guideline:
                    qa = {
                        "instruction": f"Are there dosing guidelines for {drug.name}?",
                        "input": "",
                        "output": f"Yes, there are pharmacogenomic dosing guidelines available for {drug.name}. These guidelines help adjust dosing based on genetic factors."
                    }
                    f.write(json.dumps(qa) + '\n')
                    count += 1

            # Generate Q&A for drug-gene relationships
            for rel in self.drug_gene_relationships:
                if rel.drug_name and rel.gene_symbol:
                    qa = {
                        "instruction": f"How does {rel.gene_symbol} affect {rel.drug_name}?",
                        "input": "",
                        "output": f"The gene {rel.gene_symbol} has a {rel.relationship_type or 'known'} association with {rel.drug_name}. Evidence level: {rel.evidence_level or 'documented'}."
                    }
                    f.write(json.dumps(qa) + '\n')
                    count += 1

        logger.info(f"Generated {count} training samples")
        return count

    def _generate_drug_description(self, drug: Drug) -> str:
        """Generate a natural language description of a drug."""
        parts = [f"{drug.name} is a {drug.drug_type.lower()}."]

        if drug.generic_names:
            parts.append(f"Generic names include: {', '.join(drug.generic_names[:5])}.")

        if drug.clinical_annotation_count > 0:
            parts.append(f"It has {drug.clinical_annotation_count} clinical annotations in pharmacogenomics databases.")

        if drug.has_dosing_guideline:
            parts.append("Dosing guidelines are available for this medication.")

        if drug.fda_label_testing_level:
            parts.append(f"FDA label testing level: {drug.fda_label_testing_level}.")

        return ' '.join(parts)

    def get_statistics(self) -> Dict:
        """Get statistics about processed data."""
        stats = {
            'total_drugs': len(self.drugs),
            'drugs_with_rxnorm': sum(1 for d in self.drugs.values() if d.rxnorm_ids),
            'drugs_with_ndc': sum(1 for d in self.drugs.values() if d.ndc_codes),
            'drugs_with_atc': sum(1 for d in self.drugs.values() if d.atc_codes),
            'drugs_with_dosing_guidelines': sum(1 for d in self.drugs.values() if d.has_dosing_guideline),
            'drugs_with_clinical_annotations': sum(1 for d in self.drugs.values() if d.clinical_annotation_count > 0),
            'total_drug_gene_relationships': len(self.drug_gene_relationships),
            'total_drug_labels': len(self.drug_labels),
            'unique_genes_in_relationships': len(set(r.gene_symbol for r in self.drug_gene_relationships))
        }
        return stats


def main():
    """Main processing pipeline."""
    import argparse

    parser = argparse.ArgumentParser(description='Process PharmGKB data files')
    parser.add_argument('--data-dir', default='data/pharmgkb', help='PharmGKB data directory')
    parser.add_argument('--output-dir', default='data/processed', help='Output directory')
    args = parser.parse_args()

    # Find project root
    script_dir = Path(__file__).parent
    project_root = script_dir.parent.parent.parent
    data_dir = project_root / args.data_dir
    output_dir = project_root / args.output_dir

    logger.info(f"Data directory: {data_dir}")
    logger.info(f"Output directory: {output_dir}")

    # Process data
    processor = PharmGKBProcessor(data_dir)

    # Process available files
    processor.process_drugs_file()
    processor.process_drug_labels()
    processor.process_relationships()
    processor.process_clinical_variants()

    # Print statistics
    stats = processor.get_statistics()
    logger.info("=== Processing Statistics ===")
    for key, value in stats.items():
        logger.info(f"  {key}: {value}")

    # Export data
    db_path = processor.export_to_sqlite(str(output_dir / "drugs.db"))
    json_files = processor.export_to_json(str(output_dir))
    training_count = processor.generate_training_data(str(output_dir / "training_data.jsonl"))

    logger.info("=== Export Complete ===")
    logger.info(f"SQLite database: {db_path}")
    logger.info(f"JSON files: {json_files}")
    logger.info(f"Training samples: {training_count}")


if __name__ == "__main__":
    main()
