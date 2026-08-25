# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Tests du delta hebdomadaire d'abonnés YouTube (snapshot quotidien local).

`get_youtube_snapshot` avait un TODO v2 non implémenté : la Data API v3 ne
fournit pas d'évolution dans le temps (nécessiterait l'API Analytics +
OAuth), donc `_youtube_line` (briefing.py) n'annonçait jamais de delta
hebdo. `_record_snapshot_and_get_weekly_delta` comble ce trou en persistant
un point quotidien (date, abonnés) dans un fichier JSON local et en diffant
contre l'entrée la plus proche d'il y a 7 jours.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from jarvis.providers import youtube as youtube_module


@pytest.fixture(autouse=True)
def _snapshot_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "youtube_snapshot.json"
    monkeypatch.setattr(youtube_module, "_SNAPSHOT_FILE", path)
    return path


def _write_history(path: Path, entries: list[dict]) -> None:
    path.write_text(json.dumps(entries), encoding="utf-8")


def test_premier_appel_sans_historique_retourne_none(_snapshot_file: Path) -> None:
    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta is None
    saved = json.loads(_snapshot_file.read_text(encoding="utf-8"))
    assert saved == [{"date": date.today().isoformat(), "subscribers": 1000}]


def test_delta_calcule_contre_lentree_dil_y_a_7_jours(_snapshot_file: Path) -> None:
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    _write_history(_snapshot_file, [{"date": week_ago, "subscribers": 953}])

    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta == 47


def test_delta_negatif_si_perte_dabonnes(_snapshot_file: Path) -> None:
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    _write_history(_snapshot_file, [{"date": week_ago, "subscribers": 1050}])

    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta == -50


def test_utilise_lentree_la_plus_recente_avant_7_jours_si_absente_pile(
    _snapshot_file: Path,
) -> None:
    """Si le briefing n'a pas tourné il y a exactement 7 jours, on prend le
    point le plus proche (mais pas plus récent que 7 jours)."""
    ten_days_ago = (date.today() - timedelta(days=10)).isoformat()
    eight_days_ago = (date.today() - timedelta(days=8)).isoformat()
    _write_history(
        _snapshot_file,
        [
            {"date": ten_days_ago, "subscribers": 900},
            {"date": eight_days_ago, "subscribers": 940},
        ],
    )

    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta == 60  # 1000 - 940 (l'entrée la plus proche, pas la plus vieille)


def test_ignore_les_entrees_plus_recentes_que_7_jours(_snapshot_file: Path) -> None:
    """Un point d'il y a 3 jours ne doit pas être pris comme référence hebdo."""
    three_days_ago = (date.today() - timedelta(days=3)).isoformat()
    _write_history(_snapshot_file, [{"date": three_days_ago, "subscribers": 990}])

    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta is None


def test_appel_le_meme_jour_remplace_le_point_du_jour_sans_doublon(
    _snapshot_file: Path,
) -> None:
    today = date.today().isoformat()
    _write_history(_snapshot_file, [{"date": today, "subscribers": 995}])

    youtube_module._record_snapshot_and_get_weekly_delta(1000)

    saved = json.loads(_snapshot_file.read_text(encoding="utf-8"))
    assert saved == [{"date": today, "subscribers": 1000}]


def test_purge_les_entrees_plus_vieilles_que_la_retention(_snapshot_file: Path) -> None:
    old_days = youtube_module._SNAPSHOT_RETENTION_DAYS + 5
    too_old = (date.today() - timedelta(days=old_days)).isoformat()
    _write_history(_snapshot_file, [{"date": too_old, "subscribers": 500}])

    youtube_module._record_snapshot_and_get_weekly_delta(1000)

    saved = json.loads(_snapshot_file.read_text(encoding="utf-8"))
    assert all(entry["date"] != too_old for entry in saved)


def test_fichier_corrompu_ne_plante_pas(_snapshot_file: Path) -> None:
    _snapshot_file.write_text("{ceci n'est pas du json valide", encoding="utf-8")

    delta = youtube_module._record_snapshot_and_get_weekly_delta(1000)

    assert delta is None
    saved = json.loads(_snapshot_file.read_text(encoding="utf-8"))
    assert saved == [{"date": date.today().isoformat(), "subscribers": 1000}]
