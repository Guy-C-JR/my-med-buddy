#!/usr/bin/env python3
"""
MedBuddy JARVIS Server
Integrated AI + Voice + Speech Recognition Server
"""

import os
import sys
import json
import threading
import queue
import time
from pathlib import Path
from typing import Optional
import logging

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("JARVIS")

# Try to import required modules
try:
    from inference.medbuddy_ai import MedBuddyAI
    AI_AVAILABLE = True
except ImportError as e:
    logger.warning(f"MedBuddy AI not available: {e}")
    AI_AVAILABLE = False

try:
    from voice.jarvis_voice import JARVISVoice
    VOICE_AVAILABLE = True
except ImportError as e:
    logger.warning(f"JARVIS Voice not available: {e}")
    VOICE_AVAILABLE = False

# Speech recognition
try:
    import whisper
    WHISPER_AVAILABLE = True
except ImportError:
    WHISPER_AVAILABLE = False
    logger.warning("Whisper not available. Install with: pip install openai-whisper")

try:
    import sounddevice as sd
    import soundfile as sf
    import numpy as np
    AUDIO_AVAILABLE = True
except ImportError:
    AUDIO_AVAILABLE = False
    logger.warning("Audio not available. Install with: pip install sounddevice soundfile numpy")


class JARVISServer:
    """
    JARVIS - Just A Rather Very Intelligent System (MedBuddy Edition)

    Integrates:
    - Drug interaction AI model
    - JARVIS voice synthesis
    - Speech recognition (Whisper)
    - Wake word detection
    """

    def __init__(self, owner_id: str = "developer"):
        """
        Initialize JARVIS

        Args:
            owner_id: Owner identifier for JARVIS voice access
        """
        self.owner_id = owner_id
        self.is_listening = False
        self.audio_queue = queue.Queue()

        # Status
        self.status = {
            "ai": False,
            "voice": False,
            "speech": False,
            "ready": False
        }

        print("""
╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║         ██╗ █████╗ ██████╗ ██╗   ██╗██╗███████╗             ║
║         ██║██╔══██╗██╔══██╗██║   ██║██║██╔════╝             ║
║         ██║███████║██████╔╝██║   ██║██║███████╗             ║
║    ██   ██║██╔══██║██╔══██╗╚██╗ ██╔╝██║╚════██║             ║
║    ╚█████╔╝██║  ██║██║  ██║ ╚████╔╝ ██║███████║             ║
║     ╚════╝ ╚═╝  ╚═╝╚═╝  ╚═╝  ╚═══╝  ╚═╝╚══════╝             ║
║                                                              ║
║         MedBuddy AI - Drug Interaction Assistant             ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
""")
        print("Initializing systems...\n")

        # Initialize AI
        self._init_ai()

        # Initialize Voice
        self._init_voice()

        # Initialize Speech Recognition
        self._init_speech()

        # Print status
        self._print_status()

    def _init_ai(self):
        """Initialize the AI model"""
        print("  [1/3] Loading AI Model...", end=" ", flush=True)

        if not AI_AVAILABLE:
            print("❌ Not available")
            return

        try:
            # Find data directory
            possible_paths = [
                Path(__file__).resolve().parents[3] / "data" / "processed",
                Path(__file__).parent.parent.parent / "data" / "processed",
            ]

            data_dir = None
            for path in possible_paths:
                if path.exists() and (path / "drug_interactions.json").exists():
                    data_dir = str(path)
                    break

            if data_dir:
                self.ai = MedBuddyAI(data_dir=data_dir)
                self.status["ai"] = True
                print(f"✅ Loaded ({len(self.ai.all_drugs)} drugs)")
            else:
                print("❌ Data not found")
                self.ai = None

        except Exception as e:
            print(f"❌ Error: {e}")
            self.ai = None

    def _init_voice(self):
        """Initialize JARVIS voice"""
        print("  [2/3] Loading Voice System...", end=" ", flush=True)

        if not VOICE_AVAILABLE:
            print("❌ Not available")
            self.voice = None
            return

        try:
            self.voice = JARVISVoice(default_voice="jarvis", owner_id=self.owner_id)
            self.status["voice"] = True
            print("✅ JARVIS voice ready")
        except Exception as e:
            print(f"❌ Error: {e}")
            self.voice = None

    def _init_speech(self):
        """Initialize speech recognition"""
        print("  [3/3] Loading Speech Recognition...", end=" ", flush=True)

        if not WHISPER_AVAILABLE:
            print("❌ Whisper not available")
            self.whisper_model = None
            return

        try:
            # Use 'base' model for good balance of speed/accuracy
            self.whisper_model = whisper.load_model("base")
            self.status["speech"] = True
            print("✅ Whisper ready")
        except Exception as e:
            print(f"❌ Error: {e}")
            self.whisper_model = None

    def _print_status(self):
        """Print system status"""
        print("\n" + "="*60)
        print("SYSTEM STATUS:")
        print(f"  AI Model:          {'🟢 Online' if self.status['ai'] else '🔴 Offline'}")
        print(f"  Voice Synthesis:   {'🟢 Online' if self.status['voice'] else '🔴 Offline'}")
        print(f"  Speech Recognition:{'🟢 Online' if self.status['speech'] else '🔴 Offline'}")

        if self.status["ai"] and self.status["voice"]:
            self.status["ready"] = True
            print("\n✅ JARVIS is ready!")
        else:
            print("\n⚠️  JARVIS is running in limited mode")

        print("="*60 + "\n")

    def speak(self, text: str, voice: str = "jarvis"):
        """Speak text using JARVIS voice"""
        if self.voice:
            self.voice.speak(text, voice=voice)
        else:
            print(f"[JARVIS]: {text}")

    def listen(self, duration: float = 5.0) -> Optional[str]:
        """
        Listen for voice input

        Args:
            duration: Recording duration in seconds

        Returns:
            Transcribed text or None
        """
        if not AUDIO_AVAILABLE or not self.whisper_model:
            return input("You (type): ")

        print("🎤 Listening...", end=" ", flush=True)

        try:
            # Record audio
            sample_rate = 16000
            recording = sd.rec(
                int(duration * sample_rate),
                samplerate=sample_rate,
                channels=1,
                dtype='float32'
            )
            sd.wait()

            # Save to temp file
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                sf.write(f.name, recording, sample_rate)
                temp_path = f.name

            # Transcribe
            result = self.whisper_model.transcribe(temp_path)
            text = result["text"].strip()

            # Cleanup
            os.unlink(temp_path)

            print(f"'{text}'")
            return text

        except Exception as e:
            logger.error(f"Listen error: {e}")
            return None

    def process_query(self, query: str) -> str:
        """
        Process a user query

        Args:
            query: User's question

        Returns:
            AI response
        """
        if not self.ai:
            return "I apologize, sir, but my knowledge base is currently offline."

        # Get AI response
        response = self.ai.chat(query)

        return response

    def handle_command(self, text: str) -> bool:
        """
        Handle special commands

        Returns:
            True if command was handled, False otherwise
        """
        text_lower = text.lower().strip()

        if text_lower in ["exit", "quit", "goodbye", "bye"]:
            self.speak("Goodbye, sir. It was a pleasure serving you.")
            return True

        if text_lower in ["status", "system status", "how are you"]:
            if self.status["ready"]:
                self.speak("All systems are operational, sir. How may I assist you?")
            else:
                self.speak("I'm running in limited capacity, sir. Some systems are offline.")
            return True

        if "voice" in text_lower and ("change" in text_lower or "switch" in text_lower):
            self.speak("Voice profile switching is not yet implemented, sir.")
            return True

        return False

    def conversation_loop(self):
        """Main conversation loop"""
        # Greeting
        self.speak("Good evening, sir. JARVIS online and ready. How may I assist you?")

        while True:
            try:
                # Get input (voice or text)
                if AUDIO_AVAILABLE and self.whisper_model:
                    print("\n🎤 Press Enter to speak (or type your message):")
                    user_input = input().strip()

                    if not user_input:
                        # Voice input
                        user_input = self.listen(duration=5.0)
                        if not user_input:
                            continue
                else:
                    user_input = input("\nYou: ").strip()

                if not user_input:
                    continue

                # Check for commands
                if self.handle_command(user_input):
                    if user_input.lower() in ["exit", "quit", "goodbye", "bye"]:
                        break
                    continue

                # Process query
                print("\n🧠 Processing...", end=" ", flush=True)
                response = self.process_query(user_input)
                print("Done")

                # Speak response
                print(f"\n🤖 JARVIS: {response}\n")
                self.speak(response)

            except KeyboardInterrupt:
                print("\n")
                self.speak("Shutting down, sir. Goodbye.")
                break
            except Exception as e:
                logger.error(f"Error: {e}")
                self.speak("I apologize, sir. I encountered an error processing that request.")


def main():
    """Main entry point"""
    # Check for owner flag
    import argparse
    parser = argparse.ArgumentParser(description="JARVIS Server")
    parser.add_argument("--owner", type=str, default="developer", help="Owner ID")
    parser.add_argument("--voice-only", action="store_true", help="Voice-only mode")
    args = parser.parse_args()

    # Initialize JARVIS
    jarvis = JARVISServer(owner_id=args.owner)

    # Run conversation loop
    jarvis.conversation_loop()


if __name__ == "__main__":
    main()
