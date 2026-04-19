#!/usr/bin/env python3
"""
JARVIS 3D Interface
Combines Three.js 3D face with Python voice synthesis for lip sync
Owner-only feature for Guy
"""

import sys
import os
import threading
import time
import json
import wave
import struct
import subprocess
from pathlib import Path
from typing import Optional, Callable
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("JARVIS-3D")

# Add parent path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Check for webview
WEBVIEW_AVAILABLE = False
try:
    import webview
    WEBVIEW_AVAILABLE = True
except ImportError:
    logger.warning("pywebview not available. Install with: pip install pywebview")


class AudioLevelAnalyzer:
    """Analyze audio file for lip sync levels"""

    @staticmethod
    def get_audio_levels(wav_path: str, chunk_duration_ms: int = 50) -> list:
        """
        Extract audio levels from a WAV file for lip sync

        Args:
            wav_path: Path to WAV file
            chunk_duration_ms: Duration of each chunk in milliseconds

        Returns:
            List of audio levels (0.0 to 1.0)
        """
        levels = []
        try:
            with wave.open(wav_path, 'rb') as wav_file:
                n_channels = wav_file.getnchannels()
                sample_width = wav_file.getsampwidth()
                framerate = wav_file.getframerate()
                n_frames = wav_file.getnframes()

                chunk_size = int(framerate * chunk_duration_ms / 1000)

                while True:
                    frames = wav_file.readframes(chunk_size)
                    if not frames:
                        break

                    # Calculate RMS for this chunk
                    if sample_width == 2:  # 16-bit audio
                        fmt = f'<{len(frames)//2}h'
                        try:
                            samples = struct.unpack(fmt, frames)
                        except:
                            break

                        # Calculate RMS
                        if samples:
                            rms = (sum(s**2 for s in samples) / len(samples)) ** 0.5
                            # Normalize to 0-1 range (assuming 16-bit audio)
                            normalized = min(1.0, rms / 16000)
                            levels.append(normalized)
                    else:
                        levels.append(0.5)  # Default for other formats

        except Exception as e:
            logger.error(f"Error analyzing audio: {e}")

        return levels


