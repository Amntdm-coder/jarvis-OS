# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""L1 — journal de trading discipliné, adossé au Memory Kernel natif.

Trois outils : `check_risk_rules` (calcul déterministe, jamais un jugement
LLM), `log_trade_idea` (rejette toute idée hors règle AVANT d'écrire quoi
que ce soit) et `daily_review` (relit les idées journalisées du jour).

Aucun de ces outils ne passe d'ordre réel — ils journalisent des IDÉES de
trade et vérifient une règle de risque, rien de plus. Futures uniquement :
ES (S&P 500 e-mini), NQ (Nasdaq 100 e-mini), GC (Or)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime

from loguru import logger

from jarvis.capabilities.tools.base import Tool, ToolResult
from jarvis.kernel.error_collector import collector  # jrv: autofix
from jarvis.kernel.schemas import Fact, FactStatus
from jarvis.providers.memory.kernel import MemoryKernel, normalize

# Valeur en USD d'un point de mouvement, par contrat (futures, pas de CFD).
_MULTIPLIERS: dict[str, float] = {
    "ES": 50.0,  # S&P 500 e-mini
    "NQ": 20.0,  # Nasdaq 100 e-mini
    "GC": 100.0,  # Or (contrat 100 oz troy)
}

_LABELS: dict[str, str] = {
    "ES": "S&P 500 e-mini (ES)",
    "NQ": "Nasdaq 100 e-mini (NQ)",
    "GC": "Or (GC)",
}

# Marqueur pour distinguer les facts d'idées de trade des autres facts
# de catégorie "decision" — le vocabulaire (predicate/category) du Memory
# Kernel est fermé (§3.1), on reste dedans plutôt que de l'étendre.
_FACT_KIND = "trade_idea"
_FACT_CATEGORY = "decision"
_FACT_PREDICATE = "decided"


@dataclass
class RiskCheck:
    instrument: str
    direction: str
    entry: float
    stop: float
    size: int
    capital_usd: float
    max_risk_pct: float
    risk_per_contract_usd: float
    risk_usd: float
    risk_pct_of_capital: float
    max_risk_usd: float
    ok: bool


def _compute_risk(
    instrument: str,
    entry: float,
    stop: float,
    size: int,
    capital_usd: float,
    max_risk_pct: float,
    direction: str = "",
) -> RiskCheck:
    """Calcul déterministe — aucun appel LLM, aucun jugement subjectif."""
    multiplier = _MULTIPLIERS[instrument]
    risk_per_contract = abs(entry - stop) * multiplier
    risk_usd = risk_per_contract * size
    max_risk_usd = capital_usd * (max_risk_pct / 100.0)
    risk_pct_of_capital = (risk_usd / capital_usd * 100.0) if capital_usd else float("inf")
    return RiskCheck(
        instrument=instrument,
        direction=direction,
        entry=entry,
        stop=stop,
        size=size,
        capital_usd=capital_usd,
        max_risk_pct=max_risk_pct,
        risk_per_contract_usd=risk_per_contract,
        risk_usd=risk_usd,
        risk_pct_of_capital=risk_pct_of_capital,
        max_risk_usd=max_risk_usd,
        ok=risk_usd <= max_risk_usd,
    )


def _risk_report(r: RiskCheck) -> str:
    verdict = (
        "✅ OK — dans la règle de risque" if r.ok else "❌ REJETÉ — dépasse la règle de risque"
    )
    lines = [
        f"{_LABELS.get(r.instrument, r.instrument)} — {verdict}",
        f"Stop : {abs(r.entry - r.stop):.2f} points × {size_label(r.size)} "
        f"= {r.risk_usd:.2f} USD de risque ({r.risk_pct_of_capital:.2f}% du capital)",
        f"Limite : {r.max_risk_pct:.2f}% de {r.capital_usd:.0f} USD = {r.max_risk_usd:.2f} USD max",
    ]
    return "\n".join(lines)


def size_label(size: int) -> str:
    return f"{size} contrat" if size == 1 else f"{size} contrats"


def _validate_common(instrument: str, entry: float, stop: float, size: int) -> str | None:
    instrument = instrument.strip().upper()
    if instrument not in _MULTIPLIERS:
        return f"Instrument inconnu : {instrument}. Disponibles : ES, NQ, GC."
    if size <= 0:
        return "La taille de position (size) doit être un entier positif."
    if entry == stop:
        return "Le stop ne peut pas être égal au prix d'entrée."
    return None


