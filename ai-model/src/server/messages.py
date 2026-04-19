"""
JARVIS WebSocket Message Protocol
Defines all message types for Unity/Web client communication
"""

from dataclasses import dataclass, asdict
from typing import Optional, List, Dict, Any
from enum import Enum
import json
import time


# ============================================
# Enums
# ============================================

class MessageType(str, Enum):
    # Connection
    CONNECTION_ESTABLISHED = "connection.established"
    CONNECTION_CLOSED = "connection.closed"

    # State
    STATE_UPDATE = "state.update"

    # Speech Recognition (ASR)
    ASR_PARTIAL = "asr.partial"
    ASR_FINAL = "asr.final"

    # Language Model (LLM)
    LLM_PARTIAL = "llm.partial"
    LLM_FINAL = "llm.final"

    # Text-to-Speech (TTS)
    TTS_START = "tts.start"
    TTS_AUDIO_CHUNK = "tts.audio_chunk"
    TTS_END = "tts.end"

    # Animation
    ANIM_VISEMES = "anim.visemes"
    ANIM_EMOTION = "anim.emotion"

    # Client Commands
    QUERY = "query"
    PING = "ping"
    PONG = "pong"
    SET_EMOTION = "set_emotion"


class JARVISState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"


class EmotionType(str, Enum):
    NEUTRAL = "neutral"
    ATTENTIVE = "attentive"
    THINKING = "thinking"
    CONFIDENT = "confident"
    CONCERNED = "concerned"
    SERIOUS = "serious"
    FRIENDLY = "friendly"


# ============================================
# Viseme Standard (15 visemes)
# ============================================

class Viseme(int, Enum):
    """Standard 15 viseme set compatible with Unity/Unreal"""
    SIL = 0   # Silence/Rest
    PP = 1    # p, b, m - Bilabial
    FF = 2    # f, v - Labiodental
    TH = 3    # th - Dental
    DD = 4    # t, d - Alveolar
    KK = 5    # k, g - Velar
    CH = 6    # ch, j, sh - Palatal
    SS = 7    # s, z - Sibilant
    NN = 8    # n, l - Nasal/Liquid
    RR = 9    # r - Rhotic
    AA = 10   # a (father) - Open vowel
    E = 11    # e (bed) - Mid front
    IH = 12   # i (bit) - High front
    OH = 13   # o (boat) - Mid back
    OU = 14   # u (boot) - High back


# Unity blendshape names for each viseme (standard naming)
VISEME_BLENDSHAPES = {
    Viseme.SIL: "viseme_sil",
    Viseme.PP: "viseme_PP",
    Viseme.FF: "viseme_FF",
    Viseme.TH: "viseme_TH",
    Viseme.DD: "viseme_DD",
    Viseme.KK: "viseme_kk",
    Viseme.CH: "viseme_CH",
    Viseme.SS: "viseme_SS",
    Viseme.NN: "viseme_nn",
    Viseme.RR: "viseme_RR",
    Viseme.AA: "viseme_aa",
    Viseme.E: "viseme_E",
    Viseme.IH: "viseme_ih",
    Viseme.OH: "viseme_oh",
    Viseme.OU: "viseme_ou",
}


# ============================================
# Message Data Classes
# ============================================

@dataclass
class VisemeData:
    """Single viseme timing data"""
    viseme_id: int
    start_time: float  # seconds from audio start
    duration: float    # seconds
    weight: float = 1.0

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class EmotionCue:
    """Expression/emotion cue for animation"""
    emotion: str
    intensity: float  # 0.0 - 1.0
    duration_ms: int
    gaze_target: Optional[str] = None
    blink_rate: Optional[float] = None  # blinks per second
    head_nod: Optional[bool] = None

    def to_dict(self) -> Dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class AudioChunk:
    """Audio data chunk for streaming"""
    chunk: str  # base64 encoded
    chunk_index: int
    total_chunks: int
    is_last: bool
    sample_rate: int = 22050
    channels: int = 1
    format: str = "wav"

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class WSMessage:
    """WebSocket message wrapper"""
    type: str
    data: Any
    timestamp: float = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = time.time()

    def to_json(self) -> str:
        return json.dumps({
            "type": self.type,
            "data": self.data if isinstance(self.data, dict) else asdict(self.data) if hasattr(self.data, '__dataclass_fields__') else self.data,
            "timestamp": self.timestamp
        })

    @classmethod
    def from_json(cls, json_str: str) -> "WSMessage":
        data = json.loads(json_str)
        return cls(
            type=data.get("type", ""),
            data=data.get("data", {}),
            timestamp=data.get("timestamp")
        )


