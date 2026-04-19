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
_TTS_SAFE_GLOBALS_ADDED = False

def _setup_torch_safe_globals():
    """
    PyTorch 2.6+ changed weights_only default to True.
    Coqui TTS models use pickle and need these classes allowlisted.
    """
    global _TTS_SAFE_GLOBALS_ADDED
    if _TTS_SAFE_GLOBALS_ADDED:
        return

    try:
        import torch
        if not hasattr(torch.serialization, 'add_safe_globals'):
            return  # Older PyTorch, not needed

        # Collect all TTS config classes we might encounter
        safe_classes = []

        # Try importing various TTS config classes
        config_modules = [
            ('TTS.tts.configs.xtts_config', ['XttsConfig']),
            ('TTS.tts.models.xtts', ['XttsArgs', 'XttsAudioConfig']),
            ('TTS.config', ['BaseAudioConfig', 'BaseDatasetConfig', 'BaseTrainingConfig']),
            ('TTS.tts.configs.shared_configs', ['BaseDatasetConfig', 'BaseTTSConfig', 'BaseAudioConfig']),
            ('TTS.vocoder.configs', ['BaseVocoderConfig']),
            ('TTS.encoder.configs', ['BaseEncoderConfig']),
        ]

        for module_name, class_names in config_modules:
            try:
                module = __import__(module_name, fromlist=class_names)
                for class_name in class_names:
                    if hasattr(module, class_name):
                        safe_classes.append(getattr(module, class_name))
            except ImportError:
                pass
            except Exception:
                pass

        if safe_classes:
            torch.serialization.add_safe_globals(safe_classes)
            logger.debug(f"Added {len(safe_classes)} TTS classes to torch safe globals")

        _TTS_SAFE_GLOBALS_ADDED = True

    except Exception as e:
        logger.debug(f"Could not setup torch safe globals: {e}")

# Setup safe globals before importing TTS
_setup_torch_safe_globals()

# Fallback: Patch torch.load for TTS model loading (PyTorch 2.6+ compatibility)
_original_torch_load = None

def _patch_torch_load_for_tts():
    """
    Patches torch.load to use weights_only=False for TTS model files.
    This is needed because Coqui TTS checkpoints use pickle.
    """
    global _original_torch_load
    try:
        import torch
        if _original_torch_load is not None:
            return  # Already patched

        _original_torch_load = torch.load

        def _patched_load(*args, **kwargs):
            # If weights_only not specified, default to False for compatibility
            if 'weights_only' not in kwargs:
                # Check if this looks like a TTS model file
                file_path = args[0] if args else kwargs.get('f', '')
                if isinstance(file_path, str) and ('tts' in file_path.lower() or 'xtts' in file_path.lower() or '.pth' in file_path.lower()):
                    kwargs['weights_only'] = False
            return _original_torch_load(*args, **kwargs)

        torch.load = _patched_load
        logger.debug("Patched torch.load for TTS compatibility")

    except Exception as e:
        logger.debug(f"Could not patch torch.load: {e}")

_patch_torch_load_for_tts()

try:
    from TTS.api import TTS  # type: ignore
    COQUI_AVAILABLE = True
except Exception:
    COQUI_AVAILABLE = False

