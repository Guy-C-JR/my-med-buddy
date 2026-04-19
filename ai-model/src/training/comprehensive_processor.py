"""
Comprehensive PharmGKB Data Processor
Processes all PharmGKB data files including relationships for DDI detection.
Matches DrugBank research standards while enabling My Med Buddy's novel features.
"""

import os
import csv
import json
import sqlite3
import logging
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, asdict, field
from datetime import datetime
from collections import defaultdict

# Increase CSV field size limit for large PharmGKB fields
csv.field_size_limit(sys.maxsize)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# MARK: - Data Classes

@dataclass
class Drug:
    """Drug/Chemical entity."""
    pharmgkb_id: str
    name: str
    generic_names: List[str] = field(default_factory=list)
    trade_names: List[str] = field(default_factory=list)
    drug_type: str = "Drug"
    rxnorm_ids: List[str] = field(default_factory=list)
    ndc_codes: List[str] = field(default_factory=list)
    atc_codes: List[str] = field(default_factory=list)
    pubchem_ids: List[str] = field(default_factory=list)
    drugbank_id: Optional[str] = None
    smiles: Optional[str] = None
    clinical_annotation_count: int = 0
    variant_annotation_count: int = 0
    has_dosing_guideline: bool = False
    fda_testing_level: Optional[str] = None
    cpic_level: Optional[str] = None


@dataclass
class Gene:
    """Gene entity for pharmacogenomics."""
    pharmgkb_id: str
    ncbi_gene_id: Optional[str]
    hgnc_id: Optional[str]
    ensembl_id: Optional[str]
    name: str
    symbol: str
    alternate_names: List[str] = field(default_factory=list)
    alternate_symbols: List[str] = field(default_factory=list)
    is_vip: bool = False
    has_variant_annotation: bool = False
    has_cpic_guideline: bool = False
    chromosome: Optional[str] = None


@dataclass
class Relationship:
    """Drug-Gene-Variant relationship for interaction detection."""
    entity1_id: str
    entity1_name: str
    entity1_type: str
    entity2_id: str
    entity2_name: str
    entity2_type: str
    evidence: str
    association: str
    pk: bool  # Pharmacokinetic
    pd: bool  # Pharmacodynamic
    pmids: List[str] = field(default_factory=list)


@dataclass
class ClinicalVariant:
    """Clinical variant annotation with evidence level."""
    variant: str
    gene: str
    annotation_type: str
    evidence_level: str
    chemicals: List[str] = field(default_factory=list)
    phenotypes: List[str] = field(default_factory=list)


@dataclass
class DrugInteraction:
    """Computed drug-drug interaction."""
    drug_a_id: str
    drug_a_name: str
    drug_b_id: str
    drug_b_name: str
    interaction_type: str  # PK, PD, or both
    severity: str  # major, moderate, minor
    mechanism: str
    evidence_level: str
    shared_genes: List[str] = field(default_factory=list)
    pmid_references: List[str] = field(default_factory=list)


# MARK: - Comprehensive Processor

