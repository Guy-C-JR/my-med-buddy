from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from voice.tts_service import TTSService


class FakeProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def synthesize(self, text: str, voice: str, *, language: str = "en", speed: float = 1.0) -> bytes:
        self.calls += 1
        return b"FAKE_MP3_BYTES"


def test_tts_cache_key_and_cache_hit(tmp_path: Path) -> None:
    service = TTSService(provider_name="null", cache_dir=str(tmp_path))
    provider = FakeProvider()
    service.provider = provider  # type: ignore[assignment]

    first = asyncio.run(service.synthesize_eve("Hello from EVE"))
    second = asyncio.run(service.synthesize_eve("Hello from EVE"))

    assert first["cache_key"] == second["cache_key"]
    assert first["audio_available"] is True
    assert second["cache_hit"] is True
    assert provider.calls == 1
