#!/usr/bin/env python3
"""
MedBuddy AI - Drug Interaction Assistant
Uses processed PharmGKB data for drug interaction checking
Works without external ML dependencies - designed to be enhanced with custom trained model
"""

import json
import re
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from collections import defaultdict
import os

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


@dataclass
class DrugInteraction:
    """Represents a drug-drug interaction"""
    drug1_name: str
    drug2_name: str
    severity: str
    mechanism: str
    shared_genes: List[str]
    recommendations: List[str]
    evidence_level: str


class MedBuddyAI:
    """
    MedBuddy AI Assistant for Drug Information and Interaction Checking

    This version works without sklearn/RAG - uses direct lookup from processed data.
    Designed to be enhanced with a custom trained model.
    """

    def __init__(self, data_dir: str = None, llm_backend: str = "local"):
        """
        Initialize MedBuddy AI

        Args:
            data_dir: Path to processed data directory
            llm_backend: Which LLM to use ("local", "ollama", "custom")
        """
        if data_dir is None:
            # Try to find data directory
            possible_paths = [
                Path(__file__).parent.parent.parent.parent / "data" / "processed",
                Path(__file__).resolve().parents[3] / "data" / "processed",
            ]
            for path in possible_paths:
                if path.exists():
                    data_dir = path
                    break

        if data_dir is None:
            raise ValueError("Could not find data directory. Please specify data_dir.")

        self.data_dir = Path(data_dir)
        self.llm_backend = llm_backend
        self.base_model_name = os.getenv(
            "FOUNDATION_LOCAL_BASE_MODEL",
            os.getenv("JARVIS_LOCAL_BASE_MODEL", "mistralai/Mistral-7B-Instruct-v0.2"),
        )
        self.adapter_path = os.getenv(
            "FOUNDATION_LOCAL_ADAPTER_PATH",
            os.getenv("JARVIS_LOCAL_ADAPTER_PATH", ""),
        ).strip()
        self.local_files_only = os.getenv(
            "FOUNDATION_LOCAL_FILES_ONLY",
            os.getenv("JARVIS_LOCAL_FILES_ONLY", "0"),
        ).lower() in {"1", "true", "yes", "on"}
        self.local_device_map = os.getenv(
            "FOUNDATION_LOCAL_DEVICE_MAP",
            os.getenv("JARVIS_LOCAL_DEVICE_MAP", "auto"),
        ).strip().lower()
        self.local_max_new_tokens = int(
            os.getenv(
                "FOUNDATION_LOCAL_MAX_NEW_TOKENS",
                os.getenv("JARVIS_LOCAL_MAX_NEW_TOKENS", "96"),
            )
        )
        self._hf_model = None
        self._hf_tokenizer = None
        self._hf_backend_error: Optional[str] = None
        self._hf_cache_dir: Optional[str] = None
        self._configure_hf_cache()

        # Data structures
        self.interactions_cache: Dict[str, Dict] = {}  # "drug1|drug2" -> interaction
        self.drug_index: Dict[str, List[str]] = defaultdict(list)  # drug_name -> list of interacting drugs
        self.all_drugs: set = set()  # All known drug names
        self.drug_info: Dict[str, Dict] = {}  # drug_name -> info about the drug

        # Load data
        self._load_interactions()
        self._load_drugs_json()

        if self.adapter_path:
            logger.info(
                "LoRA adapter configured for MedBuddyAI (lazy load): adapter=%s base=%s",
                self.adapter_path,
                self.base_model_name,
            )

        logger.info(f"MedBuddy AI initialized - {len(self.all_drugs)} drugs, {len(self.interactions_cache)//2} interactions")

    def _configure_hf_cache(self) -> None:
        """Prefer persistent cache location on pods to avoid quota issues on /root."""
        if os.getenv("HF_HOME"):
            self._hf_cache_dir = os.getenv("HF_HOME")
            return

        workspace_root = Path("/workspace")
        if not workspace_root.exists():
            return

        hf_home = workspace_root / "hf_cache"
        hf_home.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(hf_home)
        self._hf_cache_dir = str(hf_home)
        logger.info("HF_HOME not set; defaulting to %s", hf_home)

    def _ensure_hf_model(self) -> bool:
        """Lazy-load base model + LoRA adapter when configured."""
        if not self.adapter_path:
            return False
        if self._hf_model is not None and self._hf_tokenizer is not None:
            return True

        adapter_dir = Path(self.adapter_path)
        if not adapter_dir.exists():
            self._hf_backend_error = f"Adapter path not found: {adapter_dir}"
            logger.warning(self._hf_backend_error)
            return False

        try:
            import torch
            from peft import PeftModel
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except Exception as exc:
            self._hf_backend_error = f"Missing HF runtime deps: {exc}"
            logger.warning(self._hf_backend_error)
            return False

        try:
            tok = AutoTokenizer.from_pretrained(
                self.base_model_name,
                use_fast=True,
                trust_remote_code=True,
                local_files_only=self.local_files_only,
                cache_dir=self._hf_cache_dir,
            )
            if tok.pad_token is None:
                tok.pad_token = tok.eos_token

            has_cuda = torch.cuda.is_available()
            has_mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
            target_device: Optional[str] = None

            if has_cuda:
                is_bf16_supported = getattr(torch.cuda, "is_bf16_supported", lambda: False)()
                preferred_dtype = torch.bfloat16 if is_bf16_supported else torch.float16
                load_device_map: Any = "auto" if self.local_device_map == "auto" else self.local_device_map
                target_device = None
            elif has_mps:
                preferred_dtype = torch.float16
                if self.local_device_map in {"auto", "mps"}:
                    # Avoid transformers MPS warmup allocations from device_map dispatch.
                    load_device_map = None
                    target_device = "mps"
                elif self.local_device_map in {"cpu", "none", "off"}:
                    load_device_map = None
                    target_device = "cpu"
                else:
                    load_device_map = self.local_device_map
                    target_device = None
            else:
                preferred_dtype = torch.float32
                # On CPU-only hosts, avoid "auto" dispatch (meta+disk offload) because
                # PEFT adapter loading can fail and silently no-op on meta tensors.
                load_device_map = None if self.local_device_map in {"auto", "cpu", "none", "off"} else self.local_device_map
                target_device = "cpu"

            load_kwargs: Dict[str, Any] = {
                "trust_remote_code": True,
                "local_files_only": self.local_files_only,
                "cache_dir": self._hf_cache_dir,
                "low_cpu_mem_usage": False,
            }
            if isinstance(load_device_map, str):
                if load_device_map.strip().lower() not in {"", "none", "off", "cpu"}:
                    load_kwargs["device_map"] = load_device_map
            elif load_device_map is not None:
                load_kwargs["device_map"] = load_device_map
            logger.info(
                "HF load config: device_map=%s dtype=%s local_files_only=%s",
                load_kwargs.get("device_map", None),
                preferred_dtype,
                self.local_files_only,
            )

            # transformers>=5 prefers dtype; fallback for older stacks.
            try:
                model = AutoModelForCausalLM.from_pretrained(
                    self.base_model_name,
                    dtype=preferred_dtype,
                    **load_kwargs,
                )
            except TypeError:
                model = AutoModelForCausalLM.from_pretrained(
                    self.base_model_name,
                    torch_dtype=preferred_dtype,
                    **load_kwargs,
                )

            model = PeftModel.from_pretrained(
                model,
                str(adapter_dir),
                local_files_only=self.local_files_only,
                low_cpu_mem_usage=False,
            )
            if target_device and target_device != "cpu":
                model = model.to(target_device)
            model.eval()
            self._hf_model = model
            self._hf_tokenizer = tok
            self._hf_backend_error = None
            logger.info("Loaded HF adapter backend: %s", adapter_dir)
            return True
        except Exception as exc:
            self._hf_backend_error = str(exc)
            logger.exception("Failed loading HF adapter backend")
            self._hf_model = None
            self._hf_tokenizer = None
            return False

    def _generate_with_hf_adapter(
        self,
        prompt: str,
        do_sample: bool = True,
        temperature: float = 0.7,
        top_p: float = 0.9,
        max_new_tokens: Optional[int] = None,
    ) -> str:
        import torch

        if not self._ensure_hf_model():
            raise RuntimeError(self._hf_backend_error or "HF adapter backend unavailable.")

        assert self._hf_model is not None
        assert self._hf_tokenizer is not None
        tok = self._hf_tokenizer
        model = self._hf_model

        encoded = tok(prompt, return_tensors="pt", truncation=True, max_length=3072)
        encoded = {k: v.to(model.device) for k, v in encoded.items()}

        generate_kwargs: Dict[str, Any] = {
            "max_new_tokens": int(max_new_tokens or self.local_max_new_tokens),
            "do_sample": bool(do_sample),
            "pad_token_id": tok.eos_token_id,
            "repetition_penalty": 1.05,
        }
        if do_sample:
            generate_kwargs["temperature"] = max(float(temperature), 1e-5)
            generate_kwargs["top_p"] = float(top_p)

        with torch.no_grad():
            output_ids = model.generate(**encoded, **generate_kwargs)

        new_tokens = output_ids[0][encoded["input_ids"].shape[1]:]
        decoded = tok.decode(new_tokens, skip_special_tokens=True).strip()
        if decoded:
            return decoded

        full = tok.decode(output_ids[0], skip_special_tokens=True).strip()
        if full.startswith(prompt):
            return full[len(prompt):].strip()
        return full

    def generate(
        self,
        prompt: str,
        do_sample: bool = True,
        temperature: float = 0.7,
        top_p: float = 0.9,
        max_new_tokens: Optional[int] = None,
    ) -> str:
        """
        Gateway-facing text generation entrypoint.

        If a LoRA adapter is configured (`FOUNDATION_LOCAL_ADAPTER_PATH`), generate with the
        custom model. Otherwise, fallback to the deterministic/rule-based chat pipeline.
        """
        if self.adapter_path:
            try:
                return self._generate_with_hf_adapter(
                    prompt=prompt,
                    do_sample=do_sample,
                    temperature=temperature,
                    top_p=top_p,
                    max_new_tokens=max_new_tokens,
                )
            except Exception as exc:
                logger.warning("HF adapter generation failed, falling back to rule-based chat: %s", exc)

        return self.chat(prompt)

    def _load_interactions(self):
        """Load drug interactions from JSON"""
        interactions_path = self.data_dir / "drug_interactions.json"

        if not interactions_path.exists():
            logger.error(f"Interactions file not found: {interactions_path}")
            return

        try:
            with open(interactions_path, 'r') as f:
                interactions = json.load(f)

            loaded_count = 0
            skipped_count = 0
            for interaction in interactions:
                normalized = self._normalize_interaction_record(interaction)
                if not normalized:
                    skipped_count += 1
                    continue

                drug1 = normalized['drug1_name'].lower().strip()
                drug2 = normalized['drug2_name'].lower().strip()

                # Store interaction both ways
                key1 = f"{drug1}|{drug2}"
                key2 = f"{drug2}|{drug1}"
                self.interactions_cache[key1] = normalized
                self.interactions_cache[key2] = normalized

                # Build drug index
                self.drug_index[drug1].append(drug2)
                self.drug_index[drug2].append(drug1)

                # Track all drugs
                self.all_drugs.add(drug1)
                self.all_drugs.add(drug2)
                loaded_count += 1

            logger.info(f"Loaded {loaded_count} interactions (skipped {skipped_count})")

        except Exception as e:
            logger.error(f"Failed to load interactions: {e}")

    def _normalize_interaction_record(self, interaction: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Normalize interaction payloads from different source schemas.

        Expected canonical schema:
        {
            "drug1_name": str,
            "drug2_name": str,
            "severity": str,
            "mechanism": str,
            "shared_genes": list[str],
            "recommendations": list[str],
            "evidence_level": str,
            "interaction_type": str
        }
        """
        if not isinstance(interaction, dict):
            return None

        drug1_name = self._extract_drug_name(
            interaction.get('drug1_name')
            or interaction.get('drug1')
            or interaction.get('drug_a')
        )
        drug2_name = self._extract_drug_name(
            interaction.get('drug2_name')
            or interaction.get('drug2')
            or interaction.get('drug_b')
        )

        if not drug1_name or not drug2_name:
            return None

        severity = str(interaction.get('severity') or 'moderate').lower().strip()
        if severity not in {'major', 'moderate', 'minor', 'contraindicated'}:
            severity = 'moderate'

        mechanism = str(
            interaction.get('mechanism')
            or interaction.get('description')
            or interaction.get('interaction')
            or 'Unknown mechanism'
        ).strip()

        interaction_type = str(
            interaction.get('interaction_type')
            or interaction.get('type')
            or interaction.get('category')
            or 'Unknown'
        ).strip()

        evidence_level = str(
            interaction.get('evidence_level')
            or interaction.get('evidence')
            or interaction.get('level')
            or 'Unknown'
        ).strip()

        shared_genes_raw = interaction.get('shared_genes') or interaction.get('genes') or []
        if isinstance(shared_genes_raw, list):
            shared_genes = [str(g).strip() for g in shared_genes_raw if str(g).strip()]
        elif isinstance(shared_genes_raw, str):
            shared_genes = [g.strip() for g in shared_genes_raw.split(',') if g.strip()]
        else:
            shared_genes = []

        rec_raw = (
            interaction.get('recommendations')
            or interaction.get('recommendation')
            or interaction.get('management')
            or interaction.get('guidance')
            or []
        )
        if isinstance(rec_raw, list):
            recommendations = [str(r).strip() for r in rec_raw if str(r).strip()]
        elif isinstance(rec_raw, str):
            recommendations = [rec_raw.strip()] if rec_raw.strip() else []
        else:
            recommendations = []

        if not recommendations:
            if severity == 'major':
                recommendations = ["Avoid combining these medications without clinician/pharmacist guidance."]
            elif severity == 'moderate':
                recommendations = ["Monitor for interaction symptoms and confirm with clinician/pharmacist."]
            else:
                recommendations = ["Use caution and consult clinician/pharmacist if symptoms appear."]

        return {
            'drug1_name': drug1_name,
            'drug2_name': drug2_name,
            'severity': severity,
            'mechanism': mechanism,
            'shared_genes': shared_genes,
            'recommendations': recommendations,
            'evidence_level': evidence_level,
            'interaction_type': interaction_type,
        }

    @staticmethod
    def _extract_drug_name(value: Any) -> str:
        """Extract drug name from string or object payload."""
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            for key in ('name', 'drug_name', 'generic_name', 'display'):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
        return ""

    def _load_drugs_json(self):
        """Load drug information from drugs.json"""
        drugs_path = self.data_dir / "drugs.json"

        if not drugs_path.exists():
            logger.warning(f"Drugs file not found: {drugs_path}")
            return

        try:
            with open(drugs_path, 'r') as f:
                drugs = json.load(f)

            for drug in drugs:
                name = drug.get('name', '').lower().strip()
                if name:
                    self.drug_info[name] = drug
                    self.all_drugs.add(name)

                    # Also index by generic names
                    for gname in drug.get('generic_names', []):
                        gname_lower = gname.lower().strip()
                        self.drug_info[gname_lower] = drug
                        self.all_drugs.add(gname_lower)

            logger.info(f"Loaded {len(drugs)} drug records")

        except Exception as e:
            logger.error(f"Failed to load drugs: {e}")

    def _normalize_drug_name(self, name: str) -> str:
        """Normalize a drug name for lookup"""
        return name.lower().strip().replace('"', '').replace("'", "")

    def _find_drug(self, query: str) -> Optional[str]:
        """Find a drug name in our database from a query string"""
        query_norm = self._normalize_drug_name(query)

        # Direct match
        if query_norm in self.all_drugs:
            return query_norm

        # Partial match
        for drug in self.all_drugs:
            if query_norm in drug or drug in query_norm:
                return drug

        return None

    def _extract_drug_names(self, text: str) -> List[str]:
        """Extract potential drug names from text"""
        text_norm = self._normalize_drug_name(text)

        # Remove common words
        stop_words = {
            'what', 'is', 'the', 'a', 'an', 'tell', 'me', 'about', 'can', 'i',
            'take', 'with', 'and', 'or', 'interaction', 'between', 'drug',
            'medication', 'medicine', 'pill', 'tablet', 'capsule', 'does',
            'there', 'any', 'are', 'interactions', 'check', 'my', 'medications'
        }

        words = text_norm.split()
        potential_drugs = []

        for word in words:
            word = word.strip('?.,!:;')
            if len(word) > 2 and word not in stop_words:
                found = self._find_drug(word)
                if found:
                    potential_drugs.append(found)

        return list(set(potential_drugs))

    def check_interaction(self, drug1: str, drug2: str) -> Optional[DrugInteraction]:
        """Check for interaction between two drugs"""
        d1 = self._normalize_drug_name(drug1)
        d2 = self._normalize_drug_name(drug2)

        # Try direct lookup
        key = f"{d1}|{d2}"
        if key in self.interactions_cache:
            data = self.interactions_cache[key]
            return DrugInteraction(
                drug1_name=data['drug1_name'],
                drug2_name=data['drug2_name'],
                severity=data['severity'],
                mechanism=data.get('mechanism', 'Unknown mechanism'),
                shared_genes=data.get('shared_genes', []),
                recommendations=data.get('recommendations', []),
                evidence_level=data.get('evidence_level', 'Unknown')
            )

        # Try to find partial matches
        d1_match = self._find_drug(d1)
        d2_match = self._find_drug(d2)

        if d1_match and d2_match:
            key = f"{d1_match}|{d2_match}"
            if key in self.interactions_cache:
                data = self.interactions_cache[key]
                return DrugInteraction(
                    drug1_name=data['drug1_name'],
                    drug2_name=data['drug2_name'],
                    severity=data['severity'],
                    mechanism=data.get('mechanism', 'Unknown mechanism'),
                    shared_genes=data.get('shared_genes', []),
                    recommendations=data.get('recommendations', []),
                    evidence_level=data.get('evidence_level', 'Unknown')
                )

        return None

    def check_multiple_interactions(self, medications: List[str]) -> List[DrugInteraction]:
        """Check interactions between multiple medications"""
        interactions = []

        # Normalize all medication names
        meds = [self._normalize_drug_name(m) for m in medications]

        # Check all pairs
        for i, drug1 in enumerate(meds):
            for drug2 in meds[i+1:]:
                interaction = self.check_interaction(drug1, drug2)
                if interaction:
                    interactions.append(interaction)

        # Sort by severity
        severity_order = {'major': 0, 'moderate': 1, 'minor': 2}
        interactions.sort(key=lambda x: severity_order.get(x.severity, 3))

        return interactions

    def get_drug_info(self, drug_name: str) -> Optional[Dict]:
        """Get information about a drug"""
        name = self._normalize_drug_name(drug_name)

        # Direct lookup
        if name in self.drug_info:
            return self.drug_info[name]

        # Find matching drug
        found = self._find_drug(name)
        if found and found in self.drug_info:
            return self.drug_info[found]

        return None

    def get_drug_interactions_list(self, drug_name: str, limit: int = 10) -> List[Dict]:
        """Get list of drugs that interact with a given drug"""
        name = self._normalize_drug_name(drug_name)
        found = self._find_drug(name)

        if not found:
            return []

        interacting_drugs = self.drug_index.get(found, [])

        # Get details for top interactions
        results = []
        severity_order = {'major': 0, 'moderate': 1, 'minor': 2}

        for other_drug in interacting_drugs[:limit*3]:  # Get more to sort
            key = f"{found}|{other_drug}"
            if key in self.interactions_cache:
                data = self.interactions_cache[key]
                results.append({
                    'drug': data['drug2_name'] if data['drug1_name'].lower() == found else data['drug1_name'],
                    'severity': data['severity'],
                    'mechanism': data.get('mechanism', '')[:100]
                })

        # Sort by severity and limit
        results.sort(key=lambda x: severity_order.get(x['severity'], 3))
        return results[:limit]

    def _format_interaction_response(self, interaction: DrugInteraction) -> str:
        """Format an interaction as a readable response"""
        severity_emoji = {'major': '🔴', 'moderate': '🟡', 'minor': '🟢'}
        emoji = severity_emoji.get(interaction.severity, '⚪')

        response = f"""
{emoji} **Drug Interaction Alert: {interaction.severity.upper()}**

**Drugs:** {interaction.drug1_name} + {interaction.drug2_name}

**Mechanism:** {interaction.mechanism}

**Shared Genes:** {', '.join(interaction.shared_genes[:5]) if interaction.shared_genes else 'N/A'}

**Evidence Level:** {interaction.evidence_level}
"""
        if interaction.recommendations:
            response += "\n**Recommendations:**\n"
            for rec in interaction.recommendations[:3]:
                response += f"  • {rec}\n"

        response += "\n⚠️ Always consult your healthcare provider before making changes to your medications."

        return response.strip()

    def _format_drug_info_response(self, drug_name: str, info: Dict) -> str:
        """Format drug info as a readable response"""
        name = info.get('name', drug_name)
        drug_type = info.get('type', info.get('drug_type', 'medication'))
        generic_names = info.get('generic_names', [])
        trade_names = info.get('trade_names', [])

        response = f"""
💊 **{name}**

**Type:** {drug_type if drug_type else 'Pharmaceutical compound'}
"""

        if generic_names:
            response += f"\n**Generic Names:** {', '.join(generic_names[:5])}"

        if trade_names:
            response += f"\n**Trade Names:** {', '.join(trade_names[:5])}"

        # Get interactions summary
        interactions = self.get_drug_interactions_list(drug_name, limit=5)
        if interactions:
            response += f"\n\n**Known Interactions ({len(self.drug_index.get(drug_name.lower(), []))} total):**"
            for i in interactions[:5]:
                sev_emoji = {'major': '🔴', 'moderate': '🟡', 'minor': '🟢'}.get(i['severity'], '⚪')
                response += f"\n  {sev_emoji} {i['drug']} ({i['severity']})"

        response += "\n\n⚠️ This is educational information only. Consult your healthcare provider for medical advice."

        return response.strip()

    def chat(self, message: str) -> str:
        """Main chat interface"""
        message_lower = message.lower().strip()

        # Check for multi-drug interaction check
        if 'medications:' in message_lower or 'check my' in message_lower:
            if ':' in message:
                drugs_part = message.split(':')[1]
            else:
                drugs_part = message_lower.replace('check my', '').replace('medications', '')

            drugs = [d.strip() for d in drugs_part.replace(' and ', ',').split(',') if d.strip()]

            if len(drugs) >= 2:
                interactions = self.check_multiple_interactions(drugs)
                if interactions:
                    response = f"Found {len(interactions)} potential interactions:\n"
                    for interaction in interactions:
                        response += "\n" + self._format_interaction_response(interaction) + "\n" + "-"*40
                    return response
                else:
                    return "✅ No significant interactions found between these medications in our database."

        # Check for interaction query
        interaction_keywords = ['interaction', 'interact', 'combine', 'together', 'mix', 'take with']
        is_interaction_query = any(kw in message_lower for kw in interaction_keywords)

        if is_interaction_query:
            drugs = self._extract_drug_names(message)
            if len(drugs) >= 2:
                interaction = self.check_interaction(drugs[0], drugs[1])
                if interaction:
                    return self._format_interaction_response(interaction)
                else:
                    return f"No interaction data found between {drugs[0]} and {drugs[1]} in our database. This doesn't mean it's safe - please consult your healthcare provider."

        # Check for drug info query
        info_keywords = ['tell me about', 'what is', 'info on', 'information about', 'describe']
        is_info_query = any(kw in message_lower for kw in info_keywords)

        if is_info_query:
            drugs = self._extract_drug_names(message)
            if drugs:
                info = self.get_drug_info(drugs[0])
                if info:
                    return self._format_drug_info_response(drugs[0], info)
                else:
                    # Even without full info, show interactions
                    interactions = self.get_drug_interactions_list(drugs[0], limit=5)
                    if interactions:
                        response = f"💊 **{drugs[0].title()}**\n\nI don't have detailed info, but I found these interactions:\n"
                        for i in interactions[:5]:
                            sev_emoji = {'major': '🔴', 'moderate': '🟡', 'minor': '🟢'}.get(i['severity'], '⚪')
                            response += f"\n  {sev_emoji} {i['drug']} ({i['severity']})"
                        return response
                    return f"I don't have information about '{drugs[0]}' in my database."

        # Try to extract any drug and show info
        drugs = self._extract_drug_names(message)
        if drugs:
            # Single drug - show info
            if len(drugs) == 1:
                info = self.get_drug_info(drugs[0])
                if info:
                    return self._format_drug_info_response(drugs[0], info)
                interactions = self.get_drug_interactions_list(drugs[0], limit=5)
                if interactions:
                    response = f"💊 **{drugs[0].title()}** - Found in interaction database:\n"
                    for i in interactions[:5]:
                        sev_emoji = {'major': '🔴', 'moderate': '🟡', 'minor': '🟢'}.get(i['severity'], '⚪')
                        response += f"\n  {sev_emoji} Interacts with {i['drug']} ({i['severity']})"
                    response += "\n\nAsk about specific interactions like: 'interaction between X and Y'"
                    return response

            # Multiple drugs - check interactions
            if len(drugs) >= 2:
                interaction = self.check_interaction(drugs[0], drugs[1])
                if interaction:
                    return self._format_interaction_response(interaction)

        # Default response
        return """I can help you with:

• **Drug interactions** - "Is there an interaction between warfarin and aspirin?"
• **Drug information** - "Tell me about metformin"
• **Multiple medications** - "Check my medications: warfarin, metformin, simvastatin"

Please try one of these formats, or check your drug name spelling."""


def interactive_demo():
    """Run interactive demo"""
    print("\n" + "="*60)
    print("  🏥 MedBuddy AI - Drug Interaction Assistant")
    print("="*60)
    print("\nInitializing...")

    # Find data directory
    possible_paths = [
        Path(__file__).resolve().parents[3] / "data" / "processed",
        Path(__file__).parent.parent.parent.parent / "data" / "processed",
    ]

    data_dir = None
    for path in possible_paths:
        if path.exists() and (path / "drug_interactions.json").exists():
            data_dir = path
            break

    if not data_dir:
        print("❌ Error: Could not find data directory with drug_interactions.json")
        print("Expected locations:")
        for p in possible_paths:
            print(f"  - {p}")
        return

    try:
        ai = MedBuddyAI(data_dir=str(data_dir), llm_backend="local")
    except Exception as e:
        print(f"❌ Error initializing: {e}")
        return

    print(f"\n✅ MedBuddy AI Ready!")
    print(f"   📊 Loaded {len(ai.all_drugs)} drugs")
    print(f"   🔗 Loaded {len(ai.interactions_cache)//2} interactions")

    print("\n" + "-"*60)
    print("Try these commands:")
    print("  • 'interaction between warfarin and aspirin'")
    print("  • 'tell me about metformin'")
    print("  • 'check my medications: warfarin, aspirin, omeprazole'")
    print("  • 'quit' to exit")
    print("-"*60 + "\n")

    while True:
        try:
            user_input = input("You: ").strip()

            if not user_input:
                continue

            if user_input.lower() in ['quit', 'exit', 'q']:
                print("\n👋 Goodbye! Stay healthy!")
                break

            response = ai.chat(user_input)
            print(f"\n🤖 MedBuddy: {response}\n")

        except KeyboardInterrupt:
            print("\n\n👋 Goodbye!")
            break
        except Exception as e:
            print(f"\n❌ Error: {e}\n")


if __name__ == "__main__":
    interactive_demo()
