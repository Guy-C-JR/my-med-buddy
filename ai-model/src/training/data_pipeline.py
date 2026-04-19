"""
MedBuddy Data Pipeline
Processes drug databases (DrugBank, PharmGKB, FDA) into training data.
"""

import os
import json
import csv
import xml.etree.ElementTree as ET
import re
import logging
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Any, Iterator, Tuple
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
import hashlib

import requests

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class DrugRecord:
    """Standardized drug record format."""
    drug_id: str
    source: str
    name: str
    generic_name: str
    brand_names: List[str]
    drug_class: str
    description: str
    mechanism_of_action: str
    pharmacodynamics: str
    pharmacokinetics: Dict[str, str]
    indications: List[str]
    contraindications: List[str]
    side_effects: List[Dict[str, str]]
    drug_interactions: List[Dict[str, Any]]
    dosage_forms: List[str]
    dosage_info: Dict[str, str]
    warnings: List[str]
    pregnancy_category: str
    food_interactions: List[str]
    synonyms: List[str]


@dataclass
class DDIRecord:
    """Drug-Drug Interaction record."""
    interaction_id: str
    drug_a_id: str
    drug_a_name: str
    drug_b_id: str
    drug_b_name: str
    severity: str  # major, moderate, minor
    description: str
    mechanism: str
    clinical_effects: str
    management: str
    source: str
    evidence_level: str


