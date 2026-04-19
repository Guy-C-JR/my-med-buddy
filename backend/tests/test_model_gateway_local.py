from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from api import main as api_main
from safety.clinical_policy import CLINICAL_SAFE_REFUSAL
from services.model_gateway import JarvisModelGateway


class _ChatOnlyLocalModel:
    def chat(self, prompt: str) -> str:
        return f"Local model response to: {prompt}"


class _SamplingAwareLocalModel:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.counter = 0

    def generate(
        self,
        prompt: str,
        do_sample: bool = True,
        temperature: float = 0.7,
        top_p: float = 0.9,
    ) -> str:
        self.calls.append(
            {
                "prompt": prompt,
                "do_sample": do_sample,
                "temperature": temperature,
                "top_p": top_p,
            }
        )
        if not do_sample and temperature == 0.0 and top_p == 1.0:
            return "deterministic-local-output"
        self.counter += 1
        return f"sampled-output-{self.counter}"


def test_jarvis_query_endpoint_uses_local_model_when_base_url_unset(monkeypatch) -> None:
    model = _ChatOnlyLocalModel()

    monkeypatch.setattr(api_main.jarvis_gateway, "base_url", "")
    monkeypatch.setattr(api_main.jarvis_gateway, "enabled", False)
    monkeypatch.setattr(api_main.jarvis_gateway, "_local_model", None)
    monkeypatch.setattr(api_main.jarvis_gateway, "_get_local_model", lambda: model)

    request = api_main.JarvisQueryRequest(
        prompt="Write a short motivational quote.",
        context={"evidence_mode": "strict"},
    )

    response = asyncio.run(api_main.jarvis_model_query(request))

    assert "JARVIS runtime is not connected" not in response.text
    assert response.text.startswith("Local model response to:")
    assert response.source == "jarvis_local_model"
    assert response.used_gateway is True
    assert isinstance(response.safety, dict)
    assert response.safety.get("blocked") is False


def test_clinical_prompt_without_evidence_refuses_before_model(monkeypatch) -> None:
    gateway = JarvisModelGateway()
    called = {"hit": False}

    def _should_not_run() -> _ChatOnlyLocalModel:
        called["hit"] = True
        raise AssertionError("Local model should not be called without evidence.")

    monkeypatch.setattr(gateway, "base_url", "")
    monkeypatch.setattr(gateway, "enabled", False)
    monkeypatch.setattr(gateway, "_get_local_model", _should_not_run)

    result = asyncio.run(
        gateway.query(
            prompt="What dose of warfarin should I take?",
            context={"evidence_mode": "strict"},
        )
    )

    assert called["hit"] is False
    assert result["text"] == CLINICAL_SAFE_REFUSAL
    assert result["source"] == "policy_refusal"
    assert result["used_gateway"] is False
    assert result["safety"].get("policy_refusal") == "no_evidence"


def test_local_model_deterministic_context_is_stable(monkeypatch) -> None:
    gateway = JarvisModelGateway()
    model = _SamplingAwareLocalModel()

    monkeypatch.setattr(gateway, "base_url", "")
    monkeypatch.setattr(gateway, "enabled", False)
    monkeypatch.setattr(gateway, "_get_local_model", lambda: model)

    result_a = asyncio.run(
        gateway.query(
            prompt="Write a short welcome message.",
            context={"evidence_mode": "strict", "deterministic": True},
        )
    )
    result_b = asyncio.run(
        gateway.query(
            prompt="Write a short welcome message.",
            context={"evidence_mode": "strict", "deterministic": True},
        )
    )

    assert result_a["text"] == "deterministic-local-output"
    assert result_b["text"] == "deterministic-local-output"
    assert result_a["text"] == result_b["text"]
    assert result_a["source"] == "jarvis_local_model"
    assert result_a["used_gateway"] is True
    assert isinstance(result_a.get("safety"), dict)
    assert result_a["safety"].get("blocked") is False

    assert len(model.calls) >= 2
    for call in model.calls[:2]:
        assert call["do_sample"] is False
        assert call["temperature"] == 0.0
        assert call["top_p"] == 1.0
