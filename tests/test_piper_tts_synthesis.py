# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Test de synthèse vocale réelle via Piper (`TTSEngine._synthesize_piper`).

`test_bundle.py` vérifie seulement la présence/absence du fichier modèle
(`status["piper_model"]`) — aucun test n'invoquait réellement
`PiperVoice.synthesize_wav` pour produire de l'audio. Ce fichier comble ce
trou : synthèse réelle, vérification du conteneur WAV produit (canaux,
sample rate, durée).

Nécessite le modèle ONNX local (`models/piper/*.onnx`, gitignored, ~75 Mo,
pas garanti présent en CI) — skip proprement sinon. Exclus du gate
par-commit comme tout `@pytest.mark.integration` (CDC §A.1.5).
"""

from __future__ import annotations

import io
import wave
from pathlib import Path

import pytest

from jarvis.kernel.settings import settings
from jarvis.providers.audio.tts import TTSEngine

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _skip_without_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tts_provider", "piper")
    if not Path(settings.piper_model_path).exists():
        pytest.skip(f"Modèle Piper introuvable : {settings.piper_model_path}")


async def test_synthesize_produit_un_wav_valide_et_non_vide() -> None:
    engine = TTSEngine()

    audio = await engine.synthesize("Bonjour, ceci est un test de synthèse vocale.")

    assert audio, "la synthèse ne doit pas être vide"
    with wave.open(io.BytesIO(audio), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() > 0
        n_frames = wf.getnframes()
        assert n_frames > 0
        duration = n_frames / wf.getframerate()
        assert duration > 0.1, f"durée suspecte : {duration}s"


async def test_synthesize_textes_differents_produisent_des_audios_differents() -> None:
    engine = TTSEngine()

    court = await engine.synthesize("Oui.")
    long = await engine.synthesize(
        "Ceci est une phrase beaucoup plus longue qui devrait produire "
        "davantage d'échantillons audio."
    )

    assert len(long) > len(court)


async def test_synthesize_texte_vide_retourne_bytes_vide() -> None:
    engine = TTSEngine()

    audio = await engine.synthesize("")

    assert audio == b""