class JARVIS3DInterface:
    """
    JARVIS 3D Face Interface with Lip Sync

    Features:
    - Three.js 3D animated face
    - Real-time lip sync during speech
    - Facial expressions
    - Voice synthesis integration
    """

    def __init__(self, ai_callback: Callable = None, voice_engine = None):
        """
        Initialize JARVIS 3D interface

        Args:
            ai_callback: Function to call for AI queries (returns response string)
            voice_engine: JARVISVoice instance for voice synthesis
        """
        self.ai_callback = ai_callback
        self.voice_engine = voice_engine
        self.window = None
        self.is_speaking = False
        self.html_path = Path(__file__).parent / "jarvis_face_3d.html"

        # Verify HTML file exists
        if not self.html_path.exists():
            raise FileNotFoundError(f"JARVIS face HTML not found: {self.html_path}")

    def _get_js_api(self):
        """Create JavaScript API for Python-to-JS communication"""

        class JSAPI:
            def __init__(self, parent):
                self._parent = parent

            def submit_query(self, query: str):
                """Handle user query from web UI"""
                threading.Thread(
                    target=self._parent._process_query,
                    args=(query,),
                    daemon=True
                ).start()

            def get_status(self):
                """Return current status"""
                return json.dumps({
                    "is_speaking": self._parent.is_speaking,
                    "ai_available": self._parent.ai_callback is not None,
                    "voice_available": self._parent.voice_engine is not None
                })

        return JSAPI(self)

    def _process_query(self, query: str):
        """Process user query and respond with voice"""
        if not query.strip():
            return

        # Show thinking state
        self._call_js("setExpression('thinking')")
        self._call_js(f"setStatus('Processing...')")

        # Get AI response
        if self.ai_callback:
            try:
                response = self.ai_callback(query)
            except Exception as e:
                logger.error(f"AI error: {e}")
                response = "I apologize, but I encountered an error processing your request."
        else:
            response = f"Received: {query}"

        # Display response
        safe_response = response.replace("'", "\\'").replace("\n", " ")[:300]
        self._call_js(f"setResponse('{safe_response}')")
        self._call_js("setExpression('neutral')")

        # Speak with lip sync
        self._speak_with_lipsync(response)

    def _speak_with_lipsync(self, text: str):
        """Speak text with synchronized lip movements"""
        if not self.voice_engine:
            logger.warning("Voice engine not available")
            return

        self.is_speaking = True
        self._call_js("startSpeaking()")

        try:
            # Generate WAV file without playing
            wav_path = self.voice_engine.speak(text, play=False)

            if wav_path and os.path.exists(wav_path):
                # Get audio levels for lip sync
                levels = AudioLevelAnalyzer.get_audio_levels(wav_path, chunk_duration_ms=50)

                # Start audio playback in background
                playback_thread = threading.Thread(
                    target=self._play_audio,
                    args=(wav_path,),
                    daemon=True
                )
                playback_thread.start()

                # Animate lip sync in parallel with audio (50ms per level)
                for level in levels:
                    if not self.is_speaking:
                        break
                    self._call_js(f"setAudioLevel({level:.3f})")
                    time.sleep(0.05)

                # Wait for playback to complete
                playback_thread.join(timeout=30)
        except Exception as e:
            logger.error(f"Lip sync error: {e}")
        finally:
            self.is_speaking = False
            self._call_js("stopSpeaking()")
            self._call_js("setAudioLevel(0)")

    def _play_audio(self, wav_path: str):
        """Play audio file using system audio"""
        try:
            # Try sounddevice/soundfile first
            try:
                import sounddevice as sd
                import soundfile as sf
                data, samplerate = sf.read(wav_path)
                sd.play(data, samplerate)
                sd.wait()
                return
            except ImportError:
                pass

            # Fallback to system command
            import platform
            system = platform.system()
            if system == "Darwin":  # macOS
                subprocess.run(["afplay", wav_path], check=False)
            elif system == "Linux":
                subprocess.run(["aplay", wav_path], check=False)
            elif system == "Windows":
                import winsound
                winsound.PlaySound(wav_path, winsound.SND_FILENAME)
        except Exception as e:
            logger.error(f"Audio playback error: {e}")

    def _call_js(self, script: str):
        """Execute JavaScript in the webview"""
        if self.window:
            try:
                self.window.evaluate_js(script)
            except Exception as e:
                logger.error(f"JS error: {e}")

    def speak(self, text: str):
        """Public method to make JARVIS speak"""
        threading.Thread(
            target=self._speak_with_lipsync,
            args=(text,),
            daemon=True
        ).start()

    def set_expression(self, expression: str):
        """Set JARVIS facial expression"""
        valid = ['neutral', 'speaking', 'thinking', 'happy', 'concerned', 'alert', 'listening']
        if expression in valid:
            self._call_js(f"setExpression('{expression}')")

    def run(self):
        """Run the interface"""
        if not WEBVIEW_AVAILABLE:
            raise RuntimeError(
                "pywebview is not available.\n"
                "Install with: pip install pywebview\n"
                "On macOS you may also need: pip install pyobjc"
            )

        print("  Creating webview window...")

        # Create window
        self.window = webview.create_window(
            'J.A.R.V.I.S. - Owner Interface',
            str(self.html_path),
            width=1200,
            height=800,
            resizable=True,
            background_color='#0a0a12',
            js_api=self._get_js_api()
        )

        print("  Window created, starting webview...")

        # Start with greeting after window loads (in background thread)
        def on_loaded():
            print("  Window loaded!")
            def delayed_greeting():
                time.sleep(2)
                greeting = "Good afternoon, Guy. All systems are online. How may I assist you today?"
                self._call_js(f"setResponse('{greeting}')")
                if self.voice_engine:
                    self.speak(greeting)
            threading.Thread(target=delayed_greeting, daemon=True).start()

        self.window.events.loaded += on_loaded

        # Run webview (debug=True shows developer console)
        webview.start(debug=True)
        print("  Webview closed.")