class ComprehensiveProcessor:
    """Process all PharmGKB data for My Med Buddy knowledge base."""

    def __init__(self, data_dir: str):
        self.data_dir = Path(data_dir)
        self.drugs: Dict[str, Drug] = {}
        self.genes: Dict[str, Gene] = {}
        self.relationships: List[Relationship] = []
        self.clinical_variants: List[ClinicalVariant] = []
        self.drug_labels: Dict[str, dict] = {}

        # Computed interaction data
        self.drug_gene_map: Dict[str, Set[str]] = defaultdict(set)  # drug_id -> gene_symbols
        self.gene_drug_map: Dict[str, Set[str]] = defaultdict(set)  # gene_symbol -> drug_ids
        self.computed_ddis: List[DrugInteraction] = []

    # MARK: - File Processing

    def process_all(self):
        """Process all available data files."""
        logger.info("Starting comprehensive data processing...")

        # Process in order of dependencies
        self.process_drugs_file()
        self.process_chemicals_file()
        self.process_genes_file()
        self.process_relationships_file()
        self.process_clinical_variants_file()
        self.process_drug_labels()

        # Compute derived data
        self.build_interaction_maps()
        self.compute_drug_drug_interactions()

        logger.info("Processing complete!")

    def process_drugs_file(self) -> int:
        """Process drugs.tsv file."""
        filepath = self.data_dir / "drugs.tsv"
        if not filepath.exists():
            logger.warning(f"Drugs file not found: {filepath}")
            return 0

        logger.info(f"Processing drugs: {filepath}")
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

    def process_chemicals_file(self) -> int:
        """Process chemicals.tsv for additional drug/metabolite data."""
        filepath = self.data_dir / "chemicals.tsv"
        if not filepath.exists():
            logger.warning(f"Chemicals file not found: {filepath}")
            return 0

        logger.info(f"Processing chemicals: {filepath}")
        count = 0
        new_count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                chem_id = row.get('PharmGKB Accession Id', '')
                if chem_id not in self.drugs:
                    drug = self._parse_drug_row(row)
                    if drug:
                        self.drugs[drug.pharmgkb_id] = drug
                        new_count += 1
                count += 1

        logger.info(f"Processed {count} chemicals, {new_count} new entries added")
        return new_count

    def process_genes_file(self) -> int:
        """Process genes.tsv file."""
        filepath = self.data_dir / "genes.tsv"
        if not filepath.exists():
            logger.warning(f"Genes file not found: {filepath}")
            return 0

        logger.info(f"Processing genes: {filepath}")
        count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                gene = Gene(
                    pharmgkb_id=row.get('PharmGKB Accession Id', ''),
                    ncbi_gene_id=row.get('NCBI Gene ID') or None,
                    hgnc_id=row.get('HGNC ID') or None,
                    ensembl_id=row.get('Ensembl Id') or None,
                    name=row.get('Name', ''),
                    symbol=row.get('Symbol', ''),
                    alternate_names=self._split_field(row.get('Alternate Names', '')),
                    alternate_symbols=self._split_field(row.get('Alternate Symbols', '')),
                    is_vip=row.get('Is VIP', '').lower() == 'yes',
                    has_variant_annotation=row.get('Has Variant Annotation', '').lower() == 'yes',
                    has_cpic_guideline=row.get('Has CPIC Dosing Guideline', '').lower() == 'yes',
                    chromosome=row.get('Chromosome') or None
                )
                self.genes[gene.pharmgkb_id] = gene
                count += 1

        logger.info(f"Processed {count} genes")
        return count

    def process_relationships_file(self) -> int:
        """Process relationships.tsv - THE KEY FILE for interactions."""
        filepath = self.data_dir / "relationships.tsv"
        if not filepath.exists():
            logger.warning(f"Relationships file not found: {filepath}")
            return 0

        logger.info(f"Processing relationships: {filepath}")
        count = 0
        drug_gene_count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                rel = Relationship(
                    entity1_id=row.get('Entity1_id', ''),
                    entity1_name=row.get('Entity1_name', ''),
                    entity1_type=row.get('Entity1_type', ''),
                    entity2_id=row.get('Entity2_id', ''),
                    entity2_name=row.get('Entity2_name', ''),
                    entity2_type=row.get('Entity2_type', ''),
                    evidence=row.get('Evidence', ''),
                    association=row.get('Association', ''),
                    pk=bool(row.get('PK', '')),
                    pd=bool(row.get('PD', '')),
                    pmids=row.get('PMIDs', '').split(',') if row.get('PMIDs') else []
                )
                self.relationships.append(rel)

                # Track drug-gene relationships specifically
                if 'Chemical' in rel.entity1_type and 'Gene' in rel.entity2_type:
                    drug_gene_count += 1
                elif 'Gene' in rel.entity1_type and 'Chemical' in rel.entity2_type:
                    drug_gene_count += 1

                count += 1

        logger.info(f"Processed {count} relationships, {drug_gene_count} drug-gene pairs")
        return count

    def process_clinical_variants_file(self) -> int:
        """Process clinicalVariants.tsv for evidence-based annotations."""
        filepath = self.data_dir / "clinicalVariants.tsv"
        if not filepath.exists():
            logger.warning(f"Clinical variants file not found: {filepath}")
            return 0

        logger.info(f"Processing clinical variants: {filepath}")
        count = 0

        with open(filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                cv = ClinicalVariant(
                    variant=row.get('variant', ''),
                    gene=row.get('gene', ''),
                    annotation_type=row.get('type', ''),
                    evidence_level=row.get('level of evidence', ''),
                    chemicals=self._split_field(row.get('chemicals', '')),
                    phenotypes=self._split_field(row.get('phenotypes', ''))
                )
                self.clinical_variants.append(cv)
                count += 1

        logger.info(f"Processed {count} clinical variants")
        return count

    def process_drug_labels(self) -> int:
        """Process drugLabels.tsv for FDA/EMA annotations."""
        filepath = self.data_dir / "drugLabels.tsv"
        if not filepath.exists():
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
                    'chemicals': self._split_field(row.get('Chemicals', ''), ';'),
                    'genes': self._split_field(row.get('Genes', ''), ';')
                }
                count += 1

        logger.info(f"Processed {count} drug labels")
        return count

    # MARK: - Interaction Analysis

    def build_interaction_maps(self):
        """Build maps for drug-gene relationships."""
        logger.info("Building interaction maps...")

        for rel in self.relationships:
            # Drug -> Gene mapping
            if 'Chemical' in rel.entity1_type and 'Gene' in rel.entity2_type:
                self.drug_gene_map[rel.entity1_id].add(rel.entity2_name)
                self.gene_drug_map[rel.entity2_name].add(rel.entity1_id)
            elif 'Gene' in rel.entity1_type and 'Chemical' in rel.entity2_type:
                self.drug_gene_map[rel.entity2_id].add(rel.entity1_name)
                self.gene_drug_map[rel.entity1_name].add(rel.entity2_id)

        logger.info(f"Built maps: {len(self.drug_gene_map)} drugs with gene associations")

    def compute_drug_drug_interactions(self):
        """Compute potential DDIs based on shared gene interactions."""
        logger.info("Computing drug-drug interactions...")

        # Key pharmacogenes that indicate potential interactions
        critical_genes = {
            'CYP2D6', 'CYP2C9', 'CYP2C19', 'CYP3A4', 'CYP3A5',
            'CYP1A2', 'CYP2B6', 'CYP2E1',  # CYP450 enzymes
            'SLCO1B1', 'ABCB1', 'ABCG2',  # Transporters
            'VKORC1', 'DPYD', 'TPMT', 'UGT1A1',  # Key pharmacogenes
            'HLA-B', 'HLA-A',  # HLA genes for hypersensitivity
        }

        # Find drugs that interact with the same critical genes
        interaction_count = 0
        processed_pairs = set()

        for gene_symbol in critical_genes:
            if gene_symbol in self.gene_drug_map:
                drugs_affecting_gene = list(self.gene_drug_map[gene_symbol])

                # Create pairwise interactions
                for i in range(len(drugs_affecting_gene)):
                    for j in range(i + 1, len(drugs_affecting_gene)):
                        drug_a_id = drugs_affecting_gene[i]
                        drug_b_id = drugs_affecting_gene[j]

                        # Skip if already processed
                        pair_key = tuple(sorted([drug_a_id, drug_b_id]))
                        if pair_key in processed_pairs:
                            continue
                        processed_pairs.add(pair_key)

                        # Get drug names
                        drug_a = self.drugs.get(drug_a_id)
                        drug_b = self.drugs.get(drug_b_id)

                        if drug_a and drug_b:
                            # Find all shared genes
                            shared = self.drug_gene_map[drug_a_id] & self.drug_gene_map[drug_b_id]

                            if shared:
                                # Determine severity based on gene type
                                severity = self._determine_severity(shared)
                                mechanism = self._determine_mechanism(shared)

                                ddi = DrugInteraction(
                                    drug_a_id=drug_a_id,
                                    drug_a_name=drug_a.name,
                                    drug_b_id=drug_b_id,
                                    drug_b_name=drug_b.name,
                                    interaction_type=mechanism,
                                    severity=severity,
                                    mechanism=f"Both drugs interact with: {', '.join(shared)}",
                                    evidence_level="2A",
                                    shared_genes=list(shared)
                                )
                                self.computed_ddis.append(ddi)
                                interaction_count += 1

        logger.info(f"Computed {interaction_count} potential drug-drug interactions")

    def _determine_severity(self, shared_genes: Set[str]) -> str:
        """Determine interaction severity based on shared genes."""
        major_genes = {'CYP2D6', 'CYP2C9', 'CYP2C19', 'CYP3A4', 'VKORC1', 'DPYD', 'TPMT'}
        moderate_genes = {'CYP1A2', 'CYP2B6', 'SLCO1B1', 'ABCB1', 'UGT1A1'}

        if shared_genes & major_genes:
            return 'major'
        elif shared_genes & moderate_genes:
            return 'moderate'
        else:
            return 'minor'

    def _determine_mechanism(self, shared_genes: Set[str]) -> str:
        """Determine interaction mechanism type."""
        cyp_genes = {'CYP2D6', 'CYP2C9', 'CYP2C19', 'CYP3A4', 'CYP3A5', 'CYP1A2', 'CYP2B6'}
        transporter_genes = {'SLCO1B1', 'ABCB1', 'ABCG2'}

        has_cyp = bool(shared_genes & cyp_genes)
        has_transporter = bool(shared_genes & transporter_genes)

        if has_cyp and has_transporter:
            return 'PK+PD'
        elif has_cyp:
            return 'PK'
        elif has_transporter:
            return 'PK'
        else:
            return 'PD'

    # MARK: - Helper Methods

    def _parse_drug_row(self, row: dict) -> Optional[Drug]:
        """Parse a drug/chemical row."""
        try:
            cross_refs = row.get('Cross-references', '')

            return Drug(
                pharmgkb_id=row.get('PharmGKB Accession Id', ''),
                name=row.get('Name', ''),
                generic_names=self._split_field(row.get('Generic Names', '')),
                trade_names=self._split_field(row.get('Trade Names', '')),
                drug_type=row.get('Type', 'Drug'),
                rxnorm_ids=self._extract_ids(cross_refs, 'RxNorm:'),
                ndc_codes=self._extract_ids(cross_refs, 'NDC:'),
                atc_codes=self._extract_ids(cross_refs, 'ATC:'),
                pubchem_ids=self._extract_ids(cross_refs, 'PubChem Compound:'),
                drugbank_id=self._extract_ids(cross_refs, 'DrugBank:')[0] if self._extract_ids(cross_refs, 'DrugBank:') else None,
                smiles=row.get('SMILES') or None,
                clinical_annotation_count=int(row.get('Clinical Annotation Count', 0) or 0),
                variant_annotation_count=int(row.get('Variant Annotation Count', 0) or 0),
                has_dosing_guideline=row.get('Dosing Guideline', '').lower() == 'yes',
                fda_testing_level=row.get('Top FDA Label Testing Level') or None,
                cpic_level=row.get('Top CPIC Pairs Level') or None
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

    def _split_field(self, text: str, delimiter: str = ', ') -> List[str]:
        """Split a field by delimiter."""
        if not text:
            return []
        return [n.strip() for n in text.split(delimiter) if n.strip()]

    # MARK: - Export Methods

    def export_to_sqlite(self, db_path: str) -> str:
        """Export all data to SQLite database."""
        logger.info(f"Exporting to SQLite: {db_path}")
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Create comprehensive schema
        cursor.executescript('''
            DROP TABLE IF EXISTS drugs;
            DROP TABLE IF EXISTS drug_names;
            DROP TABLE IF EXISTS drug_codes;
            DROP TABLE IF EXISTS genes;
            DROP TABLE IF EXISTS relationships;
            DROP TABLE IF EXISTS clinical_variants;
            DROP TABLE IF EXISTS drug_interactions;
            DROP TABLE IF EXISTS drug_labels;

            CREATE TABLE drugs (
                pharmgkb_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                drug_type TEXT,
                drugbank_id TEXT,
                smiles TEXT,
                clinical_annotation_count INTEGER DEFAULT 0,
                variant_annotation_count INTEGER DEFAULT 0,
                has_dosing_guideline INTEGER DEFAULT 0,
                fda_testing_level TEXT,
                cpic_level TEXT
            );

            CREATE TABLE drug_names (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_id TEXT NOT NULL,
                name TEXT NOT NULL,
                name_type TEXT NOT NULL
            );

            CREATE TABLE drug_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_id TEXT NOT NULL,
                code TEXT NOT NULL,
                code_type TEXT NOT NULL
            );

            CREATE TABLE genes (
                pharmgkb_id TEXT PRIMARY KEY,
                ncbi_gene_id TEXT,
                symbol TEXT NOT NULL,
                name TEXT,
                is_vip INTEGER DEFAULT 0,
                has_variant_annotation INTEGER DEFAULT 0,
                has_cpic_guideline INTEGER DEFAULT 0,
                chromosome TEXT
            );

            CREATE TABLE relationships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity1_id TEXT,
                entity1_name TEXT,
                entity1_type TEXT,
                entity2_id TEXT,
                entity2_name TEXT,
                entity2_type TEXT,
                evidence TEXT,
                association TEXT,
                is_pk INTEGER DEFAULT 0,
                is_pd INTEGER DEFAULT 0
            );

            CREATE TABLE clinical_variants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                variant TEXT,
                gene TEXT,
                annotation_type TEXT,
                evidence_level TEXT,
                chemicals TEXT,
                phenotypes TEXT
            );

            CREATE TABLE drug_interactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                drug_a_id TEXT,
                drug_a_name TEXT,
                drug_b_id TEXT,
                drug_b_name TEXT,
                interaction_type TEXT,
                severity TEXT,
                mechanism TEXT,
                evidence_level TEXT,
                shared_genes TEXT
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

            -- Indices for fast lookups
            CREATE INDEX idx_drug_names_name ON drug_names(name);
            CREATE INDEX idx_drug_names_drug ON drug_names(drug_id);
            CREATE INDEX idx_drug_codes_code ON drug_codes(code);
            CREATE INDEX idx_drug_codes_drug ON drug_codes(drug_id);
            CREATE INDEX idx_genes_symbol ON genes(symbol);
            CREATE INDEX idx_rel_entity1 ON relationships(entity1_id);
            CREATE INDEX idx_rel_entity2 ON relationships(entity2_id);
            CREATE INDEX idx_cv_gene ON clinical_variants(gene);
            CREATE INDEX idx_ddi_drug_a ON drug_interactions(drug_a_id);
            CREATE INDEX idx_ddi_drug_b ON drug_interactions(drug_b_id);
            CREATE INDEX idx_ddi_severity ON drug_interactions(severity);
        ''')

        # Insert drugs
        for drug in self.drugs.values():
            cursor.execute('''
                INSERT INTO drugs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                drug.pharmgkb_id, drug.name, drug.drug_type, drug.drugbank_id,
                drug.smiles, drug.clinical_annotation_count, drug.variant_annotation_count,
                1 if drug.has_dosing_guideline else 0, drug.fda_testing_level, drug.cpic_level
            ))

            # Insert names
            for name in drug.generic_names:
                cursor.execute('INSERT INTO drug_names (drug_id, name, name_type) VALUES (?, ?, ?)',
                             (drug.pharmgkb_id, name, 'generic'))
            for name in drug.trade_names:
                cursor.execute('INSERT INTO drug_names (drug_id, name, name_type) VALUES (?, ?, ?)',
                             (drug.pharmgkb_id, name, 'trade'))

            # Insert codes
            for code in drug.rxnorm_ids:
                cursor.execute('INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)',
                             (drug.pharmgkb_id, code, 'rxnorm'))
            for code in drug.ndc_codes:
                cursor.execute('INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)',
                             (drug.pharmgkb_id, code, 'ndc'))
            for code in drug.atc_codes:
                cursor.execute('INSERT INTO drug_codes (drug_id, code, code_type) VALUES (?, ?, ?)',
                             (drug.pharmgkb_id, code, 'atc'))

        # Insert genes
        for gene in self.genes.values():
            cursor.execute('''
                INSERT INTO genes VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                gene.pharmgkb_id, gene.ncbi_gene_id, gene.symbol, gene.name,
                1 if gene.is_vip else 0, 1 if gene.has_variant_annotation else 0,
                1 if gene.has_cpic_guideline else 0, gene.chromosome
            ))

        # Insert relationships (batch for performance)
        rel_data = [
            (r.entity1_id, r.entity1_name, r.entity1_type, r.entity2_id, r.entity2_name,
             r.entity2_type, r.evidence, r.association, 1 if r.pk else 0, 1 if r.pd else 0)
            for r in self.relationships
        ]
        cursor.executemany('''
            INSERT INTO relationships
            (entity1_id, entity1_name, entity1_type, entity2_id, entity2_name, entity2_type, evidence, association, is_pk, is_pd)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', rel_data)

        # Insert clinical variants
        for cv in self.clinical_variants:
            cursor.execute('''
                INSERT INTO clinical_variants (variant, gene, annotation_type, evidence_level, chemicals, phenotypes)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (cv.variant, cv.gene, cv.annotation_type, cv.evidence_level,
                  ', '.join(cv.chemicals), ', '.join(cv.phenotypes)))

        # Insert computed drug-drug interactions
        for ddi in self.computed_ddis:
            cursor.execute('''
                INSERT INTO drug_interactions
                (drug_a_id, drug_a_name, drug_b_id, drug_b_name, interaction_type, severity, mechanism, evidence_level, shared_genes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                ddi.drug_a_id, ddi.drug_a_name, ddi.drug_b_id, ddi.drug_b_name,
                ddi.interaction_type, ddi.severity, ddi.mechanism, ddi.evidence_level,
                ', '.join(ddi.shared_genes)
            ))

        # Insert drug labels
        for label in self.drug_labels.values():
            cursor.execute('''
                INSERT INTO drug_labels VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                label['id'], label['name'], label['source'], label['testing_level'],
                1 if label['has_prescribing_info'] else 0, 1 if label['has_dosing_info'] else 0,
                '; '.join(label['chemicals']), '; '.join(label['genes'])
            ))

        conn.commit()
        conn.close()

        logger.info("SQLite export complete!")
        return db_path

    def export_interactions_json(self, output_path: str) -> str:
        """Export drug interactions to JSON for API use."""
        logger.info(f"Exporting interactions to JSON: {output_path}")

        interactions = [
            {
                'drug_a': {'id': ddi.drug_a_id, 'name': ddi.drug_a_name},
                'drug_b': {'id': ddi.drug_b_id, 'name': ddi.drug_b_name},
                'type': ddi.interaction_type,
                'severity': ddi.severity,
                'mechanism': ddi.mechanism,
                'evidence_level': ddi.evidence_level,
                'shared_genes': ddi.shared_genes
            }
            for ddi in self.computed_ddis
        ]

        with open(output_path, 'w') as f:
            json.dump(interactions, f, indent=2)

        return output_path

    def generate_training_data(self, output_path: str) -> int:
        """Generate comprehensive training data for the LLM."""
        logger.info(f"Generating training data: {output_path}")
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        count = 0
        with open(output_path, 'w') as f:
            # Drug information Q&A
            for drug in self.drugs.values():
                if drug.name:
                    # Basic info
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
                            "output": f"Brand names for {drug.name} include: {', '.join(drug.trade_names[:8])}."
                        }
                        f.write(json.dumps(qa) + '\n')
                        count += 1

            # Drug interaction Q&A
            for ddi in self.computed_ddis:
                qa = {
                    "instruction": f"Can I take {ddi.drug_a_name} with {ddi.drug_b_name}?",
                    "input": "",
                    "output": self._generate_interaction_response(ddi)
                }
                f.write(json.dumps(qa) + '\n')
                count += 1

            # Clinical variant Q&A
            for cv in self.clinical_variants:
                if cv.chemicals and cv.gene:
                    drugs_str = ', '.join(cv.chemicals[:3])
                    qa = {
                        "instruction": f"How does {cv.gene} affect {drugs_str}?",
                        "input": "",
                        "output": f"Variants in {cv.gene} ({cv.variant}) affect the {cv.annotation_type.lower()} of {drugs_str}. Evidence level: {cv.evidence_level}."
                    }
                    f.write(json.dumps(qa) + '\n')
                    count += 1

        logger.info(f"Generated {count} training samples")
        return count

    def _generate_drug_description(self, drug: Drug) -> str:
        """Generate natural language drug description."""
        parts = [f"{drug.name} is a {drug.drug_type.lower()}."]

        if drug.generic_names:
            parts.append(f"Generic names: {', '.join(drug.generic_names[:5])}.")

        if drug.clinical_annotation_count > 0:
            parts.append(f"It has {drug.clinical_annotation_count} pharmacogenomic clinical annotations.")

        if drug.has_dosing_guideline:
            parts.append("Dosing guidelines are available for this medication.")

        if drug.fda_testing_level:
            parts.append(f"FDA label testing level: {drug.fda_testing_level}.")

        return ' '.join(parts)

    def _generate_interaction_response(self, ddi: DrugInteraction) -> str:
        """Generate natural language interaction warning."""
        severity_text = {
            'major': "⚠️ CAUTION: This is a major interaction.",
            'moderate': "⚠️ Note: This is a moderate interaction.",
            'minor': "ℹ️ This is a minor interaction."
        }

        parts = [
            severity_text.get(ddi.severity, ""),
            f"{ddi.drug_a_name} and {ddi.drug_b_name} may interact because they both affect {', '.join(ddi.shared_genes[:3])}.",
            f"Mechanism: {ddi.mechanism}",
            "Consult your healthcare provider before combining these medications."
        ]

        return ' '.join(parts)

    def get_statistics(self) -> Dict:
        """Get comprehensive statistics."""
        return {
            'total_drugs': len(self.drugs),
            'total_genes': len(self.genes),
            'total_relationships': len(self.relationships),
            'total_clinical_variants': len(self.clinical_variants),
            'total_drug_labels': len(self.drug_labels),
            'computed_ddis': len(self.computed_ddis),
            'drugs_with_gene_associations': len(self.drug_gene_map),
            'genes_with_drug_associations': len(self.gene_drug_map),
            'major_interactions': sum(1 for d in self.computed_ddis if d.severity == 'major'),
            'moderate_interactions': sum(1 for d in self.computed_ddis if d.severity == 'moderate'),
            'minor_interactions': sum(1 for d in self.computed_ddis if d.severity == 'minor'),
        }


# MARK: - Main

def main():
    """Main processing pipeline."""
    import argparse

    parser = argparse.ArgumentParser(description='Comprehensive PharmGKB data processor')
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

    # Process all data
    processor = ComprehensiveProcessor(data_dir)
    processor.process_all()

    # Print statistics
    stats = processor.get_statistics()
    logger.info("=== Processing Statistics ===")
    for key, value in stats.items():
        logger.info(f"  {key}: {value}")

    # Export
    os.makedirs(output_dir, exist_ok=True)
    processor.export_to_sqlite(str(output_dir / "medbuddy_knowledge.db"))
    processor.export_interactions_json(str(output_dir / "drug_interactions.json"))
    processor.generate_training_data(str(output_dir / "training_data_comprehensive.jsonl"))

    logger.info("=== Export Complete ===")


if __name__ == "__main__":
    main()
