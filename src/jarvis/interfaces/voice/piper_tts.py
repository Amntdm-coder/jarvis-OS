# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Adaptateur LiveKit pour Piper — TTS local, gratuit, sans dépendance réseau.

ElevenLabs (plan gratuit) et Gemini TTS (crédits épuisés) sont tous deux
indisponibles pour la voix temps réel (cf. agent.py). Piper tourne déjà en
local pour le TTS non-streaming (chat texte, cf. providers/audio/tts.py) —
ce module l'expose au framework livekit-agents via l'API `tts.TTS` /
`tts.ChunkedStream` (synthèse non-streamée : on envoie la phrase entière
d'un coup, pas de token-par-token — latence plus élevée qu'ElevenLabs mais
zéro coût et zéro dépendance à un service externe).
"""

from __future__ import annotations

import asyncio
import io
import wave
from pathlib import Path

from livekit.agents import APIConnectOptions, tts, utils
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS
from loguru import logger
from piper import PiperVoice
from piper.config import SynthesisConfig


class TTS(tts.TTS):
    """TTS Piper pour le pipeline LiveKit — un seul modèle chargé en mémoire par process."""

    def __init__(self, *, model_path: str) -> None:
        self._model_path = Path(model_path)
        if not self._model_path.exists():
            raise FileNotFoundError(f"Modèle Piper introuvable : {self._model_path}")
        self._voice = PiperVoice.load(str(self._model_path))
        # fr_FR-upmc-medium a 2 voix intégrées : jessica (0, féminine) et
        # pierre (1, masculine) — on choisit pierre pour un rendu plus proche
        # d'un assistant vocal classique.
        speaker_id = self._voice.config.speaker_id_map.get("pierre")
        self._syn_config = (
            SynthesisConfig(speaker_id=speaker_id) if speaker_id is not None else None
        )
        sample_rate = self._voice.config.sample_rate
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=sample_rate,
            num_channels=1,
        )
        logger.info("Piper TTS (LiveKit) chargé — {} @ {}Hz", self._model_path.name, sample_rate)

    def _synthesize_sync(self, text: str) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            self._voice.synthesize_wav(text, wf, syn_config=self._syn_config)  # type: ignore[union-attr]
        buf.seek(0)
        return buf.read()

    def synthesize(
        self,
        text: str,
        *,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> ChunkedStream:
        return ChunkedStream(tts=self, input_text=text, conn_options=conn_options)


class ChunkedStream(tts.ChunkedStream):
    def __init__(self, *, tts: TTS, input_text: str, conn_options: APIConnectOptions) -> None:
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self._tts: TTS = tts

    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        wav_bytes = await asyncio.to_thread(self._tts._synthesize_sync, self._input_text)
        output_emitter.initialize(
            request_id=utils.shortuuid(),
            sample_rate=self._tts.sample_rate,
            num_channels=1,
            mime_type="audio/wav",
        )
        output_emitter.push(wav_bytes)