def create_enhanced_html(original_path: Path, output_path: Path):
    """Create enhanced HTML with input controls"""

    enhanced_html = '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>J.A.R.V.I.S. Owner Interface</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        body {
            background: #0a0a12;
            overflow: hidden;
            font-family: 'Courier New', monospace;
        }
        #container {
            width: 100vw;
            height: 100vh;
            position: relative;
        }
        #header {
            position: absolute;
            top: 20px;
            left: 20px;
            right: 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            z-index: 100;
        }
        #status {
            color: #00d4ff;
            font-size: 14px;
        }
        #status .dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            background: #00d4ff;
            border-radius: 50%;
            margin-right: 8px;
            box-shadow: 0 0 10px #00d4ff;
            animation: pulse 2s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
        }
        #title {
            color: #00d4ff;
            font-size: 24px;
            font-weight: bold;
            text-shadow: 0 0 20px rgba(0, 212, 255, 0.5);
            letter-spacing: 5px;
        }
        #owner-badge {
            background: rgba(0, 212, 255, 0.1);
            border: 1px solid #00d4ff;
            padding: 5px 15px;
            color: #00d4ff;
            font-size: 12px;
            border-radius: 20px;
        }
        #response {
            position: absolute;
            bottom: 120px;
            left: 50%;
            transform: translateX(-50%);
            color: #ffffff;
            font-size: 16px;
            text-align: center;
            max-width: 70%;
            z-index: 100;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
            line-height: 1.6;
        }
        #input-container {
            position: absolute;
            bottom: 30px;
            left: 50%;
            transform: translateX(-50%);
            display: flex;
            gap: 10px;
            z-index: 100;
            width: 70%;
            max-width: 800px;
        }
        #query-input {
            flex: 1;
            background: rgba(0, 20, 40, 0.8);
            border: 1px solid #00d4ff;
            color: #ffffff;
            padding: 15px 20px;
            font-size: 14px;
            font-family: 'Courier New', monospace;
            outline: none;
            border-radius: 5px;
        }
        #query-input:focus {
            box-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        #query-input::placeholder {
            color: #668899;
        }
        #submit-btn {
            background: rgba(0, 212, 255, 0.2);
            border: 1px solid #00d4ff;
            color: #00d4ff;
            padding: 15px 30px;
            font-size: 14px;
            font-family: 'Courier New', monospace;
            cursor: pointer;
            border-radius: 5px;
            transition: all 0.3s ease;
        }
        #submit-btn:hover {
            background: rgba(0, 212, 255, 0.4);
            box-shadow: 0 0 15px rgba(0, 212, 255, 0.5);
        }
        #audio-level {
            position: absolute;
            bottom: 90px;
            left: 50%;
            transform: translateX(-50%);
            display: flex;
            gap: 3px;
            z-index: 100;
        }
        .level-bar {
            width: 4px;
            background: #00d4ff;
            opacity: 0.3;
            transition: height 0.05s ease;
        }
        .level-bar.active {
            opacity: 1;
            box-shadow: 0 0 5px #00d4ff;
        }
    </style>