# ---- FIX: transformers >= 4.50 removed GenerationMixin from PreTrainedModel ----
# Coqui XTTS v2 GPT2InferenceModel relies on .generate() which came from GenerationMixin.
# We monkey-patch it back AFTER TTS is imported so all classes are available.
# Additionally, newer GenerationMixin.generate() requires self.generation_config,
# so we wrap __init__ to inject that attribute if missing.
def _patch_xtts_generation_mixin():
    """Ensure GPT2InferenceModel has .generate() for transformers >= 4.50."""
    try:
        from transformers import GenerationMixin
        from TTS.tts.layers.xtts.gpt import GPT2InferenceModel

        needs_mixin = not issubclass(GPT2InferenceModel, GenerationMixin)
        needs_generate = not hasattr(GPT2InferenceModel, 'generate')

        if needs_mixin or needs_generate:
            # Step 1: Add GenerationMixin to class hierarchy
            if needs_mixin:
                GPT2InferenceModel.__bases__ = (GenerationMixin,) + GPT2InferenceModel.__bases__

            # Step 2: Wrap __init__ so every instance gets a generation_config
            # (required by GenerationMixin.generate() in transformers >= 4.50)
            _orig_gpt2_init = GPT2InferenceModel.__init__

            def _patched_gpt2_init(self, *args, **kwargs):
                _orig_gpt2_init(self, *args, **kwargs)
                if not hasattr(self, 'generation_config'):
                    try:
                        from transformers import GenerationConfig
                        self.generation_config = GenerationConfig()
                    except Exception:
                        pass
                # Ensure can_generate works
                if not hasattr(self, '_can_generate'):
                    self._can_generate = True

            GPT2InferenceModel.__init__ = _patched_gpt2_init

            print(f"[JARVIS Voice] ✓ Patched GPT2InferenceModel with GenerationMixin + generation_config")
            logger.info("Patched GPT2InferenceModel with GenerationMixin + generation_config (transformers >= 4.50 fix)")
        else:
            print(f"[JARVIS Voice] GPT2InferenceModel already has GenerationMixin — no patch needed")
    except ImportError as e:
        print(f"[JARVIS Voice] Cannot patch (import missing): {e}")
    except Exception as e:
        print(f"[JARVIS Voice] GenerationMixin patch error: {e}")
        logger.warning(f"GenerationMixin patch failed: {e}")

if COQUI_AVAILABLE:
    _patch_xtts_generation_mixin()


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
# Emoji pattern - matches most common emoji ranges
_EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F680-\U0001F6FF"  # transport & map symbols
    "\U0001F700-\U0001F77F"  # alchemical symbols
    "\U0001F780-\U0001F7FF"  # Geometric Shapes
    "\U0001F800-\U0001F8FF"  # Supplemental Arrows-C
    "\U0001F900-\U0001F9FF"  # Supplemental Symbols and Pictographs
    "\U0001FA00-\U0001FA6F"  # Chess Symbols
    "\U0001FA70-\U0001FAFF"  # Symbols and Pictographs Extended-A
    "\U00002702-\U000027B0"  # Dingbats
    "\U000024C2-\U0001F251"  # enclosed characters
    "]+",
    flags=re.UNICODE
)
_MULTI_SPACE = re.compile(r"\s{2,}")

# Characters that often get read in an annoying way
_BAD_SYMBOLS = re.compile(r"[#*_~^=|\\]+")

