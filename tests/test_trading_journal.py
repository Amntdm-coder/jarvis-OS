# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Règle de risque 1% — le garde-fou permanent du journal de trading.

Ces tests couvrent le seul chemin qui compte pour la discipline : une idée
qui dépasse le risque max configuré ne doit JAMAIS être journalisée."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.capabilities.tools.trading_journal import (
    CheckRiskRulesTool,
    DailyReviewTool,
    LogTradeIdeaTool,
    _compute_risk,
)
from jarvis.providers.memory.kernel import MemoryKernel

CAPITAL = 10_000.0
MAX_RISK_PCT = 1.0


@pytest.fixture
def kernel(tmp_path: Path) -> MemoryKernel:
    return MemoryKernel(tmp_path / "test.db")


# ── _compute_risk (calcul pur, déterministe) ───────────────────────────────


def test_compute_risk_within_limit_is_ok() -> None:
    r = _compute_risk("ES", 5700, 5699, 1, CAPITAL, MAX_RISK_PCT, "long")
    assert r.risk_usd == pytest.approx(50.0)
    assert r.risk_pct_of_capital == pytest.approx(0.5)
    assert r.ok is True


def test_compute_risk_exceeding_limit_is_rejected() -> None:
    r = _compute_risk("ES", 5700, 5600, 5, CAPITAL, MAX_RISK_PCT, "long")
    assert r.risk_usd == pytest.approx(25_000.0)
    assert r.ok is False


def test_compute_risk_exactly_at_limit_is_ok() -> None:
    # 2 points * 50 USD/point * 1 contrat = 100 USD = exactement 1% de 10000.
    r = _compute_risk("ES", 5700, 5698, 1, CAPITAL, MAX_RISK_PCT, "long")
    assert r.risk_usd == pytest.approx(100.0)
    assert r.ok is True


# ── CheckRiskRulesTool ──────────────────────────────────────────────────────


async def test_check_risk_rules_passes_within_limit() -> None:
    tool = CheckRiskRulesTool(capital_usd=CAPITAL, max_risk_pct=MAX_RISK_PCT)
    result = await tool.execute(instrument="ES", direction="long", entry=5700, stop=5699, size=1)
    assert not result.is_error
    assert "OK" in result.content


async def test_check_risk_rules_rejects_over_limit() -> None:
    tool = CheckRiskRulesTool(capital_usd=CAPITAL, max_risk_pct=MAX_RISK_PCT)
    result = await tool.execute(instrument="ES", direction="long", entry=5700, stop=5600, size=5)
    assert not result.is_error  # le rejet est un verdict valide, pas une erreur d'outil
    assert "REJETÉ" in result.content


# ── LogTradeIdeaTool — le garde-fou : jamais d'écriture si hors règle ──────


async def test_log_trade_idea_within_limit_is_journaled(kernel: MemoryKernel) -> None:
    tool = LogTradeIdeaTool(kernel=kernel, capital_usd=CAPITAL, max_risk_pct=MAX_RISK_PCT)
    result = await tool.execute(
        instrument="ES",
        direction="long",
        entry=5700,
        stop=5699,
        target=5704,
        size=1,
        thesis="Test",
    )
    assert not result.is_error

    review = await DailyReviewTool(kernel=kernel).execute()
    assert "1 idée" in review.content


async def test_log_trade_idea_over_limit_is_rejected_and_not_journaled(
    kernel: MemoryKernel,
) -> None:
    tool = LogTradeIdeaTool(kernel=kernel, capital_usd=CAPITAL, max_risk_pct=MAX_RISK_PCT)
    result = await tool.execute(
        instrument="ES",
        direction="long",
        entry=5700,
        stop=5600,
        target=5900,
        size=5,
        thesis="Trade sur-risqué — doit être refusé",
    )
    assert result.is_error
    assert "REJETÉE" in result.content

    # Le garde-fou : rien n'a été écrit dans le journal malgré l'appel.
    review = await DailyReviewTool(kernel=kernel).execute()
    assert "Aucune idée" in review.content
