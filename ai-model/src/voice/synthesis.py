"""
MedBuddy Voice Synthesis System
Text-to-Speech with multiple voice profiles including custom JARVIS voice.
"""

import os
import math
import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class VoiceProfile:
    """Configuration for a voice profile."""
    profile_id: str
    name: str
    description: str
    gender: str  # "male", "female", "neutral"
    language: str
    pitch_shift: float = 0.0  # Semitones
    speaking_rate: float = 1.0
    energy_scale: float = 1.0
    style_embedding: Optional[np.ndarray] = None
    owner_only: bool = False  # If True, only owner can use this voice

    def to_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "name": self.name,
            "description": self.description,
            "gender": self.gender,
            "language": self.language,
            "pitch_shift": self.pitch_shift,
            "speaking_rate": self.speaking_rate,
            "energy_scale": self.energy_scale,
            "owner_only": self.owner_only,
        }


# Default voice profiles
DEFAULT_VOICES = {
    "jarvis": VoiceProfile(
        profile_id="jarvis",
        name="JARVIS",
        description="Iron Man AI assistant voice - sophisticated, British, slightly robotic warmth",
        gender="male",
        language="en-GB",
        pitch_shift=-2,
        speaking_rate=0.95,
        energy_scale=1.1,
        owner_only=True,
    ),
    "marcus": VoiceProfile(
        profile_id="marcus",
        name="Marcus",
        description="Professional male voice - warm and reassuring",
        gender="male",
        language="en-US",
        pitch_shift=0,
        speaking_rate=1.0,
        energy_scale=1.0,
    ),
    "sarah": VoiceProfile(
        profile_id="sarah",
        name="Sarah",
        description="Friendly female voice - clear and caring",
        gender="female",
        language="en-US",
        pitch_shift=0,
        speaking_rate=1.0,
        energy_scale=1.0,
    ),
    "elena": VoiceProfile(
        profile_id="elena",
        name="Elena",
        description="Calm female voice - soothing and professional",
        gender="female",
        language="en-US",
        pitch_shift=2,
        speaking_rate=0.95,
        energy_scale=0.9,
    ),
    "david": VoiceProfile(
        profile_id="david",
        name="David",
        description="Deep male voice - authoritative and trustworthy",
        gender="male",
        language="en-US",
        pitch_shift=-3,
        speaking_rate=0.9,
        energy_scale=1.0,
    ),
    "mei": VoiceProfile(
        profile_id="mei",
        name="Mei",
        description="Gentle female voice - soft and encouraging",
        gender="female",
        language="en-US",
        pitch_shift=3,
        speaking_rate=1.0,
        energy_scale=0.85,
    ),
    "alex": VoiceProfile(
        profile_id="alex",
        name="Alex",
        description="Neutral voice - balanced and clear",
        gender="neutral",
        language="en-US",
        pitch_shift=0,
        speaking_rate=1.0,
        energy_scale=1.0,
    ),
    "james": VoiceProfile(
        profile_id="james",
        name="James",
        description="British male voice - refined and articulate",
        gender="male",
        language="en-GB",
        pitch_shift=-1,
        speaking_rate=0.95,
        energy_scale=1.0,
    ),
    "olivia": VoiceProfile(
        profile_id="olivia",
        name="Olivia",
        description="British female voice - elegant and clear",
        gender="female",
        language="en-GB",
        pitch_shift=1,
        speaking_rate=0.98,
        energy_scale=0.95,
    ),
    "carlos": VoiceProfile(
        profile_id="carlos",
        name="Carlos",
        description="Spanish-accented male voice - warm and friendly",
        gender="male",
        language="es-ES",
        pitch_shift=0,
        speaking_rate=1.0,
        energy_scale=1.0,
    ),
}


