# Portfolio Summary

I am developing a domain-specific large language model as part of **My Med Buddy**, an AI-powered medication management platform that combines model training, backend services, iOS product integration, and voice-assistant workflows. The model work is focused on a practical applied problem: making medication-safety and pharmacogenomic guidance more useful, more explainable, and better integrated into a real product surface than a generic chatbot or database lookup.

What makes this work worth showing is the engineering loop behind it. I did not stop at a single fine-tuning run. The project explicitly documents a **Round 1 failure mode**: responses were too short and too database-like. Round 2 was then designed to correct that behavior by changing both the **dataset structure** and the **output target**. Instead of terse lookup-style completions, the training objective shifted toward **long-form, multi-paragraph clinical narrative responses** that could explain risk, context, and next steps in language that was more useful for the product.

The dataset and training work is broad and structured rather than ad hoc. The Round 2 data directory contains **28 topic-specific seed JSONL files** spanning CYP2D6, CYP2C19, warfarin, TPMT/NUDT15, HLA risks, DPYD/UGT1A1, general DDIs, patient safety, cardiovascular medications, diabetes, oncology, psychiatry, infectious disease, renal dosing, special populations, pain/opioids, HIV medications, women’s health, anticoagulation, respiratory/neurology topics, polypharmacy, precision medicine, emergency pharmacology, and advanced PGx content. In the checked-in workspace, those topic-split seed files account for **185 seed rows**, and the local Round 2 testing guide documents a later **Round 2.1 training run with 284 examples** and a 25-prompt evaluation harness.

The training workflow itself is real engineering work. The project includes a **QLoRA-style fine-tuning setup for Mistral-class models** using PyTorch, Transformers, PEFT, and TRL. The training code supports LoRA adapter injection, train/eval splitting, long-context settings, target-module selection, gradient accumulation, bf16/4-bit options, and adapter export. There is also a second training path for later rounds that loads supervised JSONL, supports resume-from-checkpoint, and writes adapters for downstream use.

The model was not developed in isolation. The repo includes a substantial biomedical data-engineering layer that processes drugs, genes, relationships, clinical variants, and labels into SQLite and JSON training artifacts; a local adapter-backed inference runtime; a backend **foundation-model gateway** that manages readiness, fallback behavior, and evidence/safety gating; and an assistant layer that routes medication questions through deterministic safety logic before or around generation. There is also evaluation and conversion tooling, including a **25-prompt evaluation harness** that checks for hallucinated citations, overconfident dosing, and missing safety language, and a **GGUF conversion workflow** for efficient local inference after model merge/quantization.

This is the strongest, most defensible way to describe the project: I am building a domain-specific LLM by combining **dataset design, training iteration, biomedical data processing, local inference/runtime work, and product integration**. The work demonstrates applied LLM engineering in a healthcare-adjacent domain, with a clear emphasis on failure analysis, training-data redesign, and systems thinking rather than treating model behavior as a black box.

# Resume Bullets

- Designed and iterated on a **domain-specific LLM for medication safety and pharmacogenomics** within the My Med Buddy platform, spanning training workflows, inference runtime, backend routing, and product integration.
- Reworked the model after an observed **Round 1 failure mode** in which outputs were too short and database-like, and redesigned Round 2 around **long-form, multi-paragraph clinical narrative responses**.
- Built a **Round 2 supervised training dataset in Alpaca-style instruction format** across 28 topic-specific seed files covering PGx, DDIs, anticoagulation, oncology, psychiatry, renal dosing, polypharmacy, and safety/refusal scenarios.
- Implemented a **pipeline-generated data workflow** that converts CPIC, PharmGKB, and PubMed-derived information into fine-tuning examples and then combines, deduplicates, validates, and splits the dataset into train/val/test outputs.
- Developed a **QLoRA-style fine-tuning workflow for Mistral-class models** using PyTorch, Transformers, PEFT, and TRL, including LoRA target-module selection, quantized loading, gradient accumulation, bf16, and adapter export.
- Built a **biomedical data-processing pipeline** that transforms drug, gene, relationship, clinical-variant, and label data into SQLite knowledge stores and JSONL training corpora for the medication assistant.
- Implemented a **local adapter-backed inference runtime** plus a FastAPI-side foundation-model gateway that manages model readiness, local fallback behavior, timeout handling, and evidence-aware query routing.
- Added an **evaluation and inference portability workflow** with a 25-prompt evaluation harness for safety/hallucination checks and a GGUF conversion path for efficient local inference after model merge and quantization.

# Selected Project

**Project Title**  
My Med Buddy LLM: Domain-Specific Medication Safety and Pharmacogenomics Assistant

**Project Summary**  
This project focuses on building a custom language-model workflow inside My Med Buddy, an AI-powered medication management platform. The model is intended to support medication-safety, drug-interaction, and pharmacogenomic guidance in a way that is more domain-aware and clinically legible than generic chat output.

**Technical Architecture**  
The documented system spans:
- `ai-model` for training, data processing, and inference code
- `backend` for FastAPI services, gateway routing, and assistant orchestration
- `ios-app` for product integration
- local/cloud training utilities and conversion scripts for deployment-oriented inference

The model stack uses **PyTorch, Transformers, PEFT/LoRA, TRL, FastAPI, FAISS, Whisper, Docker-based local services, PostgreSQL, and Redis** as part of the broader project architecture.

