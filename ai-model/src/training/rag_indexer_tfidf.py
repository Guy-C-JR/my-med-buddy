#!/usr/bin/env python3
"""
RAG Indexer for My Med Buddy - TF-IDF Version
Creates efficient search index for drug interactions without external model downloads
"""

import json
import sqlite3
import numpy as np
import pickle
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import re

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


@dataclass
class IndexedDocument:
    """Represents a document in the RAG index"""
    doc_id: str
    doc_type: str  # 'drug', 'interaction', 'gene', 'clinical_variant'
    content: str
    metadata: Dict[str, Any]


class RAGIndexerTFIDF:
    """Build and manage TF-IDF search index for drug knowledge base"""

    def __init__(self):
        """Initialize RAG indexer with TF-IDF"""
        logger.info("Initializing TF-IDF based RAG indexer")

        # TF-IDF with medical/pharmaceutical domain tuning
        self.vectorizer = TfidfVectorizer(
            max_features=50000,
            ngram_range=(1, 3),  # Unigrams, bigrams, trigrams
            stop_words='english',
            min_df=2,
            max_df=0.95,
            sublinear_tf=True,  # Use log scaling
            lowercase=True
        )

        self.tfidf_matrix = None
        self.documents: List[IndexedDocument] = []
        self.doc_id_map: Dict[str, int] = {}

        # Drug name aliases for better search
        self.drug_aliases: Dict[str, List[str]] = {}

    def preprocess_text(self, text: str) -> str:
        """Preprocess text for better indexing"""
        # Convert to lowercase
        text = text.lower()

        # Normalize drug names (handle common patterns)
        text = re.sub(r'(\d+)\s*mg', r'\1mg', text)  # "500 mg" -> "500mg"
        text = re.sub(r'(\d+)\s*mcg', r'\1mcg', text)
        text = re.sub(r'(\d+)\s*ml', r'\1ml', text)

        # Remove extra whitespace
        text = re.sub(r'\s+', ' ', text).strip()

        return text

    def create_drug_documents(self, db_path: str) -> List[IndexedDocument]:
        """Create searchable documents from drug database"""
        logger.info(f"Creating drug documents from: {db_path}")
        documents = []

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT pharmgkb_id, name, generic_names, trade_names, drug_type, smiles
            FROM drugs
        ''')

        for row in cursor.fetchall():
            pharmgkb_id, name, generic_names, trade_names, drug_type, smiles = row

            generic_list = json.loads(generic_names) if generic_names else []
            trade_list = json.loads(trade_names) if trade_names else []

            # Store aliases for better search
            all_names = [name.lower()] + [g.lower() for g in generic_list] + [t.lower() for t in trade_list]
            self.drug_aliases[pharmgkb_id] = all_names

            # Create rich searchable content
            content_parts = [
                name,
                f"medication drug pharmaceutical",
                drug_type if drug_type else "",
                " ".join(generic_list[:10]),
                " ".join(trade_list[:10])
            ]

            content = self.preprocess_text(" ".join(filter(None, content_parts)))

            doc = IndexedDocument(
                doc_id=f"drug_{pharmgkb_id}",
                doc_type="drug",
                content=content,
                metadata={
                    "pharmgkb_id": pharmgkb_id,
                    "name": name,
                    "drug_type": drug_type,
                    "generic_names": generic_list[:5],
                    "trade_names": trade_list[:5]
                }
            )
            documents.append(doc)

        conn.close()
        logger.info(f"Created {len(documents)} drug documents")
        return documents

    def create_interaction_documents(self, db_path: str) -> List[IndexedDocument]:
        """Create searchable documents from drug interactions"""
        logger.info("Creating interaction documents...")
        documents = []

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT id, drug1_id, drug1_name, drug2_id, drug2_name, shared_genes,
                   interaction_type, severity, description, mechanism,
                   clinical_effects, recommendations
            FROM drug_interactions
        ''')

        for row in cursor.fetchall():
            (id_, drug1_id, drug1_name, drug2_id, drug2_name, shared_genes,
             interaction_type, severity, description, mechanism,
             clinical_effects, recommendations) = row

            genes = json.loads(shared_genes) if shared_genes else []
            effects = json.loads(clinical_effects) if clinical_effects else []
            recs = json.loads(recommendations) if recommendations else []

            # Create comprehensive searchable content
            content_parts = [
                f"{drug1_name} {drug2_name}",
                f"interaction combination {severity}",
                mechanism if mechanism else "",
                " ".join(genes[:10]),
                description if description else "",
                " ".join(effects),
                " ".join(recs)
            ]

            content = self.preprocess_text(" ".join(filter(None, content_parts)))

            doc = IndexedDocument(
                doc_id=f"interaction_{id_}",
                doc_type="interaction",
                content=content,
                metadata={
                    "id": id_,
                    "drug1_id": drug1_id,
                    "drug1_name": drug1_name,
                    "drug2_id": drug2_id,
                    "drug2_name": drug2_name,
                    "severity": severity,
                    "interaction_type": interaction_type,
                    "shared_genes": genes[:5],
                    "clinical_effects": effects,
                    "recommendations": recs
                }
            )
            documents.append(doc)

        conn.close()
        logger.info(f"Created {len(documents)} interaction documents")
        return documents

    def create_gene_documents(self, db_path: str) -> List[IndexedDocument]:
        """Create searchable documents from gene database"""
        logger.info("Creating gene documents...")
        documents = []

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT pharmgkb_id, symbol, name, ncbi_gene_id, is_vip, has_cpic_dosing_guideline
            FROM genes
            WHERE is_vip = 1 OR has_cpic_dosing_guideline = 1 OR symbol LIKE 'CYP%' OR symbol LIKE 'HLA%'
        ''')

        for row in cursor.fetchall():
            pharmgkb_id, symbol, name, ncbi_gene_id, is_vip, has_cpic = row

            content_parts = [
                symbol,
                name if name else "",
                "gene pharmacogene enzyme",
                "vip important" if is_vip else "",
                "cpic dosing guideline" if has_cpic else "",
                "metabolism cyp450" if symbol.startswith("CYP") else "",
                "hla histocompatibility" if symbol.startswith("HLA") else ""
            ]

            content = self.preprocess_text(" ".join(filter(None, content_parts)))

            doc = IndexedDocument(
                doc_id=f"gene_{pharmgkb_id}",
                doc_type="gene",
                content=content,
                metadata={
                    "pharmgkb_id": pharmgkb_id,
                    "symbol": symbol,
                    "name": name,
                    "is_vip": bool(is_vip),
                    "has_cpic_dosing_guideline": bool(has_cpic)
                }
            )
            documents.append(doc)

        conn.close()
        logger.info(f"Created {len(documents)} gene documents")
        return documents

    def create_clinical_variant_documents(self, db_path: str) -> List[IndexedDocument]:
        """Create searchable documents from clinical variants"""
        logger.info("Creating clinical variant documents...")
        documents = []

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute('''
            SELECT id, variant, gene, drug, phenotype_category, significance, evidence_level, sentence
            FROM clinical_variants
            WHERE evidence_level IN ('1A', '1B', '2A', '2B')
        ''')

        for row in cursor.fetchall():
            id_, variant, gene, drug, phenotype, significance, evidence, sentence = row

            content_parts = [
                variant if variant else "",
                gene if gene else "",
                drug if drug else "",
                phenotype if phenotype else "",
                significance if significance else "",
                "clinical variant genetic",
                sentence[:200] if sentence else ""
            ]

            content = self.preprocess_text(" ".join(filter(None, content_parts)))

            doc = IndexedDocument(
                doc_id=f"variant_{id_}",
                doc_type="clinical_variant",
                content=content,
                metadata={
                    "id": id_,
                    "variant": variant,
                    "gene": gene,
                    "drug": drug,
                    "phenotype_category": phenotype,
                    "significance": significance,
                    "evidence_level": evidence
                }
            )
            documents.append(doc)

        conn.close()
        logger.info(f"Created {len(documents)} clinical variant documents")
        return documents

    def build_index(self, documents: List[IndexedDocument]):
        """Build TF-IDF index from documents"""
        logger.info(f"Building TF-IDF index from {len(documents)} documents...")

        self.documents = documents

        # Create document ID mapping
        for i, doc in enumerate(documents):
            self.doc_id_map[doc.doc_id] = i

        # Extract content for TF-IDF
        contents = [doc.content for doc in documents]

        # Fit and transform
        self.tfidf_matrix = self.vectorizer.fit_transform(contents)

        logger.info(f"Index built with {self.tfidf_matrix.shape[0]} documents, {self.tfidf_matrix.shape[1]} features")

    def search(self, query: str, k: int = 10, doc_type: Optional[str] = None) -> List[Tuple[IndexedDocument, float]]:
        """
        Search the index for relevant documents

        Args:
            query: Search query string
            k: Number of results to return
            doc_type: Filter by document type (drug, interaction, gene, clinical_variant)

        Returns:
            List of (document, score) tuples
        """
        if self.tfidf_matrix is None:
            raise ValueError("Index not built. Call build_index first.")

        # Preprocess query
        processed_query = self.preprocess_text(query)

        # Transform query
        query_vec = self.vectorizer.transform([processed_query])

        # Calculate cosine similarity
        similarities = cosine_similarity(query_vec, self.tfidf_matrix).flatten()

        # Get top indices
        if doc_type:
            # Filter by document type first
            type_mask = np.array([doc.doc_type == doc_type for doc in self.documents])
            similarities_filtered = similarities * type_mask
            top_indices = similarities_filtered.argsort()[::-1][:k]
        else:
            top_indices = similarities.argsort()[::-1][:k]

        results = []
        for idx in top_indices:
            if similarities[idx] > 0:  # Only include non-zero similarity
                doc = self.documents[idx]
                results.append((doc, float(similarities[idx])))

        return results

    def search_drug_interactions(self, drug1: str, drug2: Optional[str] = None, k: int = 10) -> List[Tuple[IndexedDocument, float]]:
        """
        Specialized search for drug interactions

        Args:
            drug1: First drug name
            drug2: Second drug name (optional)
            k: Number of results to return

        Returns:
            List of (document, score) tuples
        """
        if drug2:
            query = f"{drug1} {drug2} interaction"
        else:
            query = f"{drug1} interaction drug"

        return self.search(query, k=k, doc_type="interaction")

    def save(self, output_dir: str):
        """Save index and documents to disk"""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        # Save everything in a single pickle file
        index_data = {
            'vectorizer': self.vectorizer,
            'tfidf_matrix': self.tfidf_matrix,
            'documents': self.documents,
            'doc_id_map': self.doc_id_map,
            'drug_aliases': self.drug_aliases
        }

        index_path = output_path / "tfidf_index.pkl"
        with open(index_path, 'wb') as f:
            pickle.dump(index_data, f)

        logger.info(f"Saved TF-IDF index to: {index_path}")

        # Also save a JSON summary
        summary = {
            'total_documents': len(self.documents),
            'vocabulary_size': len(self.vectorizer.vocabulary_) if hasattr(self.vectorizer, 'vocabulary_') else 0,
            'document_types': {
                'drug': sum(1 for d in self.documents if d.doc_type == 'drug'),
                'interaction': sum(1 for d in self.documents if d.doc_type == 'interaction'),
                'gene': sum(1 for d in self.documents if d.doc_type == 'gene'),
                'clinical_variant': sum(1 for d in self.documents if d.doc_type == 'clinical_variant')
            }
        }

        summary_path = output_path / "index_summary.json"
        with open(summary_path, 'w') as f:
            json.dump(summary, f, indent=2)

        logger.info(f"Saved index summary to: {summary_path}")

    def load(self, input_dir: str):
        """Load index from disk"""
        input_path = Path(input_dir)
        index_path = input_path / "tfidf_index.pkl"

        with open(index_path, 'rb') as f:
            data = pickle.load(f)

        self.vectorizer = data['vectorizer']
        self.tfidf_matrix = data['tfidf_matrix']
        self.documents = data['documents']
        self.doc_id_map = data['doc_id_map']
        self.drug_aliases = data['drug_aliases']

        logger.info(f"Loaded index with {len(self.documents)} documents")


def main():
    # Paths
    db_path = "/tmp/medbuddy_processed/medbuddy_knowledge.db"
    output_dir = "/tmp/medbuddy_processed/rag_index"
    final_dir = str(Path(__file__).resolve().parents[3] / "data" / "processed" / "rag_index")

    # Initialize indexer
    indexer = RAGIndexerTFIDF()

    # Create documents from all sources
    all_documents = []
    all_documents.extend(indexer.create_drug_documents(db_path))
    all_documents.extend(indexer.create_interaction_documents(db_path))
    all_documents.extend(indexer.create_gene_documents(db_path))
    all_documents.extend(indexer.create_clinical_variant_documents(db_path))

    logger.info(f"Total documents to index: {len(all_documents)}")

    # Build the index
    indexer.build_index(all_documents)

    # Save to temp directory
    indexer.save(output_dir)

    # Copy to final directory
    import shutil
    import os
    os.makedirs(final_dir, exist_ok=True)
    for filename in ['tfidf_index.pkl', 'index_summary.json']:
        src = f"{output_dir}/{filename}"
        dst = f"{final_dir}/{filename}"
        if os.path.exists(src):
            shutil.copy2(src, dst)
            logger.info(f"Copied {filename} to project directory")

    # Test the index with some sample queries
    logger.info("\n=== Testing TF-IDF RAG Index ===")

    test_queries = [
        ("warfarin blood thinner", None),
        ("metformin diabetes", "drug"),
        ("CYP2D6 metabolism", "gene"),
        ("aspirin ibuprofen interaction", "interaction"),
        ("simvastatin cholesterol", "drug"),
        ("omeprazole acid reflux", "drug")
    ]

    for query, doc_type in test_queries:
        logger.info(f"\nQuery: '{query}' (type: {doc_type or 'all'})")
        results = indexer.search(query, k=3, doc_type=doc_type)
        for doc, score in results:
            logger.info(f"  [{doc.doc_type}] Score: {score:.4f}")
            if doc.doc_type == 'drug':
                logger.info(f"    {doc.metadata.get('name', 'N/A')}")
            elif doc.doc_type == 'interaction':
                logger.info(f"    {doc.metadata.get('drug1_name', '')} + {doc.metadata.get('drug2_name', '')} ({doc.metadata.get('severity', '')})")
            elif doc.doc_type == 'gene':
                logger.info(f"    {doc.metadata.get('symbol', '')} - {doc.metadata.get('name', '')[:50]}")
            else:
                logger.info(f"    {doc.content[:80]}...")

    # Test specialized drug interaction search
    logger.info("\n=== Testing Drug Interaction Search ===")
    test_drug_pairs = [
        ("warfarin", "aspirin"),
        ("metformin", "insulin"),
        ("simvastatin", "grapefruit"),
        ("omeprazole", "clopidogrel")
    ]

    for drug1, drug2 in test_drug_pairs:
        logger.info(f"\nSearching interactions: {drug1} + {drug2}")
        results = indexer.search_drug_interactions(drug1, drug2, k=3)
        for doc, score in results[:2]:
            meta = doc.metadata
            logger.info(f"  Score: {score:.4f} - {meta.get('drug1_name', '')} + {meta.get('drug2_name', '')} ({meta.get('severity', '')})")

    print("\n=== RAG INDEX SUMMARY ===")
    print(f"Total indexed documents: {len(all_documents)}")
    print(f"Drug documents: {sum(1 for d in all_documents if d.doc_type == 'drug')}")
    print(f"Interaction documents: {sum(1 for d in all_documents if d.doc_type == 'interaction')}")
    print(f"Gene documents: {sum(1 for d in all_documents if d.doc_type == 'gene')}")
    print(f"Clinical variant documents: {sum(1 for d in all_documents if d.doc_type == 'clinical_variant')}")
    print(f"Vocabulary size: {len(indexer.vectorizer.vocabulary_)}")
    print(f"Index saved to: {final_dir}")


if __name__ == "__main__":
    main()
