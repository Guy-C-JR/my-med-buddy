"""
MedBuddy RAG System - Retrieval Augmented Generation for Drug Information
Integrates drug databases (DrugBank, PharmGKB, FDA) for accurate medical responses.
"""

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Any
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn


@dataclass
class DrugDocument:
    """Represents a drug information document."""
    drug_id: str
    drug_name: str
    generic_name: str
    brand_names: List[str]
    drug_class: str
    mechanism_of_action: str
    indications: List[str]
    contraindications: List[str]
    side_effects: List[Dict[str, str]]  # {effect: severity}
    drug_interactions: List[Dict[str, Any]]  # DDI information
    dosage_forms: List[str]
    dosage_info: Dict[str, str]
    warnings: List[str]
    source: str  # drugbank, pharmgkb, fda, etc.
    embedding: Optional[np.ndarray] = None


@dataclass
class DDIResult:
    """Drug-Drug Interaction result."""
    drug_a: str
    drug_b: str
    severity: str  # major, moderate, minor
    description: str
    mechanism: str
    clinical_effects: str
    management: str
    source: str
    confidence_score: float


class DrugEmbeddingModel(nn.Module):
    """
    Specialized embedding model for drug information.
    Creates dense vector representations of drug documents.
    """

    def __init__(
        self,
        vocab_size: int = 50000,
        embedding_dim: int = 768,
        hidden_dim: int = 1024,
        num_layers: int = 6,
        num_heads: int = 12,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.embedding_dim = embedding_dim

        self.token_embedding = nn.Embedding(vocab_size, embedding_dim)
        self.position_embedding = nn.Embedding(512, embedding_dim)

        encoder_layer = nn.TransformerEncoderLayer(
            d_model=embedding_dim,
            nhead=num_heads,
            dim_feedforward=hidden_dim,
            dropout=dropout,
            batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)

        self.pooler = nn.Sequential(
            nn.Linear(embedding_dim, embedding_dim),
            nn.Tanh(),
        )

    def forward(
        self,
        input_ids: torch.LongTensor,
        attention_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Generate embeddings for drug text.

        Args:
            input_ids: Token IDs [batch, seq_len]
            attention_mask: Attention mask [batch, seq_len]

        Returns:
            Embeddings [batch, embedding_dim]
        """
        batch_size, seq_len = input_ids.shape

        # Token + position embeddings
        positions = torch.arange(seq_len, device=input_ids.device).unsqueeze(0)
        embeddings = self.token_embedding(input_ids) + self.position_embedding(positions)

        # Transformer encoding
        if attention_mask is not None:
            # Convert to transformer mask format (True = ignore)
            src_key_padding_mask = ~attention_mask.bool()
        else:
            src_key_padding_mask = None

        encoded = self.encoder(embeddings, src_key_padding_mask=src_key_padding_mask)

        # Mean pooling over sequence
        if attention_mask is not None:
            mask_expanded = attention_mask.unsqueeze(-1).expand(encoded.size()).float()
            sum_embeddings = torch.sum(encoded * mask_expanded, dim=1)
            sum_mask = mask_expanded.sum(dim=1).clamp(min=1e-9)
            pooled = sum_embeddings / sum_mask
        else:
            pooled = encoded.mean(dim=1)

        return self.pooler(pooled)


class VectorIndex:
    """
    Vector similarity search index using FAISS.
    Stores and retrieves drug document embeddings.
    """

    def __init__(self, embedding_dim: int = 768, index_type: str = "IVF"):
        self.embedding_dim = embedding_dim
        self.index_type = index_type
        self.index = None
        self.documents: List[DrugDocument] = []
        self.id_to_idx: Dict[str, int] = {}

        # Import FAISS (lazy import to handle optional dependency)
        try:
            import faiss
            self.faiss = faiss
        except ImportError:
            self.faiss = None
            print("Warning: FAISS not installed. Using numpy for vector search.")

    def build_index(self, embeddings: np.ndarray, documents: List[DrugDocument]):
        """
        Build the vector index from embeddings.

        Args:
            embeddings: Document embeddings [num_docs, embedding_dim]
            documents: List of drug documents
        """
        self.documents = documents
        self.id_to_idx = {doc.drug_id: idx for idx, doc in enumerate(documents)}

        if self.faiss is not None:
            # Normalize embeddings for cosine similarity
            faiss.normalize_L2(embeddings)

            if self.index_type == "IVF":
                # IVF index for large-scale search
                nlist = min(100, len(documents) // 10)
                quantizer = self.faiss.IndexFlatIP(self.embedding_dim)
                self.index = self.faiss.IndexIVFFlat(
                    quantizer, self.embedding_dim, nlist, self.faiss.METRIC_INNER_PRODUCT
                )
                self.index.train(embeddings)
            else:
                # Flat index for exact search
                self.index = self.faiss.IndexFlatIP(self.embedding_dim)

            self.index.add(embeddings)
        else:
            # Fallback to numpy
            self.embeddings = embeddings / np.linalg.norm(embeddings, axis=1, keepdims=True)

    def search(
        self,
        query_embedding: np.ndarray,
        top_k: int = 5,
        threshold: float = 0.0,
    ) -> List[Tuple[DrugDocument, float]]:
        """
        Search for similar documents.

        Args:
            query_embedding: Query vector [embedding_dim] or [1, embedding_dim]
            top_k: Number of results to return
            threshold: Minimum similarity score

        Returns:
            List of (document, score) tuples
        """
        if query_embedding.ndim == 1:
            query_embedding = query_embedding.reshape(1, -1)

        query_embedding = query_embedding.astype(np.float32)

        if self.faiss is not None:
            self.faiss.normalize_L2(query_embedding)
            scores, indices = self.index.search(query_embedding, top_k)
            results = [
                (self.documents[idx], score)
                for idx, score in zip(indices[0], scores[0])
                if score >= threshold and idx >= 0
            ]
        else:
            # Numpy fallback
            query_norm = query_embedding / np.linalg.norm(query_embedding)
            scores = np.dot(self.embeddings, query_norm.T).flatten()
            top_indices = np.argsort(scores)[::-1][:top_k]
            results = [
                (self.documents[idx], scores[idx])
                for idx in top_indices
                if scores[idx] >= threshold
            ]

        return results

    def save(self, path: str):
        """Save the index and documents to disk."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)

        if self.faiss is not None and self.index is not None:
            self.faiss.write_index(self.index, str(path / "index.faiss"))

        # Save documents as JSON
        docs_data = [
            {
                "drug_id": doc.drug_id,
                "drug_name": doc.drug_name,
                "generic_name": doc.generic_name,
                "brand_names": doc.brand_names,
                "drug_class": doc.drug_class,
                "mechanism_of_action": doc.mechanism_of_action,
                "indications": doc.indications,
                "contraindications": doc.contraindications,
                "side_effects": doc.side_effects,
                "drug_interactions": doc.drug_interactions,
                "dosage_forms": doc.dosage_forms,
                "dosage_info": doc.dosage_info,
                "warnings": doc.warnings,
                "source": doc.source,
            }
            for doc in self.documents
        ]
        with open(path / "documents.json", "w") as f:
            json.dump(docs_data, f)

    def load(self, path: str):
        """Load the index and documents from disk."""
        path = Path(path)

        if self.faiss is not None and (path / "index.faiss").exists():
            self.index = self.faiss.read_index(str(path / "index.faiss"))

        with open(path / "documents.json") as f:
            docs_data = json.load(f)

        self.documents = [
            DrugDocument(
                drug_id=d["drug_id"],
                drug_name=d["drug_name"],
                generic_name=d["generic_name"],
                brand_names=d["brand_names"],
                drug_class=d["drug_class"],
                mechanism_of_action=d["mechanism_of_action"],
                indications=d["indications"],
                contraindications=d["contraindications"],
                side_effects=d["side_effects"],
                drug_interactions=d["drug_interactions"],
                dosage_forms=d["dosage_forms"],
                dosage_info=d["dosage_info"],
                warnings=d["warnings"],
                source=d["source"],
            )
            for d in docs_data
        ]
        self.id_to_idx = {doc.drug_id: idx for idx, doc in enumerate(self.documents)}


class DDIChecker:
    """
    Drug-Drug Interaction Checker.
    Identifies potential interactions between medications.
    """

    def __init__(self, ddi_database_path: Optional[str] = None):
        self.interactions: Dict[Tuple[str, str], DDIResult] = {}
        self.drug_name_to_id: Dict[str, str] = {}

        if ddi_database_path:
            self.load_database(ddi_database_path)

    def load_database(self, path: str):
        """Load DDI database from JSON file."""
        with open(path) as f:
            data = json.load(f)

        for item in data.get("interactions", []):
            key = (item["drug_a_id"], item["drug_b_id"])
            self.interactions[key] = DDIResult(
                drug_a=item["drug_a"],
                drug_b=item["drug_b"],
                severity=item["severity"],
                description=item["description"],
                mechanism=item["mechanism"],
                clinical_effects=item["clinical_effects"],
                management=item["management"],
                source=item["source"],
                confidence_score=item.get("confidence", 1.0),
            )
            # Add reverse mapping
            key_rev = (item["drug_b_id"], item["drug_a_id"])
            self.interactions[key_rev] = self.interactions[key]

        for drug in data.get("drugs", []):
            self.drug_name_to_id[drug["name"].lower()] = drug["id"]
            for alias in drug.get("aliases", []):
                self.drug_name_to_id[alias.lower()] = drug["id"]

    def check_interaction(
        self,
        drug_a: str,
        drug_b: str,
    ) -> Optional[DDIResult]:
        """
        Check for interaction between two drugs.

        Args:
            drug_a: First drug name or ID
            drug_b: Second drug name or ID

        Returns:
            DDIResult if interaction found, None otherwise
        """
        # Resolve drug names to IDs
        drug_a_id = self.drug_name_to_id.get(drug_a.lower(), drug_a)
        drug_b_id = self.drug_name_to_id.get(drug_b.lower(), drug_b)

        # Look up interaction
        key = (drug_a_id, drug_b_id)
        return self.interactions.get(key)

    def check_all_interactions(
        self,
        drug_list: List[str],
    ) -> List[DDIResult]:
        """
        Check for all interactions among a list of drugs.

        Args:
            drug_list: List of drug names or IDs

        Returns:
            List of all DDIResults found
        """
        results = []
        seen = set()

        for i, drug_a in enumerate(drug_list):
            for drug_b in drug_list[i + 1:]:
                result = self.check_interaction(drug_a, drug_b)
                if result:
                    key = tuple(sorted([drug_a, drug_b]))
                    if key not in seen:
                        results.append(result)
                        seen.add(key)

        # Sort by severity
        severity_order = {"major": 0, "moderate": 1, "minor": 2}
        results.sort(key=lambda x: severity_order.get(x.severity, 3))

        return results


class RAGEngine:
    """
    Main RAG Engine for MedBuddy.
    Retrieves relevant drug information and generates context for the LLM.
    """

    def __init__(
        self,
        embedding_model: DrugEmbeddingModel,
        vector_index: VectorIndex,
        ddi_checker: DDIChecker,
        device: str = "cuda" if torch.cuda.is_available() else "cpu",
    ):
        self.embedding_model = embedding_model.to(device)
        self.vector_index = vector_index
        self.ddi_checker = ddi_checker
        self.device = device

        self.embedding_model.eval()

    def encode_query(self, query: str, tokenizer) -> np.ndarray:
        """Encode a text query into an embedding."""
        inputs = tokenizer(
            query,
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="pt",
        ).to(self.device)

        with torch.no_grad():
            embedding = self.embedding_model(
                inputs["input_ids"],
                inputs.get("attention_mask"),
            )

        return embedding.cpu().numpy()

    def retrieve(
        self,
        query: str,
        tokenizer,
        top_k: int = 5,
        threshold: float = 0.5,
    ) -> List[Tuple[DrugDocument, float]]:
        """
        Retrieve relevant drug documents for a query.

        Args:
            query: Natural language query
            tokenizer: Tokenizer for encoding
            top_k: Number of documents to retrieve
            threshold: Minimum similarity threshold

        Returns:
            List of (document, score) tuples
        """
        query_embedding = self.encode_query(query, tokenizer)
        return self.vector_index.search(query_embedding, top_k, threshold)

    def generate_context(
        self,
        query: str,
        tokenizer,
        user_medications: Optional[List[str]] = None,
        top_k: int = 5,
    ) -> Dict[str, Any]:
        """
        Generate full context for the LLM including retrieved documents and DDI analysis.

        Args:
            query: User's question
            tokenizer: Tokenizer for encoding
            user_medications: List of user's current medications
            top_k: Number of documents to retrieve

        Returns:
            Context dictionary with drug info and DDI warnings
        """
        # Retrieve relevant documents
        retrieved_docs = self.retrieve(query, tokenizer, top_k)

        # Format drug information
        drug_context = []
        for doc, score in retrieved_docs:
            drug_info = {
                "name": doc.drug_name,
                "generic_name": doc.generic_name,
                "class": doc.drug_class,
                "mechanism": doc.mechanism_of_action,
                "indications": doc.indications[:5],  # Limit for context
                "side_effects": doc.side_effects[:10],
                "warnings": doc.warnings[:5],
                "relevance_score": float(score),
            }
            drug_context.append(drug_info)

        # Check for DDIs if user has medications
        ddi_warnings = []
        if user_medications:
            # Check interactions among user's medications
            ddi_results = self.ddi_checker.check_all_interactions(user_medications)
            for ddi in ddi_results:
                ddi_warnings.append({
                    "drugs": [ddi.drug_a, ddi.drug_b],
                    "severity": ddi.severity,
                    "description": ddi.description,
                    "management": ddi.management,
                })

            # Check interactions with retrieved drugs
            for doc, _ in retrieved_docs:
                for user_med in user_medications:
                    ddi_result = self.ddi_checker.check_interaction(doc.drug_name, user_med)
                    if ddi_result:
                        ddi_warnings.append({
                            "drugs": [ddi_result.drug_a, ddi_result.drug_b],
                            "severity": ddi_result.severity,
                            "description": ddi_result.description,
                            "management": ddi_result.management,
                            "query_related": True,
                        })

        return {
            "query": query,
            "retrieved_drugs": drug_context,
            "ddi_warnings": ddi_warnings,
            "user_medications": user_medications or [],
        }

    def format_context_for_prompt(self, context: Dict[str, Any]) -> str:
        """
        Format the context dictionary into a text prompt for the LLM.

        Args:
            context: Context dictionary from generate_context()

        Returns:
            Formatted text string
        """
        parts = []

        # Add retrieved drug information
        if context["retrieved_drugs"]:
            parts.append("=== Relevant Drug Information ===")
            for drug in context["retrieved_drugs"]:
                parts.append(f"\nDrug: {drug['name']} ({drug['generic_name']})")
                parts.append(f"Class: {drug['class']}")
                parts.append(f"Mechanism: {drug['mechanism']}")
                if drug['indications']:
                    parts.append(f"Uses: {', '.join(drug['indications'])}")
                if drug['side_effects']:
                    effects = [f"{e['effect']} ({e.get('severity', 'unknown')})"
                               for e in drug['side_effects'][:5]]
                    parts.append(f"Side Effects: {', '.join(effects)}")

        # Add DDI warnings
        if context["ddi_warnings"]:
            parts.append("\n=== DRUG INTERACTION WARNINGS ===")
            for warning in context["ddi_warnings"]:
                severity_marker = "⚠️" if warning["severity"] == "moderate" else "🚨"
                if warning["severity"] == "minor":
                    severity_marker = "ℹ️"
                parts.append(f"\n{severity_marker} {warning['severity'].upper()}: "
                           f"{warning['drugs'][0]} + {warning['drugs'][1]}")
                parts.append(f"   {warning['description']}")
                parts.append(f"   Management: {warning['management']}")

        # Add user medication context
        if context["user_medications"]:
            parts.append(f"\n=== Patient's Current Medications ===")
            parts.append(", ".join(context["user_medications"]))

        return "\n".join(parts)


def create_rag_engine(
    embedding_model_path: Optional[str] = None,
    index_path: Optional[str] = None,
    ddi_database_path: Optional[str] = None,
    device: str = "cuda" if torch.cuda.is_available() else "cpu",
) -> RAGEngine:
    """
    Factory function to create a RAG engine.

    Args:
        embedding_model_path: Path to embedding model weights
        index_path: Path to vector index
        ddi_database_path: Path to DDI database
        device: Device to run on

    Returns:
        Configured RAGEngine instance
    """
    # Create embedding model
    embedding_model = DrugEmbeddingModel()
    if embedding_model_path and os.path.exists(embedding_model_path):
        embedding_model.load_state_dict(torch.load(embedding_model_path, map_location=device))

    # Create vector index
    vector_index = VectorIndex()
    if index_path and os.path.exists(index_path):
        vector_index.load(index_path)

    # Create DDI checker
    ddi_checker = DDIChecker(ddi_database_path)

    return RAGEngine(embedding_model, vector_index, ddi_checker, device)
