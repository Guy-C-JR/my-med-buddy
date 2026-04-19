# My Med Buddy
## Repository Evidence Appendix

Use this appendix alongside the resume or portfolio version. It ties the strongest claims to concrete files and gives suggested screenshot targets for a short code appendix.

| Flow / Claim | Why It Matters | Strongest Evidence | Suggested Screenshot |
|---|---|---|---|
| Document scan -> OCR -> backend parse | Shows real mobile/backend workflow ownership | `ios-app/MyMedBuddy/Shared/Scanning/DocumentScannerView.swift:11`, `ios-app/MyMedBuddy/Shared/OCR/OCRService.swift:11`, `backend/src/api/routes/medication_scan.py:50` | VisionKit wrapper + OCR request + `scan-document` route |
| Structured medication parsing | Demonstrates backend extraction logic beyond mockups | `backend/src/services/document_parser.py:76`, `:238`, `:575`, `:613` | `parse_document`, `_parse_candidate_block`, confidence/duplicate functions |
| Provenance-enforced import | Strongest safety-oriented implementation detail | `backend/src/services/medication_importer.py:64`, `:98`, `:155` | `detect_duplicate`, `build_import_payload`, `write_import_audit` |
| NDC-first RxNorm normalization | Concrete healthcare data-engineering accomplishment | `backend/src/services/medication_normalizer.py:101`, `backend/src/services/external_drug_sources.py:74`, `:202`, `:209` | `normalize_name`, `normalize_ndc`, `findRxcuiByString`, `approximateTerm` |
| Deterministic medication-safety assistant routing | Distinguishes system design from generic chatbot work | `backend/src/agent/eve_agent.py:661`, `:678`, `:862`, `:1063` | clarification logic + `handle(...)` tool-routing path |
| Foundation model gateway and fallback | Shows real model-serving/runtime engineering | `backend/src/services/model_gateway.py:81`, `:144`, `:368`, `:431` | health/query/local generation methods |
| Knowledge service with external enrichment | Proves system is not hardcoded | `backend/src/services/knowledge_base_service.py:91`, `:207`, `:263`, `:275` | `get_drug_info`, `check_interactions`, PubChem/ClinPGx methods |
| ClinPGx/CPIC pipeline | Strong biomedical AI/data contribution | `backend/src/services/clinpgx_service.py:121`, `:343`, `:379`, `backend/scripts/build_clinpgx_knowledge.py:39` | service summary + builder script main |
| PubChem pipeline | Strong chemistry/knowledge integration example | `backend/scripts/build_pubchem_knowledge.py:111`, `:149`, `:197`, `:293` | knowledge-pack/training-sample generation |
| QLoRA training workflow | Strongest model-training artifact | `ai-model/src/training/finetune_qlora.py:44`, `:78`, `:130`, `:179` | config, dataset selection, model setup, train loop |
| Biomedical ETL pipeline | Strongest data-engineering artifact | `ai-model/src/training/comprehensive_processor.py:128`, `:323`, `:474`, `:702` | processing pipeline + export methods |
| Local dev/runtime stabilization | Good debugging and engineering-maturity proof | `start_ios_dev.sh:14`, `:108`, `:244`, `:359` | mirror path setup + prewarm + xcodebuild launch |
| iOS reminders/state persistence | Verifies real product plumbing, not just backend work | `ios-app/MyMedBuddy/Services/NotificationManager.swift:48`, `ios-app/MyMedBuddy/Stores/MedicationStore.swift:85`, `:171`, `:346` | reminder schedule method + `addOrActivateMedicationFromScan` |
| Test coverage for parser/normalizer/import | Gives credibility to reliability claims | `backend/tests/test_document_parser.py`, `backend/tests/test_medication_normalizer.py`, `backend/tests/test_medication_importer.py` | one test per area + passing test run |

### Short Screenshot Set To Use
Use 4 to 6 screenshots max.

1. **Scan-to-import flow**
   - `DocumentScannerView.swift`
   - `OCRService.swift`
   - `medication_scan.py`

2. **Parser and import safety**
   - `document_parser.py`
   - `medication_importer.py`

3. **NDC/RxNorm normalization**
   - `medication_normalizer.py`
   - `external_drug_sources.py`

4. **Assistant safety orchestration**
   - `eve_agent.py`
   - `model_gateway.py`

5. **AI/data pipeline**
   - `finetune_qlora.py`
   - `comprehensive_processor.py`

6. **Developer workflow / reliability**
   - `start_ios_dev.sh`
   - optional screenshot of test output showing parser/normalizer/import tests passing

### Notes On Safe Positioning
Do not pair this appendix with claims about full production readiness, HIPAA certification, complete EHR integration, Apple Watch support, or multilingual support unless those are separately proven outside this repository.
