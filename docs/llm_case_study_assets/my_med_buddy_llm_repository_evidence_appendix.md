# My Med Buddy LLM Repository Evidence Appendix

This appendix ties the strongest LLM-focused claims to concrete repository evidence.

## 1. Round 2 dataset redesign and Alpaca-format generation
- Evidence:
  - `round2_training/generate_pipeline.py:3`
  - `round2_training/generate_pipeline.py:5`
  - `round2_training/generate_pipeline.py:39`
  - `round2_training/generate_pipeline.py:84`
- What it shows:
  - The Round 2 pipeline explicitly generates Alpaca-style instruction/output training rows from CPIC, PharmGKB, and PubMed-oriented sources.

## 2. Seed dataset breadth across medication-safety domains
- Evidence:
  - `round2_training/data/seed_dataset_part1_cyp2d6.jsonl`
  - `round2_training/data/seed_dataset_part2_cyp2c19.jsonl`
  - `round2_training/data/seed_dataset_part3_warfarin.jsonl`
  - `round2_training/data/seed_dataset_part7_ddi_general.jsonl`
  - `round2_training/data/seed_dataset_part10_refusal_safety.jsonl`
  - `round2_training/data/seed_dataset_part19_anticoagulation.jsonl`
  - plus 22 additional topic-split seed files under `round2_training/data/`
- What it shows:
  - The seed data is partitioned by biomedical topic rather than being a single generic text dump. In the checked-in workspace, the 28 topic-specific seed files total 185 rows.

## 3. Dataset combine, deduplicate, validate, and split workflow
- Evidence:
  - `round2_training/combine_and_dedup.py:3`
  - `round2_training/combine_and_dedup.py:5`
  - `round2_training/combine_and_dedup.py:34`
  - `round2_training/combine_and_dedup.py:104`
  - `round2_training/combine_and_dedup.py:149`
  - `round2_training/combine_and_dedup.py:175`
  - `round2_training/combine_and_dedup.py:240`
- What it shows:
  - The repository contains real tooling to merge seed and pipeline-generated examples, remove exact and fuzzy duplicates, validate instruction/output shape, and write train/val/test datasets.

## 4. QLoRA-style fine-tuning implementation
- Evidence:
  - `ai-model/src/training/finetune_qlora.py:43`
  - `ai-model/src/training/finetune_qlora.py:130`
  - `ai-model/src/training/finetune_qlora.py:157`
  - `ai-model/src/training/finetune_qlora.py:179`
  - `scripts/train_qlora_round3.py:54`
  - `scripts/train_qlora_round3.py:125`
  - `scripts/train_qlora_round3.py:172`
- What it shows:
  - The repo contains two concrete training paths for Mistral-class models using LoRA adapters, quantized loading, bf16, gradient accumulation, target-module selection, and adapter saving.

## 5. Biomedical knowledge processing into SQLite and training data
- Evidence:
  - `ai-model/src/training/comprehensive_processor.py:110`
  - `ai-model/src/training/comprehensive_processor.py:128`
  - `ai-model/src/training/comprehensive_processor.py:474`
  - `ai-model/src/training/comprehensive_processor.py:702`
- What it shows:
  - The project processes structured biomedical sources into SQLite tables and JSONL training examples instead of relying only on raw prompt engineering.

## 6. Local adapter-backed inference runtime
- Evidence:
  - `ai-model/src/inference/medbuddy_ai.py:42`
  - `ai-model/src/inference/medbuddy_ai.py:66`
  - `ai-model/src/inference/medbuddy_ai.py:129`
  - `ai-model/src/inference/medbuddy_ai.py:243`
  - `ai-model/src/inference/medbuddy_ai.py:287`
- What it shows:
  - The repo contains a local Hugging Face + PEFT adapter inference path with runtime dependency checks, device handling, and fallback behavior.

## 7. Backend foundation-model gateway and evidence-aware routing
- Evidence:
  - `backend/src/services/model_gateway.py:40`
  - `backend/src/services/model_gateway.py:81`
  - `backend/src/services/model_gateway.py:144`
  - `backend/src/services/model_gateway.py:368`
  - `backend/src/services/model_gateway.py:431`
  - `backend/src/agent/eve_agent.py:544`
  - `backend/src/agent/eve_agent.py:661`
  - `backend/src/agent/eve_agent.py:1063`
- What it shows:
  - The model is integrated into a real backend control plane with health checks, readiness gating, fallback, feedback queueing, and assistant orchestration.

## 8. Evaluation harness for safety and quality checks
- Evidence:
  - `eval_harness.py:3`
  - `eval_harness.py:5`
  - `eval_harness.py:41`
  - `eval_harness.py:264`
  - `round2_training/LOCAL_TESTING_GUIDE.md:49`
  - `round2_training/LOCAL_TESTING_GUIDE.md:85`
- What it shows:
  - There is a real prompt-based eval harness checking hallucinated citations, overconfident dosing, safety language, and response quality across 25 standardized prompts.

## 9. GGUF conversion and local inference portability
- Evidence:
  - `medbuddy_testing_kit/scripts/convert_to_gguf.sh:3`
  - `medbuddy_testing_kit/scripts/convert_to_gguf.sh:7`
  - `medbuddy_testing_kit/scripts/convert_to_gguf.sh:113`
  - `medbuddy_testing_kit/scripts/convert_to_gguf.sh:139`
  - `medbuddy_testing_kit/README.md:82`
- What it shows:
  - The workflow explicitly accounts for model merge, GGUF conversion, quantization, checksums, and transfer to a Mac for local inference.

## 10. Safe wording for interviews
- Strongest defensible claims:
  - domain-specific LLM dataset design
  - Round 1 -> Round 2 training iteration based on failure analysis
  - QLoRA-style fine-tuning workflow for Mistral-class models
  - biomedical data engineering for training + inference artifacts
  - local adapter inference runtime and backend gateway integration
  - evaluation harness and inference portability workflows
- Claims to avoid without stronger evidence:
  - benchmark superiority
  - clinical validation
  - regulated clinical deployment
  - production-scale usage metrics