def clean_text(text: str) -> str:
    """Remove markdown / symbols / emojis that cause weird spoken output, keep punctuation for natural phrasing."""
    if not text:
        return ""

    t = text.strip()

    # remove emojis first (they cause TTS issues)
    t = _EMOJI_PATTERN.sub(" ", t)

    # remove code blocks + inline code
    t = _MD_CODEBLOCK.sub(" ", t)
    t = _MD_INLINE.sub(r"\1", t)

    # convert markdown links -> just the visible text
    t = _MD_LINK.sub(r"\1", t)

    # remove stray brackets
    t = _BRACKETED.sub(" ", t)

    # remove junk symbols
    t = _BAD_SYMBOLS.sub(" ", t)

    # remove bullet points and other unicode symbols
    t = re.sub(r'[•▪▸►◆●○◯★☆→←↑↓⚠️🟢🔴🟡]', ' ', t)

    # Convert punctuation that might get spoken to natural pauses
    t = t.replace(":", " ")  # colons become space (avoid "colon")
    t = t.replace(";", ",")  # semicolons become commas
    t = t.replace(" - ", ", ")  # dashes become commas
    t = t.replace("-", " ")  # hyphens become space
    t = t.replace("–", " ")  # en-dash
    t = t.replace("—", " ")  # em-dash
    t = t.replace("/", " or ")  # slashes become "or"
    t = t.replace("&", " and ")  # ampersand becomes "and"
    t = t.replace("+", " and ")  # plus becomes "and"
    t = t.replace("@", " at ")  # @ becomes "at"
    t = t.replace("%", " percent ")  # percent sign
    t = t.replace("=", " equals ")  # equals sign
    t = t.replace(">", " ")  # greater than
    t = t.replace("<", " ")  # less than

    # Remove any remaining special characters that might be spoken
    # NOTE: Preserve apostrophes (') so contractions like "doesn't" stay intact
    t = re.sub(r'[<>@#$%^&*(){}|~`\[\]\\""]', ' ', t)

    # Remove numbered list markers like "1." "2." etc at start of lines
    t = re.sub(r'(\d+)\.\s+', r'\1, ', t)

    # collapse whitespace
    t = _MULTI_SPACE.sub(" ", t).strip()

    # Clean up double commas or comma-period combos
    t = re.sub(r',\s*,', ',', t)
    t = re.sub(r',\s*\.', '.', t)
    t = re.sub(r'\s+,', ',', t)  # remove space before comma

    return t


