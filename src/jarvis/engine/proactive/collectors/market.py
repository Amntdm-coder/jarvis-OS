# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Futures indices US (S&P/Nasdaq) et Or — mouvements significatifs et niveaux clés.

Niveau d'autonomie 0/1 : informe uniquement, ne déclenche jamais d'action
(pas d'ordre, pas de conseil personnalisé formulé comme tel). Réutilise
`fetch_quote_data` du tool `market_futures` pour ne pas dupliquer l'accès
Yahoo Finance."""

from __future__ import annotations

import asyncio
from datetime import datetime

from loguru import logger

from jarvis.capabilities.tools.market_futures import _LABELS, _SYMBOLS, fetch_quote_data
from jarvis.engine.proactive.collectors.base import CollectorBase
from jarvis.engine.proactive.schemas import ContextItem, ItemType, Priority
from jarvis.kernel.connectivity import is_offline_mode
from jarvis.kernel.error_collector import collector

_SIGNIFICANT_MOVE_PCT = 1.0  # % vs clôture précédente
_NEAR_LEVEL_PCT = 0.3  # proximité au range 1 mois


class MarketCollector(CollectorBase):
    """Cotations futures ES/NQ/GC — alerte sur mouvement significatif ou niveau clé franchi."""

    name = "market"

    async def _collect(self) -> list[ContextItem]:
        if is_offline_mode():
            logger.debug("MarketCollector ignoré — mode local")
            return []

        items: list[ContextItem] = []

        for instrument in _SYMBOLS:
            try:
                data = await asyncio.to_thread(fetch_quote_data, instrument)
            except Exception as e:
                collector.warning(
                    "JRV-PRO-001", f"MarketCollector: {instrument} indisponible", cause=e
                )
                continue

            alerts: list[str] = []

            if abs(data["change_pct"]) >= _SIGNIFICANT_MOVE_PCT:
                direction = "hausse" if data["change_pct"] > 0 else "baisse"
                alerts.append(
                    f"Mouvement significatif : {direction} de {data['change_pct']:+.2f}% "
                    f"({data['last']:.2f})"
                )

            month_high = data.get("month_high")
            month_low = data.get("month_low")
            last = data["last"]
            if month_high and last >= month_high * (1 - _NEAR_LEVEL_PCT / 100):
                alerts.append(f"Proche du plus haut 1 mois ({month_high:.2f})")
            if month_low and last <= month_low * (1 + _NEAR_LEVEL_PCT / 100):
                alerts.append(f"Proche du plus bas 1 mois ({month_low:.2f})")

            if not alerts:
                continue

            summary = f"{_LABELS[instrument]} — " + " ; ".join(alerts)
            priority = Priority.HIGH if abs(data["change_pct"]) >= 2.0 else Priority.MEDIUM

            items.append(
                ContextItem(
                    type=ItemType.NEWS,
                    title=f"Marché {instrument} — alerte niveau",
                    summary=summary,
                    raw=summary,
                    source="market",
                    timestamp=datetime.now(),
                    priority=priority,
                    metadata={
                        "instrument": instrument,
                        "last": data["last"],
                        "change_pct": data["change_pct"],
                        "month_high": month_high,
                        "month_low": month_low,
                    },
                )
            )

        return items
