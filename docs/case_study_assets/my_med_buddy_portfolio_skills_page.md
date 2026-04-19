# My Med Buddy
## Skills-Forward Portfolio Page

### What This Project Actually Demonstrates
My Med Buddy is strongest as an evidence-backed engineering case study, not as a generic startup summary. The project shows practical work across mobile capture, OCR, backend parsing, medication normalization, deterministic AI orchestration, biomedical data engineering, and local/remote model workflows.

### Core Technical Themes
#### 1. Scan-to-Import Healthcare Workflow
Built a real pipeline that starts with iPhone document capture and ends with structured medication candidates, duplicate-safe import, reminder setup, and safety review.

What was implemented:
- VisionKit-based document capture
- On-device OCR with Apple Vision
- Barcode/QR extraction before final parse
- Backend parsing into medication candidates
- RxNorm/NDC normalization
- Import provenance and audit recording
- Reminder and interaction-review handoff

#### 2. Clinical Safety and Assistant Orchestration
Instead of treating the assistant as unrestricted chat, the backend uses clarification logic and deterministic tooling for medication-safety questions.

What was implemented:
- Medication ambiguity detection
- Clarification prompts for underspecified queries
- DDI routing and tool-backed responses
- PubChem and ClinPGx guidance formatting
- Local model gateway with readiness and fallback behavior

#### 3. Biomedical Data and Model Adaptation
The repo contains real data-engineering and ML infrastructure beyond app code.

What was implemented:
- QLoRA fine-tuning script
- Biomedical dataset processing over drugs, genes, relationships, and variants
- ClinPGx / CPIC guideline ingestion and training-data generation
- PubChem compound enrichment and knowledge-pack generation
- Remote GPU training bundle queue/staging scripts

### Skills Displayed
- Full-stack mobile/backend integration
- Applied healthcare data normalization
- Safety-aware AI product engineering
- OCR and scan-intake workflow design
- Biomedical ETL and training-data generation
- LLM orchestration with deterministic tool routing
- Local model runtime handling and fallback design
- Developer workflow automation and environment stabilization

### Strongest Engineering Contributions
- Implemented a medication document intake workflow spanning SwiftUI, Vision OCR, FastAPI parsing, normalization, import controls, and reminder handoff.
- Added NDC-first RxNorm normalization so product-code evidence can rescue poor OCR on bottle labels and pharmacy printouts.
- Enforced provenance and duplicate checks before scan-derived medications can be imported into a user profile.
- Built a unified medication knowledge layer combining local SQLite data with external enrichers such as RxNorm, OpenFDA, PubChem, and ClinPGx.
- Created a hybrid AI stack combining deterministic safety tools, biomedical retrieval/enrichment, and adapter-backed local inference.
- Wrote QLoRA and biomedical data-processing pipelines that prepare domain-specific training corpora rather than relying on prompting alone.
- Stabilized fragile local development by automating backend startup, simulator launch, model readiness checks, and voice configuration from a single launcher.

### Why This Is Portfolio-Worthy
This project is a strong portfolio case because it shows more than feature ideation. It contains real implementation artifacts, tested parsing/normalization behavior, AI/data workflows, and evidence of debugging under ambiguity. The strongest story is not “I built an app”; it is “I engineered a healthcare-adjacent AI system across mobile, backend, data, and model-serving layers, while adding safety constraints and reliability improvements.”

### Suggested Interview Framing
- I treated medication intake as a systems problem, not just a UI feature.
- I used deterministic tools and provenance requirements to constrain risk in a healthcare-adjacent assistant.
- I improved model behavior by changing data and orchestration, not just prompts.
- I built enough infrastructure to support real experimentation: local runtime, test coverage, and remote training prep.

### What I Would Not Overclaim
- Full production readiness
- Completed compliance certification
- Full EHR platform integration
- Mature Apple Watch or multilingual support
