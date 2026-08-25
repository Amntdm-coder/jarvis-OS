# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Test d'intégration réel du mission worker Docker.

`test_backends.py` porte déjà `@pytest.mark.integration` mais mocke
`DockerExecutor` de bout en bout (AsyncMock) — aucun test n'exécutait
réellement `docker run`, contrairement à SkillLab (vérifié en conditions
réelles). Ce fichier comble ce trou : vrai container, vraie commande, vrai
échange de fichier via le volume monté, vrai timeout.

Nécessite le daemon Docker — skip proprement sinon. Exclus du gate
par-commit comme tout `@pytest.mark.integration` (CDC §A.1.5).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from jarvis.engine.mission.docker_executor import DockerExecutor

pytestmark = pytest.mark.integration


async def _docker_available() -> bool:
    return await DockerExecutor.is_available()


@pytest.fixture(autouse=True)
async def _skip_without_docker() -> None:
    if not await _docker_available():
        pytest.skip("Docker daemon indisponible")


async def test_execute_reelle_dans_un_container(tmp_path: Path) -> None:
    executor = DockerExecutor(str(tmp_path), "test-integration-exec")
    async with executor:
        result = await executor.execute("echo hello-from-container")

    assert result["success"] is True
    assert result["returncode"] == 0
    assert "hello-from-container" in result["stdout"]


async def test_workspace_partage_via_volume_rw(tmp_path: Path) -> None:
    """Le workspace est monté rw : un fichier écrit dans le container doit
    apparaître sur l'hôte, et inversement."""
    (tmp_path / "input.txt").write_text("depuis l'hote\n", encoding="utf-8")

    executor = DockerExecutor(str(tmp_path), "test-integration-volume")
    async with executor:
        result = await executor.execute(
            "cat /workspace/input.txt && echo 'depuis le container' > /workspace/output.txt"
        )

    assert result["success"] is True
    assert "depuis l'hote" in result["stdout"]
    assert (tmp_path / "output.txt").read_text(encoding="utf-8").strip() == (
        "depuis le container"
    )


async def test_timeout_tue_le_process_et_retourne_erreur(tmp_path: Path) -> None:
    executor = DockerExecutor(str(tmp_path), "test-integration-timeout")
    async with executor:
        result = await executor.execute("sleep 30", timeout=1)

    assert result["success"] is False
    assert result["returncode"] == -1
    assert "Timeout" in result["stderr"]


async def test_stop_supprime_le_container(tmp_path: Path) -> None:
    executor = DockerExecutor(str(tmp_path), "test-integration-cleanup")
    await executor.start()
    container_name = executor._container_name
    await executor.stop()

    proc = await asyncio.create_subprocess_exec(
        "docker",
        "inspect",
        container_name,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.communicate()
    assert proc.returncode != 0, "le container aurait dû être supprimé (--rm)"
