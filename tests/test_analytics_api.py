# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Tests de GET /api/analytics/jarvis.

Régression : le frontend (dashboard.js) lit `total_calls` et `total_cost_usd`
sur la réponse de cet endpoint — `get_jarvis_stats()` ne retournait ni l'un
ni l'autre correctement (total_calls absent, cost déjà nommé total_cost_usd
mais le frontend lisait total_cost), donc "Requêtes 30j" et "Coût 30j"
restaient à 0/"—" dans le dashboard malgré des tokens comptés.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis.interfaces.api import analytics as analytics_module
from jarvis.interfaces.api.analytics import router as analytics_router


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(analytics_router)
    return app


def test_analytics_jarvis_reports_calls_and_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics_module, "MEMORY_DATA_DIR", tmp_path)
    conso_dir = tmp_path / "conso"
    conso_dir.mkdir()
    today = datetime.now(UTC).date().isoformat()
    entries = [
        {"input_tokens": 100, "output_tokens": 50, "cost_usd": 0.01, "model": "claude-sonnet-4-6"},
        {"input_tokens": 200, "output_tokens": 100, "cost_usd": 0.02, "model": "claude-sonnet-4-6"},
    ]
    (conso_dir / f"{today}.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
    )

    client = TestClient(_app())
    resp = client.get("/api/analytics/jarvis?days=30")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total_calls"] == 2
    assert body["total_tokens"] == 450
    assert body["total_cost_usd"] == 0.03
    assert body["top_model"] == "claude-sonnet-4-6"


def test_analytics_jarvis_empty_conso_returns_zeroes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics_module, "MEMORY_DATA_DIR", tmp_path)

    client = TestClient(_app())
    resp = client.get("/api/analytics/jarvis?days=30")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total_calls"] == 0
    assert body["total_tokens"] == 0
    assert body["total_cost_usd"] == 0.0
    assert body["top_model"] == "—"