class TextEncoder(nn.Module):
    """
    Text encoder for TTS system.
    Converts phoneme sequences to hidden representations.
    """

    def __init__(
        self,
        vocab_size: int = 256,
        hidden_dim: int = 256,
        num_layers: int = 4,
        num_heads: int = 4,
        ffn_dim: int = 1024,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.hidden_dim = hidden_dim

        self.embedding = nn.Embedding(vocab_size, hidden_dim)
        self.pos_embedding = nn.Embedding(2048, hidden_dim)

        encoder_layer = nn.TransformerEncoderLayer(
            d_model=hidden_dim,
            nhead=num_heads,
            dim_feedforward=ffn_dim,
            dropout=dropout,
            batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)

        self.output_proj = nn.Linear(hidden_dim, hidden_dim)

    def forward(
        self,
        phoneme_ids: torch.LongTensor,
        attention_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Encode phoneme sequence.

        Args:
            phoneme_ids: Phoneme token IDs [batch, seq_len]
            attention_mask: Attention mask [batch, seq_len]

        Returns:
            Encoded representations [batch, seq_len, hidden_dim]
        """
        batch_size, seq_len = phoneme_ids.shape

        # Embeddings
        positions = torch.arange(seq_len, device=phoneme_ids.device).unsqueeze(0)
        x = self.embedding(phoneme_ids) + self.pos_embedding(positions)

        # Encode
        if attention_mask is not None:
            src_key_padding_mask = ~attention_mask.bool()
        else:
            src_key_padding_mask = None

        encoded = self.encoder(x, src_key_padding_mask=src_key_padding_mask)

        return self.output_proj(encoded)


class DurationPredictor(nn.Module):
    """
    Predicts phoneme durations for controlling speech tempo.
    """

    def __init__(
        self,
        hidden_dim: int = 256,
        kernel_size: int = 3,
        num_layers: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.layers = nn.ModuleList()

        for _ in range(num_layers):
            self.layers.append(nn.Sequential(
                nn.Conv1d(hidden_dim, hidden_dim, kernel_size, padding=kernel_size // 2),
                nn.ReLU(),
                nn.LayerNorm(hidden_dim),
                nn.Dropout(dropout),
            ))

        self.output_proj = nn.Linear(hidden_dim, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Predict durations from encoded features.

        Args:
            x: Encoded features [batch, seq_len, hidden_dim]

        Returns:
            Durations [batch, seq_len]
        """
        x = x.transpose(1, 2)  # [batch, hidden_dim, seq_len]

        for layer in self.layers:
            residual = x
            x = layer[0](x)  # Conv
            x = layer[1](x)  # ReLU
            x = x.transpose(1, 2)  # [batch, seq_len, hidden_dim]
            x = layer[2](x)  # LayerNorm
            x = layer[3](x)  # Dropout
            x = x.transpose(1, 2)  # [batch, hidden_dim, seq_len]
            x = x + residual

        x = x.transpose(1, 2)  # [batch, seq_len, hidden_dim]
        durations = self.output_proj(x).squeeze(-1)

        return F.softplus(durations)  # Ensure positive durations


class PitchPredictor(nn.Module):
    """
    Predicts pitch (F0) contour for prosody control.
    """

    def __init__(
        self,
        hidden_dim: int = 256,
        num_layers: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.lstm = nn.LSTM(
            hidden_dim,
            hidden_dim // 2,
            num_layers=num_layers,
            bidirectional=True,
            dropout=dropout if num_layers > 1 else 0,
            batch_first=True,
        )
        self.output_proj = nn.Linear(hidden_dim, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Predict pitch contour.

        Args:
            x: Encoded features [batch, seq_len, hidden_dim]

        Returns:
            Pitch values [batch, seq_len]
        """
        output, _ = self.lstm(x)
        pitch = self.output_proj(output).squeeze(-1)
        return pitch


class EnergyPredictor(nn.Module):
    """
    Predicts energy/volume contour for emphasis control.
    """

    def __init__(
        self,
        hidden_dim: int = 256,
        num_layers: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        layers = []
        for _ in range(num_layers):
            layers.extend([
                nn.Linear(hidden_dim, hidden_dim),
                nn.ReLU(),
                nn.Dropout(dropout),
            ])
        layers.append(nn.Linear(hidden_dim, 1))
        self.network = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Predict energy contour.

        Args:
            x: Encoded features [batch, seq_len, hidden_dim]

        Returns:
            Energy values [batch, seq_len]
        """
        return self.network(x).squeeze(-1)


class MelDecoder(nn.Module):
    """
    Decodes hidden representations to mel spectrograms.
    """

    def __init__(
        self,
        hidden_dim: int = 256,
        num_mels: int = 80,
        num_layers: int = 4,
        num_heads: int = 4,
        ffn_dim: int = 1024,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.num_mels = num_mels

        # Pitch and energy embeddings
        self.pitch_embedding = nn.Conv1d(1, hidden_dim, kernel_size=9, padding=4)
        self.energy_embedding = nn.Conv1d(1, hidden_dim, kernel_size=9, padding=4)

        # Decoder layers
        decoder_layer = nn.TransformerDecoderLayer(
            d_model=hidden_dim,
            nhead=num_heads,
            dim_feedforward=ffn_dim,
            dropout=dropout,
            batch_first=True,
        )
        self.decoder = nn.TransformerDecoder(decoder_layer, num_layers=num_layers)

        # Mel output projection
        self.mel_proj = nn.Linear(hidden_dim, num_mels)

        # Post-net for mel refinement
        self.postnet = nn.Sequential(
            nn.Conv1d(num_mels, 512, kernel_size=5, padding=2),
            nn.BatchNorm1d(512),
            nn.Tanh(),
            nn.Dropout(0.5),
            nn.Conv1d(512, 512, kernel_size=5, padding=2),
            nn.BatchNorm1d(512),
            nn.Tanh(),
            nn.Dropout(0.5),
            nn.Conv1d(512, 512, kernel_size=5, padding=2),
            nn.BatchNorm1d(512),
            nn.Tanh(),
            nn.Dropout(0.5),
            nn.Conv1d(512, num_mels, kernel_size=5, padding=2),
        )

    def forward(
        self,
        encoder_output: torch.Tensor,
        pitch: torch.Tensor,
        energy: torch.Tensor,
    ) -> torch.Tensor:
        """
        Decode to mel spectrogram.

        Args:
            encoder_output: Encoder output [batch, seq_len, hidden_dim]
            pitch: Pitch values [batch, seq_len]
            energy: Energy values [batch, seq_len]

        Returns:
            Mel spectrogram [batch, seq_len, num_mels]
        """
        # Add pitch and energy information
        pitch_emb = self.pitch_embedding(pitch.unsqueeze(1)).transpose(1, 2)
        energy_emb = self.energy_embedding(energy.unsqueeze(1)).transpose(1, 2)

        x = encoder_output + pitch_emb + energy_emb

        # Decode
        decoded = self.decoder(x, encoder_output)

        # Project to mel
        mel = self.mel_proj(decoded)

        # Postnet refinement
        mel_post = self.postnet(mel.transpose(1, 2)).transpose(1, 2)
        mel = mel + mel_post

        return mel


class HiFiGANGenerator(nn.Module):
    """
    HiFi-GAN vocoder for converting mel spectrograms to audio waveforms.
    Produces high-quality audio output.
    """

    def __init__(
        self,
        num_mels: int = 80,
        upsample_rates: List[int] = [8, 8, 2, 2],
        upsample_kernel_sizes: List[int] = [16, 16, 4, 4],
        resblock_kernel_sizes: List[int] = [3, 7, 11],
        resblock_dilation_sizes: List[List[int]] = [[1, 3, 5], [1, 3, 5], [1, 3, 5]],
        initial_channel: int = 512,
    ):
        super().__init__()
        self.num_kernels = len(resblock_kernel_sizes)
        self.num_upsamples = len(upsample_rates)

        # Initial convolution
        self.conv_pre = nn.Conv1d(num_mels, initial_channel, kernel_size=7, padding=3)

        # Upsampling layers
        self.ups = nn.ModuleList()
        for i, (u, k) in enumerate(zip(upsample_rates, upsample_kernel_sizes)):
            ch = initial_channel // (2 ** (i + 1))
            self.ups.append(
                nn.ConvTranspose1d(
                    initial_channel // (2 ** i),
                    ch,
                    kernel_size=k,
                    stride=u,
                    padding=(k - u) // 2,
                )
            )

        # Residual blocks
        self.resblocks = nn.ModuleList()
        for i in range(len(self.ups)):
            ch = initial_channel // (2 ** (i + 1))
            for j, (k, d) in enumerate(zip(resblock_kernel_sizes, resblock_dilation_sizes)):
                self.resblocks.append(self._make_resblock(ch, k, d))

        # Output convolution
        self.conv_post = nn.Conv1d(ch, 1, kernel_size=7, padding=3)

    def _make_resblock(
        self,
        channels: int,
        kernel_size: int,
        dilations: List[int],
    ) -> nn.Module:
        """Create a residual block."""
        layers = nn.ModuleList()
        for d in dilations:
            layers.append(nn.Sequential(
                nn.LeakyReLU(0.1),
                nn.Conv1d(
                    channels, channels,
                    kernel_size=kernel_size,
                    dilation=d,
                    padding=self._get_padding(kernel_size, d),
                ),
                nn.LeakyReLU(0.1),
                nn.Conv1d(channels, channels, kernel_size=kernel_size, padding=kernel_size // 2),
            ))
        return layers

    def _get_padding(self, kernel_size: int, dilation: int) -> int:
        return (kernel_size * dilation - dilation) // 2

    def forward(self, mel: torch.Tensor) -> torch.Tensor:
        """
        Generate audio waveform from mel spectrogram.

        Args:
            mel: Mel spectrogram [batch, num_mels, time]

        Returns:
            Audio waveform [batch, 1, time * upsample_factor]
        """
        x = self.conv_pre(mel)

        for i in range(self.num_upsamples):
            x = F.leaky_relu(x, 0.1)
            x = self.ups[i](x)

            xs = None
            for j in range(self.num_kernels):
                idx = i * self.num_kernels + j
                for layer in self.resblocks[idx]:
                    if xs is None:
                        xs = layer(x)
                    else:
                        xs += layer(x)
            x = xs / self.num_kernels

        x = F.leaky_relu(x)
        x = self.conv_post(x)
        x = torch.tanh(x)

        return x


class MedBuddyTTS(nn.Module):
    """
    Complete Text-to-Speech system for MedBuddy.
    Combines all components for end-to-end speech synthesis.
    """

    def __init__(
        self,
        vocab_size: int = 256,
        hidden_dim: int = 256,
        num_mels: int = 80,
        sample_rate: int = 22050,
    ):
        super().__init__()
        self.hidden_dim = hidden_dim
        self.num_mels = num_mels
        self.sample_rate = sample_rate

        # Components
        self.text_encoder = TextEncoder(vocab_size, hidden_dim)
        self.duration_predictor = DurationPredictor(hidden_dim)
        self.pitch_predictor = PitchPredictor(hidden_dim)
        self.energy_predictor = EnergyPredictor(hidden_dim)
        self.mel_decoder = MelDecoder(hidden_dim, num_mels)
        self.vocoder = HiFiGANGenerator(num_mels)

        # Style embedding for voice profiles
        self.style_embedding = nn.Embedding(20, hidden_dim)  # Up to 20 voice profiles

        # Voice profiles
        self.voice_profiles: Dict[str, VoiceProfile] = {}

    def load_voice_profiles(self, profiles: Dict[str, VoiceProfile]):
        """Load voice profiles."""
        self.voice_profiles = profiles

    def get_available_voices(self, is_owner: bool = False) -> List[VoiceProfile]:
        """Get list of available voice profiles."""
        voices = []
        for profile in self.voice_profiles.values():
            if not profile.owner_only or is_owner:
                voices.append(profile)
        return voices

    @torch.no_grad()
    def synthesize(
        self,
        text: str,
        phonemizer,  # Text to phoneme converter
        voice_profile: Optional[VoiceProfile] = None,
        pitch_scale: float = 1.0,
        speed_scale: float = 1.0,
        energy_scale: float = 1.0,
    ) -> Tuple[np.ndarray, int]:
        """
        Synthesize speech from text.

        Args:
            text: Input text to speak
            phonemizer: Phoneme conversion function
            voice_profile: Voice to use (or None for default)
            pitch_scale: Pitch scaling factor
            speed_scale: Speed scaling factor
            energy_scale: Energy/volume scaling factor

        Returns:
            Tuple of (audio waveform as numpy array, sample rate)
        """
        self.eval()

        # Get voice profile settings
        if voice_profile:
            pitch_scale *= (2 ** (voice_profile.pitch_shift / 12))  # Semitones to ratio
            speed_scale *= voice_profile.speaking_rate
            energy_scale *= voice_profile.energy_scale

        # Convert text to phonemes
        phoneme_ids = phonemizer(text)
        phoneme_tensor = torch.LongTensor(phoneme_ids).unsqueeze(0)

        # Move to model device
        device = next(self.parameters()).device
        phoneme_tensor = phoneme_tensor.to(device)

        # Encode text
        encoded = self.text_encoder(phoneme_tensor)

        # Predict prosody
        durations = self.duration_predictor(encoded) / speed_scale
        pitch = self.pitch_predictor(encoded) * pitch_scale
        energy = self.energy_predictor(encoded) * energy_scale

        # Expand according to durations
        expanded = self._length_regulate(encoded, durations)
        expanded_pitch = self._expand_values(pitch, durations)
        expanded_energy = self._expand_values(energy, durations)

        # Decode to mel spectrogram
        mel = self.mel_decoder(expanded, expanded_pitch, expanded_energy)

        # Convert to audio
        mel = mel.transpose(1, 2)  # [batch, num_mels, time]
        audio = self.vocoder(mel)

        # Post-process
        audio = audio.squeeze().cpu().numpy()

        return audio, self.sample_rate

    def _length_regulate(
        self,
        encoded: torch.Tensor,
        durations: torch.Tensor,
    ) -> torch.Tensor:
        """Expand encoded features according to durations."""
        batch_size = encoded.size(0)
        max_len = int(durations.sum(dim=1).max().item())

        # Round durations
        durations = torch.round(durations).long()

        expanded = torch.zeros(
            batch_size, max_len, encoded.size(2),
            device=encoded.device, dtype=encoded.dtype
        )

        for b in range(batch_size):
            pos = 0
            for i, dur in enumerate(durations[b]):
                dur = dur.item()
                if pos + dur > max_len:
                    dur = max_len - pos
                if dur > 0:
                    expanded[b, pos:pos+dur] = encoded[b, i]
                pos += dur

        return expanded

    def _expand_values(
        self,
        values: torch.Tensor,
        durations: torch.Tensor,
    ) -> torch.Tensor:
        """Expand 1D values according to durations."""
        batch_size = values.size(0)
        max_len = int(durations.sum(dim=1).max().item())
        durations = torch.round(durations).long()

        expanded = torch.zeros(batch_size, max_len, device=values.device, dtype=values.dtype)

        for b in range(batch_size):
            pos = 0
            for i, dur in enumerate(durations[b]):
                dur = dur.item()
                if pos + dur > max_len:
                    dur = max_len - pos
                if dur > 0:
                    expanded[b, pos:pos+dur] = values[b, i]
                pos += dur

        return expanded


class VoiceCloner:
    """
    Voice cloning system for creating custom voice profiles.
    Can clone a voice from reference audio samples.
    """

    def __init__(self, tts_model: MedBuddyTTS):
        self.tts_model = tts_model
        self.speaker_encoder = None  # Would be a separate speaker embedding model

    def clone_voice(
        self,
        reference_audio: List[np.ndarray],
        name: str,
        description: str,
        gender: str = "neutral",
    ) -> VoiceProfile:
        """
        Create a new voice profile from reference audio.

        Args:
            reference_audio: List of audio samples from target voice
            name: Name for the new voice
            description: Description of the voice
            gender: Gender classification

        Returns:
            New VoiceProfile with learned style embedding
        """
        # Extract speaker embedding from reference audio
        # This would use a speaker encoder model to extract voice characteristics
        # For now, we create a placeholder

        profile = VoiceProfile(
            profile_id=name.lower().replace(" ", "_"),
            name=name,
            description=description,
            gender=gender,
            language="en-US",
            style_embedding=None,  # Would be computed from reference_audio
        )

        return profile


def create_tts_system(
    model_path: Optional[str] = None,
    device: str = "cuda" if torch.cuda.is_available() else "cpu",
) -> MedBuddyTTS:
    """
    Factory function to create and configure the TTS system.

    Args:
        model_path: Path to pretrained model weights
        device: Device to run on

    Returns:
        Configured MedBuddyTTS instance
    """
    tts = MedBuddyTTS()

    if model_path and os.path.exists(model_path):
        state_dict = torch.load(model_path, map_location=device)
        tts.load_state_dict(state_dict)

    # Load default voice profiles
    tts.load_voice_profiles(DEFAULT_VOICES)

    return tts.to(device)
