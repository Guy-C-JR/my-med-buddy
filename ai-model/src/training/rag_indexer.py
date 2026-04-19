#!/usr/bin/env python3
"""
RAG Indexer for My Med Buddy
Creates FAISS vector index for semantic search over drug interactions and knowledge base
"""

import json
import sqlite3
import numpy as np
import faiss
import pickle
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from sentence_transformers import SentenceTransformer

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


class RAGIndexer:
    """Build and manage FAISS vector index for drug knowledge base"""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        """
        Initialize RAG indexer with sentence transformer model

        Args:
            model_name: HuggingFace model name for embeddings
        """
        logger.info(f"Loading embedding model: {model_name}")
        self.model = SentenceTransformer(model_name)
        self.embedding_dim = self.model.get_sentence_embedding_dimension()

        self.index: Optional[faiss.Index] = None
        self.documents: List[IndexedDocument] = []
        self.doc_id_map: Dict[str, int] = {}

        logger.info(f"Embedding dimension: {self.embedding_dim}")

    def create_drug_documents(self, db_path: str) -> List[IndexedDocument]:
        """Create searchable documents from drug database"""
        logger.info(f"Creating drug documents from: {db_path}")
        documents = []

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Index drugs
        cursor.execute('''
            SELECT pharmgkb_id, name, generic_names, trade_names, drug_type, smiles
            FROM drugs
        ''')

        for row in cursor.fetchall():
            pharmgkb_id, name, generic_names, trade_names, drug_type, smiles = row

            # Parse JSON fields
            generic_list = json.loads(generic_names) if generic_names else []
            trade_list = json.loads(trade_names) if trade_names else []

            # Create searchable content
            content_parts = [f"Drug: {name}"]
            if drug_type:
                content_parts.append(f"Type: {drug_type}")
            if generic_list:
                content_parts.append(f"Generic names: {', '.join(generic_list[:5])}")
            if trade_list:
                content_parts.append(f"Trade names: {', '.join(trade_list[:5])}")

            content = ". ".join(content_parts)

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

            # Parse JSON fields
            genes = json.loads(shared_genes) if shared_genes else []
            effects = json.loads(clinical_effects) if clinical_effects else []
            recs = json.loads(recommendations) if recommendations else []

            # Create comprehensive searchable content
            content_parts = [
                f"Drug interaction between {drug1_name} and {drug2_name}",
                f"Severity: {severity}",
                f"Mechanism: {mechanism}" if mechanism else "",
                f"Shared genes: {', '.join(genes[:5])}" if genes else "",
                description if description else ""
            ]

            content = ". ".join([p for p in content_parts if p])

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

        # Only index VIP genes or those with CPIC guidelines for relevance
        cursor.execute('''
            SELECT pharmgkb_id, symbol, name, ncbi_gene_id, is_vip, has_cpic_dosing_guideline
            FROM genes
            WHERE is_vip = 1 OR has_cpic_dosing_guideline = 1
        ''')

        for row in cursor.fetchall():
            pharmgkb_id, symbol, name, ncbi_gene_id, is_vip, has_cpic = row

            content_parts = [f"Gene: {symbol}"]
            if name:
                content_parts.append(f"Full name: {name}")
            if is_vip:
                content_parts.append("This is a VIP (Very Important Pharmacogene)")
            if has_cpic:
                content_parts.append("Has CPIC dosing guidelines")

            content = ". ".join(content_parts)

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
        ''')

        for row in cursor.fetchall():
            id_, variant, gene, drug, phenotype, significance, evidence, sentence = row

            content_parts = [f"Clinical variant: {variant}"]
            if gene:
                content_parts.append(f"Gene: {gene}")
            if drug:
                content_parts.append(f"Drug: {drug}")
            if phenotype:
                content_parts.append(f"Phenotype: {phenotype}")
            if significance:
                content_parts.append(f"Clinical significance: {significance}")
            if sentence:
                content_parts.append(sentence[:200])  # Truncate long sentences

            content = ". ".join(content_parts)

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

    def build_index(self, documents: List[IndexedDocument], batch_size: int = 1000):
        """Build FAISS index from documents"""
        logger.info(f"Building index from {len(documents)} documents...")

        self.documents = documents

        # Create document ID mapping
        for i, doc in enumerate(documents):
            self.doc_id_map[doc.doc_id] = i

        # Generate embeddings in batches
        all_embeddings = []
        contents = [doc.content for doc in documents]

        for i in range(0, len(contents), batch_size):
            batch = contents[i:i + batch_size]
            logger.info(f"Processing batch {i // batch_size + 1}/{(len(contents) + batch_size - 1) // batch_size}")
            embeddings = self.model.encode(batch, show_progress_bar=False)
            all_embeddings.append(embeddings)

        embeddings_array = np.vstack(all_embeddings).astype('float32')

        # Normalize embeddings for cosine similarity
        faiss.normalize_L2(embeddings_array)

        # Create FAISS index (using IndexFlatIP for cosine similarity after L2 normalization)
        self.index = faiss.IndexFlatIP(self.embedding_dim)
        self.index.add(embeddings_array)

        logger.info(f"Index built with {self.index.ntotal} vectors")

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
        if self.index is None:
            raise ValueError("Index not built. Call build_index first.")

        # Encode query
        query_embedding = self.model.encode([query]).astype('float32')
        faiss.normalize_L2(query_embedding)

        # Search with larger k if filtering by type
        search_k = k * 5 if doc_type else k

        distances, indices = self.index.search(query_embedding, search_k)

        results = []
        for dist, idx in zip(distances[0], indices[0]):
            if idx < len(self.documents):
                doc = self.documents[idx]
                if doc_type is None or doc.doc_type == doc_type:
                    results.append((doc, float(dist)))
                    if len(results) >= k:
                        break

        return results

    def save(self, output_dir: str):
        """Save index and documents to disk"""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        # Save FAISS index
        index_path = output_path / "faiss_index.bin"
        faiss.write_index(self.index, str(index_path))
        logger.info(f"Saved FAISS index to: {index_path}")

        # Save documents and metadata
        docs_path = output_path / "documents.pkl"
        with open(docs_path, 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                'doc_id_map': self.doc_id_map,
                'embedding_dim': self.embedding_dim
            }, f)
        logger.info(f"Saved documents to: {docs_path}")

    def load(self, input_dir: str):
        """Load index and documents from disk"""
        input_path = Path(input_dir)

        # Load FAISS index
        index_path = input_path / "faiss_index.bin"
        self.index = faiss.read_index(str(index_path))
        logger.info(f"Loaded FAISS index from: {index_path}")

        # Load documents and metadata
        docs_path = input_path / "documents.pkl"
        with open(docs_path, 'rb') as f:
            data = pickle.load(f)
            self.documents = data['documents']
            self.doc_id_map = data['doc_id_map']
            self.embedding_dim = data['embedding_dim']
        logger.info(f"Loaded {len(self.documents)} documents")


def main():
    # Paths
    db_path = "/tmp/medbuddy_processed/medbuddy_knowledge.db"
    output_dir = "/tmp/medbuddy_processed/rag_index"
    final_dir = str(Path(__file__).resolve().parents[3] / "data" / "processed" / "rag_index")

    # Initialize indexer
    indexer = RAGIndexer()

    # Create documents from all sources
    all_documents = []
    all_documents.extend(indexer.create_drug_documents(db_path))
    all_documents.extend(indexer.create_interaction_documents(db_path))
    all_documents.extend(indexer.create_gene_documents(db_path))
    all_documents.extend(indexer.create_clinical_variant_documents(db_path))

    logger.info(f"Total documents to index: {len(all_documents)}")

    # Build the index
    indexer.build_index(all_documents, batch_size=2000)

    # Save to temp directory
    indexer.save(output_dir)

    # Copy to final directory
    import shutil
    import os
    os.makedirs(final_dir, exist_ok=True)
    for filename in ['faiss_index.bin', 'documents.pkl']:
        src = f"{output_dir}/{filename}"
        dst = f"{final_dir}/{filename}"
        if os.path.exists(src):
            shutil.copy2(src, dst)
            logger.info(f"Copied {filename} to project directory")

    # Test the index with some sample queries
    logger.info("\n=== Testing RAG Index ===")

    test_queries = [
        ("warfarin blood thinner interaction", "interaction"),
        ("metformin diabetes", "drug"),
        ("CYP2D6 enzyme", "gene"),
        ("aspirin and ibuprofen", "interaction"),
        ("simvastatin cholesterol", "drug")
    ]

    for query, expected_type in test_queries:
        logger.info(f"\nQuery: '{query}'")
        results = indexer.search(query, k=3)
        for doc, score in results:
            logger.info(f"  [{doc.doc_type}] Score: {score:.3f}")
            logger.info(f"    {doc.content[:100]}...")

    print("\n=== RAG INDEX SUMMARY ===")
    print(f"Total indexed documents: {len(all_documents)}")
    print(f"Drug documents: {sum(1 for d in all_documents if d.doc_type == 'drug')}")
    print(f"Interaction documents: {sum(1 for d in all_documents if d.doc_type == 'interaction')}")
    print(f"Gene documents: {sum(1 for d in all_documents if d.doc_type == 'gene')}")
    print(f"Clinical variant documents: {sum(1 for d in all_documents if d.doc_type == 'clinical_variant')}")
    print(f"Embedding dimension: {indexer.embedding_dim}")
    print(f"Index saved to: {final_dir}")


if __name__ == "__main__":
    main()
