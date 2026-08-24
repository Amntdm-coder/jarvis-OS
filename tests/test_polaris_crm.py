# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""CRM Polaris — lecture seule. Ces tests couvrent le formatage/filtrage
purs (jamais de vrai fichier .numbers) et les deux points d'entrée qui
consomment le CRM : les outils LLM et le collecteur proactif."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from jarvis.capabilities.tools import polaris_crm as crm
from jarvis.engine.proactive.collectors.polaris import PolarisCollector
from jarvis.engine.proactive.schemas import Priority

PIPELINE_HEADER = [
    "Établissement",
    "Secteur",
    "Statut",
    "Email / Interlocuteur",
    "Téléphone",
    "Dernière action",
    "Prochaine relance",
    "Montant estimé HT",
    "% comm.",
    "Commission attendue",
]


def _row(**kw: object) -> dict[str, object]:
    d: dict[str, object] = dict.fromkeys(PIPELINE_HEADER)
    d.update(kw)
    return d


# ── _matches / formatage (calcul pur, déterministe) ────────────────────────


def test_matches_is_case_insensitive_substring() -> None:
    assert crm._matches({"Nom": "Dupont Chauffage"}, "Nom", "dupont")
    assert not crm._matches({"Nom": "Dupont Chauffage"}, "Nom", "peinture")


def test_matches_handles_missing_field() -> None:
    assert not crm._matches({}, "Nom", "dupont")
    assert not crm._matches({"Nom": None}, "Nom", "dupont")


def test_fmt_date_formats_datetime_and_defaults() -> None:
    assert crm._fmt_date(datetime(2026, 9, 3)) == "03/09/2026"
    assert crm._fmt_date(None) == "—"


def test_fmt_pct_and_amount() -> None:
    assert crm._fmt_pct(0.15) == "15%"
    assert crm._fmt_pct(None) == "—"
    assert crm._fmt_amount(1234) == "1 234 €"
    assert crm._fmt_amount("") == "—"


# ── CrmPipelineTool ─────────────────────────────────────────────────────────


@pytest.fixture
def pipeline_rows() -> list[dict[str, object]]:
    today = datetime.now()
    return [
        _row(
            Établissement="Hôtel Bellevue",
            Secteur="Saint-Tropez",
            Statut="Contacté",
            **{"Prochaine relance": datetime(2020, 1, 1)},  # en retard
        ),
        _row(
            Établissement="Résidence Les Pins",
            Secteur="Fréjus",
            Statut="À contacter",
            **{"Prochaine relance": today},
        ),
        _row(
            Établissement="Camping du Golfe",
            Secteur="Fréjus",
            Statut="Signé",
            **{"Prochaine relance": datetime(2099, 1, 1)},  # loin, pas dû
        ),
    ]


async def test_crm_pipeline_reports_error_when_read_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(path: Path, sheet_name: str) -> tuple[list[str], list[dict[str, object]]]:
        raise ValueError("fichier introuvable")

    monkeypatch.setattr(crm, "_load_rows", boom)
    tool = crm.CrmPipelineTool(crm_path=Path("/nonexistent.numbers"))
    result = await tool.execute()
    assert result.is_error
    assert "impossible" in result.content


async def test_crm_pipeline_default_shows_only_relance_due(
    monkeypatch: pytest.MonkeyPatch, pipeline_rows: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(crm, "_load_rows", lambda path, sheet: (PIPELINE_HEADER, pipeline_rows))
    tool = crm.CrmPipelineTool(crm_path=Path("/fake.numbers"))
    result = await tool.execute()
    assert "Hôtel Bellevue" in result.content
    assert "Résidence Les Pins" in result.content
    assert "Camping du Golfe" not in result.content
    assert "EN RETARD" in result.content


async def test_crm_pipeline_query_filter_ignores_relance_gate(
    monkeypatch: pytest.MonkeyPatch, pipeline_rows: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(crm, "_load_rows", lambda path, sheet: (PIPELINE_HEADER, pipeline_rows))
    tool = crm.CrmPipelineTool(crm_path=Path("/fake.numbers"))
    result = await tool.execute(query="Golfe")
    assert "Camping du Golfe" in result.content


async def test_crm_pipeline_no_match_returns_friendly_message(
    monkeypatch: pytest.MonkeyPatch, pipeline_rows: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(crm, "_load_rows", lambda path, sheet: (PIPELINE_HEADER, pipeline_rows))
    tool = crm.CrmPipelineTool(crm_path=Path("/fake.numbers"))
    result = await tool.execute(query="ne-matche-rien")
    assert not result.is_error
    assert "Aucun prospect" in result.content


# ── CrmInstallateursTool ─────────────────────────────────────────────────────


async def test_crm_installateurs_filters_by_metier_and_secteur(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {"Nom": "Clim Var", "Métier": "Clim", "Secteur": "Fréjus", "Contrat signé": "Oui"},
        {"Nom": "Chauffe Sud", "Métier": "Chauffage", "Secteur": "Fréjus", "Contrat signé": "Non"},
    ]
    monkeypatch.setattr(crm, "_load_rows", lambda path, sheet: (["Nom", "Métier", "Secteur"], rows))
    tool = crm.CrmInstallateursTool(crm_path=Path("/fake.numbers"))
    result = await tool.execute(metier="Clim")
    assert "Clim Var" in result.content
    assert "Chauffe Sud" not in result.content


# ── CrmReportTool ─────────────────────────────────────────────────────────


async def test_crm_report_aggregates_across_sheets(
    monkeypatch: pytest.MonkeyPatch, pipeline_rows: list[dict[str, object]]
) -> None:
    def fake_load_rows(path: Path, sheet: str) -> tuple[list[str], list[dict[str, object]]]:
        if sheet == "Pipeline":
            return PIPELINE_HEADER, pipeline_rows
        if sheet == "Installateurs":
            return ["Nom", "Contrat signé"], [{"Nom": "A", "Contrat signé": "Oui"}]
        return [], []

    monkeypatch.setattr(crm, "_load_rows", fake_load_rows)
    tool = crm.CrmReportTool(crm_path=Path("/fake.numbers"))
    result = await tool.execute()
    assert not result.is_error
    assert "3 prospect(s)/client(s)" in result.content
    assert "1 en retard" in result.content
    assert "Réseau installateurs : 1" in result.content


# ── PolarisCollector ─────────────────────────────────────────────────────────


async def test_polaris_collector_returns_nothing_when_crm_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from jarvis.kernel.settings import settings

    monkeypatch.setattr(settings, "polaris_crm_path", "/definitely/not/here.numbers")
    items = await PolarisCollector().collect()
    assert items == []


async def test_polaris_collector_flags_overdue_relance_as_high_priority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pipeline_rows: list[dict[str, object]]
) -> None:
    from jarvis.kernel.settings import settings

    crm_file = tmp_path / "crm.numbers"
    crm_file.write_text("stub")
    monkeypatch.setattr(settings, "polaris_crm_path", str(crm_file))

    def fake_load_rows(path: Path, sheet: str) -> tuple[list[str], list[dict[str, object]]]:
        if sheet == "Pipeline":
            return PIPELINE_HEADER, pipeline_rows
        return [], []

    import jarvis.engine.proactive.collectors.polaris as polaris_module

    monkeypatch.setattr(polaris_module, "_load_rows", fake_load_rows)
    items = await PolarisCollector().collect()

    assert any(i.title == "Polaris — relances en retard" for i in items)
    retard_item = next(i for i in items if i.title == "Polaris — relances en retard")
    assert retard_item.priority == Priority.HIGH
    assert "Hôtel Bellevue" in retard_item.summary
