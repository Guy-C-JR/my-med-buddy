"""
Voice AI Toolkit service scaffolding.

This module wires API contracts expected by iOS for:
- transcript refinement (STT post-processing)
- speech synthesis metadata
"""

from __future__ import annotations

import base64
import os
import re
from datetime import datetime, timezone
from typing import Any


class VoiceAIToolkitService:
    """Provider abstraction for voice toolkit integration."""

    def __init__(self) -> None:
        self.provider_name = os.getenv("VOICE_PROVIDER_DEFAULT", "ai_toolkit")

    async def refine_transcript(
        self,
        transcript_hint: str,
        provider: str = "ai_toolkit",
        language: str = "en-US",
    ) -> dict[str, Any]:
        """
        Refine a rough transcript hint.

        In production this should call your external ASR/cleanup model.
        """
        _ = language
        selected_provider = provider or self.provider_name
        cleaned = self._clean_transcript(transcript_hint)
        return {
            "text": cleaned,
            "confidence": 0.96 if selected_provider == "ai_toolkit" else 0.9,
            "provider": selected_provider,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def synthesize_speech(
        self,
        text: str,
        voice_profile: str,
        provider: str = "ai_toolkit",
    ) -> dict[str, Any]:
        """
        Produce TTS metadata for client playback.

        In production this should call your TTS engine and return a real URL or base64 audio.
        """
        selected_provider = provider or self.provider_name
        audio_url = f"/audio/{selected_provider}/{voice_profile}/{abs(hash(text))}.wav"
        fake_wav = self._build_placeholder_audio_bytes(text)
        return {
            "audio_base64": base64.b64encode(fake_wav).decode("utf-8"),
            "audio_url": audio_url,
            "format": "wav",
            "voice_profile": voice_profile,
            "provider": selected_provider,
            "duration_seconds": round(max(len(text) * 0.055, 0.4), 2),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def _clean_transcript(self, text: str) -> str:
        collapsed = re.sub(r"\s+", " ", text).strip()
        if not collapsed:
            return text

        # Normalize common wake-word artifacts.
        collapsed = re.sub(r"^hey\s+med\s+buddy[, ]*", "", collapsed, flags=re.IGNORECASE)
        if collapsed and collapsed[-1] not in {"?", "!", "."}:
            collapsed = f"{collapsed}."
        return collapsed[0].upper() + collapsed[1:] if len(collapsed) > 1 else collapsed.upper()

    def _build_placeholder_audio_bytes(self, text: str) -> bytes:
        """
        Return deterministic placeholder bytes.
        This is intentionally not a real WAV encoder, but keeps the interface wired.
        """
        payload = f"VOICE_PLACEHOLDER::{text}".encode("utf-8")
        return payload[:2048]