</head>
<body>
    <div id="container">
        <div id="header">
            <div id="status">
                <span class="dot"></span>
                <span id="status-text">J.A.R.V.I.S. Online</span>
            </div>
            <div id="title">J.A.R.V.I.S.</div>
            <div id="owner-badge">OWNER ACCESS</div>
        </div>
        <div id="response"></div>
        <div id="audio-level"></div>
        <div id="input-container">
            <input type="text" id="query-input" placeholder="Ask JARVIS anything..." />
            <button id="submit-btn">SUBMIT</button>
        </div>
    </div>

    <script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
    <script>
        // ============================================
        // JARVIS 3D Face - Three.js Implementation
        // ============================================

        let scene, camera, renderer;
        let jarvisFace, leftEye, rightEye, mouth, mouthOpen;
        let rings = [];
        let particles;
        let audioLevel = 0;
        let targetAudioLevel = 0;
        let currentExpression = 'neutral';
        let isSpeaking = false;

        // Colors
        const JARVIS_CYAN = 0x00d4ff;
        const JARVIS_BLUE = 0x0088aa;
        const DARK_BG = 0x0a0a12;

        init();
        animate();

        function init() {
            // Scene
            scene = new THREE.Scene();
            scene.background = new THREE.Color(DARK_BG);

            // Camera
            camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.1, 1000);
            camera.position.z = 5;

            // Renderer
            renderer = new THREE.WebGLRenderer({ antialias: true });
            renderer.setSize(window.innerWidth, window.innerHeight);
            renderer.setPixelRatio(window.devicePixelRatio);
            document.getElementById('container').insertBefore(renderer.domElement, document.getElementById('header'));

            // Lights
            const ambientLight = new THREE.AmbientLight(0x004466, 0.5);
            scene.add(ambientLight);

            const directionalLight = new THREE.DirectionalLight(JARVIS_CYAN, 1);
            directionalLight.position.set(2, 2, 5);
            scene.add(directionalLight);

            // Create JARVIS face
            createJARVISFace();
            createHolographicRings();
            createParticles();
            createAudioLevelBars();

            // Handle resize
            window.addEventListener('resize', onWindowResize);

            // Handle input
            document.getElementById('query-input').addEventListener('keypress', function(e) {
                if (e.key === 'Enter') {
                    submitQuery();
                }
            });
            document.getElementById('submit-btn').addEventListener('click', submitQuery);

            // Expose API to Python
            window.jarvis = {
                setAudioLevel: setAudioLevel,
                startSpeaking: startSpeaking,
                stopSpeaking: stopSpeaking,
                setExpression: setExpression,
                setResponse: setResponse,
                setStatus: setStatus
            };
        }

        function submitQuery() {
            const input = document.getElementById('query-input');
            const query = input.value.trim();
            if (query && window.pywebview) {
                input.value = '';
                setStatus('Processing...');
                window.pywebview.api.submit_query(query);
            }
        }

        function createJARVISFace() {
            jarvisFace = new THREE.Group();

            // Head wireframe sphere
            const headGeometry = new THREE.SphereGeometry(1.5, 32, 32);
            const headMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_CYAN,
                wireframe: true,
                transparent: true,
                opacity: 0.3
            });
            const head = new THREE.Mesh(headGeometry, headMaterial);
            head.name = 'head';
            jarvisFace.add(head);

            // Inner sphere
            const innerGeometry = new THREE.SphereGeometry(1.3, 24, 24);
            const innerMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_BLUE,
                wireframe: true,
                transparent: true,
                opacity: 0.15
            });
            const inner = new THREE.Mesh(innerGeometry, innerMaterial);
            jarvisFace.add(inner);

            // Eyes
            const eyeGeometry = new THREE.SphereGeometry(0.12, 16, 16);
            const eyeMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_CYAN,
                transparent: true,
                opacity: 0.9
            });

            leftEye = new THREE.Mesh(eyeGeometry, eyeMaterial.clone());
            leftEye.position.set(-0.35, 0.25, 1.2);
            jarvisFace.add(leftEye);

            rightEye = new THREE.Mesh(eyeGeometry, eyeMaterial.clone());
            rightEye.position.set(0.35, 0.25, 1.2);
            jarvisFace.add(rightEye);

            // Eye glow
            const eyeGlowGeometry = new THREE.RingGeometry(0.15, 0.2, 32);
            const eyeGlowMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_CYAN,
                transparent: true,
                opacity: 0.5,
                side: THREE.DoubleSide
            });

            const leftEyeGlow = new THREE.Mesh(eyeGlowGeometry, eyeGlowMaterial);
            leftEyeGlow.position.set(-0.35, 0.25, 1.15);
            jarvisFace.add(leftEyeGlow);

            const rightEyeGlow = new THREE.Mesh(eyeGlowGeometry, eyeGlowMaterial);
            rightEyeGlow.position.set(0.35, 0.25, 1.15);
            jarvisFace.add(rightEyeGlow);

            // Mouth (base)
            const mouthGeometry = new THREE.BoxGeometry(0.5, 0.06, 0.04);
            const mouthMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_CYAN,
                transparent: true,
                opacity: 0.9
            });
            mouth = new THREE.Mesh(mouthGeometry, mouthMaterial);
            mouth.position.set(0, -0.25, 1.3);
            jarvisFace.add(mouth);

            // Mouth opening (animated for lip sync)
            const mouthOpenGeometry = new THREE.BoxGeometry(0.4, 0.02, 0.04);
            const mouthOpenMaterial = new THREE.MeshBasicMaterial({
                color: JARVIS_BLUE,
                transparent: true,
                opacity: 0.7
            });
            mouthOpen = new THREE.Mesh(mouthOpenGeometry, mouthOpenMaterial);
            mouthOpen.position.set(0, -0.3, 1.3);
            jarvisFace.add(mouthOpen);

            // Facial structure lines
            const lineMaterial = new THREE.LineBasicMaterial({
                color: JARVIS_CYAN,
                transparent: true,
                opacity: 0.4
            });

            const faceLines = [
                [[-0.7, 0, 1.0], [-0.35, -0.35, 1.2]],
                [[0.7, 0, 1.0], [0.35, -0.35, 1.2]],
                [[-0.5, 0.45, 1.1], [-0.15, 0.5, 1.2]],
                [[0.5, 0.45, 1.1], [0.15, 0.5, 1.2]],
                [[0, 0.35, 1.3], [0, 0, 1.4]],
                [[-0.5, -0.45, 1.0], [0, -0.6, 1.1]],
                [[0.5, -0.45, 1.0], [0, -0.6, 1.1]]
            ];

            faceLines.forEach(([start, end]) => {
                const geometry = new THREE.BufferGeometry().setFromPoints([
                    new THREE.Vector3(...start),
                    new THREE.Vector3(...end)
                ]);
                const line = new THREE.Line(geometry, lineMaterial);
                jarvisFace.add(line);
            });

            scene.add(jarvisFace);
        }

        function createHolographicRings() {
            for (let i = 0; i < 3; i++) {
                const ringGeometry = new THREE.TorusGeometry(2 + i * 0.3, 0.01, 8, 64);
                const ringMaterial = new THREE.MeshBasicMaterial({
                    color: JARVIS_CYAN,
                    transparent: true,
                    opacity: 0.25 - i * 0.06
                });
                const ring = new THREE.Mesh(ringGeometry, ringMaterial);
                ring.rotation.x = Math.PI / 2 + i * 0.15;
                ring.rotation.y = i * 0.2;
                ring.userData = { speed: 0.002 + i * 0.001, axis: i % 2 === 0 ? 'y' : 'x' };
                rings.push(ring);
                scene.add(ring);
            }
        }

        function createParticles() {
            const particleCount = 500;
            const geometry = new THREE.BufferGeometry();
            const positions = new Float32Array(particleCount * 3);

            for (let i = 0; i < particleCount * 3; i += 3) {
                const radius = 2 + Math.random() * 2;
                const theta = Math.random() * Math.PI * 2;
                const phi = Math.random() * Math.PI;

                positions[i] = radius * Math.sin(phi) * Math.cos(theta);
                positions[i + 1] = radius * Math.sin(phi) * Math.sin(theta);
                positions[i + 2] = radius * Math.cos(phi);
            }

            geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));

            const material = new THREE.PointsMaterial({
                color: JARVIS_CYAN,
                size: 0.03,
                transparent: true,
                opacity: 0.6,
                blending: THREE.AdditiveBlending
            });

            particles = new THREE.Points(geometry, material);
            scene.add(particles);
        }

        function createAudioLevelBars() {
            const container = document.getElementById('audio-level');
            for (let i = 0; i < 20; i++) {
                const bar = document.createElement('div');
                bar.className = 'level-bar';
                bar.style.height = '20px';
                container.appendChild(bar);
            }
        }

        function animate() {
            requestAnimationFrame(animate);

            // Smooth audio level
            audioLevel += (targetAudioLevel - audioLevel) * 0.3;

            // Animate mouth for lip sync
            if (mouthOpen) {
                const openAmount = audioLevel * 0.15;
                mouthOpen.scale.y = 1 + openAmount * 3;
                mouthOpen.position.y = -0.3 - openAmount * 0.1;
            }

            // Animate eye glow
            const glowPulse = 0.8 + Math.sin(Date.now() * 0.003) * 0.2;
            if (leftEye && rightEye) {
                leftEye.material.opacity = glowPulse;
                rightEye.material.opacity = glowPulse;
            }

            // Rotate rings
            rings.forEach(ring => {
                if (ring.userData.axis === 'y') {
                    ring.rotation.y += ring.userData.speed;
                } else {
                    ring.rotation.x += ring.userData.speed;
                }
            });

            // Rotate particles slowly
            if (particles) {
                particles.rotation.y += 0.0005;
            }

            // Subtle head movement when speaking
            if (isSpeaking && jarvisFace) {
                jarvisFace.rotation.y = Math.sin(Date.now() * 0.002) * 0.05;
                jarvisFace.rotation.x = Math.sin(Date.now() * 0.003) * 0.02;
            } else if (jarvisFace) {
                jarvisFace.rotation.y *= 0.95;
                jarvisFace.rotation.x *= 0.95;
            }

            // Update audio level visualization
            updateAudioLevelBars();

            renderer.render(scene, camera);
        }

        function updateAudioLevelBars() {
            const bars = document.querySelectorAll('.level-bar');
            bars.forEach((bar, index) => {
                const threshold = index / bars.length;
                const isActive = audioLevel > threshold;
                const height = isActive ? 10 + audioLevel * 30 : 10;

                bar.style.height = `${height}px`;
                bar.classList.toggle('active', isActive);
            });
        }

        function onWindowResize() {
            camera.aspect = window.innerWidth / window.innerHeight;
            camera.updateProjectionMatrix();
            renderer.setSize(window.innerWidth, window.innerHeight);
        }

        // ============================================
        // API Functions (called from Python)
        // ============================================

        function setAudioLevel(level) {
            targetAudioLevel = Math.min(Math.max(level, 0), 1);
        }

        function startSpeaking() {
            isSpeaking = true;
            document.getElementById('status-text').textContent = 'Speaking...';
        }

        function stopSpeaking() {
            isSpeaking = false;
            targetAudioLevel = 0;
            document.getElementById('status-text').textContent = 'J.A.R.V.I.S. Online';
        }

        function setExpression(expression) {
            currentExpression = expression;

            switch (expression) {
                case 'thinking':
                    jarvisFace.rotation.z = 0.1;
                    document.getElementById('status-text').textContent = 'Thinking...';
                    break;
                case 'alert':
                    leftEye.scale.set(1.2, 1.2, 1.2);
                    rightEye.scale.set(1.2, 1.2, 1.2);
                    break;
                case 'concerned':
                    leftEye.position.x = -0.3;
                    rightEye.position.x = 0.3;
                    break;
                case 'listening':
                    document.getElementById('status-text').textContent = 'Listening...';
                    break;
                default:
                    jarvisFace.rotation.z = 0;
                    leftEye.scale.set(1, 1, 1);
                    rightEye.scale.set(1, 1, 1);
                    leftEye.position.x = -0.35;
                    rightEye.position.x = 0.35;
            }
        }

        function setResponse(text) {
            document.getElementById('response').textContent = text;
        }

        function setStatus(text) {
            document.getElementById('status-text').textContent = text;
        }
    </script>
