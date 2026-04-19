"""
EHR sync service scaffolding.

Implements SMART on FHIR-style connect/patient/condition flow with:
- provider-specific configuration via environment variables
- simulation fallback mode for local development
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx


class EHRSyncService:
    """Service layer for EHR connectivity and diagnosis import."""

    def __init__(self) -> None:
        self._session_cache: dict[str, dict[str, Any]] = {}

    async def connect(self, provider: str, user_id: str | None = None) -> dict[str, Any]:
        """
        Create/connect an EHR session.

        In production this should exchange OAuth code for an access token.
        For now it supports:
        - simulation mode (default)
        - optional live metadata call if base URL is configured
        """
        provider_key = self._normalize_provider(provider)
        simulation = self._is_simulation_enabled(provider_key)

        if simulation:
            return self._build_simulation_session(provider_key, user_id)

        base_url = self._provider_base_url(provider_key)
        if not base_url:
            return self._build_simulation_session(provider_key, user_id)

        # Lightweight "contact check" to verify backend can reach configured FHIR host.
        async with httpx.AsyncClient(timeout=8.0) as client:
            try:
                await client.get(f"{base_url}/metadata")
            except Exception:
                # Degrade safely to simulation session when external EHR is unavailable.
                return self._build_simulation_session(provider_key, user_id)

        # Placeholder token/session for route wiring.
        session = {
            "provider": provider_key,
            "authorized": True,
            "accessToken": f"live-token-{provider_key}",
            "patientID": f"{provider_key}-patient-001",
            "patientDisplayName": "Connected EHR Patient",
            "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        }
        self._session_cache[self._session_cache_key(provider_key, user_id)] = session
        return session

    async def get_patient(self, provider: str, patient_id: str | None = None) -> dict[str, Any]:
        """Return a normalized patient summary from EHR."""
        provider_key = self._normalize_provider(provider)
        patient_id = patient_id or f"{provider_key}-patient-001"

        # Future live flow: GET /Patient/{id}
        return {
            "id": patient_id,
            "full_name": "Local Test Patient",
            "birth_date": "1985-01-01",
            "gender": "unknown",
        }

    async def get_conditions(self, provider: str, patient_id: str) -> list[dict[str, Any]]:
        """Return normalized condition resources (FHIR Condition -> app schema)."""
        provider_key = self._normalize_provider(provider)
        _ = patient_id

        if provider_key == "epic":
            return [
                {
                    "id": "epic-cond-001",
                    "code": "I10",
                    "display": "Essential (primary) hypertension",
                    "system": "http://hl7.org/fhir/sid/icd-10-cm",
                    "recorded_date": datetime.now(timezone.utc).isoformat(),
                },
                {
                    "id": "epic-cond-002",
                    "code": "E78.5",
                    "display": "Hyperlipidemia, unspecified",
                    "system": "http://hl7.org/fhir/sid/icd-10-cm",
                    "recorded_date": datetime.now(timezone.utc).isoformat(),
                },
            ]
        if provider_key == "cerner":
            return [
                {
                    "id": "cerner-cond-001",
                    "code": "E11.9",
                    "display": "Type 2 diabetes mellitus without complications",
                    "system": "http://hl7.org/fhir/sid/icd-10-cm",
                    "recorded_date": datetime.now(timezone.utc).isoformat(),
                }
            ]
        if provider_key == "athenahealth":
            return [
                {
                    "id": "athena-cond-001",
                    "code": "J45.909",
                    "display": "Unspecified asthma, uncomplicated",
                    "system": "http://hl7.org/fhir/sid/icd-10-cm",
                    "recorded_date": datetime.now(timezone.utc).isoformat(),
                }
            ]

        return [
            {
                "id": "allscripts-cond-001",
                "code": "F41.9",
                "display": "Anxiety disorder, unspecified",
                "system": "http://hl7.org/fhir/sid/icd-10-cm",
                "recorded_date": datetime.now(timezone.utc).isoformat(),
            }
        ]

    def _provider_base_url(self, provider: str) -> str | None:
        env_key = f"EHR_{provider.upper()}_FHIR_BASE_URL"
        value = os.getenv(env_key)
        return value.rstrip("/") if value else None

    def _is_simulation_enabled(self, provider: str) -> bool:
        provider_toggle = os.getenv(f"EHR_{provider.upper()}_SIMULATION", "")
        global_toggle = os.getenv("EHR_SIMULATION_MODE", "true")
        raw = provider_toggle or global_toggle
        return raw.lower() in {"1", "true", "yes", "on"}

    def _build_simulation_session(self, provider: str, user_id: str | None) -> dict[str, Any]:
        key = self._session_cache_key(provider, user_id)
        existing = self._session_cache.get(key)
        if existing:
            return existing

        session = {
            "provider": provider,
            "authorized": True,
            "accessToken": f"local-dev-token-{provider}",
            "patientID": f"local-patient-{provider}",
            "patientDisplayName": "Local Test Patient",
            "expiresAt": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        }
        self._session_cache[key] = session
        return session

    def _session_cache_key(self, provider: str, user_id: str | None) -> str:
        return f"{provider}:{user_id or 'anonymous'}"

    def _normalize_provider(self, provider: str) -> str:
        normalized = provider.strip().lower()
        aliases = {
            "oracle_cerner": "cerner",
            "oracle-cerner": "cerner",
            "athena": "athenahealth",
            "allscripts_tsunami": "allscripts",
        }
        return aliases.get(normalized, normalized)
