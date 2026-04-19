# src/voice/jarvis_voice.py
"""
JARVIS voice synthesis + playback

Goals:
- Stable on macOS (Apple Silicon) with Coqui TTS (XTTS v2) running on CPU by default.
- Works even when sounddevice/soundfile are not installed (uses OS playback fallback, e.g., afplay).
- Avoids "multi-speaker but no `speaker` is provided" by always supplying `speaker_wav` when available.
- Cleans text so symbols/markdown don't get spoken.
- Defaults to English for the owner ("Guy") and uses the owner's name instead of overusing "sir".
"""

from __future__ import annotations

import os
import re
import sys
import time
import shutil
import logging
import tempfile
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# -----------------------------
# Optional audio playback libs
# -----------------------------
AUDIO_AVAILABLE = False
try:
    import sounddevice as sd  # type: ignore
    import soundfile as sf  # type: ignore
    AUDIO_AVAILABLE = True
except Exception:
    AUDIO_AVAILABLE = False


# -----------------------------
# Coqui TTS (optional)
# -----------------------------
COQUI_AVAILABLE = False
try:
    from TTS.api import TTS  # type: ignore
    COQUI_AVAILABLE = True
except Exception:
    COQUI_AVAILABLE = False


@dataclass
class VoiceProfile:
    key: str
    name: str
    description: str = ""
    # XTTS voice cloning reference audio (recommended)
    speaker_wav: Optional[str] = None  # path relative to project root
    # language code for XTTS (e.g., "en")
    language: str = "en"
    # If using a multi-speaker non-XTTS model, you can set `speaker` here
    speaker: Optional[str] = None
    # Only the owner can use this voice
    is_owner_only: bool = False
    # Speed/style knobs (applied via text formatting + pauses; XTTS has limited native controls)
    crisp: bool = True


def _project_root() -> Path:
    # src/voice/jarvis_voice.py -> project root is 3 levels up
    return Path(__file__).resolve().parents[2]


def _exists(rel_or_abs: str) -> Optional[str]:
    p = Path(rel_or_abs)
    if p.is_absolute() and p.exists():
        return str(p)
    root = _project_root()
    p2 = root / rel_or_abs
    if p2.exists():
        return str(p2)
    return None


def _os_play_cmd() -> Optional[list]:
    """Return a command prefix to play a wav file on this OS."""
    if sys.platform == "darwin":
        return ["afplay"]
    if sys.platform.startswith("linux"):
        # try common players
        for cmd in ("paplay", "aplay", "play"):
            if shutil.which(cmd):
                return [cmd]
        return None
    if sys.platform.startswith("win"):
        return None
    return None


def _play_audio_os(path: str) -> bool:
    cmd = _os_play_cmd()
    if not cmd:
        return False
    try:
        subprocess.run(cmd + [path], check=False)
        return True
    except Exception:
        return False


# -----------------------------
# Text cleanup / style
# -----------------------------
_MD_CODEBLOCK = re.compile(r"```.*?```", re.DOTALL)
_MD_INLINE = re.compile(r"`([^`]*)`")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BRACKETED = re.compile(r"[\[\]\(\)\{\}<>]")
_MULTI_SPACE = re.compile(r"\s{2,}")

# Characters that often get read in an annoying way
_BAD_SYMBOLS = re.compile(r"[#*_~^=|\\]+")

def clean_text(text: str) -> str:
    """Remove markdown / symbols that cause weird spoken output, keep punctuation for natural phrasing."""
    if not text:
        return ""

    t = text.strip()

    # remove code blocks + inline code
    t = _MD_CODEBLOCK.sub(" ", t)
    t = _MD_INLINE.sub(r"\1", t)

    # convert markdown links -> just the visible text
    t = _MD_LINK.sub(r"\1", t)

    # remove stray brackets
    t = _BRACKETED.sub(" ", t)

    # remove junk symbols
    t = _BAD_SYMBOLS.sub(" ", t)

    # collapse whitespace
    t = _MULTI_SPACE.sub(" ", t).strip()

    # Keep it sane
    return t


def jarvis_style(text: str, owner_name: Optional[str], crisp: bool = True) -> str:
    """
    Add slight "JARVIS-ness" without overdoing it.
    - Uses owner's name occasionally.
    - Adds punctuation for pacing (helps sound less robotic).
    """
    t = clean_text(text)

    if not t:
        return ""

    # Make sure sentences end with punctuation so XTTS doesn't trail off
    if t[-1] not in ".!?":
        t += "."

    # Prefer "Guy" over constant "sir"
    if owner_name:
        # If the owner's name isn't already in the first clause, prepend once in a while.
        if owner_name.lower() not in t[:40].lower():
            # Use a light touch: "Guy," not "Sir,"
            t = f"{owner_name}, {t}"

    # Crisp: slightly shorter pauses by limiting excessive ellipses
    if crisp:
        t = t.replace("...", ".").replace("..", ".")
        # Encourage clear phrasing
        t = t.replace(";", ",")
    return t


