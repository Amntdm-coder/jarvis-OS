# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""youtube.py — Snapshot YouTube (Data API v3, clé seule) pour le briefing.

Distinct du widget analytics (analytics/widgets/youtube.py) : ce module fournit
les vues de la *dernière vidéo* (que le widget ne récupère pas) et un dataclass
simple consommé par le builder de preset.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta

import httpx
from loguru import logger

from jarvis.kernel.error_collector import collector  # jrv: autofix
from jarvis.kernel.paths import MEMORY_DATA_DIR

_API = "https://www.googleapis.com/youtube/v3"

# Delta hebdo ("+47 cette semaine") : la Data API v3 ne donne pas l'évolution
# (il faudrait l'API Analytics, qui exige OAuth plutôt qu'une simple clé). On
# le reconstruit nous-mêmes en écrivant un snapshot quotidien local et en
# diffant contre l'entrée la plus proche d'il y a 7 jours — cf.
# _record_snapshot_and_get_weekly_delta.
_SNAPSHOT_FILE = MEMORY_DATA_DIR / "youtube_snapshot.json"
_SNAPSHOT_RETENTION_DAYS = 35


@dataclass
class YouTubeSnapshot:
    handle: str
    subscribers: int
    total_views: int
    video_count: int
    last_video_title: str
    last_video_views: int
    last_video_url: str
    subscribers_delta_7d: int | None = None


def _record_snapshot_and_get_weekly_delta(subscribers: int) -> int | None:
    """Persiste le nombre d'abonnés du jour et retourne le delta vs. ~7 jours avant.

    None si aucun point d'il y a 7 jours ou plus n'est disponible (première
    semaine d'utilisation, ou fichier illisible/absent).
    """
    today = date.today().isoformat()
    history: list[dict] = []
    if _SNAPSHOT_FILE.exists():
        try:
            history = json.loads(_SNAPSHOT_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            collector.warning("JRV-ENG-000", "JRV-ENG-000", cause=e)
            history = []

    history = [h for h in history if h.get("date") != today]
    history.append({"date": today, "subscribers": subscribers})
    cutoff = (date.today() - timedelta(days=_SNAPSHOT_RETENTION_DAYS)).isoformat()
    history = sorted(
        (h for h in history if h.get("date", "") >= cutoff), key=lambda h: h["date"]
    )

    try:
        _SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SNAPSHOT_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except OSError as e:
        collector.warning("JRV-ENG-000", "JRV-ENG-000", cause=e)

    target_date = (date.today() - timedelta(days=7)).isoformat()
    candidates = [h for h in history if h["date"] <= target_date]
    if not candidates:
        return None
    week_ago = max(candidates, key=lambda h: h["date"])
    return subscribers - week_ago["subscribers"]


async def get_youtube_snapshot() -> YouTubeSnapshot | None:
    """Instantané de la chaîne via la YouTube Data API v3.

    Retourne None si non configuré (clé/channel manquants) ou en cas d'erreur —
    le builder de preset omet alors simplement le segment YouTube.
    """
    api_key = os.getenv("YOUTUBE_API_KEY")
    channel_id = os.getenv("YOUTUBE_CHANNEL_ID")
    if not api_key or not channel_id:
        logger.warning("[briefing] YouTube non configuré (YOUTUBE_API_KEY/CHANNEL_ID)")
        return None

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            ch = (
                await client.get(
                    f"{_API}/channels",
                    params={
                        "part": "statistics,contentDetails,snippet",
                        "id": channel_id,
                        "key": api_key,
                    },
                )
            ).json()
            item = ch["items"][0]
            stats = item["statistics"]
            snippet = item.get("snippet", {})
            uploads = item["contentDetails"]["relatedPlaylists"]["uploads"]
            handle = (snippet.get("customUrl") or snippet.get("title") or "").lstrip("@")

            # Dernière vidéo : playlist "uploads" -> videoId -> stats + titre.
            last_title, last_views, last_url = "", 0, ""
            pl = (
                await client.get(
                    f"{_API}/playlistItems",
                    params={
                        "part": "contentDetails",
                        "playlistId": uploads,
                        "maxResults": 1,
                        "key": api_key,
                    },
                )
            ).json()
            pl_items = pl.get("items", [])
            if pl_items:
                vid = pl_items[0]["contentDetails"]["videoId"]
                last_url = f"https://youtu.be/{vid}"
                vd = (
                    await client.get(
                        f"{_API}/videos",
                        params={"part": "statistics,snippet", "id": vid, "key": api_key},
                    )
                ).json()
                vitems = vd.get("items", [])
                if vitems:
                    last_title = vitems[0]["snippet"]["title"]
                    last_views = int(vitems[0]["statistics"].get("viewCount", 0))

            subscribers = int(stats.get("subscriberCount", 0))
            delta_7d = _record_snapshot_and_get_weekly_delta(subscribers)

            return YouTubeSnapshot(
                handle=handle,
                subscribers=subscribers,
                total_views=int(stats.get("viewCount", 0)),
                video_count=int(stats.get("videoCount", 0)),
                last_video_title=last_title,
                last_video_views=last_views,
                last_video_url=last_url,
                subscribers_delta_7d=delta_7d,
            )
    except Exception as e:
        collector.error("JRV-ENG-000", "JRV-ENG-000", cause=e)
        logger.warning("[briefing] get_youtube_snapshot: {}", e)
        return None
