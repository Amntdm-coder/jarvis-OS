# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""API JSON structurée pour la vue Trading Desk — cotations, budget de risque
journalier et dernières idées journalisées. Aucun ordre réel n'est jamais
passé ; lecture seule sur le Memory Kernel et sur yfinance."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime

from fastapi import APIRouter, Request

from jarvis.capabilities.tools.market_futures import _SYMBOLS, fetch_quote_data
from jarvis.capabilities.tools.trading_journal import _FACT_CATEGORY, _FACT_KIND
from jarvis.kernel.error_collector import collector  # jrv: autofix
from jarvis.kernel.schemas import FactStatus
from jarvis.kernel.settings import settings

router = APIRouter()


@router.get("/api/trading/quotes")
async def trading_quotes() -> dict:
    """Cotations en direct ES/NQ/GC — mêmes données que l'outil `market_futures`,
    au format structuré pour la vue Trading Desk."""
    quotes: dict[str, dict | None] = {}
    for instrument in _SYMBOLS:
        try:
            quotes[instrument] = await asyncio.to_thread(fetch_quote_data, instrument)
        except Exception as e:
            collector.error("JRV-TOL-015", "JRV-TOL-015", cause=e)
            quotes[instrument] = None
    return {"quotes": quotes}


@router.get("/api/trading/journal/today")
async def trading_journal_today(request: Request) -> dict:
    """Idées de trade journalisées aujourd'hui + budget de risque utilisé."""
    kernel = request.app.state.memory_kernel
    facts = kernel.list_facts_by_category(_FACT_CATEGORY, status=FactStatus.ACTIVE)
    today = date.today()
    entries: list[dict] = []
    for f in facts:
        try:
            payload = json.loads(f.object)
        except (json.JSONDecodeError, TypeError) as e:
            collector.warning("JRV-TOL-017", "JRV-TOL-017", cause=e)
            continue
        if payload.get("kind") != _FACT_KIND:
            continue
        logged_at = payload.get("logged_at", "")
        try:
            if datetime.fromisoformat(logged_at).date() != today:
                continue
        except ValueError as e:
            collector.warning("JRV-TOL-017", "JRV-TOL-017", cause=e)
            continue
        entries.append(payload)

    entries.sort(key=lambda e: e.get("logged_at", ""), reverse=True)
    total_risk_pct = sum(e.get("risk_pct_of_capital", 0.0) for e in entries)

    return {
        "entries": entries,
        "total_risk_pct": round(total_risk_pct, 3),
        "capital_usd": settings.trading_capital_usd,
        "max_risk_pct": settings.trading_max_risk,
    }
