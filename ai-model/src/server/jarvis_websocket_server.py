#!/usr/bin/env python3
"""
JARVIS WebSocket Server
Real-time event-driven backend for Unity/Web clients

Events emitted:
- state.update: listening/thinking/speaking/idle
- asr.partial, asr.final: Speech recognition
- llm.partial, llm.final: AI response
- tts.start, tts.audio_chunk, tts.end: Audio streaming
- anim.visemes: Lip sync data
- anim.emotion: Expression cues
"""

import os
import sys
import json
import asyncio
import logging
import base64
import time
import tempfile
from pathlib import Path
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, asdict
from enum import Enum

# FastAPI
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
import uvicorn

# Add parent path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("JARVIS-WS")


# ============================================
# Event Types & Data Structures
# ============================================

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


@dataclass
class VisemeData:
    """Viseme timing for lip sync"""
    viseme_id: int  # 0-14 standard viseme set
    start_time: float  # seconds
    duration: float  # seconds
    weight: float = 1.0  # blend weight


@dataclass
class EmotionCue:
    """Expression cue for animation"""
    emotion: str
    intensity: float  # 0-1
    duration_ms: int
    gaze_target: Optional[str] = None  # "user", "panel_left", "panel_right"


@dataclass
class WSMessage:
    """WebSocket message structure"""
    type: str
    data: Any
    timestamp: float = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = time.time()

    def to_json(self) -> str:
        return json.dumps(asdict(self))


# ============================================
# Viseme Mapping (Preston Blair / Oculus style)
# ============================================

# Standard 15 viseme set
VISEME_MAP = {
    "sil": 0,   # Silence
    "PP": 1,    # p, b, m
    "FF": 2,    # f, v
    "TH": 3,    # th
    "DD": 4,    # t, d
    "kk": 5,    # k, g
    "CH": 6,    # ch, j, sh
    "SS": 7,    # s, z
    "nn": 8,    # n, l
    "RR": 9,    # r
    "aa": 10,   # a (father)
    "E": 11,    # e (bed)
    "ih": 12,   # i (bit)
    "oh": 13,   # o (boat)
    "ou": 14,   # u (boot)
}

# ARPAbet phoneme to viseme mapping
PHONEME_TO_VISEME = {
    # Silence
    "": 0, "SIL": 0, "sp": 0, "spn": 0,
    # Bilabials (PP)
    "P": 1, "B": 1, "M": 1,
    # Labiodentals (FF)
    "F": 2, "V": 2,
    # Dentals (TH)
    "TH": 3, "DH": 3,
    # Alveolars (DD)
    "T": 4, "D": 4,
    # Velars (kk)
    "K": 5, "G": 5, "NG": 5,
    # Palatals (CH)
    "CH": 6, "JH": 6, "SH": 6, "ZH": 6,
    # Sibilants (SS)
    "S": 7, "Z": 7,
    # Nasals/Liquids (nn)
    "N": 8, "L": 8,
    # Rhotic (RR)
    "R": 9, "ER": 9,
    # Vowels
    "AA": 10, "AE": 10, "AH": 10, "AO": 10,
    "EH": 11, "EY": 11,
    "IH": 12, "IY": 12,
    "OW": 13, "OY": 13,
    "UH": 14, "UW": 14,
    # Dipthongs - map to dominant vowel
    "AW": 10, "AY": 10,
    "W": 14, "Y": 12, "HH": 0,
}


# ============================================
# Connection Manager
# ============================================