def split_text_into_chunks(text: str, max_chars: int = 250) -> list:
    """
    Split text into chunks for TTS synthesis.
    Smaller chunks (250 chars) produce clearer, more reliable audio on CPU.
    XTTS quality degrades with long inputs especially on CPU mode.
    Only splits at sentence boundaries for natural pauses.
    """
    if not text:
        return []

    # For shorter text, don't split at all - let XTTS handle it
    if len(text) <= max_chars:
        return [text]

    chunks = []
    # Split by sentence-ending punctuation
    sentences = re.split(r'(?<=[.!?])\s+', text)

    current_chunk = ""
    for sentence in sentences:
        # If adding this sentence fits, add it
        if len(current_chunk) + len(sentence) + 1 <= max_chars:
            current_chunk = (current_chunk + " " + sentence).strip()
        else:
            # Save current chunk and start new one
            if current_chunk:
                chunks.append(current_chunk)

            # If single sentence is very long, let XTTS handle it
            # (it will work, just may warn - better than choppy splits)
            current_chunk = sentence

    if current_chunk:
        chunks.append(current_chunk)

    return chunks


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
            # Split text into smaller chunks for reliable CPU synthesis
            chunks = split_text_into_chunks(text, max_chars=250)

            if not chunks:
                return None

            # Resolve speaker wav if present
            speaker_wav = _exists(profile.speaker_wav) if profile.speaker_wav else None

            if speaker_wav:
                logger.info(f"Using speaker_wav: {speaker_wav}")

            # If only one chunk, process normally
            if len(chunks) == 1:
                if save_path is None:
                    fd, save_path = tempfile.mkstemp(suffix=".wav")
                    os.close(fd)

                kwargs: Dict[str, Any] = {
                    "text": chunks[0],
                    "file_path": save_path,
                    "language": language,
                }

                if speaker_wav:
                    kwargs["speaker_wav"] = speaker_wav
                elif profile.speaker:
                    kwargs["speaker"] = profile.speaker

                self.tts_coqui.tts_to_file(**kwargs)

                # Trim trailing silence to avoid bloated audio
                self._trim_silence(save_path)

                if play:
                    self._play(save_path)

                return save_path

            # Multiple chunks: synthesize each and concatenate
            logger.info(f"Splitting into {len(chunks)} chunks for TTS")
            temp_files = []

            for i, chunk in enumerate(chunks):
                fd, temp_path = tempfile.mkstemp(suffix=f"_chunk{i}.wav")
                os.close(fd)
                temp_files.append(temp_path)

                kwargs: Dict[str, Any] = {
                    "text": chunk,
                    "file_path": temp_path,
                    "language": language,
                }

                if speaker_wav:
                    kwargs["speaker_wav"] = speaker_wav
                elif profile.speaker:
                    kwargs["speaker"] = profile.speaker

                self.tts_coqui.tts_to_file(**kwargs)

            # Concatenate audio files
            if save_path is None:
                fd, save_path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)

            self._concatenate_wav_files(temp_files, save_path)

            # Trim trailing silence from concatenated audio
            self._trim_silence(save_path)

            # Cleanup temp files
            for temp_path in temp_files:
                try:
                    os.unlink(temp_path)
                except:
                    pass

            if play:
                self._play(save_path)

            return save_path

        except Exception as e:
            import traceback
            print(f"[JARVIS Voice] ✗ Coqui TTS error: {e}")
            print(f"[JARVIS Voice] Traceback:\n{traceback.format_exc()}")
            logger.error(f"Coqui TTS error: {e}")
            return None

    def _concatenate_wav_files(self, input_files: list, output_file: str, gap_ms: int = 50):
        """Concatenate multiple WAV files into one with small gaps for natural flow."""
        try:
            import numpy as np

            if AUDIO_AVAILABLE:
                # Use soundfile for concatenation
                all_data = []
                sample_rate = None

                for i, f in enumerate(input_files):
                    data, sr = sf.read(f)
                    if sample_rate is None:
                        sample_rate = sr

                    all_data.append(data)

                    # Add small silence gap between chunks (not after last one)
                    if i < len(input_files) - 1 and gap_ms > 0:
                        gap_samples = int(sr * gap_ms / 1000)
                        silence = np.zeros(gap_samples, dtype=data.dtype)
                        all_data.append(silence)

                combined = np.concatenate(all_data)
                sf.write(output_file, combined, sample_rate)
            else:
                # Fallback: use wave module from stdlib
                import wave

                with wave.open(output_file, 'wb') as output:
                    for i, f in enumerate(input_files):
                        with wave.open(f, 'rb') as w:
                            if i == 0:
                                output.setparams(w.getparams())
                            output.writeframes(w.readframes(w.getnframes()))

        except Exception as e:
            logger.error(f"Error concatenating audio: {e}")
            # If concatenation fails, just use the first chunk
            if input_files:
                import shutil
                shutil.copy(input_files[0], output_file)

    def _trim_silence(self, wav_path: str, threshold: float = 0.01, tail_padding_ms: int = 300):
        """Trim trailing silence from a WAV file to avoid bloated audio from XTTS."""
        try:
            import wave
            import numpy as np

            with wave.open(wav_path, 'rb') as wf:
                params = wf.getparams()
                frames = wf.readframes(wf.getnframes())

            # Convert to numpy
            if params.sampwidth == 2:
                audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            elif params.sampwidth == 4:
                audio = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                return  # Unknown format, skip trimming

            # Find last sample above threshold
            abs_audio = np.abs(audio)
            above = np.where(abs_audio > threshold)[0]
            if len(above) == 0:
                return  # All silence, nothing to trim

            last_sound = above[-1]
            # Add padding after last sound
            pad_samples = int(params.framerate * tail_padding_ms / 1000)
            trim_point = min(last_sound + pad_samples, len(audio))

            if trim_point < len(audio) * 0.9:  # Only trim if we're removing >10%
                trimmed = audio[:trim_point]
                # Convert back to int16
                trimmed_int = (trimmed * 32768).astype(np.int16)

                with wave.open(wav_path, 'wb') as wf:
                    wf.setparams(params)
                    wf.writeframes(trimmed_int.tobytes())

                original_dur = len(audio) / params.framerate
                new_dur = trim_point / params.framerate
                logger.info(f"Trimmed silence: {original_dur:.1f}s → {new_dur:.1f}s")
        except Exception as e:
            logger.warning(f"Could not trim silence: {e}")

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
