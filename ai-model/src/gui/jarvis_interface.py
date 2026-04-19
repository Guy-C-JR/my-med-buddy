#!/usr/bin/env python3
"""
JARVIS GUI Interface
Visual interface inspired by Iron Man's JARVIS
"""

import sys
import threading
import time
import math
from pathlib import Path
from typing import Optional, Callable
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("JARVIS-GUI")

# Try to import GUI libraries
TK_AVAILABLE = False
tk = None
ttk = None
tkfont = None

try:
    import tkinter as tk
    from tkinter import ttk, font as tkfont
    TK_AVAILABLE = True
except ImportError as e:
    logger.error(f"tkinter not available: {e}")
    logger.info("To install tkinter on macOS: brew install python-tk@3.11")
    logger.info("Then reinstall Python or use: brew install python-tk")

# Add parent path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))


class JARVISInterface:
    """
    JARVIS Visual Interface

    Features:
    - Animated circular display
    - System status panels
    - Voice waveform visualization
    - Chat interface
    """

    # Color scheme (JARVIS blue theme)
    COLORS = {
        "bg": "#0a0a12",
        "primary": "#00d4ff",
        "secondary": "#0088aa",
        "accent": "#00ffff",
        "warning": "#ffaa00",
        "danger": "#ff4444",
        "text": "#ffffff",
        "text_dim": "#668899",
        "panel_bg": "#0d1117",
        "panel_border": "#1a3344"
    }

    def __init__(self, ai_callback: Callable = None, voice_callback: Callable = None):
        """
        Initialize JARVIS interface

        Args:
            ai_callback: Function to call for AI queries
            voice_callback: Function to call for voice synthesis
        """
        if not TK_AVAILABLE:
            raise RuntimeError(
                "tkinter is not available. Install with:\n"
                "  macOS: brew install python-tk@3.11\n"
                "  Linux: sudo apt-get install python3-tk\n"
                "  Then recreate your venv."
            )

        self.ai_callback = ai_callback
        self.voice_callback = voice_callback

        self.root = tk.Tk()
        self.root.title("J.A.R.V.I.S. - Artificial Intelligence Interface")
        self.root.geometry("1200x800")
        self.root.configure(bg=self.COLORS["bg"])
        self.root.resizable(True, True)

        # State
        self.is_listening = False
        self.is_processing = False
        self.animation_angle = 0
        self.waveform_data = [0] * 50

        # Fonts
        self.font_title = tkfont.Font(family="Helvetica", size=24, weight="bold")
        self.font_subtitle = tkfont.Font(family="Helvetica", size=12)
        self.font_status = tkfont.Font(family="Courier", size=10)
        self.font_chat = tkfont.Font(family="Helvetica", size=11)

        self._create_ui()
        self._start_animations()

        # Speak startup greeting after UI is ready
        self.root.after(500, self._speak_startup_greeting)

    def _speak_startup_greeting(self):
        """Speak the startup greeting when GUI launches"""
        greeting = "Good afternoon, Guy. All systems are online. How may I assist you today?"
        self.response_label.config(text=greeting)
        if self.voice_callback:
            threading.Thread(target=self.voice_callback, args=(greeting,), daemon=True).start()

    def _create_ui(self):
        """Create the user interface"""
        # Main container
        self.main_frame = tk.Frame(self.root, bg=self.COLORS["bg"])
        self.main_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # Title bar
        self._create_title_bar()

        # Content area (3 columns)
        self.content_frame = tk.Frame(self.main_frame, bg=self.COLORS["bg"])
        self.content_frame.pack(fill=tk.BOTH, expand=True, pady=10)

        # Left panel - System Status
        self._create_status_panel()

        # Center - Main display with JARVIS face
        self._create_center_display()

        # Right panel - Analysis Module
        self._create_analysis_panel()

        # Bottom - Chat interface
        self._create_chat_interface()

    def _create_title_bar(self):
        """Create title bar"""
        title_frame = tk.Frame(self.main_frame, bg=self.COLORS["bg"])
        title_frame.pack(fill=tk.X, pady=(0, 10))

        # Title
        title = tk.Label(
            title_frame,
            text="J.A.R.V.I.S.",
            font=self.font_title,
            fg=self.COLORS["primary"],
            bg=self.COLORS["bg"]
        )
        title.pack(side=tk.LEFT)

        # Subtitle
        subtitle = tk.Label(
            title_frame,
            text="Artificial Intelligence Interface",
            font=self.font_subtitle,
            fg=self.COLORS["text_dim"],
            bg=self.COLORS["bg"]
        )
        subtitle.pack(side=tk.LEFT, padx=10, pady=8)

        # Status indicator
        self.status_indicator = tk.Canvas(
            title_frame,
            width=20,
            height=20,
            bg=self.COLORS["bg"],
            highlightthickness=0
        )
        self.status_indicator.pack(side=tk.RIGHT, padx=5)
        self.status_indicator.create_oval(5, 5, 15, 15, fill=self.COLORS["primary"], outline="")

    def _create_status_panel(self):
        """Create left status panel"""
        left_frame = tk.Frame(
            self.content_frame,
            bg=self.COLORS["panel_bg"],
            highlightbackground=self.COLORS["panel_border"],
            highlightthickness=1
        )
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        # Title
        tk.Label(
            left_frame,
            text="SYSTEM STATUS",
            font=self.font_subtitle,
            fg=self.COLORS["primary"],
            bg=self.COLORS["panel_bg"]
        ).pack(pady=10, padx=10)

        # Status items
        self.status_items = {}
        status_data = [
            ("AI Core", "Online"),
            ("Voice Synth", "Ready"),
            ("Database", "Connected"),
            ("Speech Rec", "Active"),
            ("Security", "Secure"),
        ]

        for name, status in status_data:
            frame = tk.Frame(left_frame, bg=self.COLORS["panel_bg"])
            frame.pack(fill=tk.X, padx=10, pady=2)

            tk.Label(
                frame,
                text=name,
                font=self.font_status,
                fg=self.COLORS["text_dim"],
                bg=self.COLORS["panel_bg"],
                anchor="w"
            ).pack(side=tk.LEFT)

            status_label = tk.Label(
                frame,
                text=status,
                font=self.font_status,
                fg=self.COLORS["primary"],
                bg=self.COLORS["panel_bg"],
                anchor="e"
            )
            status_label.pack(side=tk.RIGHT)
            self.status_items[name] = status_label

        # Separator
        tk.Frame(left_frame, height=1, bg=self.COLORS["panel_border"]).pack(fill=tk.X, pady=10, padx=10)

        # Processing section
        tk.Label(
            left_frame,
            text="PROCESSING",
            font=self.font_subtitle,
            fg=self.COLORS["primary"],
            bg=self.COLORS["panel_bg"]
        ).pack(pady=5, padx=10)

        # Waveform canvas
        self.waveform_canvas = tk.Canvas(
            left_frame,
            width=180,
            height=60,
            bg=self.COLORS["bg"],
            highlightthickness=0
        )
        self.waveform_canvas.pack(pady=5, padx=10)

    def _create_center_display(self):
        """Create center display with animated circle"""
        center_frame = tk.Frame(self.content_frame, bg=self.COLORS["bg"])
        center_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10)

        # Main canvas for JARVIS display
        self.main_canvas = tk.Canvas(
            center_frame,
            width=400,
            height=400,
            bg=self.COLORS["bg"],
            highlightthickness=0
        )
        self.main_canvas.pack(pady=20)

        # Draw initial circle
        self._draw_jarvis_circle()

        # Response text
        self.response_label = tk.Label(
            center_frame,
            text="How can I assist you today?",
            font=self.font_chat,
            fg=self.COLORS["text"],
            bg=self.COLORS["bg"],
            wraplength=350
        )
        self.response_label.pack(pady=10)

    def _create_analysis_panel(self):
        """Create right analysis panel"""
        right_frame = tk.Frame(
            self.content_frame,
            bg=self.COLORS["panel_bg"],
            highlightbackground=self.COLORS["panel_border"],
            highlightthickness=1
        )
        right_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))

        # Title
        tk.Label(
            right_frame,
            text="ANALYSIS MODULE",
            font=self.font_subtitle,
            fg=self.COLORS["primary"],
            bg=self.COLORS["panel_bg"]
        ).pack(pady=10, padx=10)

        # Info display
        self.info_text = tk.Text(
            right_frame,
            width=25,
            height=15,
            font=self.font_status,
            fg=self.COLORS["text_dim"],
            bg=self.COLORS["bg"],
            highlightthickness=0,
            wrap=tk.WORD
        )
        self.info_text.pack(padx=10, pady=5)
        self.info_text.insert(tk.END, "Drug Database: 5,163 entries\n")
        self.info_text.insert(tk.END, "Interactions: 133,551\n")
        self.info_text.insert(tk.END, "Genes: 25,041\n")
        self.info_text.insert(tk.END, "\n--- Recent Queries ---\n")
        self.info_text.config(state=tk.DISABLED)

        # Separator
        tk.Frame(right_frame, height=1, bg=self.COLORS["panel_border"]).pack(fill=tk.X, pady=10, padx=10)

        # Database Access
        tk.Label(
            right_frame,
            text="DATABASE ACCESS",
            font=self.font_subtitle,
            fg=self.COLORS["primary"],
            bg=self.COLORS["panel_bg"]
        ).pack(pady=5, padx=10)

        # Mini graph canvas
        self.graph_canvas = tk.Canvas(
            right_frame,
            width=180,
            height=80,
            bg=self.COLORS["bg"],
            highlightthickness=0
        )
        self.graph_canvas.pack(pady=5, padx=10)
        self._draw_mini_graph()

    def _create_chat_interface(self):
        """Create bottom chat interface"""
        chat_frame = tk.Frame(self.main_frame, bg=self.COLORS["panel_bg"])
        chat_frame.pack(fill=tk.X, pady=(10, 0))

        # Input field
        self.input_var = tk.StringVar()
        self.input_entry = tk.Entry(
            chat_frame,
            textvariable=self.input_var,
            font=self.font_chat,
            fg=self.COLORS["text"],
            bg=self.COLORS["bg"],
            insertbackground=self.COLORS["primary"],
            highlightthickness=1,
            highlightbackground=self.COLORS["panel_border"],
            highlightcolor=self.COLORS["primary"]
        )
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10, pady=10)
        self.input_entry.bind("<Return>", self._on_submit)

        # Submit button
        self.submit_btn = tk.Button(
            chat_frame,
            text="SUBMIT",
            font=self.font_subtitle,
            fg=self.COLORS["bg"],
            bg=self.COLORS["primary"],
            activebackground=self.COLORS["accent"],
            activeforeground=self.COLORS["bg"],
            relief=tk.FLAT,
            cursor="hand2",
            command=self._on_submit
        )
        self.submit_btn.pack(side=tk.LEFT, padx=(0, 10), pady=10)

        # Voice button
        self.voice_btn = tk.Button(
            chat_frame,
            text="🎤",
            font=("Helvetica", 16),
            fg=self.COLORS["primary"],
            bg=self.COLORS["panel_bg"],
            activebackground=self.COLORS["bg"],
            relief=tk.FLAT,
            cursor="hand2",
            command=self._on_voice
        )
        self.voice_btn.pack(side=tk.LEFT, padx=(0, 10), pady=10)

    def _draw_jarvis_circle(self):
        """Draw the animated JARVIS circle"""
        self.main_canvas.delete("all")

        cx, cy = 200, 200
        radius = 150

        # Outer glow
        for i in range(5):
            r = radius + i * 3
            alpha = 0.3 - i * 0.05
            color = self._blend_color(self.COLORS["primary"], self.COLORS["bg"], alpha)
            self.main_canvas.create_oval(
                cx - r, cy - r, cx + r, cy + r,
                outline=color, width=1
            )

        # Main circle
        self.main_canvas.create_oval(
            cx - radius, cy - radius, cx + radius, cy + radius,
            outline=self.COLORS["primary"], width=2
        )

        # Inner circle
        self.main_canvas.create_oval(
            cx - radius + 20, cy - radius + 20,
            cx + radius - 20, cy + radius - 20,
            outline=self.COLORS["secondary"], width=1
        )

        # Rotating arcs
        for i in range(3):
            angle = self.animation_angle + i * 120
            start = angle
            extent = 60
            self.main_canvas.create_arc(
                cx - radius + 40, cy - radius + 40,
                cx + radius - 40, cy + radius - 40,
                start=start, extent=extent,
                outline=self.COLORS["accent"], width=2, style=tk.ARC
            )

        # Center dot
        self.main_canvas.create_oval(
            cx - 10, cy - 10, cx + 10, cy + 10,
            fill=self.COLORS["primary"], outline=""
        )

        # Status text
        status = "LISTENING" if self.is_listening else ("PROCESSING" if self.is_processing else "READY")
        self.main_canvas.create_text(
            cx, cy + radius + 20,
            text=status,
            font=self.font_status,
            fill=self.COLORS["primary"]
        )

    def _draw_mini_graph(self):
        """Draw mini activity graph"""
        self.graph_canvas.delete("all")

        # Draw bars
        import random
        for i in range(20):
            height = random.randint(10, 70)
            x = i * 9 + 5
            self.graph_canvas.create_rectangle(
                x, 80 - height, x + 6, 80,
                fill=self.COLORS["secondary"], outline=""
            )

    def _draw_waveform(self):
        """Draw audio waveform"""
        self.waveform_canvas.delete("all")

        # Draw waveform bars
        for i, val in enumerate(self.waveform_data):
            height = max(2, abs(val) * 25)
            x = i * 3.6 + 5
            y_center = 30
            self.waveform_canvas.create_rectangle(
                x, y_center - height, x + 2, y_center + height,
                fill=self.COLORS["primary"], outline=""
            )

    def _blend_color(self, color1: str, color2: str, alpha: float) -> str:
        """Blend two colors"""
        # Simple hex color blending
        r1, g1, b1 = int(color1[1:3], 16), int(color1[3:5], 16), int(color1[5:7], 16)
        r2, g2, b2 = int(color2[1:3], 16), int(color2[3:5], 16), int(color2[5:7], 16)

        r = int(r1 * alpha + r2 * (1 - alpha))
        g = int(g1 * alpha + g2 * (1 - alpha))
        b = int(b1 * alpha + b2 * (1 - alpha))

        return f"#{r:02x}{g:02x}{b:02x}"

    def _start_animations(self):
        """Start animation loops"""
        self._animate()

    def _animate(self):
        """Animation loop"""
        self.animation_angle = (self.animation_angle + 2) % 360

        # Update waveform
        import random
        if self.is_listening or self.is_processing:
            self.waveform_data = [random.uniform(-1, 1) for _ in range(50)]
        else:
            self.waveform_data = [v * 0.9 for v in self.waveform_data]

        self._draw_jarvis_circle()
        self._draw_waveform()

        # Periodically update graph
        if self.animation_angle % 30 == 0:
            self._draw_mini_graph()

        self.root.after(50, self._animate)

    def _on_submit(self, event=None):
        """Handle submit"""
        query = self.input_var.get().strip()
        if not query:
            return

        self.input_var.set("")
        self.is_processing = True
        self.response_label.config(text="Processing...")

        # Add to info panel
        self._add_to_info(f"Q: {query[:30]}...")

        # Process in thread
        def process():
            if self.ai_callback:
                response = self.ai_callback(query)
            else:
                response = f"Received query: {query}"

            self.root.after(0, lambda: self._display_response(response))

        threading.Thread(target=process, daemon=True).start()

    def _on_voice(self):
        """Handle voice button"""
        self.is_listening = not self.is_listening

        if self.is_listening:
            self.voice_btn.config(fg=self.COLORS["accent"])
            self.response_label.config(text="Listening...")
        else:
            self.voice_btn.config(fg=self.COLORS["primary"])
            self.response_label.config(text="How can I assist you?")

    def _display_response(self, response: str):
        """Display AI response"""
        self.is_processing = False
        self.response_label.config(text=response[:300] + "..." if len(response) > 300 else response)

        # Voice output
        if self.voice_callback:
            threading.Thread(target=self.voice_callback, args=(response,), daemon=True).start()

    def _add_to_info(self, text: str):
        """Add text to info panel"""
        self.info_text.config(state=tk.NORMAL)
        self.info_text.insert(tk.END, f"\n{text}")
        self.info_text.see(tk.END)
        self.info_text.config(state=tk.DISABLED)

    def update_status(self, name: str, status: str, color: str = None):
        """Update a status item"""
        if name in self.status_items:
            self.status_items[name].config(text=status)
            if color:
                self.status_items[name].config(fg=color)

    def run(self):
        """Run the interface"""
        self.root.mainloop()


