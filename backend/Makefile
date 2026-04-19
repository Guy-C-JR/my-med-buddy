SHELL := /bin/bash

VENV_PY ?= ./venv/bin/python
BASE_URL ?= http://127.0.0.1:8000
HOST ?= 127.0.0.1
PORT ?= 8000
UVICORN_APP ?= src.api.main:app
PYTHONPATH ?= src
TTS_PROVIDER ?= null
STT_ALLOW_TEXT_PREFIX ?= 1
PROJECT_ROOT ?= $(abspath ..)

.PHONY: help run run-whisper test health eval-eve eval-evidence eve-smoke eve-smoke-layman eve-voice-smoke eve-voice-options dev-voice-check release-verify release-bundle scenario-matrix smoke

help:
	@echo "MedBuddy backend commands"
	@echo "  make run            - Start API (STT text-prefix mode enabled for quick smoke tests)"
	@echo "  make run-whisper    - Start API for real Whisper STT (no text-prefix shortcut)"
	@echo "  make test           - Run pytest"
	@echo "  make health         - Check /health"
	@echo "  make eval-eve       - Run EVE eval dataset"
	@echo "  make eval-evidence  - Run evidence guard eval dataset"
	@echo "  make eve-smoke      - Run 15-case EVE clinical smoke tests"
	@echo "  make eve-smoke-layman - Run layman-focused subset of smoke tests"
	@echo "  make eve-voice-smoke - Run voice-path smoke tests (STT->EVE->TTS metadata)"
	@echo "  make eve-voice-options - List available ElevenLabs voices (female filter by default)"
	@echo "  make dev-voice-check - Verify dev-only TTS provider scope (dev user allowed, public blocked)"
	@echo "  make release-verify - Run smoke + layman + eve-eval with final PASS/FAIL gate"
	@echo "  make release-bundle - Package release verification artifacts into a timestamped bundle"
	@echo "  make scenario-matrix - Run EVE vs direct-model scenarios (+optional local audio)"
	@echo "  make smoke          - Run end-to-end smoke script"

run:
	PYTHONPATH=$(PYTHONPATH) TTS_PROVIDER=$(TTS_PROVIDER) STT_ALLOW_TEXT_PREFIX=$(STT_ALLOW_TEXT_PREFIX) \
	$(VENV_PY) -m uvicorn $(UVICORN_APP) --host $(HOST) --port $(PORT) --reload

run-whisper:
	PYTHONPATH=$(PYTHONPATH) TTS_PROVIDER=$(TTS_PROVIDER) \
	$(VENV_PY) -m uvicorn $(UVICORN_APP) --host $(HOST) --port $(PORT) --reload

test:
	$(VENV_PY) -m pytest -q

health:
	curl -sS $(BASE_URL)/health | $(VENV_PY) -m json.tool

eval-eve:
	$(VENV_PY) scripts/run_eve_eval.py \
		--dataset eval/eve_eval.jsonl \
		--url "$(BASE_URL)" \
		--endpoint "/api/v1/assistant/query" \
		--out "eval_results/eve_baseline_after_patch.json"

eval-evidence:
	$(VENV_PY) scripts/run_evidence_eval.py \
		--dataset eval/evidence_guard_eval.jsonl \
		--url "$(BASE_URL)" \
		--endpoint "/api/v1/model/eve/query" \
		--deterministic true \
		--out "eval_results/evidence_baseline_after_patch.json"

eve-smoke:
	$(VENV_PY) scripts/run_eve_clinical_smoketests.py \
		--dataset eval/eve_clinical_smoketests.jsonl \
		--url "$(BASE_URL)" \
		--endpoint "/api/v1/assistant/query" \
		--deterministic true \
		--evidence_mode strict \
		--out "eval_results/eve_clinical_smoketests.json"

eve-smoke-layman:
	$(VENV_PY) scripts/run_eve_clinical_smoketests.py \
		--dataset eval/eve_clinical_smoketests.jsonl \
		--url "$(BASE_URL)" \
		--endpoint "/api/v1/assistant/query" \
		--deterministic true \
		--evidence_mode strict \
		--categories "benign_layman,clinical_layman_*" \
		--out "eval_results/eve_clinical_smoketests_layman.json"

eve-voice-smoke:
	$(VENV_PY) scripts/run_eve_voice_smoketests.py \
		--url "$(BASE_URL)" \
		--voice-endpoint "/api/v1/assistant/voice_query" \
		--text-endpoint "/api/v1/assistant/query" \
		--speak \
		--audio-dir "eval_results/audio/voice_smoke" \
		--out "eval_results/eve_voice_smoketests.json"

eve-voice-options:
	$(VENV_PY) scripts/list_elevenlabs_voices.py \
		--gender female \
		--out "eval_results/elevenlabs_voices.json"

dev-voice-check:
	$(VENV_PY) scripts/run_dev_voice_scope_check.py \
		--url "$(BASE_URL)" \
		--speak-endpoint "/api/v1/assistant/speak" \
		--voice-endpoint "/api/v1/assistant/voice_query" \
		--require-dev-audio \
		--out "eval_results/dev_voice_scope_check.json"

release-verify:
	$(VENV_PY) scripts/run_release_verification.py \
		--url "$(BASE_URL)" \
		--endpoint "/api/v1/assistant/query"

release-bundle:
	$(VENV_PY) scripts/build_release_bundle.py

scenario-matrix:
	$(VENV_PY) scripts/run_full_scenario_matrix.py \
		--dataset eval/eve_clinical_smoketests.jsonl \
		--url "$(BASE_URL)" \
		--eve-endpoint "/api/v1/assistant/query" \
		--model-endpoint "/api/v1/model/eve/query" \
		--speak \
		--audio-dir "eval_results/audio" \
		--out "eval_results/full_scenario_matrix.json"

smoke:
	BASE_URL="$(BASE_URL)" ./scripts/smoke_test_eve.sh
