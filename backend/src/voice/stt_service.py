from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path


class STTService:
    def __init__(self) -> None:
        self.model_name = os.getenv("STT_WHISPER_MODEL", "base")
        self._model = None

    def _load_model(self):
        if self._model is not None:
            return self._model

        try:
            import whisper  # type: ignore
        except Exception as exc:
            raise NotImplementedError(
                "STT is not configured. Install openai-whisper and ffmpeg, "
                "or provide text queries directly."
            ) from exc

        self._model = whisper.load_model(self.model_name)
        return self._model

    async def transcribe(self, audio_bytes: bytes, mime_type: str | None = None) -> str:
        if not audio_bytes:
            raise ValueError("No audio payload provided.")

        # Lightweight test/dev hook when whisper isn't installed.
        if os.getenv("STT_ALLOW_TEXT_PREFIX", "0").lower() in {"1", "true", "yes", "on"}:
            if audio_bytes.startswith(b"TEXT:"):
                return audio_bytes[5:].decode("utf-8", errors="ignore").strip()

        ext = {
            "audio/m4a": ".m4a",
            "audio/mp4": ".m4a",
            "audio/wav": ".wav",
            "audio/x-wav": ".wav",
            "audio/mpeg": ".mp3",
            "audio/mp3": ".mp3",
        }.get((mime_type or "").lower(), ".wav")

        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = Path(tmp.name)

        try:
            model = self._load_model()

            def _run() -> str:
                result = model.transcribe(str(tmp_path))
                return str(result.get("text") or "").strip()

            text = await asyncio.to_thread(_run)
            if not text:
                raise RuntimeError("Speech transcription returned empty text.")
            return text
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
