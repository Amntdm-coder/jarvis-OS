# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""L1 — cotations futures via Yahoo Finance (yfinance, gratuit, sans clé).

Univers volontairement restreint aux 3 futures suivis par le skill
finance-analyst : ES (S&P 500 e-mini), NQ (Nasdaq 100 e-mini), GC (Or).
Futures uniquement — jamais de CFD, jamais d'action au comptant."""

from __future__ import annotations

import asyncio

import yfinance as yf
from loguru import logger

from jarvis.capabilities.tools.base import Tool, ToolResult
from jarvis.kernel.error_collector import collector  # jrv: autofix

_SYMBOLS: dict[str, str] = {
    "ES": "ES=F",  # S&P 500 e-mini
    "NQ": "NQ=F",  # Nasdaq 100 e-mini
    "GC": "GC=F",  # Or
}

_LABELS: dict[str, str] = {
    "ES": "S&P 500 e-mini (ES)",
    "NQ": "Nasdaq 100 e-mini (NQ)",
    "GC": "Or (GC)",
}


def fetch_quote_data(instrument: str) -> dict:
    """Bloquant — exécuté dans un thread via asyncio.to_thread (yfinance n'a pas d'API async).

    Retourne des données structurées, réutilisées par le tool (formatage texte
    pour le LLM) et par l'API `/api/trading/quotes` (vue Trading Desk)."""
    ticker_symbol = _SYMBOLS[instrument]
    ticker = yf.Ticker(ticker_symbol)

    info = ticker.fast_info
    last = info["lastPrice"]
    prev_close = info["previousClose"]
    day_high = info["dayHigh"]
    day_low = info["dayLow"]
    change = last - prev_close
    change_pct = (change / prev_close * 100) if prev_close else 0.0

    hist = ticker.history(period="1mo", interval="1d")
    month_high = float(hist["High"].max()) if not hist.empty else None
    month_low = float(hist["Low"].min()) if not hist.empty else None

    return {
        "instrument": instrument,
        "symbol": ticker_symbol,
        "label": _LABELS[instrument],
        "last": last,
        "prev_close": prev_close,
        "change": change,
        "change_pct": change_pct,
        "day_high": day_high,
        "day_low": day_low,
        "month_high": month_high,
        "month_low": month_low,
    }


def _fetch_quote(instrument: str) -> str:
    d = fetch_quote_data(instrument)
    lines = [
        f"{d['label']} — {d['symbol']}",
        f"Dernier : {d['last']:.2f} ({d['change']:+.2f}, {d['change_pct']:+.2f}% vs clôture "
        f"précédente {d['prev_close']:.2f})",
        f"Range du jour : {d['day_low']:.2f} — {d['day_high']:.2f}",
    ]
    if d["month_high"] is not None and d["month_low"] is not None:
        lines.append(
            f"Range 1 mois (niveaux de référence) : {d['month_low']:.2f} — {d['month_high']:.2f}"
        )

    return "\n".join(lines)


class MarketFuturesTool(Tool):
    """Cotation + niveaux de référence pour un future indice US ou Or."""

    name = "market_futures"
    description = (
        "Obtient la cotation en direct et les niveaux de référence (range du jour, "
        "range 1 mois) pour un future indice US ou Or. Instruments disponibles : "
        "ES (S&P 500 e-mini), NQ (Nasdaq 100 e-mini), GC (Or). Utilise cet outil "
        "pour toute analyse ou question de marché sur ces instruments — ne jamais "
        "inventer un prix ou un niveau."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "instrument": {
                "type": "string",
                "enum": ["ES", "NQ", "GC"],
                "description": "Instrument futures : ES (S&P 500), NQ (Nasdaq 100), GC (Or)",
            },
        },
        "required": ["instrument"],
    }

    async def execute(self, instrument: str, **_: object) -> ToolResult:
        instrument = instrument.strip().upper()
        if instrument not in _SYMBOLS:
            return ToolResult(
                content=f"Instrument inconnu : {instrument}. Disponibles : ES, NQ, GC.",
                is_error=True,
            )
        try:
            content = await asyncio.to_thread(_fetch_quote, instrument)
            logger.debug("Market futures fetched", instrument=instrument)
            return ToolResult(content=content)
        except Exception as e:
            collector.error("JRV-TOL-015", "JRV-TOL-015", cause=e)
            return ToolResult(
                content=f"Cotation indisponible pour {instrument}: {e}", is_error=True
            )