class CheckRiskRulesTool(Tool):
    """Vérifie de façon déterministe qu'une idée de trade respecte le risque max configuré."""

    name = "check_risk_rules"
    description = (
        "Calcule le risque en USD et en % du capital pour une idée de trade "
        "(instrument, entrée, stop, taille) et vérifie qu'il respecte la règle "
        "de risque max par trade configurée (défaut 1% du capital). Calcul "
        "purement déterministe — utilise cet outil AVANT log_trade_idea pour "
        "toute idée concrète, et refuse de journaliser si le verdict est rejeté."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "instrument": {
                "type": "string",
                "enum": ["ES", "NQ", "GC"],
                "description": "Instrument futures : ES (S&P 500), NQ (Nasdaq 100), GC (Or)",
            },
            "direction": {
                "type": "string",
                "enum": ["long", "short"],
                "description": "Sens de l'idée de trade.",
            },
            "entry": {"type": "number", "description": "Prix d'entrée envisagé."},
            "stop": {"type": "number", "description": "Prix du stop (invalidation)."},
            "size": {"type": "integer", "description": "Nombre de contrats."},
        },
        "required": ["instrument", "direction", "entry", "stop", "size"],
    }

    def __init__(self, capital_usd: float, max_risk_pct: float) -> None:
        self._capital_usd = capital_usd
        self._max_risk_pct = max_risk_pct

    async def execute(
        self,
        instrument: str,
        direction: str,
        entry: float,
        stop: float,
        size: int,
        **_: object,
    ) -> ToolResult:
        instrument = instrument.strip().upper()
        error = _validate_common(instrument, entry, stop, size)
        if error:
            return ToolResult(content=error, is_error=True)
        try:
            r = _compute_risk(
                instrument, entry, stop, size, self._capital_usd, self._max_risk_pct, direction
            )
            return ToolResult(content=_risk_report(r))
        except Exception as e:
            collector.error("JRV-TOL-016", "JRV-TOL-016", cause=e)
            return ToolResult(content=f"Vérification de risque impossible : {e}", is_error=True)