**Model / Training Work**  
I implemented a QLoRA-style fine-tuning workflow for a Mistral-class base model and built the surrounding dataset tooling needed to support iterative training. The Round 2 pipeline generates Alpaca-format instruction examples from CPIC, PharmGKB, and PubMed, while the combine/dedup tooling merges seed and generated data, removes near-duplicates, validates schema, and writes train/validation/test splits.

The Round 2 seed set is organized into 28 topic-specific JSONL files that cover major medication-safety and PGx domains. In the checked-in workspace, those seed files total 185 rows, and the local testing guide documents a Round 2.1 run trained on 284 examples. This matters because it shows the work was structured and iterated, not just a single monolithic dataset dump.

**What Problem the Model Was Designed to Solve**  
The model was designed to improve how a medication assistant explains drug interactions, pharmacogenomic implications, dosing/safety issues, and other medication-related questions. The goal was not only factual recall, but producing responses that were understandable, context-rich, and safer for downstream product use.

**What Changed from Round 1 to Round 2**  
Round 1 exposed a concrete failure mode: the model produced responses that were too short and too database-like. Round 2 explicitly changed the training target to **long-form clinical narrative output**, expanded the domain coverage, and paired seed examples with pipeline-generated examples to improve breadth and response style. The local evaluation harness and testing guide reinforce that this iteration was driven by observed model behavior rather than guesswork.

**Why This Work Is Defensible and Technically Meaningful**  
This project is defensible because the repo contains the actual pieces needed to support the story: training scripts, dataset-generation scripts, seed data, dedup/splitting logic, a biomedical processor, local inference runtime, evaluation harness, GGUF conversion path, and backend gateway/orchestration code. The meaningful part is not simply that a model was fine-tuned; it is that the model work was treated as a systems problem involving **data design, failure analysis, inference constraints, and product integration**.

# Skills

**LLM / ML**
- PyTorch
- Transformers
- Mistral-class fine-tuning
- QLoRA-style training workflows
- PEFT / LoRA adapters
- TRL / supervised fine-tuning
- Long-context training configuration
- Local adapter inference
- GGUF conversion / inference portability
- LLM evaluation harness design

**Data / Training**
- Alpaca-format instruction dataset design
- Seed example authoring
- Pipeline-generated training example creation
- Train/validation/test split workflows
- Deduplication and dataset validation
- Biomedical / pharmacogenomic data processing
- SQLite knowledge-base generation
- Applied failure analysis and dataset iteration

**Backend / Infrastructure**
- FastAPI
- Foundation-model gateway design
- Local model readiness / fallback handling
- Docker-based local services
- PostgreSQL
- Redis
- Local/cloud GPU training workflow support
- Inference runtime integration

**Product / Integration**
- Voice-assistant integration
- Backend assistant orchestration
- Evidence-aware query routing
- Medication-safety assistant design
- Applied healthcare AI workflow integration
- iOS/backend/model system integration

# AI Engineer Version

I am building a domain-specific LLM for medication safety and pharmacogenomics inside the My Med Buddy platform. The strongest part of the work is not “medical AI” as a vague concept; it is the engineering loop behind the model: dataset design, failure analysis, fine-tuning workflow implementation, inference/runtime integration, and product-facing orchestration.

The key iteration point was a documented **Round 1 failure mode**: responses were too short and resembled database lookups. Round 2 was then redesigned to target **long-form, multi-paragraph clinical narrative answers**, with the dataset organized into 28 topic-specific seed files and paired with pipeline-generated examples derived from CPIC, PharmGKB, and PubMed sources. The checked-in workspace contains the seed corpus, the combine/dedup/split pipeline, and a local testing guide that documents a Round 2.1 training/evaluation cycle.

On the training side, the repo contains real **QLoRA-style fine-tuning code for Mistral-class models**, including LoRA target modules, quantized loading, gradient accumulation, bf16 configuration, supervised JSONL loading, and adapter export. On the inference side, it includes a **local adapter-backed runtime**, a FastAPI **foundation-model gateway** with readiness/fallback handling, and assistant orchestration that routes medication questions through evidence-aware logic before or around generation.

For hiring teams, the credible framing is: this project demonstrates **applied LLM engineering in a healthcare-adjacent domain**, with evidence of dataset iteration, domain-specific training design, model-systems integration, and evaluation thinking. It is not just prompt engineering and it is not just a one-off fine-tune.

# Gaps / Risky Claims To Avoid

- Do not claim benchmark superiority, SOTA performance, or quantitative accuracy unless backed by formal evaluation results.
- Do not claim clinical validation, real-world patient outcomes, or validated clinical decision support status.
- Do not claim production-scale deployment or user/traffic scale unless supported by runtime metrics.
- Do not claim regulatory approval, compliance certification, or medically validated dosing guidance.
- Do not claim the model is a fully autonomous medication expert; the safer claim is a domain-specific medication-safety and PGx assistant under active development.
- Do not claim that every external data source is fully integrated into deployed inference behavior in the same way; some components are training/data builders, some are inference/runtime components, and some are later-round expansions.
- Do not overstate the exact final training-set size beyond what is documented in repo artifacts; the safest language is “hundreds of examples,” with more specific counts tied to the checked-in seed files and the Round 2.1 testing guide.
