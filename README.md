# My Med Buddy

Recruiter-facing project page: https://guy-c-jr.github.io/my-med-buddy/

My Med Buddy is a healthcare-adjacent AI product prototype that combines iOS medication capture, OCR, FastAPI services, medication normalization, deterministic safety routing, and domain-specific LLM training workflows.

## Why This Project Matters

This repository is packaged as a public portfolio version of a larger local workspace. It highlights the pieces that best match Guy Giordano Jr's CV:

- SwiftUI medication scan/import workflow with VisionKit and OCR
- FastAPI medication parsing, RxNorm/NDC normalization, provenance, and duplicate checks
- Evidence-aware medication assistant orchestration with safety routing and fallback behavior
- Biomedical ETL for PubChem, ClinPGx/CPIC, drug/gene relationships, and training artifacts
- QLoRA-style training and evaluation workflows for Mistral-class medication-safety models

## Repository Map

- `ios-app/MyMedBuddy`: SwiftUI app source for medication scanning, reminders, profile state, voice assistant integration, and document capture.
- `backend/src`: FastAPI routes, medication parser, normalizer, assistant agent, model gateway, external drug sources, and biomedical knowledge services.
- `backend/tests`: parser, normalizer, importer, assistant, policy, and evidence-guard tests.
- `backend/scripts`: evaluation, smoke-test, release-verification, PubChem, ClinPGx, and pill-dataset utilities.
- `ai-model/src`: training, inference, RAG, voice, and local runtime support code.
- `docs/case_study_assets`: portfolio evidence appendix and skills-forward project notes.
- `docs/llm_case_study_assets`: LLM-specific project framing and repository evidence notes.
- `site`: static GitHub Pages case study.

## Technical Highlights

### Scan-to-Import Healthcare Workflow

- VisionKit document capture and OCR service flow
- Backend parse route for scanned medication documents
- Medication candidate extraction with confidence and duplicate checks
- NDC-first RxNorm normalization to rescue weak OCR from bottle labels and printouts
- Import audit payloads and provenance preservation before profile mutation

### Safety-Aware Assistant System

- Clarification handling for ambiguous medication questions
- Deterministic routing around drug interaction and safety tools
- Evidence guardrails for higher-risk clinical language
- Local model gateway with readiness checks and fallback behavior

### Biomedical AI and Training Infrastructure

- QLoRA-style fine-tuning code for Mistral-class models
- Biomedical processors for drugs, genes, relationships, clinical variants, and labels
- PubChem and ClinPGx/CPIC knowledge builders
- Evaluation scripts for medication-safety prompts, hallucination checks, and evidence behavior

## Evidence Anchors

- Scan and OCR: `ios-app/MyMedBuddy/Shared/Scanning/DocumentScannerView.swift`, `ios-app/MyMedBuddy/Shared/OCR/OCRService.swift`
- Backend scan route: `backend/src/api/routes/medication_scan.py`
- Parser/import safety: `backend/src/services/document_parser.py`, `backend/src/services/medication_importer.py`
- NDC/RxNorm normalization: `backend/src/services/medication_normalizer.py`, `backend/src/services/external_drug_sources.py`
- Assistant routing: `backend/src/agent/eve_agent.py`, `backend/src/services/model_gateway.py`
- QLoRA and biomedical ETL: `ai-model/src/training/finetune_qlora.py`, `ai-model/src/training/comprehensive_processor.py`

## Local Development

Backend setup:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

AI model tooling:

```bash
cd ai-model
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The iOS source is included for code review and portfolio inspection. Open it from the original full Xcode workspace when working on the private development copy.

## Portfolio Positioning

The strongest claim for this project is not that it is a finished regulated clinical product. The strongest claim is that it demonstrates applied AI engineering across mobile intake, backend normalization, biomedical data engineering, model training, evaluation, and safety-aware orchestration.

Avoid overclaiming production readiness, HIPAA certification, regulatory approval, or validated clinical decision support. This is a technical case study in healthcare-adjacent AI product engineering.