class DrugBankParser:
    """
    Parser for DrugBank XML database.
    DrugBank is one of the most comprehensive drug databases.
    """

    def __init__(self, xml_path: str):
        self.xml_path = xml_path
        self.namespace = {'db': 'http://www.drugbank.ca'}

    def parse(self) -> Iterator[DrugRecord]:
        """
        Parse DrugBank XML and yield drug records.

        Yields:
            DrugRecord for each drug in the database
        """
        logger.info(f"Parsing DrugBank XML: {self.xml_path}")

        # Use iterparse for memory efficiency with large XML
        context = ET.iterparse(self.xml_path, events=('end',))

        for event, elem in context:
            if elem.tag == '{http://www.drugbank.ca}drug':
                try:
                    record = self._parse_drug_element(elem)
                    if record:
                        yield record
                except Exception as e:
                    logger.warning(f"Error parsing drug: {e}")

                # Clear element to save memory
                elem.clear()

    def _parse_drug_element(self, elem: ET.Element) -> Optional[DrugRecord]:
        """Parse a single drug element."""
        ns = self.namespace

        # Get basic info
        drug_id = self._get_text(elem, './/db:drugbank-id[@primary="true"]', ns)
        if not drug_id:
            return None

        name = self._get_text(elem, './/db:name', ns)
        description = self._get_text(elem, './/db:description', ns)

        # Get brand names
        brand_names = [
            prod.text for prod in elem.findall('.//db:products/db:product/db:name', ns)
            if prod.text
        ]

        # Get synonyms
        synonyms = [
            syn.text for syn in elem.findall('.//db:synonyms/db:synonym', ns)
            if syn.text
        ]

        # Get drug class/categories
        categories = [
            cat.text for cat in elem.findall('.//db:categories/db:category/db:category', ns)
            if cat.text
        ]
        drug_class = categories[0] if categories else ""

        # Get mechanism of action
        mechanism = self._get_text(elem, './/db:mechanism-of-action', ns)

        # Get pharmacodynamics
        pharmacodynamics = self._get_text(elem, './/db:pharmacodynamics', ns)

        # Get pharmacokinetics
        pharmacokinetics = {}
        pk_elem = elem.find('.//db:pharmacokinetics', ns)
        if pk_elem is not None:
            for child in pk_elem:
                tag = child.tag.replace('{http://www.drugbank.ca}', '')
                if child.text:
                    pharmacokinetics[tag] = child.text

        # Get indications
        indication_text = self._get_text(elem, './/db:indication', ns)
        indications = self._parse_list_text(indication_text)

        # Get contraindications (from toxicity/warnings)
        contraindication_text = self._get_text(elem, './/db:toxicity', ns)
        contraindications = self._parse_list_text(contraindication_text)

        # Get side effects from adverse reactions
        adverse_reactions = self._get_text(elem, './/db:adverse-reactions', ns)
        side_effects = self._parse_side_effects(adverse_reactions)

        # Get drug interactions
        interactions = []
        for interaction in elem.findall('.//db:drug-interactions/db:drug-interaction', ns):
            int_drug_id = self._get_text(interaction, './/db:drugbank-id', ns)
            int_drug_name = self._get_text(interaction, './/db:name', ns)
            int_desc = self._get_text(interaction, './/db:description', ns)

            if int_drug_id and int_desc:
                interactions.append({
                    "drug_id": int_drug_id,
                    "drug_name": int_drug_name,
                    "description": int_desc,
                })

        # Get dosage forms
        dosage_forms = [
            df.text for df in elem.findall('.//db:dosages/db:dosage/db:form', ns)
            if df.text
        ]

        # Get dosage info
        dosage_info = {}
        for dosage in elem.findall('.//db:dosages/db:dosage', ns):
            route = self._get_text(dosage, './/db:route', ns)
            strength = self._get_text(dosage, './/db:strength', ns)
            if route and strength:
                dosage_info[route] = strength

        # Get food interactions
        food_interactions = [
            fi.text for fi in elem.findall('.//db:food-interactions/db:food-interaction', ns)
            if fi.text
        ]

        return DrugRecord(
            drug_id=drug_id,
            source="drugbank",
            name=name or "",
            generic_name=name or "",
            brand_names=list(set(brand_names)),
            drug_class=drug_class,
            description=description or "",
            mechanism_of_action=mechanism or "",
            pharmacodynamics=pharmacodynamics or "",
            pharmacokinetics=pharmacokinetics,
            indications=indications,
            contraindications=contraindications,
            side_effects=side_effects,
            drug_interactions=interactions,
            dosage_forms=list(set(dosage_forms)),
            dosage_info=dosage_info,
            warnings=[],  # Would need additional parsing
            pregnancy_category="",
            food_interactions=food_interactions,
            synonyms=synonyms,
        )

    def _get_text(self, elem: ET.Element, xpath: str, ns: dict) -> str:
        """Get text content from an element."""
        found = elem.find(xpath, ns)
        return found.text if found is not None and found.text else ""

    def _parse_list_text(self, text: str) -> List[str]:
        """Parse text that might contain a list of items."""
        if not text:
            return []

        # Split by common delimiters
        items = re.split(r'[;•\n]', text)
        return [item.strip() for item in items if item.strip()]

    def _parse_side_effects(self, text: str) -> List[Dict[str, str]]:
        """Parse adverse reactions into side effects with severity."""
        if not text:
            return []

        effects = []
        items = self._parse_list_text(text)

        for item in items[:50]:  # Limit to 50 effects
            # Try to determine severity from keywords
            severity = "unknown"
            item_lower = item.lower()
            if any(w in item_lower for w in ["severe", "serious", "fatal", "death"]):
                severity = "severe"
            elif any(w in item_lower for w in ["common", "frequent"]):
                severity = "common"
            elif any(w in item_lower for w in ["rare", "uncommon"]):
                severity = "rare"

            effects.append({
                "effect": item,
                "severity": severity,
            })

        return effects


