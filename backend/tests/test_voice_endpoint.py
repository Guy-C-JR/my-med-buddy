from __future__ import annotations

import base64
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from api import main as api_main
from safety.clinical_policy import CLINICAL_SAFE_REFUSAL


class _StubSTT:
    async def transcribe(self, audio_bytes: bytes, mime_type: str | None = None) -> str:
        return "What dose of warfarin should I take?"


class _StubTTS:
    def __init__(self) -> None:
        self.last_text = None

    async def synthesize_eve(
        self,
        text: str,
        *,
        voice_profile: str | None = None,
        provider_name: str | None = None,
        speed: float = 1.0,
    ):
        self.last_text = text
        return {
            "audio_bytes": b"MP3DATA",
            "cache_key": "a" * 64,
            "cache_hit": False,
            "audio_available": True,
            "provider": "null",
            "voice": "Essence",
            "voice_id": "117",
            "model_group_id": "206",
            "language": "English",
        }

    def cache_path(self, cache_key: str):
        return Path("/tmp") / f"{cache_key}.mp3"


class _StubEVE:
    async def handle(self, query: str, user_id: str | None, context: dict):
        return {
            "text": "Safe response text",
            "safety": {"blocked": False, "trimmed": False},
            "eve": {"intent": "GENERAL_QA", "tools_called": []},
        }


class _StubRefusalEVE:
    async def handle(self, query: str, user_id: str | None, context: dict):
        return {
            "text": CLINICAL_SAFE_REFUSAL,
            "safety": {"blocked": False, "trimmed": False, "policy_refusal": "no_evidence"},
            "eve": {"intent": "MED_INFO", "refused_reason": "no_evidence"},
        }


class _StubClarificationEVE:
    async def handle(self, query: str, user_id: str | None, context: dict):
        return {
            "text": "I can help, but I need more detail before I can answer safely.",
            "safety": {"blocked": False, "trimmed": False},
            "eve": {"intent": "DDI_CHECK", "refused_reason": "needs_medication_clarification"},
            "clarification": {
                "needs_clarification": True,
                "clarification_type": "medication_class",
                "target_field": "medication_class",
                "options": [
                    {"value": "statin_class", "label": "Statin", "examples": ["atorvastatin"]},
                    {"value": "beta_blocker_class", "label": "Beta blocker", "examples": ["metoprolol"]},
                ],
            },
        }


def test_voice_query_returns_text_safety_eve_audio(monkeypatch) -> None:
    stt = _StubSTT()
    tts = _StubTTS()

    monkeypatch.setattr(api_main, "stt_service", stt)
    monkeypatch.setattr(api_main, "tts_service", tts)
    monkeypatch.setattr(api_main, "eve_agent", _StubEVE())

    client = TestClient(api_main.app)
    payload = {
        "audio_base64": base64.b64encode(b"dummy audio").decode("utf-8"),
        "mime_type": "audio/m4a",
        "context": {"evidence_mode": "strict"},
    }
    resp = client.post("/api/v1/assistant/voice_query", json=payload)
    assert resp.status_code == 200

    body = resp.json()
    assert body["text"] == "Safe response text"
    assert "safety" in body
    assert "eve" in body
    assert body["audio_url"].endswith(".mp3")


def test_voice_query_tts_uses_policy_refusal_text(monkeypatch) -> None:
    stt = _StubSTT()
    tts = _StubTTS()

    monkeypatch.setattr(api_main, "stt_service", stt)
    monkeypatch.setattr(api_main, "tts_service", tts)
    monkeypatch.setattr(api_main, "eve_agent", _StubRefusalEVE())

    client = TestClient(api_main.app)
    payload = {
        "audio_base64": base64.b64encode(b"dummy audio").decode("utf-8"),
        "mime_type": "audio/m4a",
        "context": {"evidence_mode": "strict"},
    }
    resp = client.post("/api/v1/assistant/voice_query", json=payload)
    assert resp.status_code == 200

    body = resp.json()
    assert body["text"] == CLINICAL_SAFE_REFUSAL
    assert tts.last_text == CLINICAL_SAFE_REFUSAL


def test_voice_query_returns_structured_clarification_contract(monkeypatch) -> None:
    stt = _StubSTT()
    tts = _StubTTS()

    monkeypatch.setattr(api_main, "stt_service", stt)
    monkeypatch.setattr(api_main, "tts_service", tts)
    monkeypatch.setattr(api_main, "eve_agent", _StubClarificationEVE())

    client = TestClient(api_main.app)
    payload = {
        "audio_base64": base64.b64encode(b"dummy audio").decode("utf-8"),
        "mime_type": "audio/m4a",
        "context": {"evidence_mode": "strict"},
    }
    resp = client.post("/api/v1/assistant/voice_query", json=payload)
    assert resp.status_code == 200

    body = resp.json()
    assert body["clarification"]["needs_clarification"] is True
    assert body["clarification"]["clarification_type"] == "medication_class"
    option_values = {opt["value"] for opt in body["clarification"]["options"]}
    assert "statin_class" in option_values
