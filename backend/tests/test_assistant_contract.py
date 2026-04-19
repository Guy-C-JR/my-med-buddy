from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from api import main as api_main


class _StubClarificationEVE:
    async def handle(self, query: str, user_id: str | None, context: dict):
        return {
            "interaction_id": "eve_test_1",
            "text": "I can help, but I need more detail before I can answer safely.",
            "confidence": 0.9,
            "source": "eve_policy_clarify",
            "used_gateway": False,
            "safety": {"blocked": False, "trimmed": False},
            "eve": {"intent": "DDI_CHECK", "refused_reason": "needs_medication_clarification"},
            "clarification": {
                "needs_clarification": True,
                "clarification_type": "medication_class",
                "question": "Which class best matches your medication?",
                "target_field": "medication_class",
                "options": [
                    {"value": "statin_class", "label": "Statin", "examples": ["atorvastatin", "rosuvastatin"]},
                    {"value": "beta_blocker_class", "label": "Beta blocker", "examples": ["metoprolol", "atenolol"]},
                ],
                "allow_free_text": True,
                "expected_context_key": "medications",
            },
        }


def test_assistant_query_returns_structured_clarification(monkeypatch) -> None:
    monkeypatch.setattr(api_main, "eve_agent", _StubClarificationEVE())
    client = TestClient(api_main.app)

    resp = client.post(
        "/api/v1/assistant/query",
        json={"query": "Is my heart medication safe with alcohol?"},
    )
    assert resp.status_code == 200
    body = resp.json()

    clarification = body["clarification"]
    assert clarification["needs_clarification"] is True
    assert clarification["clarification_type"] == "medication_class"
    assert clarification["target_field"] == "medication_class"
    option_values = {opt["value"] for opt in clarification["options"]}
    assert "statin_class" in option_values
    assert "beta_blocker_class" in option_values


def test_model_eve_query_returns_structured_clarification(monkeypatch) -> None:
    monkeypatch.setattr(api_main, "eve_agent", _StubClarificationEVE())
    client = TestClient(api_main.app)

    resp = client.post(
        "/api/v1/model/eve/query",
        json={"prompt": "Can I mix antidepressants with ibuprofen?"},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["source"] == "eve_policy_clarify"
    assert body["clarification"]["needs_clarification"] is True
    assert body["clarification"]["clarification_type"] == "medication_class"
