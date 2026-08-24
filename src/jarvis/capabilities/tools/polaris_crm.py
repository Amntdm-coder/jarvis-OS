# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""L1 — lecture du CRM Polaris (activité d'apporteur d'affaires bâtiment).

Trois outils, tous en LECTURE SEULE sur le fichier `.numbers` d'Anthony
(`crm_pipeline`, `crm_installateurs`, `crm_report`) — jamais d'écriture.
Le fichier est édité à la main dans Numbers et contient un tableau de bord
à formules ; y écrire depuis un outil risquerait de le corrompre. La
donnée est relue en direct à chaque appel, pas de cache ni de copie."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from pathlib import Path

from jarvis.capabilities.tools.base import Tool, ToolResult
from jarvis.kernel.error_collector import collector  # jrv: autofix

_RELANCE_HORIZON_DAYS = 7
_RECONDUCTION_HORIZON_DAYS = 30


def _load_rows(path: Path, sheet_name: str) -> tuple[list[str], list[dict[str, object]]]:
    """Bloquant — exécuté via asyncio.to_thread. Retourne (header, lignes en dict).

    Ignore les lignes gabarit vides (premier champ non renseigné) — les
    feuilles Fiches/Reconductions contiennent des lignes pré-formatées
    vides tant qu'Anthony n'a rien saisi."""
    from numbers_parser import Document

    doc = Document(str(path))
    for sheet in doc.sheets:
        if sheet.name != sheet_name:
            continue
        for table in sheet.tables:
            raw_rows = table.rows(values_only=True)
            if not raw_rows:
                return [], []
            header = [str(h) if h is not None else "" for h in raw_rows[0]]
            rows = []
            for r in raw_rows[1:]:
                d = dict(zip(header, r, strict=False))
                if d.get(header[0]) in (None, ""):
                    continue
                rows.append(d)
            return header, rows
    raise ValueError(f"Feuille '{sheet_name}' introuvable dans {path.name}.")


def _fmt_date(v: object) -> str:
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y")
    if v in (None, ""):
        return "—"
    return str(v)


def _fmt_pct(v: object) -> str:
    if isinstance(v, (int, float)):
        return f"{v * 100:.0f}%"
    return "—" if v in (None, "") else str(v)


def _fmt_amount(v: object) -> str:
    if isinstance(v, (int, float)):
        return f"{v:,.0f} €".replace(",", " ")
    return "—" if v in (None, "") else str(v)


def _s(v: object, default: str = "—") -> str:
    """Formatte un champ texte pour l'affichage — None/vide devient le tiret par défaut."""
    return default if v in (None, "") else str(v)


def _matches(d: dict[str, object], field: str, needle: str) -> bool:
    val = d.get(field)
    return val is not None and needle.strip().lower() in str(val).strip().lower()