class LogTradeIdeaTool(Tool):
    """Journalise une idée de trade validée — rejette avant écriture si le risque dépasse."""

    name = "log_trade_idea"
    description = (
        "Journalise une idée de trade (instrument, direction, entrée, stop, "
        "cible, taille, thèse) dans le journal de trading. Applique d'abord "
        "la même règle de risque déterministe que check_risk_rules : une idée "
        "qui dépasse le risque max configuré est REJETÉE et n'est jamais "
        "écrite dans le journal. N'exécute aucun ordre réel — journalisation "
        "seule."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "instrument": {
                "type": "string",
                "enum": ["ES", "NQ", "GC"],
                "description": "Instrument futures : ES (S&P 500), NQ (Nasdaq 100), GC (Or)",
            },
            "direction": {
                "type": "string",
                "enum": ["long", "short"],
                "description": "Sens de l'idée de trade.",
            },
            "entry": {"type": "number", "description": "Prix d'entrée envisagé."},
            "stop": {"type": "number", "description": "Prix du stop (invalidation)."},
            "target": {"type": "number", "description": "Prix cible (objectif)."},
            "size": {"type": "integer", "description": "Nombre de contrats."},
            "thesis": {
                "type": "string",
                "description": "Thèse de trade en une ou deux phrases (setup, catalyseur).",
            },
        },
        "required": ["instrument", "direction", "entry", "stop", "target", "size", "thesis"],
    }

    def __init__(self, kernel: MemoryKernel, capital_usd: float, max_risk_pct: float) -> None:
        self._kernel = kernel
        self._capital_usd = capital_usd
        self._max_risk_pct = max_risk_pct

    async def execute(
        self,
        instrument: str,
        direction: str,
        entry: float,
        stop: float,
        target: float,
        size: int,
        thesis: str,
        **_: object,
    ) -> ToolResult:
        instrument = instrument.strip().upper()
        direction = direction.strip().lower()
        error = _validate_common(instrument, entry, stop, size)
        if error:
            return ToolResult(content=error, is_error=True)

        try:
            r = _compute_risk(
                instrument, entry, stop, size, self._capital_usd, self._max_risk_pct, direction
            )
            if not r.ok:
                return ToolResult(
                    content=(
                        "Idée REJETÉE — dépasse la règle de risque, non journalisée.\n"
                        + _risk_report(r)
                    ),
                    is_error=True,
                )

            reward_per_contract = abs(target - entry) * _MULTIPLIERS[instrument]
            rr_ratio = (
                reward_per_contract / r.risk_per_contract_usd if r.risk_per_contract_usd else 0.0
            )

            payload = {
                "kind": _FACT_KIND,
                "instrument": instrument,
                "direction": direction,
                "entry": entry,
                "stop": stop,
                "target": target,
                "size": size,
                "thesis": thesis.strip(),
                "risk_usd": round(r.risk_usd, 2),
                "risk_pct_of_capital": round(r.risk_pct_of_capital, 3),
                "reward_risk_ratio": round(rr_ratio, 2),
                "logged_at": datetime.now().isoformat(),
            }

            evt = self._kernel.log_event(
                type="trade_idea",
                source="trading_journal",
                content=f"{instrument} {direction} — {thesis.strip()}",
                metadata=payload,
            )
            fact = Fact(
                id=f"trd_{evt.id.split('_', 1)[1]}",
                subject=normalize(instrument),
                predicate=_FACT_PREDICATE,
                object=json.dumps(payload, ensure_ascii=False),
                category=_FACT_CATEGORY,
                status=FactStatus.ACTIVE,
                confidence=1.0,
                source_event_id=evt.id,
            )
            self._kernel.insert_fact(fact)
            logger.info("Trade idea logged", instrument=instrument, fact_id=fact.id)

            return ToolResult(
                content=(
                    "Idée journalisée ✅\n"
                    f"{_LABELS.get(instrument, instrument)} {direction} — entrée {entry:.2f}, "
                    f"stop {stop:.2f}, cible {target:.2f}, {size_label(size)}\n"
                    f"Risque : {r.risk_usd:.2f} USD ({r.risk_pct_of_capital:.2f}% du capital) — "
                    f"R:R {rr_ratio:.2f}\n"
                    f"Thèse : {thesis.strip()}"
                )
            )
        except Exception as e:
            collector.error("JRV-TOL-016", "JRV-TOL-016", cause=e)
            return ToolResult(content=f"Journalisation impossible : {e}", is_error=True)


class DailyReviewTool(Tool):
    """Bilan factuel des idées de trade journalisées aujourd'hui."""

    name = "daily_review"
    description = (
        "Relit les idées de trade journalisées aujourd'hui (log_trade_idea) et "
        "produit un bilan factuel : liste des idées, risque total déployé en % "
        "du capital, respect de la règle de risque. Pas de suivi de gain/perte "
        "réel — le journal n'enregistre que des idées, jamais d'exécution "
        "d'ordre."
    )
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, kernel: MemoryKernel) -> None:
        self._kernel = kernel

    async def execute(self, **_: object) -> ToolResult:
        try:
            facts = self._kernel.list_facts_by_category(_FACT_CATEGORY, status=FactStatus.ACTIVE)
            today = date.today()
            entries = []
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

            if not entries:
                return ToolResult(content="Aucune idée de trade journalisée aujourd'hui.")

            total_risk_pct = sum(e["risk_pct_of_capital"] for e in entries)
            lines = [
                f"Bilan du jour — {len(entries)} idée(s) journalisée(s), "
                f"{total_risk_pct:.2f}% de capital de risque cumulé (règle respectée à chaque "
                f"entrée, puisque check_risk_rules bloque toute idée hors limite avant "
                f"journalisation).",
                "",
            ]
            for e in entries:
                lines.append(
                    f"- {_LABELS.get(e['instrument'], e['instrument'])} {e['direction']} — "
                    f"entrée {e['entry']:.2f}, stop {e['stop']:.2f}, cible {e['target']:.2f}, "
                    f"{size_label(e['size'])} — risque {e['risk_pct_of_capital']:.2f}%, "
                    f"R:R {e['reward_risk_ratio']:.2f}\n  Thèse : {e['thesis']}"
                )
            return ToolResult(content="\n".join(lines))
        except Exception as e:
            collector.error("JRV-TOL-016", "JRV-TOL-016", cause=e)
            return ToolResult(content=f"Bilan indisponible : {e}", is_error=True)