# ============================================
# Message Builders (convenience functions)
# ============================================

def state_update(state: JARVISState) -> WSMessage:
    """Create state update message"""
    return WSMessage(
        type=MessageType.STATE_UPDATE.value,
        data={"state": state.value}
    )


def llm_response(text: str, is_final: bool = True) -> WSMessage:
    """Create LLM response message"""
    return WSMessage(
        type=MessageType.LLM_FINAL.value if is_final else MessageType.LLM_PARTIAL.value,
        data={"text": text}
    )


def viseme_timeline(visemes: List[VisemeData], total_duration: float) -> WSMessage:
    """Create viseme animation message"""
    return WSMessage(
        type=MessageType.ANIM_VISEMES.value,
        data={
            "visemes": [v.to_dict() for v in visemes],
            "total_duration": total_duration
        }
    )


def emotion_cue(
    emotion: EmotionType,
    intensity: float = 0.8,
    duration_ms: int = 1000,
    gaze_target: str = None
) -> WSMessage:
    """Create emotion animation message"""
    return WSMessage(
        type=MessageType.ANIM_EMOTION.value,
        data=EmotionCue(
            emotion=emotion.value,
            intensity=intensity,
            duration_ms=duration_ms,
            gaze_target=gaze_target
        ).to_dict()
    )


def audio_chunk(
    chunk_data: bytes,
    chunk_index: int,
    total_chunks: int,
    is_last: bool = False
) -> WSMessage:
    """Create audio chunk message"""
    import base64
    return WSMessage(
        type=MessageType.TTS_AUDIO_CHUNK.value,
        data=AudioChunk(
            chunk=base64.b64encode(chunk_data).decode('utf-8'),
            chunk_index=chunk_index,
            total_chunks=total_chunks,
            is_last=is_last
        ).to_dict()
    )


# ============================================
# Protocol Documentation
# ============================================

PROTOCOL_DOCS = """
JARVIS WebSocket Protocol v2.0

CONNECTION:
  Connect to: ws://host:8765/ws

CLIENT → SERVER:
  {"type": "query", "data": {"text": "Your question here"}}
  {"type": "ping", "data": {}}
  {"type": "set_emotion", "data": {"emotion": "thinking", "intensity": 0.8}}

SERVER → CLIENT:
  {"type": "connection.established", "data": {...}, "timestamp": 1234567890.123}
  {"type": "state.update", "data": {"state": "thinking"}, "timestamp": ...}
  {"type": "llm.final", "data": {"text": "Response..."}, "timestamp": ...}
  {"type": "anim.visemes", "data": {"visemes": [...], "total_duration": 5.2}, "timestamp": ...}
  {"type": "anim.emotion", "data": {"emotion": "confident", "intensity": 0.7}, "timestamp": ...}
  {"type": "tts.start", "data": {"text_length": 150}, "timestamp": ...}
  {"type": "tts.audio_chunk", "data": {"chunk": "base64...", "chunk_index": 0, ...}, "timestamp": ...}
  {"type": "tts.end", "data": {}, "timestamp": ...}

VISEME FORMAT:
  {"viseme_id": 10, "start_time": 0.5, "duration": 0.08, "weight": 1.0}

  viseme_id: 0-14 (see Viseme enum)
  start_time: seconds from audio start
  duration: viseme hold time in seconds
  weight: blend weight (0.0-1.0)

STATES:
  idle, listening, thinking, speaking

EMOTIONS:
  neutral, attentive, thinking, confident, concerned, serious, friendly
"""