class CrmPipelineTool(Tool):
    """Recherche/filtre la feuille Pipeline (prospects/clients Polaris)."""

    name = "crm_pipeline"
    description = (
        "Recherche dans le pipeline de prospects/clients Polaris (activité "
        "d'apporteur d'affaires bâtiment) : établissement, secteur, statut, "
        "dernière action, prochaine relance, montant estimé, commission "
        "attendue. Lecture seule sur le CRM réel — ne jamais inventer un "
        "prospect ou une donnée, toujours utiliser cet outil. Sans filtre, "
        "retourne les prospects dont la relance est due (en retard ou sous "
        "7 jours)."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Texte libre à chercher dans établissement/interlocuteur/email.",
            },
            "statut": {
                "type": "string",
                "description": "Filtre exact sur le statut (ex. 'Contacté', 'À contacter').",
            },
            "secteur": {
                "type": "string",
                "description": "Filtre sur le secteur géographique (ex. 'Saint-Tropez').",
            },
            "only_relance_due": {
                "type": "boolean",
                "description": (
                    "Si vrai (ou si aucun autre filtre n'est fourni), ne retourne que "
                    "les prospects dont la prochaine relance est en retard ou sous 7 jours."
                ),
            },
        },
    }

    def __init__(self, crm_path: Path) -> None:
        self._path = crm_path

    async def execute(
        self,
        query: str = "",
        statut: str = "",
        secteur: str = "",
        only_relance_due: bool = False,
        **_: object,
    ) -> ToolResult:
        try:
            _, rows = await asyncio.to_thread(_load_rows, self._path, "Pipeline")
        except Exception as e:
            collector.error("JRV-TOL-018", "JRV-TOL-018", cause=e)
            return ToolResult(content=f"Lecture du CRM Pipeline impossible : {e}", is_error=True)

        no_filter = not (query or statut or secteur) and not only_relance_due
        apply_relance_filter = only_relance_due or no_filter

        today = date.today()
        matched = []
        for d in rows:
            if query and not (
                _matches(d, "Établissement", query)
                or _matches(d, "Email / Interlocuteur", query)
                or _matches(d, "Téléphone", query)
            ):
                continue
            if statut and not _matches(d, "Statut", statut):
                continue
            if secteur and not _matches(d, "Secteur", secteur):
                continue
            if apply_relance_filter:
                relance = d.get("Prochaine relance")
                if not isinstance(relance, datetime):
                    continue
                if (relance.date() - today).days > _RELANCE_HORIZON_DAYS:
                    continue
            matched.append(d)

        if not matched:
            return ToolResult(content="Aucun prospect ne correspond à cette recherche.")

        matched.sort(key=lambda d: d.get("Prochaine relance") or datetime.max)
        total = len(matched)
        shown = matched[:30]
        suffix = " (30 premiers affichés)" if total > 30 else ""
        lines = [f"{total} prospect(s) trouvé(s){suffix} :", ""]
        for d in shown:
            relance = d.get("Prochaine relance")
            retard = (
                " ⚠️ EN RETARD" if isinstance(relance, datetime) and relance.date() < today else ""
            )
            lines.append(
                f"- {_s(d.get('Établissement'), '?')} ({_s(d.get('Secteur'), '?')}) — "
                f"statut : {_s(d.get('Statut'), '?')} — relance : {_fmt_date(relance)}{retard}\n"
                f"  Contact : {_s(d.get('Email / Interlocuteur'))} / {_s(d.get('Téléphone'))}\n"
                f"  Dernière action : {_s(d.get('Dernière action'))}\n"
                f"  Commission attendue : {_fmt_amount(d.get('Commission attendue'))} "
                f"({_fmt_pct(d.get('% comm.'))} de {_fmt_amount(d.get('Montant estimé HT'))})"
            )
        return ToolResult(content="\n".join(lines))


class CrmInstallateursTool(Tool):
    """Recherche dans le réseau d'installateurs sous-traitants Polaris."""

    name = "crm_installateurs"
    description = (
        "Recherche dans le réseau d'installateurs sous-traitants Polaris "
        "(CVC/clim, chauffage, plomberie, peinture...) : métier, secteur, "
        "contrat signé, % commission convenu. Lecture seule sur le CRM réel "
        "— utiliser cet outil pour trouver un installateur à qui affecter "
        "un prospect, ne jamais en inventer un."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "metier": {
                "type": "string",
                "description": (
                    "Filtre sur le métier (ex. 'Clim', 'Chauffage', 'Plomberie', 'Peinture')."
                ),
            },
            "secteur": {
                "type": "string",
                "description": "Filtre sur le secteur géographique (ex. 'Fréjus').",
            },
            "query": {
                "type": "string",
                "description": "Texte libre à chercher dans le nom de l'installateur.",
            },
        },
    }

    def __init__(self, crm_path: Path) -> None:
        self._path = crm_path

    async def execute(
        self, metier: str = "", secteur: str = "", query: str = "", **_: object
    ) -> ToolResult:
        try:
            _, rows = await asyncio.to_thread(_load_rows, self._path, "Installateurs")
        except Exception as e:
            collector.error("JRV-TOL-018", "JRV-TOL-018", cause=e)
            return ToolResult(
                content=f"Lecture du CRM Installateurs impossible : {e}", is_error=True
            )

        matched = []
        for d in rows:
            if metier and not _matches(d, "Métier", metier):
                continue
            if secteur and not _matches(d, "Secteur", secteur):
                continue
            if query and not _matches(d, "Nom", query):
                continue
            matched.append(d)

        if not matched:
            return ToolResult(content="Aucun installateur ne correspond à cette recherche.")

        lines = [f"{len(matched)} installateur(s) trouvé(s) :", ""]
        for d in matched[:30]:
            lines.append(
                f"- {_s(d.get('Nom'), '?')} — {_s(d.get('Métier'), '?')} "
                f"({_s(d.get('Secteur'), '?')}) — "
                f"contrat signé : {_s(d.get('Contrat signé'), '?')} — "
                f"comm. convenue : {_fmt_pct(d.get('% comm. convenu'))} — "
                f"tél : {_s(d.get('Téléphone'))}"
            )
        return ToolResult(content="\n".join(lines))


