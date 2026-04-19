from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .tts_provider import ArtlistTTSProvider, ElevenLabsProvider, NullTTSProvider, StaticMP3Provider, TTSProvider


class TTSService:
    def __init__(self, provider_name: str | None = None, cache_dir: str | None = None) -> None:
        self.provider_name = (provider_name or os.getenv("TTS_PROVIDER", "null")).strip().lower()
        self.default_voice_name = os.getenv("EVE_VOICE_NAME", "Essence")
        self.voice_id = str(os.getenv("ARTLIST_VOICE_ID", "117"))
        self.model_group_id = str(os.getenv("ARTLIST_MODEL_GROUP_ID", "206"))
        self.language = os.getenv("ARTLIST_LANGUAGE", "English")
        self.cache_dir = Path(cache_dir or os.getenv("TTS_CACHE_DIR", "backend/data/tts_cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.provider = self._select_provider(self.provider_name)
        self.voice_profile_map = self._load_voice_profile_map()

    def _select_provider(self, name: str) -> TTSProvider:
        if name == "artlist":
            return ArtlistTTSProvider()
        if name == "elevenlabs":
            return ElevenLabsProvider()
        if name in {"static", "static_mp3", "recorded"}:
            return StaticMP3Provider()
        return NullTTSProvider()

    def _load_voice_profile_map(self) -> dict[str, str]:
        raw_map = os.getenv("EVE_VOICE_PROFILE_MAP", "{}").strip()
        loaded: dict[str, str] = {}
        if raw_map:
            try:
                parsed = json.loads(raw_map)
                if isinstance(parsed, dict):
                    loaded = {
                        str(k).strip().lower(): str(v).strip()
                        for k, v in parsed.items()
                        if str(v).strip()
                    }
            except Exception:
                loaded = {}

        # Safe defaults so app voice-profile names can map to a model/provider voice.
        if "eve" not in loaded:
            loaded["eve"] = self.default_voice_name
        if "default" not in loaded:
            loaded["default"] = self.default_voice_name
        return loaded

    @staticmethod
    def _normalize_profile_key(profile: str | None) -> str:
        return re.sub(r"\s+", " ", str(profile or "").strip().lower())

    def _resolve_voice_name(self, voice_profile: str | None) -> str:
        normalized = self._normalize_profile_key(voice_profile)
        if normalized and normalized in self.voice_profile_map:
            return self.voice_profile_map[normalized]
        return str(voice_profile or self.default_voice_name).strip() or self.default_voice_name

    def _resolve_provider(self, provider_name: str | None) -> tuple[str, TTSProvider]:
        selected = (provider_name or self.provider_name).strip().lower()
        if selected == self.provider_name:
            return selected, self.provider
        return selected, self._select_provider(selected)

    def _cache_key(
        self,
        text: str,
        *,
        provider_name: str,
        voice_name: str,
        voice_profile: str,
        provider_voice_id: str | None,
    ) -> str:
        payload = (
            f"{provider_name}|{voice_profile}|{voice_name}|{provider_voice_id or self.voice_id}|"
            f"{self.model_group_id}|{self.language}|{text}"
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def cache_path(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.mp3"

    async def synthesize_eve(
        self,
        text: str,
        *,
        voice_profile: str | None = None,
        provider_name: str | None = None,
        speed: float = 1.0,
    ) -> dict[str, Any]:
        resolved_voice_profile = str(voice_profile or "default").strip() or "default"
        resolved_voice_name = self._resolve_voice_name(resolved_voice_profile)
        resolved_provider_name, resolved_provider = self._resolve_provider(provider_name)
        if hasattr(resolved_provider, "resolve_voice"):
            resolved_voice_meta = resolved_provider.resolve_voice(resolved_voice_name)
        else:
            resolved_voice_meta = {
                "voice": resolved_voice_name,
                "voice_id": self.voice_id,
                "voice_source": "service_default",
            }
        resolved_voice_id = str(resolved_voice_meta.get("voice_id") or self.voice_id)
        resolved_voice_source = str(resolved_voice_meta.get("voice_source") or "provider_default")
        key = self._cache_key(
            text,
            provider_name=resolved_provider_name,
            voice_name=resolved_voice_name,
            voice_profile=resolved_voice_profile,
            provider_voice_id=resolved_voice_id,
        )
        path = self.cache_path(key)

        if path.exists() and path.stat().st_size > 0:
            audio = path.read_bytes()
            return {
                "audio_bytes": audio,
                "cache_key": key,
                "cache_hit": True,
                "audio_available": True,
                "provider": resolved_provider_name,
                "voice_profile": resolved_voice_profile,
                "voice": resolved_voice_name,
                "voice_id": resolved_voice_id,
                "voice_source": resolved_voice_source,
                "model_group_id": self.model_group_id,
                "language": self.language,
            }

        try:
            audio = await resolved_provider.synthesize(
                text=text,
                voice=resolved_voice_name,
                language=self.language,
                speed=speed,
            )
        except NotImplementedError:
            audio = b""
        except Exception:
            audio = b""

        if audio:
            path.write_bytes(audio)

        return {
            "audio_bytes": audio,
            "cache_key": key,
            "cache_hit": False,
            "audio_available": bool(audio),
            "provider": resolved_provider_name,
            "voice_profile": resolved_voice_profile,
            "voice": resolved_voice_name,
            "voice_id": resolved_voice_id,
            "voice_source": resolved_voice_source,
            "model_group_id": self.model_group_id,
            "language": self.language,
        }