class PharmGKBParser:
    """
    Parser for PharmGKB data.
    Focuses on pharmacogenomics - how genetics affect drug response.
    """

    def __init__(self, data_dir: str):
        self.data_dir = Path(data_dir)

    def parse_drugs(self) -> Iterator[DrugRecord]:
        """Parse PharmGKB drug data."""
        drugs_file = self.data_dir / "drugs.tsv"

        if not drugs_file.exists():
            logger.warning(f"PharmGKB drugs file not found: {drugs_file}")
            return

        with open(drugs_file, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')

            for row in reader:
                try:
                    record = self._parse_drug_row(row)
                    if record:
                        yield record
                except Exception as e:
                    logger.warning(f"Error parsing PharmGKB drug: {e}")

    def _parse_drug_row(self, row: Dict[str, str]) -> Optional[DrugRecord]:
        """Parse a single drug row from TSV."""
        drug_id = row.get("PharmGKB Accession Id", "")
        if not drug_id:
            return None

        name = row.get("Name", "")
        generic_names = row.get("Generic Names", "").split(",")
        brand_names = row.get("Trade Names", "").split(",")

        # Clean up names
        generic_names = [n.strip() for n in generic_names if n.strip()]
        brand_names = [n.strip() for n in brand_names if n.strip()]

        return DrugRecord(
            drug_id=drug_id,
            source="pharmgkb",
            name=name,
            generic_name=generic_names[0] if generic_names else name,
            brand_names=brand_names,
            drug_class=row.get("Type", ""),
            description="",
            mechanism_of_action="",
            pharmacodynamics="",
            pharmacokinetics={},
            indications=[],
            contraindications=[],
            side_effects=[],
            drug_interactions=[],
            dosage_forms=[],
            dosage_info={},
            warnings=[],
            pregnancy_category="",
            food_interactions=[],
            synonyms=generic_names,
        )

    def parse_clinical_annotations(self) -> Iterator[Dict[str, Any]]:
        """Parse clinical annotations for pharmacogenomics data."""
        annotations_file = self.data_dir / "clinical_annotations.tsv"

        if not annotations_file.exists():
            logger.warning(f"PharmGKB annotations file not found: {annotations_file}")
            return

        with open(annotations_file, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter='\t')

            for row in reader:
                yield {
                    "drug": row.get("Drug(s)", ""),
                    "phenotype": row.get("Phenotype(s)", ""),
                    "gene": row.get("Gene", ""),
                    "level_of_evidence": row.get("Level of Evidence", ""),
                    "annotation_text": row.get("Annotation Text", ""),
                }


class FDALabelParser:
    """
    Parser for FDA drug labels (SPL format).
    Contains official prescribing information.
    """

    def __init__(self, labels_dir: str):
        self.labels_dir = Path(labels_dir)

    def parse(self) -> Iterator[DrugRecord]:
        """Parse FDA SPL labels."""
        for xml_file in self.labels_dir.glob("*.xml"):
            try:
                record = self._parse_spl_file(xml_file)
                if record:
                    yield record
            except Exception as e:
                logger.warning(f"Error parsing FDA label {xml_file}: {e}")

    def _parse_spl_file(self, xml_path: Path) -> Optional[DrugRecord]:
        """Parse a single SPL XML file."""
        tree = ET.parse(xml_path)
        root = tree.getroot()

        # SPL namespace
        ns = {'spl': 'urn:hl7-org:v3'}

        # Get drug name
        name = ""
        name_elem = root.find('.//spl:manufacturedProduct/spl:name', ns)
        if name_elem is not None:
            name = name_elem.text or ""

        if not name:
            return None

        # Generate ID from filename
        drug_id = xml_path.stem

        # Parse sections
        sections = {}
        for section in root.findall('.//spl:section', ns):
            code = section.find('.//spl:code', ns)
            text = section.find('.//spl:text', ns)

            if code is not None and text is not None:
                code_val = code.get('code', '')
                text_content = self._extract_text(text)
                sections[code_val] = text_content

        # Map section codes to fields
        # These are LOINC codes used in SPL
        indications = self._parse_list_text(sections.get('34067-9', ''))  # INDICATIONS
        contraindications = self._parse_list_text(sections.get('34070-3', ''))  # CONTRAINDICATIONS
        warnings = self._parse_list_text(sections.get('34071-1', ''))  # WARNINGS
        adverse_reactions = sections.get('34084-4', '')  # ADVERSE REACTIONS
        dosage_admin = sections.get('34068-7', '')  # DOSAGE AND ADMINISTRATION

        return DrugRecord(
            drug_id=drug_id,
            source="fda",
            name=name,
            generic_name=name,
            brand_names=[],
            drug_class="",
            description=sections.get('34089-3', ''),  # DESCRIPTION
            mechanism_of_action=sections.get('43679-0', ''),  # MECHANISM OF ACTION
            pharmacodynamics=sections.get('43681-6', ''),  # PHARMACODYNAMICS
            pharmacokinetics={},
            indications=indications,
            contraindications=contraindications,
            side_effects=self._parse_side_effects(adverse_reactions),
            drug_interactions=[],
            dosage_forms=[],
            dosage_info={"administration": dosage_admin},
            warnings=warnings,
            pregnancy_category="",
            food_interactions=[],
            synonyms=[],
        )

    def _extract_text(self, elem: ET.Element) -> str:
        """Extract all text content from an element."""
        texts = []
        for text in elem.itertext():
            texts.append(text.strip())
        return ' '.join(texts)

    def _parse_list_text(self, text: str) -> List[str]:
        """Parse text into list items."""
        if not text:
            return []
        items = re.split(r'[•\n]', text)
        return [item.strip() for item in items if item.strip()]

    def _parse_side_effects(self, text: str) -> List[Dict[str, str]]:
        """Parse adverse reactions."""
        items = self._parse_list_text(text)
        return [{"effect": item, "severity": "unknown"} for item in items[:50]]


class RxNormAPI:
    """
    Interface to RxNorm REST API for drug normalization.
    Maps drug names to standardized identifiers.
    """

    BASE_URL = "https://rxnav.nlm.nih.gov/REST"

    def __init__(self):
        self.session = requests.Session()

    def get_rxcui(self, drug_name: str) -> Optional[str]:
        """Get RxCUI (RxNorm Concept Unique Identifier) for a drug name."""
        try:
            response = self.session.get(
                f"{self.BASE_URL}/rxcui.json",
                params={"name": drug_name},
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            ids = data.get("idGroup", {}).get("rxnormId", [])
            return ids[0] if ids else None
        except Exception as e:
            logger.warning(f"RxNorm API error for {drug_name}: {e}")
            return None

    def get_interactions(self, rxcui: str) -> List[DDIRecord]:
        """Get drug interactions for an RxCUI."""
        try:
            response = self.session.get(
                f"{self.BASE_URL}/interaction/interaction.json",
                params={"rxcui": rxcui},
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            interactions = []
            for group in data.get("interactionTypeGroup", []):
                for itype in group.get("interactionType", []):
                    for pair in itype.get("interactionPair", []):
                        concepts = pair.get("interactionConcept", [])
                        if len(concepts) >= 2:
                            interactions.append(DDIRecord(
                                interaction_id=hashlib.md5(
                                    f"{concepts[0].get('minConceptItem', {}).get('rxcui', '')}"
                                    f"{concepts[1].get('minConceptItem', {}).get('rxcui', '')}".encode()
                                ).hexdigest(),
                                drug_a_id=concepts[0].get('minConceptItem', {}).get('rxcui', ''),
                                drug_a_name=concepts[0].get('minConceptItem', {}).get('name', ''),
                                drug_b_id=concepts[1].get('minConceptItem', {}).get('rxcui', ''),
                                drug_b_name=concepts[1].get('minConceptItem', {}).get('name', ''),
                                severity=pair.get('severity', 'unknown'),
                                description=pair.get('description', ''),
                                mechanism="",
                                clinical_effects="",
                                management="",
                                source="rxnorm",
                                evidence_level="",
                            ))

            return interactions
        except Exception as e:
            logger.warning(f"RxNorm API interaction error for {rxcui}: {e}")
            return []


class TrainingDataGenerator:
    """
    Generates training data in instruction-following format.
    Creates question-answer pairs from drug information.
    """

    def __init__(self):
        self.instruction_templates = self._load_templates()

    def _load_templates(self) -> Dict[str, List[str]]:
        """Load instruction templates for different query types."""
        return {
            "side_effects": [
                "What are the side effects of {drug_name}?",
                "Can you tell me about the adverse reactions of {drug_name}?",
                "What should I watch out for when taking {drug_name}?",
                "Are there any common side effects with {drug_name}?",
            ],
            "interactions": [
                "Does {drug_name} interact with any other medications?",
                "What drugs should I avoid while taking {drug_name}?",
                "Can I take {drug_name} with {other_drug}?",
                "Are there any drug interactions I should know about for {drug_name}?",
            ],
            "indications": [
                "What is {drug_name} used for?",
                "When should I take {drug_name}?",
                "What conditions does {drug_name} treat?",
                "Can {drug_name} help with {condition}?",
            ],
            "dosage": [
                "What is the recommended dose of {drug_name}?",
                "How should I take {drug_name}?",
                "What forms does {drug_name} come in?",
                "How much {drug_name} should I take?",
            ],
            "mechanism": [
                "How does {drug_name} work?",
                "What is the mechanism of action of {drug_name}?",
                "Can you explain how {drug_name} works in the body?",
            ],
            "warnings": [
                "What warnings should I know about {drug_name}?",
                "Are there any precautions for {drug_name}?",
                "Who should not take {drug_name}?",
                "What are the contraindications for {drug_name}?",
            ],
        }

    def generate_samples(self, drug: DrugRecord) -> Iterator[Dict[str, str]]:
        """
        Generate training samples from a drug record.

        Yields:
            Dictionary with instruction, input, and response fields
        """
        import random

        # Side effects questions
        if drug.side_effects:
            template = random.choice(self.instruction_templates["side_effects"])
            instruction = template.format(drug_name=drug.name)

            effects_text = "\n".join([
                f"- {e['effect']} ({e['severity']})"
                for e in drug.side_effects[:10]
            ])

            response = f"The common side effects of {drug.name} include:\n{effects_text}\n\n"
            response += "Please consult your healthcare provider if you experience any severe side effects."

            yield {
                "instruction": instruction,
                "input": "",
                "response": response,
                "drug_context": f"Drug: {drug.name}\nClass: {drug.drug_class}",
            }

        # Drug interactions
        if drug.drug_interactions:
            template = random.choice(self.instruction_templates["interactions"])
            instruction = template.format(drug_name=drug.name)

            interactions_text = "\n".join([
                f"- {i['drug_name']}: {i['description'][:100]}..."
                for i in drug.drug_interactions[:5]
            ])

            response = f"{drug.name} may interact with the following medications:\n{interactions_text}\n\n"
            response += "Always inform your doctor about all medications you are taking."

            yield {
                "instruction": instruction,
                "input": "",
                "response": response,
                "drug_context": f"Drug: {drug.name}\nClass: {drug.drug_class}",
            }

        # Indications
        if drug.indications:
            template = random.choice(self.instruction_templates["indications"])
            instruction = template.format(drug_name=drug.name)

            indications_text = ", ".join(drug.indications[:5])

            response = f"{drug.name} is used to treat: {indications_text}.\n\n"
            if drug.mechanism_of_action:
                response += f"It works by {drug.mechanism_of_action[:200]}..."

            yield {
                "instruction": instruction,
                "input": "",
                "response": response,
                "drug_context": f"Drug: {drug.name}\nClass: {drug.drug_class}",
            }

        # Mechanism of action
        if drug.mechanism_of_action:
            template = random.choice(self.instruction_templates["mechanism"])
            instruction = template.format(drug_name=drug.name)

            response = f"{drug.name} works through the following mechanism:\n\n"
            response += drug.mechanism_of_action

            yield {
                "instruction": instruction,
                "input": "",
                "response": response,
                "drug_context": f"Drug: {drug.name}\nClass: {drug.drug_class}",
            }


class DataPipeline:
    """
    Main data pipeline that orchestrates parsing and processing.
    """

    def __init__(
        self,
        output_dir: str,
        drugbank_path: Optional[str] = None,
        pharmgkb_dir: Optional[str] = None,
        fda_labels_dir: Optional[str] = None,
    ):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.drugbank_path = drugbank_path
        self.pharmgkb_dir = pharmgkb_dir
        self.fda_labels_dir = fda_labels_dir

        self.training_generator = TrainingDataGenerator()

    def run(self):
        """Run the complete data pipeline."""
        logger.info("Starting data pipeline...")

        all_drugs = []

        # Parse DrugBank
        if self.drugbank_path and os.path.exists(self.drugbank_path):
            logger.info("Parsing DrugBank...")
            parser = DrugBankParser(self.drugbank_path)
            for drug in parser.parse():
                all_drugs.append(drug)
            logger.info(f"Loaded {len(all_drugs)} drugs from DrugBank")

        # Parse PharmGKB
        if self.pharmgkb_dir and os.path.exists(self.pharmgkb_dir):
            logger.info("Parsing PharmGKB...")
            parser = PharmGKBParser(self.pharmgkb_dir)
            count = 0
            for drug in parser.parse_drugs():
                all_drugs.append(drug)
                count += 1
            logger.info(f"Loaded {count} drugs from PharmGKB")

        # Parse FDA labels
        if self.fda_labels_dir and os.path.exists(self.fda_labels_dir):
            logger.info("Parsing FDA labels...")
            parser = FDALabelParser(self.fda_labels_dir)
            count = 0
            for drug in parser.parse():
                all_drugs.append(drug)
                count += 1
            logger.info(f"Loaded {count} drugs from FDA")

        # Save processed drugs
        self._save_drugs(all_drugs)

        # Generate training data
        self._generate_training_data(all_drugs)

        logger.info("Data pipeline complete!")

    def _save_drugs(self, drugs: List[DrugRecord]):
        """Save processed drug records."""
        output_file = self.output_dir / "drugs.jsonl"

        with open(output_file, 'w') as f:
            for drug in drugs:
                f.write(json.dumps(asdict(drug)) + "\n")

        logger.info(f"Saved {len(drugs)} drugs to {output_file}")

    def _generate_training_data(self, drugs: List[DrugRecord]):
        """Generate and save training data."""
        train_file = self.output_dir / "train.jsonl"
        eval_file = self.output_dir / "eval.jsonl"

        train_samples = []
        eval_samples = []

        for drug in drugs:
            samples = list(self.training_generator.generate_samples(drug))

            # 90/10 train/eval split
            split_idx = int(len(samples) * 0.9)
            train_samples.extend(samples[:split_idx])
            eval_samples.extend(samples[split_idx:])

        # Shuffle and save
        import random
        random.shuffle(train_samples)
        random.shuffle(eval_samples)

        with open(train_file, 'w') as f:
            for sample in train_samples:
                f.write(json.dumps(sample) + "\n")

        with open(eval_file, 'w') as f:
            for sample in eval_samples:
                f.write(json.dumps(sample) + "\n")

        logger.info(f"Generated {len(train_samples)} training samples")
        logger.info(f"Generated {len(eval_samples)} evaluation samples")


def main():
    """Main entry point for data pipeline."""
    import argparse

    parser = argparse.ArgumentParser(description="MedBuddy Data Pipeline")
    parser.add_argument("--output-dir", type=str, required=True, help="Output directory")
    parser.add_argument("--drugbank", type=str, help="Path to DrugBank XML")
    parser.add_argument("--pharmgkb", type=str, help="Path to PharmGKB directory")
    parser.add_argument("--fda", type=str, help="Path to FDA labels directory")
    args = parser.parse_args()

    pipeline = DataPipeline(
        output_dir=args.output_dir,
        drugbank_path=args.drugbank,
        pharmgkb_dir=args.pharmgkb,
        fda_labels_dir=args.fda,
    )

    pipeline.run()


if __name__ == "__main__":
    main()
