# Image dédiée au test sandbox SkillLab (src/jarvis/capabilities/skills/lab.py).
#
# Remplace le bind-mount du .venv de l'hôte (qui casse sur macOS : binaires
# Mach-O incompatibles avec ce conteneur Linux, et des paquets comme enum34
# peuvent shadower des modules de la stdlib du conteneur) par une dépendance
# installée nativement pour Linux.
#
# Le code source jarvis (/jarvis_src) et la candidate testée
# (/workspace/candidate) restent montés en lecture seule au runtime par
# lab.py — ils ne sont pas copiés ici, donc rebuild cette image seulement
# quand le besoin en dépendances du test sandbox change.
#
# Dépendances = closure d'import réelle de `from jarvis.capabilities.skills.base
# import SkillBase` (déclenche jarvis.capabilities.skills.__init__ ->
# jarvis.kernel.__init__ -> events.py + settings.py) + skill.yaml (PyYAML) :
#   - pyyaml            (skill.yaml)
#   - loguru            (jarvis.kernel.events)
#   - pydantic          (jarvis.kernel.settings)
#   - pydantic-settings (jarvis.kernel.settings)
#
# Build : docker build -t jarvis-skill-lab:latest -f docker/skill-lab.Dockerfile .

FROM python:3.11-slim

RUN pip install --no-cache-dir pyyaml loguru pydantic pydantic-settings

WORKDIR /workspace