class JARVISVoice:
    def __init__(
        self,
        owner_id: str = "owner",
        owner_name: str = "Guy",
        default_language: str = "en",
        default_voice: str = "jarvis",
        model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2",
        use_mps: bool = False,
        enable_mps_fallback: bool = True,
    ):
        """
        - model_name defaults to XTTS v2 for voice cloning.
        - On Apple Silicon, XTTS is most stable on CPU. You *can* try MPS, but some ops fallback or fail.
        """
        self.owner_id = owner_id
        self.owner_name = owner_name
        self.default_language = default_language or "en"
        self.default_voice = default_voice
        self.model_name = model_name
        self.use_mps = use_mps
        self.enable_mps_fallback = enable_mps_fallback

        self.tts_coqui = None
        self._device = "cpu"

        self._init_profiles()
        self._init_engines()

        logger.info(f"JARVIS Voice ready | engine={'coqui' if self.tts_coqui else 'none'} | device={self._device} | default_lang={self.default_language}")

    # -----------------------------
    # Setup
    # -----------------------------
    def _init_profiles(self):
        # Default jarvis sample path (you already generated a mono 22k wav)
        default_sample = "voice_samples/jarvis_sample_22k_mono.wav"
        sample_path = _exists(default_sample)

        self.voice_profiles: Dict[str, VoiceProfile] = {
            "jarvis": VoiceProfile(
                key="jarvis",
                name="JARVIS",
                description="Crisp, helpful, slightly theatrical assistant voice (XTTS clone).",
                speaker_wav=default_sample if sample_path else None,
                language="en",
                is_owner_only=False,
                crisp=True,
            ),
            "default": VoiceProfile(
                key="default",
                name="Default",
                description="Fallback voice (no cloning).",
                speaker_wav=None,
                language="en",
                is_owner_only=False,
                crisp=False,
            ),
        }

    def _init_engines(self):
        if not COQUI_AVAILABLE:
            logger.warning("Coqui TTS not available. Install with: python -m pip install TTS")
            return

        # MPS fallback env var must be set BEFORE torch ops happen.
        if self.enable_mps_fallback:
            os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

        try:
            self.tts_coqui = TTS(self.model_name, gpu=False)
            self._device = "cpu"

            # Optional: move to MPS
            if self.use_mps:
                try:
                    import torch  # type: ignore
                    if torch.backends.mps.is_available():
                        self.tts_coqui.to("mps")
                        self._device = "mps"
                        logger.info("Using Apple MPS for TTS (fallback may be used for unsupported ops).")
                    else:
                        logger.info("MPS not available; staying on CPU.")
                except Exception as e:
                    logger.warning(f"Could not enable MPS. Staying on CPU. Reason: {e}")

            logger.info("Coqui TTS available")
        except Exception as e:
            self.tts_coqui = None
            logger.error(f"Failed to initialize Coqui TTS: {e}")

        if not AUDIO_AVAILABLE:
            logger.warning("Audio playback libs not available (sounddevice/soundfile). Will use OS playback fallback (afplay on macOS).")

    # -----------------------------
    # Public API
    # -----------------------------
    def speak(
        self,
        text: str,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        save_path: Optional[str] = None,
        play: bool = True,
    ) -> Optional[str]:
        """
        Synthesize speech to a wav file and (optionally) play it.

        Returns:
            Path to wav file (if generated), else None.
        """
        voice_key = voice or self.default_voice or "default"
        profile = self.voice_profiles.get(voice_key, self.voice_profiles["default"])

        lang = (language or profile.language or self.default_language or "en").strip()
        if not lang:
            lang = "en"

        styled = jarvis_style(text, owner_name=self.owner_name if voice_key == "jarvis" else None, crisp=profile.crisp)

        if not styled:
            return None

        if self.tts_coqui:
            return self._speak_coqui(styled, profile, lang, save_path=save_path, play=play)

        logger.error("No TTS engine available!")
        return None

    def speak_async(self, text: str, voice: Optional[str] = None, language: Optional[str] = None):
        t = threading.Thread(target=self.speak, args=(text, voice, language))
        t.daemon = True
        t.start()
        return t

    def get_available_voices(self, user_id: Optional[str] = None):
        out = []
        for k, p in self.voice_profiles.items():
            if p.is_owner_only and user_id != self.owner_id:
                continue
            out.append({"name": k, "display_name": p.name, "description": p.description, "is_owner_only": p.is_owner_only})
        return out

    # -----------------------------
    # Engine impl
    # -----------------------------
    def _speak_coqui(self, text: str, profile: VoiceProfile, language: str, save_path: Optional[str], play: bool) -> Optional[str]:
        try:
            if save_path is None:
                fd, save_path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)

            # Resolve speaker wav if present
            speaker_wav = _exists(profile.speaker_wav) if profile.speaker_wav else None

            kwargs: Dict[str, Any] = {
                "text": text,
                "file_path": save_path,
                "language": language,
            }

            if speaker_wav:
                kwargs["speaker_wav"] = speaker_wav
                logger.info(f"Using speaker_wav: {speaker_wav}")
            elif profile.speaker:
                # for multi-speaker non-XTTS models
                kwargs["speaker"] = profile.speaker

            # This avoids the "multi-speaker but no speaker is provided" crash by ensuring we always
            # pass speaker_wav for jarvis (if the file exists).
            self.tts_coqui.tts_to_file(**kwargs)

            if play:
                self._play(save_path)

            return save_path

        except Exception as e:
            logger.error(f"Coqui TTS error: {e}")
            return None

    def _play(self, wav_path: str):
        # Preferred: sounddevice
        if AUDIO_AVAILABLE:
            try:
                data, samplerate = sf.read(wav_path)
                sd.play(data, samplerate)
                sd.wait()
                return
            except Exception as e:
                logger.warning(f"sounddevice playback failed, falling back to OS player. Reason: {e}")

        # macOS/Linux fallback
        if _play_audio_os(wav_path):
            return

        logger.warning("No audio playback method available. Install one of:\n"
                       "  - python -m pip install sounddevice soundfile\n"
                       "  - or use macOS 'afplay' (built-in) / Linux 'paplay'/'aplay'")


def setup_jarvis_voice():
    """Quick CLI check: generates + plays a sample line."""
    v = JARVISVoice(owner_name="Guy", default_language="en")
    v.speak("Good afternoon, Guy. All systems optimal. Jarvis online.", voice="jarvis", language="en")


if __name__ == "__main__":
    setup_jarvis_voice()