class ConnectionManager:
    """Manages WebSocket connections"""

    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.client_states: Dict[WebSocket, Dict] = {}

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.client_states[websocket] = {"authenticated": False}
        logger.info(f"Client connected. Total: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        if websocket in self.client_states:
            del self.client_states[websocket]
        logger.info(f"Client disconnected. Total: {len(self.active_connections)}")

    async def broadcast(self, message: WSMessage):
        """Send message to all connected clients"""
        json_msg = message.to_json()
        for connection in self.active_connections:
            try:
                await connection.send_text(json_msg)
            except Exception as e:
                logger.error(f"Broadcast error: {e}")

    async def send_personal(self, websocket: WebSocket, message: WSMessage):
        """Send message to specific client"""
        try:
            await websocket.send_text(message.to_json())
        except Exception as e:
            logger.error(f"Send error: {e}")


# ============================================
# JARVIS Engine (wraps AI + Voice)
# ============================================

class JARVISEngine:
    """Core JARVIS engine with AI and Voice"""

    def __init__(self):
        self.ai = None
        self.voice = None
        self.state = JARVISState.IDLE
        self.current_emotion = EmotionType.NEUTRAL

    async def initialize(self):
        """Initialize AI and Voice engines"""
        logger.info("Initializing JARVIS Engine...")

        # Load AI
        try:
            from inference.medbuddy_ai import MedBuddyAI
            possible_paths = [
                Path(__file__).resolve().parents[3] / "data" / "processed",
            ]
            for path in possible_paths:
                if path.exists():
                    self.ai = MedBuddyAI(data_dir=str(path))
                    logger.info(f"AI loaded from: {path}")
                    break
        except Exception as e:
            logger.warning(f"AI not available: {e}")

        # Load Voice (in background to not block)
        asyncio.create_task(self._load_voice())

        return self

    async def _load_voice(self):
        """Load voice engine asynchronously"""
        try:
            logger.info("Loading voice synthesis (background)...")
            from voice.jarvis_voice import JARVISVoice
            self.voice = JARVISVoice(owner_name="Guy", default_language="en")
            logger.info("Voice synthesis loaded!")
        except Exception as e:
            logger.warning(f"Voice not available: {e}")

    async def process_query(self, query: str, manager: ConnectionManager) -> Dict:
        """Process a query and return response with events"""

        # Update state: thinking
        self.state = JARVISState.THINKING
        await manager.broadcast(WSMessage(
            type="state.update",
            data={"state": self.state.value}
        ))

        # Emotion: attentive while processing
        await manager.broadcast(WSMessage(
            type="anim.emotion",
            data=asdict(EmotionCue(
                emotion=EmotionType.ATTENTIVE.value,
                intensity=0.8,
                duration_ms=500
            ))
        ))

        # Get AI response
        response_text = ""
        if self.ai:
            try:
                response_text = self.ai.chat(query)
            except Exception as e:
                logger.error(f"AI error: {e}")
                response_text = "I apologize, but I encountered an error processing your request."
        else:
            response_text = f"AI module not available. Received: {query}"

        # Send LLM response
        await manager.broadcast(WSMessage(
            type="llm.final",
            data={"text": response_text}
        ))

        # Determine emotion based on response
        emotion = self._analyze_emotion(response_text)
        await manager.broadcast(WSMessage(
            type="anim.emotion",
            data=asdict(EmotionCue(
                emotion=emotion.value,
                intensity=0.7,
                duration_ms=2000
            ))
        ))

        # Generate speech with visemes
        if self.voice:
            await self._speak_with_visemes(response_text, manager)
        else:
            # No voice - just return to idle
            self.state = JARVISState.IDLE
            await manager.broadcast(WSMessage(
                type="state.update",
                data={"state": self.state.value}
            ))

        return {"success": True, "response": response_text}

    def _analyze_emotion(self, text: str) -> EmotionType:
        """Analyze text to determine appropriate emotion"""
        text_lower = text.lower()

        if any(word in text_lower for word in ["warning", "caution", "danger", "serious"]):
            return EmotionType.CONCERNED
        elif any(word in text_lower for word in ["error", "apologize", "sorry", "cannot"]):
            return EmotionType.SERIOUS
        elif any(word in text_lower for word in ["good", "great", "excellent", "safe"]):
            return EmotionType.FRIENDLY
        elif any(word in text_lower for word in ["recommend", "suggest", "advise"]):
            return EmotionType.CONFIDENT
        else:
            return EmotionType.NEUTRAL

    async def _speak_with_visemes(self, text: str, manager: ConnectionManager):
        """Generate speech and viseme data"""

        self.state = JARVISState.SPEAKING
        await manager.broadcast(WSMessage(
            type="state.update",
            data={"state": self.state.value}
        ))

        await manager.broadcast(WSMessage(
            type="tts.start",
            data={"text_length": len(text)}
        ))

        try:
            # Generate WAV file
            wav_path = self.voice.speak(text, play=False)

            if wav_path and os.path.exists(wav_path):
                # Generate viseme timeline
                visemes = self._generate_visemes(text)

                # Send viseme data
                await manager.broadcast(WSMessage(
                    type="anim.visemes",
                    data={
                        "visemes": [asdict(v) for v in visemes],
                        "total_duration": visemes[-1].start_time + visemes[-1].duration if visemes else 0
                    }
                ))

                # Read and send audio as base64 chunks
                await self._stream_audio(wav_path, manager)

        except Exception as e:
            logger.error(f"TTS error: {e}")

        finally:
            await manager.broadcast(WSMessage(
                type="tts.end",
                data={}
            ))

            self.state = JARVISState.IDLE
            await manager.broadcast(WSMessage(
                type="state.update",
                data={"state": self.state.value}
            ))

    def _generate_visemes(self, text: str) -> List[VisemeData]:
        """Generate viseme timeline from text"""
        visemes = []

        try:
            # Try to use g2p for phoneme conversion
            from g2p_en import G2p
            g2p = G2p()
            phonemes = g2p(text)

            # Estimate timing (average ~80ms per phoneme for normal speech)
            current_time = 0.0
            phoneme_duration = 0.08

            for phoneme in phonemes:
                # Skip non-speech
                if phoneme in [' ', ',', '.', '!', '?', '-', "'", '"']:
                    current_time += 0.1  # Pause for punctuation
                    continue

                # Map to viseme
                viseme_id = PHONEME_TO_VISEME.get(phoneme.upper(), 0)

                visemes.append(VisemeData(
                    viseme_id=viseme_id,
                    start_time=current_time,
                    duration=phoneme_duration,
                    weight=1.0
                ))

                current_time += phoneme_duration

        except ImportError:
            # Fallback: simple text-to-viseme estimation
            logger.warning("g2p_en not available, using fallback viseme generation")
            visemes = self._fallback_visemes(text)

        return visemes

    def _fallback_visemes(self, text: str) -> List[VisemeData]:
        """Fallback viseme generation without g2p"""
        visemes = []
        current_time = 0.0

        # Simple vowel detection for mouth movement
        vowels = "aeiouAEIOU"
        consonants = "bcdfghjklmnpqrstvwxyzBCDFGHJKLMNPQRSTVWXYZ"

        for char in text:
            if char in vowels:
                # Open mouth for vowels
                viseme_id = {"a": 10, "e": 11, "i": 12, "o": 13, "u": 14}.get(char.lower(), 10)
                visemes.append(VisemeData(viseme_id, current_time, 0.1, 1.0))
                current_time += 0.1
            elif char in consonants:
                # Various consonant visemes
                viseme_id = 4 if char.lower() in "td" else 1 if char.lower() in "pbm" else 7
                visemes.append(VisemeData(viseme_id, current_time, 0.06, 0.8))
                current_time += 0.06
            elif char in " .,!?":
                current_time += 0.1

        return visemes

    async def _stream_audio(self, wav_path: str, manager: ConnectionManager):
        """Stream audio file in chunks"""
        chunk_size = 16384  # 16KB chunks

        try:
            with open(wav_path, 'rb') as f:
                audio_data = f.read()

            # Send as base64 chunks
            total_chunks = (len(audio_data) + chunk_size - 1) // chunk_size

            for i in range(0, len(audio_data), chunk_size):
                chunk = audio_data[i:i + chunk_size]
                chunk_b64 = base64.b64encode(chunk).decode('utf-8')

                await manager.broadcast(WSMessage(
                    type="tts.audio_chunk",
                    data={
                        "chunk": chunk_b64,
                        "chunk_index": i // chunk_size,
                        "total_chunks": total_chunks,
                        "is_last": (i + chunk_size) >= len(audio_data)
                    }
                ))

                # Small delay to simulate streaming
                await asyncio.sleep(0.01)

        except Exception as e:
            logger.error(f"Audio streaming error: {e}")


# ============================================
# FastAPI Application
# ============================================

app = FastAPI(
    title="JARVIS WebSocket Server",
    description="Real-time AI assistant with viseme-based lip sync",
    version="2.0.0"
)

# CORS for Unity WebGL
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global instances
manager = ConnectionManager()
engine: Optional[JARVISEngine] = None


@app.on_event("startup")
async def startup():
    """Initialize engine on startup"""
    global engine
    engine = JARVISEngine()
    await engine.initialize()
    logger.info("JARVIS WebSocket Server started!")


@app.get("/")
async def root():
    """Health check"""
    return {
        "status": "online",
        "name": "JARVIS",
        "version": "2.0.0",
        "ai_available": engine.ai is not None if engine else False,
        "voice_available": engine.voice is not None if engine else False
    }


@app.get("/api/status")
async def status():
    """Get current status"""
    return {
        "state": engine.state.value if engine else "offline",
        "emotion": engine.current_emotion.value if engine else "neutral",
        "connections": len(manager.active_connections)
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Main WebSocket endpoint"""
    await manager.connect(websocket)

    try:
        # Send welcome message
        await manager.send_personal(websocket, WSMessage(
            type="connection.established",
            data={
                "message": "Connected to JARVIS",
                "ai_available": engine.ai is not None if engine else False,
                "voice_available": engine.voice is not None if engine else False
            }
        ))

        while True:
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
                msg_type = message.get("type", "")
                msg_data = message.get("data", {})

                if msg_type == "query":
                    # Process AI query
                    query_text = msg_data.get("text", "")
                    if query_text:
                        await engine.process_query(query_text, manager)

                elif msg_type == "ping":
                    # Heartbeat
                    await manager.send_personal(websocket, WSMessage(
                        type="pong",
                        data={}
                    ))

                elif msg_type == "set_emotion":
                    # Manual emotion override
                    emotion = msg_data.get("emotion", "neutral")
                    await manager.broadcast(WSMessage(
                        type="anim.emotion",
                        data=asdict(EmotionCue(
                            emotion=emotion,
                            intensity=msg_data.get("intensity", 0.8),
                            duration_ms=msg_data.get("duration_ms", 1000)
                        ))
                    ))

            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON: {data}")
            except Exception as e:
                logger.error(f"Message handling error: {e}")

    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        manager.disconnect(websocket)


# ============================================
# REST API Endpoints
# ============================================

@app.post("/api/query")
async def api_query(query: dict):
    """REST endpoint for queries (fallback if WebSocket unavailable)"""
    text = query.get("text", "")
    if not text:
        raise HTTPException(status_code=400, detail="No query text provided")

    if engine and engine.ai:
        response = engine.ai.chat(text)
        return {"response": response}
    else:
        raise HTTPException(status_code=503, detail="AI not available")


@app.get("/api/voices")
async def get_voices():
    """Get available voice profiles"""
    if engine and engine.voice:
        return {"voices": engine.voice.get_available_voices()}
    return {"voices": []}


@app.get("/api/visemes")
async def get_viseme_info():
    """Get viseme mapping info for Unity"""
    return {
        "viseme_count": 15,
        "viseme_names": list(VISEME_MAP.keys()),
        "viseme_ids": VISEME_MAP
    }


# ============================================
# Entry Point
# ============================================

def main():
    """Run the server"""
    print("\n" + "="*60)
    print("  JARVIS WebSocket Server")
    print("  For Unity/Web Client Integration")
    print("="*60)
    print("\nEndpoints:")
    print("  WebSocket: ws://localhost:8765/ws")
    print("  REST API:  http://localhost:8765/api/")
    print("  Status:    http://localhost:8765/")
    print("\n" + "="*60 + "\n")

    uvicorn.run(
        "jarvis_websocket_server:app",
        host="0.0.0.0",
        port=8765,
        reload=False,
        log_level="info"
    )


if __name__ == "__main__":
    main()
