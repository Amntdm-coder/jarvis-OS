# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""CRM Polaris (apporteur d'affaires bâtiment) — relances en retard et
reconductions proches de leur échéance.

Niveau d'autonomie 0/1 : informe uniquement, ne déclenche jamais d'action
(pas d'envoi de mail, pas de modification du CRM). Réutilise les fonctions
de lecture de `polaris_crm` pour ne pas dupliquer l'accès au fichier
`.numbers`, qui reste en lecture seule."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from pathlib import Path

from loguru import logger

from jarvis.capabilities.tools.polaris_crm import (
    _RECONDUCTION_HORIZON_DAYS,
    _RELANCE_HORIZON_DAYS,
    _load_rows,
)
from jarvis.engine.proactive.collectors.base import CollectorBase
from jarvis.engine.proactive.schemas import ContextItem, ItemType, Priority
from jarvis.kernel.error_collector import collector
from jarvis.kernel.settings import settings


class PolarisCollector(CollectorBase):
    """Relances Pipeline en retard/dues + reconductions à J-30 — CRM Polaris."""

    name = "polaris"

    async def _collect(self) -> list[ContextItem]:
        crm_path = Path(settings.polaris_crm_path).expanduser()
        if not crm_path.exists():
            logger.debug(f"PolarisCollector ignoré — CRM introuvable ({crm_path})")
            return []

        items: list[ContextItem] = []
        today = date.today()

        try:
            _, pipeline = await asyncio.to_thread(_load_rows, crm_path, "Pipeline")
        except Exception as e:
            collector.warning(
                "JRV-PRO-001", "PolarisCollector: lecture Pipeline impossible", cause=e
            )
            pipeline = []

        en_retard = []
        dues = []
        for d in pipeline:
            relance = d.get("Prochaine relance")
            if not isinstance(relance, datetime):
                continue
            delta = (relance.date() - today).days
            if delta < 0:
                en_retard.append(d)
            elif delta <= _RELANCE_HORIZON_DAYS:
                dues.append(d)

        if en_retard:
            noms = ", ".join((d.get("Établissement") or "?") for d in en_retard[:5])
            extra = f" (+{len(en_retard) - 5} autre(s))" if len(en_retard) > 5 else ""
            items.append(
                ContextItem(
                    type=ItemType.TASK,
                    title="Polaris — relances en retard",
                    summary=f"{len(en_retard)} relance(s) en retard : {noms}{extra}",
                    raw=noms,
                    source="polaris",
                    timestamp=datetime.now(),
                    priority=Priority.HIGH,
                    metadata={"count": len(en_retard)},
                )
            )
        elif dues:
            noms = ", ".join((d.get("Établissement") or "?") for d in dues[:5])
            extra = f" (+{len(dues) - 5} autre(s))" if len(dues) > 5 else ""
            summary = (
                f"{len(dues)} relance(s) due(s) sous {_RELANCE_HORIZON_DAYS} jours : "
                f"{noms}{extra}"
            )
            items.append(
                ContextItem(
                    type=ItemType.TASK,
                    title="Polaris — relances à venir",
                    summary=summary,
                    raw=noms,
                    source="polaris",
                    timestamp=datetime.now(),
                    priority=Priority.MEDIUM,
                    metadata={"count": len(dues)},
                )
            )

        try:
            _, reconductions = await asyncio.to_thread(_load_rows, crm_path, "Reconductions")
        except Exception as e:
            collector.warning(
                "JRV-PRO-001", "PolarisCollector: lecture Reconductions impossible", cause=e
            )
            reconductions = []

        proches = [
            r
            for r in reconductions
            if isinstance(r.get("Prochaine reconduction"), datetime)
            and 0 <= (r["Prochaine reconduction"].date() - today).days <= _RECONDUCTION_HORIZON_DAYS
        ]
        if proches:
            noms = ", ".join((r.get("Client") or "?") for r in proches[:5])
            summary = (
                f"{len(proches)} reconduction(s) sous {_RECONDUCTION_HORIZON_DAYS} jours : {noms}"
            )
            items.append(
                ContextItem(
                    type=ItemType.TASK,
                    title="Polaris — reconductions à échéance",
                    summary=summary,
                    raw=noms,
                    source="polaris",
                    timestamp=datetime.now(),
                    priority=Priority.MEDIUM,
                    metadata={"count": len(proches)},
                )
            )

        return items
