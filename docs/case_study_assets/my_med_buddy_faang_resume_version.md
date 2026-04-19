# My Med Buddy
## FAANG-Style Resume Project Version

### Positioning
AI-assisted medication workflow project demonstrating cross-functional engineering across SwiftUI, FastAPI, biomedical data pipelines, and local model orchestration. Strongest evidence is in scan-to-import infrastructure, healthcare data normalization, safety-oriented assistant routing, and training/data engineering.

### Recruiter-Safe Summary
- Built a hybrid iOS + FastAPI medication assistant with real document capture, OCR, backend parsing, normalization, reminder, and interaction-review flows.
- Implemented NDC-first RxNorm normalization and barcode-assisted recovery to improve medication resolution under noisy OCR conditions.
- Added provenance-enforced import and duplicate detection to prevent unsafe blind insertion of scan-derived medications.
- Built biomedical data pipelines and QLoRA training workflows for domain adaptation using ClinPGx/CPIC, PubChem, and curated medication data.
- Stabilized local development and adapter-backed model workflows with launcher automation, readiness checks, and remote training bundle tooling.

### Strongest Resume Bullets
- Built an end-to-end medication document intake workflow across SwiftUI and FastAPI, connecting document capture, OCR, backend parsing, normalization, duplicate-safe import, reminder setup, and medication review paths.
- Implemented structured medication extraction from noisy pharmacy documents using candidate-block parsing, field heuristics, confidence scoring, and duplicate detection.
- Improved medication resolution reliability by prioritizing NDC-first RxNorm normalization and barcode-assisted enrichment before OCR-text fallback.
- Designed provenance-enforced scan import logic that requires source traceability and writes import audits instead of allowing blind insertion of OCR-derived records.
- Developed a safety-oriented healthcare assistant architecture that routes medication-safety questions through clarification and deterministic tool paths rather than relying on raw LLM output alone.
- Built a local foundation-model gateway with health checks, adapter readiness behavior, and degraded-mode fallback to support local inference experimentation.
- Integrated medication knowledge services across local SQLite data, RxNorm, OpenFDA, PubChem, and ClinPGx/CPIC sources.
- Created QLoRA fine-tuning and remote GPU training-bundle workflows for domain-specific model adaptation.
- Engineered biomedical data-processing workflows covering drugs, genes, relationships, clinical variants, and training-data generation.
- Added iOS-side reminder scheduling and persisted medication/reminder state using local notifications and application stores.
- Expanded reliability with backend tests for document parsing, sig normalization, barcode/NDC rescue, QR handling, duplicate detection, and import confirmation logic.
- Stabilized local developer workflows by mirroring builds out of iCloud-managed paths and automating backend/model/simulator startup.

### High-Signal Technical Scope
- SwiftUI, FastAPI, Python 3.11
- VisionKit document capture, Apple Vision OCR
- RxNorm / RxNav, NDC normalization
- SQLite-backed knowledge services
- QLoRA, PEFT, Hugging Face Transformers
- Biomedical ETL and training-data generation
- Local notification scheduling
- Local model orchestration and remote training prep

### Safe Scope Boundaries
Safe to claim:
- Major scan-to-import workflow implementation
- Hybrid deterministic-tool + model orchestration
- Biomedical data and training pipeline work
- Reliability and ambiguity-handling improvements
- iOS/backend integration work

Avoid claiming:
- Full production readiness
- Achieved HIPAA/SOC 2/TLS control certification
- Complete Apple Watch support
- Broad localization / 10-language support
- Production-grade pill identification
- Full EHR vendor integration
