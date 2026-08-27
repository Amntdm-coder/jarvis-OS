# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Synchronisation en LECTURE SEULE des exécutions réelles depuis l'API Tradovate.

N'appelle jamais un endpoint de passage/modification/annulation d'ordre — seuls
auth/accesstokenrequest, fill/list et contract/item sont utilisés. Journalise les
fills bruts (prix, quantité, sens, horodatage) tels que rapportés par le broker,
sans recalcul de P&L : un matching FIFO/LIFO de fills partiels serait une source
d'erreur silencieuse, exactement ce qu'on veut éviter sur un journal de trading."""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

import httpx
from loguru import logger

from jarvis.capabilities.tools.base import Tool, ToolResult
from jarvis.kernel.error_collector import collector  # jrv: autofix
from jarvis.kernel.schemas import Fact, FactStatus
from jarvis.kernel.settings import Settings
from jarvis.providers.memory.kernel import MemoryKernel, normalize

# Marqueur pour distinguer les facts d'exécution réelle des idées de trade
# (trading_journal.py) — même convention : vocabulaire fermé (category="decision",
# predicate="decided"), le "kind" dans le payload JSON fait la distinction.
_FACT_KIND = "trade_execution"
_FACT_CATEGORY = "decision"
_FACT_PREDICATE = "decided"

_TIMEOUT = httpx.Timeout(20.0)
_TOKEN_TTL_SECONDS = 55 * 60  # tokens Tradovate valides ~1h — marge de sécurité


class TradovateSyncTool(Tool):
    """Récupère les exécutions réelles (fills) depuis Tradovate et les journalise.

    Lecture seule stricte, idempotent (skip des fills déjà journalisés via
    get_fact avant insert_fact — pas de doublon en cas de resynchronisation).
    """

    name = "sync_tradovate_trades"
    description = (
        "Synchronise les trades RÉELLEMENT EXÉCUTÉS sur Tradovate (broker connecté "
        "à TradingView) — récupère les fills directement depuis l'API du broker "
        "(source de vérité, pas une capture d'écran) et les journalise. Lecture "
        "seule : ne passe, ne modifie et n'annule jamais un ordre. Utilise cet "
        "outil quand l'utilisateur demande le bilan de ses trades RÉELS — pas ses "
        "idées de trade (voir log_trade_idea/daily_review pour ça)."
    )
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, kernel: MemoryKernel, settings: Settings) -> None:
        self._kernel = kernel
        self._settings = settings
        self._token: str | None = None
        self._token_expiry: float = 0.0
        self._contract_cache: dict[int, str] = {}

    @property
    def _base_url(self) -> str:
        return (
            "https://demo.tradovateapi.com/v1"
            if self._settings.tradovate_demo
            else "https://live.tradovateapi.com/v1"
        )

    async def execute(self, **_: object) -> ToolResult:
        if not self._settings.tradovate_username.get_secret_value():
            return ToolResult(
                content=(
                    "Tradovate non configuré — renseigne TRADOVATE_USERNAME, "
                    "TRADOVATE_PASSWORD, TRADOVATE_CID et TRADOVATE_SECRET dans .env "
                    "(voir docs/04-capabilities/tools/tradovate.md)."
                ),
                is_error=True,
            )

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                token = await self._ensure_token(client)
                fills = await self._fetch_fills(client, token)
                new_count = await self._journal_new_fills(client, token, fills)
        except httpx.HTTPStatusError as e:
            collector.error("JRV-TOL-019", "JRV-TOL-019", cause=e)
            return ToolResult(
                content=(
                    f"Tradovate a refusé la requête ({e.response.status_code}) : "
                    f"{e.response.text[:200]}"
                ),
                is_error=True,
            )
        except httpx.HTTPError as e:
            collector.error("JRV-TOL-019", "JRV-TOL-019", cause=e)
            return ToolResult(content=f"Tradovate inaccessible : {e}", is_error=True)
        except Exception as e:
            collector.error("JRV-TOL-019", "JRV-TOL-019", cause=e)
            return ToolResult(
                content=f"Synchronisation Tradovate impossible : {e}", is_error=True
            )

        env = "DEMO" if self._settings.tradovate_demo else "LIVE"
        if new_count == 0:
            return ToolResult(
                content=(
                    f"Tradovate ({env}) : aucune nouvelle exécution depuis la "
                    "dernière synchronisation."
                )
            )
        return ToolResult(
            content=f"Tradovate ({env}) : {new_count} nouvelle(s) exécution(s) journalisée(s)."
        )

    # ── Auth ─────────────────────────────────────────────────────────────────

    async def _ensure_token(self, client: httpx.AsyncClient) -> str:
        if self._token and time.monotonic() < self._token_expiry:
            return self._token

        resp = await client.post(
            f"{self._base_url}/auth/accesstokenrequest",
            json={
                "name": self._settings.tradovate_username.get_secret_value(),
                "password": self._settings.tradovate_password.get_secret_value(),
                "appId": self._settings.tradovate_app_id,
                "appVersion": self._settings.tradovate_app_version,
                "cid": self._settings.tradovate_cid,
                "sec": self._settings.tradovate_secret.get_secret_value(),
                "deviceId": "jarvis-os",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        if "accessToken" not in data:
            raise RuntimeError(data.get("errorText", "Authentification Tradovate refusée."))

        self._token = data["accessToken"]
        self._token_expiry = time.monotonic() + _TOKEN_TTL_SECONDS
        return self._token

    # ── Fetch (lecture seule) ────────────────────────────────────────────────

    async def _fetch_fills(self, client: httpx.AsyncClient, token: str) -> list[dict[str, Any]]:
        resp = await client.get(
            f"{self._base_url}/fill/list",
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return resp.json()

    async def _resolve_contract_name(
        self, client: httpx.AsyncClient, token: str, contract_id: int
    ) -> str:
        if contract_id in self._contract_cache:
            return self._contract_cache[contract_id]
        resp = await client.get(
            f"{self._base_url}/contract/item",
            params={"id": contract_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        name = resp.json().get("name", f"contract-{contract_id}")
        self._contract_cache[contract_id] = name
        return name

    # ── Journal (idempotent) ─────────────────────────────────────────────────

    async def _journal_new_fills(
        self, client: httpx.AsyncClient, token: str, fills: list[dict[str, Any]]
    ) -> int:
        new_count = 0
        for fill in fills:
            fill_id = fill.get("id")
            if fill_id is None:
                continue
            fact_id = f"trdx_{fill_id}"
            if self._kernel.get_fact(fact_id) is not None:
                continue  # déjà journalisé lors d'une synchro précédente

            contract_name = await self._resolve_contract_name(
                client, token, fill["contractId"]
            )
            action = fill.get("action", "?")  # "Buy" / "Sell"
            qty = fill.get("qty", 0)
            price = fill.get("price", 0.0)
            timestamp = fill.get("timestamp", "")

            payload = {
                "kind": _FACT_KIND,
                "fill_id": fill_id,
                "contract": contract_name,
                "action": action,
                "qty": qty,
                "price": price,
                "timestamp": timestamp,
                "logged_at": datetime.now().isoformat(),
            }

            evt = self._kernel.log_event(
                type="trade_execution",
                source="tradovate_sync",
                content=f"{contract_name} {action} {qty}@{price}",
                metadata=payload,
            )
            fact = Fact(
                id=fact_id,
                subject=normalize(contract_name),
                predicate=_FACT_PREDICATE,
                object=json.dumps(payload, ensure_ascii=False),
                category=_FACT_CATEGORY,
                status=FactStatus.ACTIVE,
                confidence=1.0,
                source_event_id=evt.id,
            )
            self._kernel.insert_fact(fact)
            new_count += 1
            logger.info("Tradovate fill journalisé", fill_id=fill_id, contract=contract_name)

        return new_count
