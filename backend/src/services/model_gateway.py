"""
Foundation model gateway scaffold for EVE orchestration.

Purpose:
- Provide a stable backend integration layer for future trained model runtime
- Route assistant queries to foundation runtime endpoint when available
- Capture model feedback for continual learning pipelines
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import importlib.util
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from safety.clinical_policy import (
    CLINICAL_SAFE_REFUSAL,
    NO_EVIDENCE_SENTINEL,
    build_evidence_prefix,
    enforce_reference_gate,
    is_clinical_query,
)
from safety.evidence_guard import sanitize_output


logger = logging.getLogger(__name__)


class FoundationModelGateway:
    """Gateway layer for the foundation model runtime used by EVE."""

    def __init__(self) -> None:
        self.backend_root = Path(__file__).resolve().parents[2]
        self.project_root = self.backend_root.parent
        self.base_url = os.getenv("FOUNDATION_MODEL_BASE_URL", os.getenv("JARVIS_MODEL_BASE_URL", "")).rstrip("/")
        self.enabled = os.getenv("FOUNDATION_GATEWAY_ENABLED", os.getenv("JARVIS_GATEWAY_ENABLED", "false")).lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.timeout_seconds = float(
            os.getenv("FOUNDATION_GATEWAY_TIMEOUT_SECONDS", os.getenv("JARVIS_GATEWAY_TIMEOUT_SECONDS", "12"))
        )
        self.local_generate_timeout_seconds = float(
            os.getenv(
                "FOUNDATION_LOCAL_GENERATE_TIMEOUT_SECONDS",
                os.getenv("JARVIS_LOCAL_GENERATE_TIMEOUT_SECONDS", "120"),
            )
        )
        self.local_max_new_tokens = int(
            os.getenv(
                "FOUNDATION_LOCAL_MAX_NEW_TOKENS",
                os.getenv("JARVIS_LOCAL_MAX_NEW_TOKENS", "96"),
            )
        )
        self.feedback_queue_path = Path(
            os.getenv(
                "FOUNDATION_FEEDBACK_QUEUE_PATH",
                os.getenv("JARVIS_FEEDBACK_QUEUE_PATH", "backend/data/foundation_feedback_queue.jsonl"),
            )
        )
        self.feedback_queue_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit_raw_enabled = os.getenv("EVIDENCE_GUARD_AUDIT_RAW", "0").lower() in {"1", "true", "yes", "on"}
        self.audit_log_path = self.backend_root / "logs" / "evidence_guard_audit.jsonl"
        self._local_model: Any | None = None
        if self.audit_raw_enabled:
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)

    async def health(self) -> dict[str, Any]:
        timestamp = datetime.now(timezone.utc).isoformat()

        if not self.enabled:
            return {
                "enabled": False,
                "ready": False,
                "status": "gateway_disabled",
                "model_name": "foundation_model",
                "timestamp": timestamp,
            }

        if not self.base_url:
            local_mode = self._local_mode_health()
            if local_mode["configured"]:
                return {
                    "enabled": True,
                    "ready": local_mode["ready"],
                    "status": "local_adapter_mode",
                    "model_name": "foundation_model",
                    "timestamp": timestamp,
                    "local_adapter_mode": True,
                    "local_adapter_path": local_mode["adapter_path"],
                    "local_adapter_exists": local_mode["adapter_exists"],
                    "local_base_model": local_mode["base_model"],
                    "local_base_model_exists": local_mode["base_model_exists"],
                    "local_base_model_has_config": local_mode["base_model_has_config"],
                    "local_runtime_deps_ok": local_mode["deps_ok"],
                    "local_runtime_missing_deps": local_mode["missing_deps"],
                }

            return {
                "enabled": True,
                "ready": False,
                "status": "gateway_disabled",
                "model_name": "foundation_model",
                "timestamp": timestamp,
                "local_adapter_mode": False,
            }

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            try:
                resp = await client.get(f"{self.base_url}/health")
                if resp.is_success:
                    data = resp.json() if resp.content else {}
                    return {
                        "enabled": True,
                        "ready": True,
                        "status": data.get("status", "online"),
                        "model_name": data.get("model_name", "foundation_model"),
                        "timestamp": timestamp,
                    }
            except Exception:
                pass

        return {
            "enabled": True,
            "ready": False,
            "status": "unreachable",
            "model_name": "foundation_model",
            "timestamp": timestamp,
        }

    async def query(
        self,
        prompt: str,
        user_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        interaction_id = f"foundation_{uuid4().hex}"
        effective_context = dict(context or {})
        clinical_query = is_clinical_query(prompt)
        effective_context["_clinical_query"] = clinical_query

        policy_prompt = build_evidence_prefix(prompt, effective_context)
        evidence_present = clinical_query and (policy_prompt != NO_EVIDENCE_SENTINEL)
        effective_context["_clinical_evidence_present"] = evidence_present

        endpoint = str(effective_context.get("_endpoint") or "gateway.query")
        allow_ungrounded_local = bool(effective_context.get("_allow_ungrounded_dev_local_model"))

        if policy_prompt == NO_EVIDENCE_SENTINEL and allow_ungrounded_local and not self.base_url:
            local_mode = self._local_mode_health()
            if local_mode["configured"] and local_mode["ready"]:
                policy_prompt = (
                    "Development local-model mode: MedBuddy evidence was not available for this clinical query. "
                    "Answer carefully using general model knowledge, state uncertainty plainly, and do not claim "
                    "that MedBuddy verified the answer.\n\n"
                    f"User Question:\n{prompt.strip()}"
                )
                effective_context["_clinical_evidence_present"] = False
                effective_context["_dev_local_model_fallback"] = True

        if policy_prompt == NO_EVIDENCE_SENTINEL:
            _, safety = sanitize_output("", context=effective_context)
            safety = dict(safety)
            safety["policy_refusal"] = "no_evidence"
            safety["refused_no_citation"] = False
            self._audit_guardrail(
                endpoint=endpoint,
                user_id=user_id,
                raw_text="",
                safety=safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": CLINICAL_SAFE_REFUSAL,
                "confidence": 0.0,
                "source": "policy_refusal",
                "used_gateway": False,
                "safety": safety,
            }

        if not self.enabled:
            _, disabled_safety = sanitize_output("", context=effective_context)
            self._audit_guardrail(
                endpoint=endpoint,
                user_id=user_id,
                raw_text="",
                safety=disabled_safety,
            )
            return {
                "interaction_id": interaction_id,
                "text": (
                    "Foundation model gateway is disabled. "
                    "Using backend fallback assistant response pipeline."
                ),
                "confidence": 0.35,
                "source": "gateway_disabled",
                "used_gateway": False,
                "safety": disabled_safety,
            }

        payload = {
            "prompt": policy_prompt,
            "user_id": user_id,
            "context": effective_context,
            "interaction_id": interaction_id,
        }
        if effective_context.get("deterministic"):
            # Best-effort deterministic decoding; upstream runtime may ignore.
            payload.update(
                {
                    "do_sample": False,
                    "temperature": 0.0,
                    "top_p": 1.0,
                }
            )

        if self.enabled and self.base_url:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                try:
                    resp = await client.post(f"{self.base_url}/v1/generate", json=payload)
                    if resp.is_success:
                        data = resp.json() if resp.content else {}
                        raw_text = data.get("text") or data.get("output") or data.get("response") or ""
                        sanitized_text, safety = sanitize_output(raw_text, context=effective_context)
                        sanitized_text, policy_meta = enforce_reference_gate(sanitized_text, context=effective_context)
                        safety = {**safety, **policy_meta}

                        data["text"] = sanitized_text
                        data["safety"] = safety

                        if safety.get("blocked") or safety.get("trimmed") or safety.get("policy_refusal"):
                            logger.warning(
                                (
                                    "policy_or_guardrail_triggered interaction_id=%s blocked=%s reason=%s "
                                    "trimmed=%s trim_reason=%s policy_refusal=%s refused_no_citation=%s"
                                ),
                                interaction_id,
                                safety.get("blocked"),
                                safety.get("reason"),
                                safety.get("trimmed"),
                                safety.get("trim_reason"),
                                safety.get("policy_refusal"),
                                safety.get("refused_no_citation"),
                            )
                        self._audit_guardrail(
                            endpoint=endpoint,
                            user_id=user_id,
                            raw_text=raw_text,
                            safety=safety,
                        )

                        return {
                            "interaction_id": interaction_id,
                            "text": data.get("text", ""),
                            "confidence": float(data.get("confidence", 0.88)),
                            "source": "foundation_runtime",
                            "used_gateway": True,
                            "safety": data.get("safety", {"blocked": False, "trimmed": False}),
                        }
                except Exception:
                    pass

        if not self.base_url:
            local_mode = self._local_mode_health()
            if not local_mode["configured"] or not local_mode["ready"]:
                _, unavailable_safety = sanitize_output("", context=effective_context)
                self._audit_guardrail(
                    endpoint=endpoint,
                    user_id=user_id,
                    raw_text="",
                    safety=unavailable_safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": (
                        "Foundation local model is not configured or not ready yet. "
                        "Using backend fallback assistant response pipeline."
                    ),
                    "confidence": 0.35,
                    "source": "local_gateway_not_ready",
                    "used_gateway": False,
                    "safety": unavailable_safety,
                }
            try:
                raw_text = await self._generate_local_text(prompt=policy_prompt, context=effective_context)
                sanitized_text, safety = sanitize_output(raw_text, context=effective_context)
                sanitized_text, policy_meta = enforce_reference_gate(sanitized_text, context=effective_context)
                safety = {**safety, **policy_meta}
                if safety.get("blocked") or safety.get("trimmed") or safety.get("policy_refusal"):
                    logger.warning(
                        (
                            "policy_or_guardrail_triggered interaction_id=%s blocked=%s reason=%s "
                            "trimmed=%s trim_reason=%s policy_refusal=%s refused_no_citation=%s"
                        ),
                        interaction_id,
                        safety.get("blocked"),
                        safety.get("reason"),
                        safety.get("trimmed"),
                        safety.get("trim_reason"),
                        safety.get("policy_refusal"),
                        safety.get("refused_no_citation"),
                    )
                self._audit_guardrail(
                    endpoint=endpoint,
                    user_id=user_id,
                    raw_text=raw_text,
                    safety=safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": sanitized_text,
                    "confidence": 0.82,
                    "source": "foundation_local_model",
                    "used_gateway": True,
                    "safety": safety,
                }
            except Exception as exc:
                logger.exception("local_foundation_model_query_failed error=%s", exc)
                _, fallback_safety = sanitize_output("", context=effective_context)
                self._audit_guardrail(
                    endpoint=endpoint,
                    user_id=user_id,
                    raw_text="",
                    safety=fallback_safety,
                )
                return {
                    "interaction_id": interaction_id,
                    "text": "Local foundation model is unavailable. Please try again shortly.",
                    "confidence": 0.2,
                    "source": "local_model_unavailable",
                    "used_gateway": False,
                    "safety": fallback_safety,
                }

        # Fallback behavior until model runtime is available.
        _, fallback_safety = sanitize_output("", context=effective_context)
        self._audit_guardrail(
            endpoint=endpoint,
            user_id=user_id,
            raw_text="",
            safety=fallback_safety,
        )
        return {
            "interaction_id": interaction_id,
            "text": (
                "Foundation model runtime is not connected yet. "
                "Using backend fallback assistant response pipeline."
            ),
            "confidence": 0.35,
            "source": "backend_fallback",
            "used_gateway": False,
            "safety": fallback_safety,
        }

    def _get_local_model(self) -> Any:
        if self._local_model is not None:
            return self._local_model

        ai_src = self.project_root / "ai-model" / "src"
        if str(ai_src) not in sys.path:
            sys.path.insert(0, str(ai_src))

        from inference.medbuddy_ai import MedBuddyAI

        data_dir = os.getenv("FOUNDATION_LOCAL_DATA_DIR", os.getenv("JARVIS_LOCAL_DATA_DIR"))
        model_kwargs: dict[str, Any] = {}
        if data_dir:
            model_kwargs["data_dir"] = data_dir
        self._local_model = MedBuddyAI(**model_kwargs)
        return self._local_model

    @staticmethod
    def _local_mode_health() -> dict[str, Any]:
        adapter_path_raw = os.getenv("FOUNDATION_LOCAL_ADAPTER_PATH", os.getenv("JARVIS_LOCAL_ADAPTER_PATH", "")).strip()
        base_model_raw = os.getenv("FOUNDATION_LOCAL_BASE_MODEL", os.getenv("JARVIS_LOCAL_BASE_MODEL", "")).strip()

        adapter_path = ""
        adapter_exists = False
        if adapter_path_raw:
            adapter_path = str(Path(adapter_path_raw).expanduser())
            adapter_exists = Path(adapter_path).exists()

        base_model = ""
        base_model_exists = False
        base_model_has_config = False
        if base_model_raw:
            base_model = str(Path(base_model_raw).expanduser())
            base_model_path = Path(base_model)
            base_model_exists = base_model_path.exists()
            if base_model_path.is_dir():
                base_model_has_config = (base_model_path / "config.json").exists()
            else:
                base_model_has_config = base_model_path.name == "config.json"

        missing_deps = []
        for dep in ("transformers", "peft", "accelerate", "safetensors"):
            if importlib.util.find_spec(dep) is None:
                missing_deps.append(dep)

        configured = bool(adapter_path_raw or base_model_raw)
        deps_ok = not missing_deps
        adapter_ready = adapter_exists or not adapter_path_raw
        base_model_ready = bool(base_model_raw) and base_model_exists and base_model_has_config
        ready = configured and deps_ok and adapter_ready and base_model_ready

        return {
            "configured": configured,
            "adapter_path": adapter_path or None,
            "adapter_exists": adapter_exists,
            "base_model": base_model or None,
            "base_model_exists": base_model_exists,
            "base_model_has_config": base_model_has_config,
            "deps_ok": deps_ok,
            "missing_deps": missing_deps,
            "ready": ready,
        }

    async def _generate_local_text(self, prompt: str, context: dict[str, Any]) -> str:
        model = self._get_local_model()
        deterministic = bool(context.get("deterministic"))

        local_generate_kwargs: dict[str, Any] = {}
        if deterministic:
            local_generate_kwargs = {
                "do_sample": False,
                "temperature": 0.0,
                "top_p": 1.0,
            }
        local_generate_kwargs["max_new_tokens"] = self.local_max_new_tokens

        return await asyncio.wait_for(
            asyncio.to_thread(
                self._invoke_local_model,
                model,
                prompt,
                local_generate_kwargs,
            ),
            timeout=self.local_generate_timeout_seconds,
        )

    @staticmethod
    def _invoke_local_model(
        model: Any,
        prompt: str,
        local_generate_kwargs: dict[str, Any],
    ) -> str:
        generation_method = getattr(model, "generate", None)
        if callable(generation_method):
            output = FoundationModelGateway._call_model_callable(
                fn=generation_method,
                prompt=prompt,
                extra_kwargs=local_generate_kwargs,
            )
            return str(output).strip()

        chat_method = getattr(model, "chat", None)
        if callable(chat_method):
            output = FoundationModelGateway._call_model_callable(
                fn=chat_method,
                prompt=prompt,
                extra_kwargs={},
            )
            return str(output).strip()

        query_method = getattr(model, "query", None)
        if callable(query_method):
            output = FoundationModelGateway._call_model_callable(
                fn=query_method,
                prompt=prompt,
                extra_kwargs={},
            )
            return str(output).strip()

        raise RuntimeError("Local foundation model does not expose generate/chat/query.")

    @staticmethod
    def _call_model_callable(fn: Any, prompt: str, extra_kwargs: dict[str, Any]) -> Any:
        try:
            sig = inspect.signature(fn)
            accepted_kwargs = {k: v for k, v in extra_kwargs.items() if k in sig.parameters}
            if accepted_kwargs:
                try:
                    return fn(prompt, **accepted_kwargs)
                except TypeError:
                    pass
        except (TypeError, ValueError):
            pass

        try:
            return fn(prompt)
        except TypeError:
            pass

        for named_prompt_arg in ("prompt", "query", "message", "instruction", "text"):
            try:
                return fn(**{named_prompt_arg: prompt})
            except TypeError:
                continue

        raise RuntimeError("Failed to invoke local foundation model callable.")

    def _audit_guardrail(
        self,
        endpoint: str,
        user_id: str | None,
        raw_text: str,
        safety: dict[str, Any],
    ) -> None:
        if not self.audit_raw_enabled:
            return

        try:
            raw_bytes = raw_text.encode("utf-8", errors="ignore")
            row = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "endpoint": endpoint,
                "user_id": user_id,
                "raw_len": len(raw_text),
                "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "safety": safety,
            }
            with self.audit_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except Exception as exc:
            logger.warning("failed_to_write_evidence_guard_audit error=%s", exc)

    async def enqueue_feedback(
        self,
        interaction_id: str,
        user_id: str | None,
        rating: int,
        correction: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        row = {
            "interaction_id": interaction_id,
            "user_id": user_id,
            "rating": rating,
            "correction": correction,
            "metadata": metadata or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        with self.feedback_queue_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")

        return {
            "queued": True,
            "queue_path": str(self.feedback_queue_path),
            "interaction_id": interaction_id,
        }