def main():
    """Main entry point"""
    # Check tkinter availability first
    if not TK_AVAILABLE:
        print("\n" + "="*60)
        print(" ERROR: tkinter is not available")
        print("="*60)
        print("\nTo install tkinter:")
        print("  macOS:  brew install python-tk@3.11")
        print("  Linux:  sudo apt-get install python3-tk")
        print("\nAfter installing, recreate your virtual environment:")
        print("  rm -rf venv-voice")
        print("  python3 -m venv venv-voice")
        print("  source venv-voice/bin/activate")
        print("  pip install -r requirements.txt")
        print("")
        sys.exit(1)

    # Try to import AI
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
                break
    except Exception as e:
        logger.warning(f"AI not available: {e}")

    try:
        from voice.jarvis_voice import JARVISVoice
        voice = JARVISVoice(owner_name="Guy", default_language="en")
    except Exception as e:
        logger.warning(f"Voice not available: {e}")

    # Create callbacks
    def ai_callback(query):
        if ai:
            return ai.chat(query)
        return "AI module not available"

    def voice_callback(text):
        if voice:
            voice.speak(text)

    # Create and run interface
    try:
        interface = JARVISInterface(
            ai_callback=ai_callback,
            voice_callback=voice_callback
        )
        interface.run()
    except RuntimeError as e:
        print(f"\nError: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
