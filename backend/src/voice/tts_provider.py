from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path

import httpx


class TTSProvider(ABC):
    def resolve_voice(self, voice: str) -> dict[str, str | None]:
        return {
            "voice": str(voice or "").strip() or None,
            "voice_id": None,
            "voice_source": "provider_default",
        }

    @abstractmethod
    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        raise NotImplementedError


class ArtlistTTSProvider(TTSProvider):
    """Dev-only Artlist provider placeholder using official API variables if available."""

    @staticmethod
    def _voice_env_key(voice: str) -> str:
        normalized = re.sub(r"[^A-Za-z0-9]+", "_", voice or "").strip("_").upper()
        return f"ARTLIST_VOICE_ID_{normalized}" if normalized else "ARTLIST_VOICE_ID"

    def resolve_voice(self, voice: str) -> dict[str, str | None]:
        requested = str(voice or "").strip()
        default_voice_id = os.getenv("ARTLIST_VOICE_ID", "117")
        env_voice_id = os.getenv(self._voice_env_key(requested), default_voice_id)
        is_direct_id = requested.isdigit()
        return {
            "voice": requested or None,
            "voice_id": requested if is_direct_id else str(env_voice_id),
            "voice_source": "direct_id" if is_direct_id else "env_or_default",
        }

    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        api_base = os.getenv("ARTLIST_API_BASE") or os.getenv("ARTList_API_BASE")
        token = os.getenv("ARTLIST_TOKEN") or os.getenv("ARTList_TOKEN")
        if not api_base or not token:
            raise NotImplementedError(
                "Artlist TTS is not configured. Set ARTLIST_API_BASE and ARTLIST_TOKEN for official API use. "
                "Web UI scraping is intentionally not supported."
            )

        # Support either an explicit numeric voice_id or env-mapped profile names.
        resolved = self.resolve_voice(voice)
        voice_id = str(resolved.get("voice_id") or os.getenv("ARTLIST_VOICE_ID", "117"))

        payload = {
            "text": text,
            "voice": voice,
            "language": language,
            "speed": speed,
            "voice_id": voice_id,
            "model_group_id": os.getenv("ARTLIST_MODEL_GROUP_ID", "206"),
        }
        headers = {"Authorization": f"Bearer {token}"}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(f"{api_base.rstrip('/')}/v1/tts", json=payload, headers=headers)
            if not response.is_success:
                raise RuntimeError(f"Artlist TTS request failed: HTTP {response.status_code}")
            return response.content


class ElevenLabsProvider(TTSProvider):
    def __init__(self) -> None:
        self.api_key = self._resolve_api_key()
        self.base = os.getenv("ELEVENLABS_API_BASE", "https://api.elevenlabs.io")
        self.voice_id = os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")
        self.model_id = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")
        raw_voice_map = os.getenv("ELEVENLABS_VOICE_MAP", "{}")
        try:
            parsed = json.loads(raw_voice_map)
            if isinstance(parsed, dict):
                self.voice_map = {str(k).strip().lower(): str(v).strip() for k, v in parsed.items() if str(v).strip()}
            else:
                self.voice_map = {}
        except Exception:
            self.voice_map = {}

    @staticmethod
    def _resolve_api_key() -> str | None:
        from_env = os.getenv("ELEVENLABS_API_KEY")
        if from_env:
            return from_env.strip()

        key_file = os.getenv("ELEVENLABS_API_KEY_FILE", "elevenLABSAPI.txt")
        if os.path.exists(key_file):
            content = open(key_file, "r", encoding="utf-8").read().strip()
            if content:
                return content
        return None

    def _resolve_voice(self, voice: str) -> tuple[str, str]:
        requested = str(voice or "").strip()
        if not requested:
            return self.voice_id, "default"

        # If caller passed a direct ElevenLabs voice id, use it as-is.
        if re.fullmatch(r"[A-Za-z0-9]{16,}", requested):
            return requested, "direct_id"

        mapped = self.voice_map.get(requested.lower())
        if mapped:
            return mapped, "voice_map"

        normalized = re.sub(r"[^A-Za-z0-9]+", "_", requested).strip("_").upper()
        if normalized:
            env_key = f"ELEVENLABS_VOICE_ID_{normalized}"
            env_mapped = os.getenv(env_key)
            if env_mapped:
                return env_mapped.strip(), f"env:{env_key}"

        return self.voice_id, "default"

    def resolve_voice(self, voice: str) -> dict[str, str | None]:
        voice_id, voice_source = self._resolve_voice(voice)
        return {
            "voice": str(voice or "").strip() or None,
            "voice_id": voice_id,
            "voice_source": voice_source,
        }

    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        if not self.api_key:
            raise NotImplementedError("ElevenLabs API key not configured.")

        voice_id, _ = self._resolve_voice(voice)
        payload = {
            "text": text,
            "model_id": self.model_id,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75,
                "style": 0.25,
                "use_speaker_boost": True,
            },
        }
        headers = {
            "xi-api-key": self.api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=40.0) as client:
            response = await client.post(
                f"{self.base.rstrip('/')}/v1/text-to-speech/{voice_id}",
                json=payload,
                headers=headers,
            )
            if not response.is_success:
                raise RuntimeError(f"ElevenLabs TTS request failed: HTTP {response.status_code}")
            return response.content


class StaticMP3Provider(TTSProvider):
    """
    Return pre-recorded local MP3 bytes instead of synthesizing text.

    Useful as an offline fallback or when using a fixed branded voice clip.
    """

    def __init__(self) -> None:
        self.default_mp3_path = os.getenv("STATIC_TTS_MP3_PATH", "backend/data/voice/eve_default.mp3")
        raw_map = os.getenv("STATIC_TTS_PROFILE_MAP", "{}")
        try:
            parsed = json.loads(raw_map)
            if isinstance(parsed, dict):
                self.profile_map = {
                    str(k).strip().lower(): str(v).strip()
                    for k, v in parsed.items()
                    if str(v).strip()
                }
            else:
                self.profile_map = {}
        except Exception:
            self.profile_map = {}

    def _resolve_path(self, voice: str) -> Path:
        key = str(voice or "").strip().lower()
        mapped = self.profile_map.get(key)
        candidate = mapped or self.default_mp3_path
        return Path(candidate)

    def resolve_voice(self, voice: str) -> dict[str, str | None]:
        path = self._resolve_path(voice)
        key = str(voice or "").strip().lower()
        return {
            "voice": str(voice or "").strip() or None,
            "voice_id": str(path),
            "voice_source": "profile_map" if key and key in self.profile_map else "default_path",
        }

    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        _ = text
        _ = language
        _ = speed
        path = self._resolve_path(voice)
        if not path.exists() or not path.is_file():
            raise NotImplementedError(
                f"Static MP3 not configured for profile '{voice}'. "
                f"Expected file: {path}"
            )
        data = path.read_bytes()
        if not data:
            raise NotImplementedError(f"Static MP3 is empty: {path}")
        return data


class NullTTSProvider(TTSProvider):
    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        return b""