class CrmReportTool(Tool):
    """Bilan factuel du CRM Polaris — pipeline, relances, reconductions, commissions."""

    name = "crm_report"
    description = (
        "Produit un bilan factuel de l'activité Polaris à partir du CRM réel : "
        "répartition du pipeline par statut, relances en retard ou dues sous "
        "7 jours, reconductions à échéance sous 30 jours, total des "
        "commissions attendues, taille du réseau d'installateurs. Sert de "
        "base à un bilan/reporting périodique — ne jamais inventer de chiffre."
    )
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, crm_path: Path) -> None:
        self._path = crm_path

    async def execute(self, **_: object) -> ToolResult:
        try:
            _, pipeline = await asyncio.to_thread(_load_rows, self._path, "Pipeline")
            _, fiches = await asyncio.to_thread(_load_rows, self._path, "Fiches")
            _, reconductions = await asyncio.to_thread(_load_rows, self._path, "Reconductions")
            _, installateurs = await asyncio.to_thread(_load_rows, self._path, "Installateurs")
        except Exception as e:
            collector.error("JRV-TOL-018", "JRV-TOL-018", cause=e)
            return ToolResult(content=f"Bilan CRM indisponible : {e}", is_error=True)

        today = date.today()
        by_statut: dict[str, int] = {}
        en_retard = 0
        sous_7j = 0
        commission_pipeline = 0.0
        for d in pipeline:
            statut = str(d.get("Statut") or "—")
            by_statut[statut] = by_statut.get(statut, 0) + 1
            relance = d.get("Prochaine relance")
            if isinstance(relance, datetime):
                delta = (relance.date() - today).days
                if delta < 0:
                    en_retard += 1
                elif delta <= _RELANCE_HORIZON_DAYS:
                    sous_7j += 1
            comm = d.get("Commission attendue")
            if isinstance(comm, (int, float)):
                commission_pipeline += comm

        commission_fiches = sum(
            f["Commission attendue"]
            for f in fiches
            if isinstance(f.get("Commission attendue"), (int, float))
        )

        reconductions_proches = 0
        for r in reconductions:
            prochaine = r.get("Prochaine reconduction")
            if not isinstance(prochaine, datetime):
                continue
            if 0 <= (prochaine.date() - today).days <= _RECONDUCTION_HORIZON_DAYS:
                reconductions_proches += 1

        signes = sum(
            1 for i in installateurs if str(i.get("Contrat signé", "")).strip().lower() == "oui"
        )

        lines = [
            f"Bilan Polaris — {today.strftime('%d/%m/%Y')}",
            "",
            f"Pipeline : {len(pipeline)} prospect(s)/client(s) actif(s)",
        ]
        for statut, n in sorted(by_statut.items(), key=lambda kv: -kv[1]):
            lines.append(f"  - {statut} : {n}")
        lines += [
            "",
            f"Relances : {en_retard} en retard ⚠️, {sous_7j} due(s) sous 7 jours",
            f"Reconductions à échéance sous 30 jours : {reconductions_proches}",
            f"Fiches (apports formalisés) : {len(fiches)}",
            "",
            f"Commissions attendues — pipeline : {_fmt_amount(commission_pipeline)}, "
            f"fiches : {_fmt_amount(commission_fiches)}",
            "",
            f"Réseau installateurs : {len(installateurs)} ({signes} sous contrat signé)",
        ]
        return ToolResult(content="\n".join(lines))