</body>
</html>'''

    with open(output_path, 'w') as f:
        f.write(enhanced_html)

    return output_path


def main():
    """Main entry point"""
    print("\n" + "="*60)
    print("  J.A.R.V.I.S. 3D INTERFACE - OWNER ONLY")
    print("="*60)

    # Check dependencies
    if not WEBVIEW_AVAILABLE:
        print("\nERROR: pywebview is not installed")
        print("\nTo install:")
        print("  pip install pywebview")
        print("  pip install pyobjc  # macOS only")
        print("")
        sys.exit(1)

    # Create enhanced HTML
    gui_dir = Path(__file__).parent
    enhanced_html = gui_dir / "jarvis_owner_interface.html"

    print(f"\nCreating enhanced interface at: {enhanced_html}")
    create_enhanced_html(
        gui_dir / "jarvis_face_3d.html",
        enhanced_html
    )

    # Try to import AI and voice
    ai = None
    voice = None

    try:
        from inference.medbuddy_ai import MedBuddyAI
        possible_paths = [
            Path(__file__).resolve().parents[3] / "data" / "processed",
        ]
        for path in possible_paths:
            if path.exists():
                ai = MedBuddyAI(data_dir=str(path))
                print(f"✓ AI loaded from: {path}")
                break
    except Exception as e:
        print(f"⚠ AI not available: {e}")

    # Create AI callback
    def ai_callback(query):
        if ai:
            return ai.chat(query)
        return f"AI module not available. Received: {query}"

    # Create interface WITHOUT voice first (loads fast)
    interface = JARVIS3DInterface(
        ai_callback=ai_callback,
        voice_engine=None  # Will be added after window opens
    )
    interface.html_path = enhanced_html

    # Load voice in background after window starts
    def load_voice_background():
        try:
            print("  Loading voice synthesis in background...")
            from voice.jarvis_voice import JARVISVoice
            voice = JARVISVoice(owner_name="Guy", default_language="en")
            interface.voice_engine = voice
            print("✓ Voice synthesis loaded!")
            # Speak greeting now that voice is ready
            interface.speak("Voice synthesis online. Ready for your commands.")
        except Exception as e:
            print(f"⚠ Voice not available: {e}")

    # Start voice loading in background thread
    voice_thread = threading.Thread(target=load_voice_background, daemon=True)
    voice_thread.start()

    print("\n✓ Starting JARVIS 3D Interface...")
    print("  Owner: Guy")
    print("  (Voice loading in background...)")
    print("")

    try:
        interface.run()
    except Exception as e:
        print(f"\nError: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
