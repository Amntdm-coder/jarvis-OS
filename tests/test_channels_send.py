# Copyright (C) 2026 Barthélemy Houot
# This file is part of Jarvis OS, licensed under the GNU AGPL-3.0-or-later.
# See the LICENSE file or <https://www.gnu.org/licenses/agpl-3.0.html>.

"""Tests de l'envoi sortant réel des adaptateurs Telegram et Discord.

`test_channels.py` couvre déjà le routage générique de `MessagingGateway`
(via un `FakeAdapter` qui bypass entièrement `TelegramChannel.send()` /
`DiscordChannel.send()`) et la réception Telegram (`_on_message`), mais
aucun test n'exerçait la logique réelle de `send()` de chaque adaptateur :
troncature à la limite de la plateforme, format des arguments passés au
client (`bot.send_message` / `channel.send` / `user.send`), fallback DM
Discord quand aucun `channel_id` n'est fourni.

Ces tests simulent l'objet client (python-telegram-bot `Application.bot`,
discord.py `Client`) avec des `AsyncMock`/`MagicMock` — pas d'appel réseau
réel, `discord.py` n'étant même pas une dépendance installée par défaut —
mais exercent le vrai code de `send()`, pas une interface stub.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from jarvis.interfaces.channels.base import MessageTarget, Platform
from jarvis.interfaces.channels.discord_bot import DiscordChannel
from jarvis.interfaces.channels.telegram_bot import TelegramChannel

# ── TelegramChannel.send() ──────────────────────────────────────────────────


async def test_telegram_send_appelle_bot_send_message_avec_les_bons_arguments() -> None:
    ch = TelegramChannel()
    fake_app = MagicMock()
    fake_app.bot.send_message = AsyncMock()
    ch._app = fake_app

    target = MessageTarget(platform=Platform.TELEGRAM, user_id="42", channel_id="100")
    await ch.send("Bonjour !", target)

    fake_app.bot.send_message.assert_awaited_once()
    call = fake_app.bot.send_message.call_args
    assert call.kwargs["chat_id"] == 100
    assert call.kwargs["text"] == "Bonjour !"
    assert call.kwargs["parse_mode"] == "Markdown"


async def test_telegram_send_utilise_user_id_si_pas_de_channel_id() -> None:
    ch = TelegramChannel()
    fake_app = MagicMock()
    fake_app.bot.send_message = AsyncMock()
    ch._app = fake_app

    target = MessageTarget(platform=Platform.TELEGRAM, user_id="7", channel_id="")
    await ch.send("Salut", target)

    assert fake_app.bot.send_message.call_args.kwargs["chat_id"] == 7


async def test_telegram_send_tronque_au_dela_de_4000_caracteres() -> None:
    ch = TelegramChannel()
    fake_app = MagicMock()
    fake_app.bot.send_message = AsyncMock()
    ch._app = fake_app

    long_text = "a" * 5000
    target = MessageTarget(platform=Platform.TELEGRAM, user_id="1")
    await ch.send(long_text, target)

    sent_text = fake_app.bot.send_message.call_args.kwargs["text"]
    assert len(sent_text) < len(long_text)
    assert "tronquée" in sent_text


async def test_telegram_send_sans_app_est_un_noop() -> None:
    """Avant start() (ou après stop()), _app est None : send() ne doit pas planter."""
    ch = TelegramChannel()
    target = MessageTarget(platform=Platform.TELEGRAM, user_id="1")
    await ch.send("test", target)  # ne doit lever aucune exception


# ── DiscordChannel.send() ───────────────────────────────────────────────────


async def test_discord_send_dans_le_canal_dorigine() -> None:
    ch = DiscordChannel()
    fake_channel = MagicMock()
    fake_channel.send = AsyncMock()
    fake_client = MagicMock()
    fake_client.get_channel = MagicMock(return_value=fake_channel)
    ch._client = fake_client

    target = MessageTarget(platform=Platform.DISCORD, user_id="1", channel_id="555")
    await ch.send("Salut Discord", target)

    fake_client.get_channel.assert_called_once_with(555)
    fake_channel.send.assert_awaited_once_with("Salut Discord")


async def test_discord_send_fallback_dm_quand_pas_de_channel_id() -> None:
    ch = DiscordChannel()
    fake_user = MagicMock()
    fake_user.send = AsyncMock()
    fake_client = MagicMock()
    fake_client.fetch_user = AsyncMock(return_value=fake_user)
    ch._client = fake_client

    target = MessageTarget(platform=Platform.DISCORD, user_id="99", channel_id="")
    await ch.send("DM test", target)

    fake_client.fetch_user.assert_awaited_once_with(99)
    fake_user.send.assert_awaited_once_with("DM test")


async def test_discord_send_tronque_a_2000_caracteres() -> None:
    ch = DiscordChannel()
    fake_channel = MagicMock()
    fake_channel.send = AsyncMock()
    fake_client = MagicMock()
    fake_client.get_channel = MagicMock(return_value=fake_channel)
    ch._client = fake_client

    target = MessageTarget(platform=Platform.DISCORD, user_id="1", channel_id="1")
    await ch.send("x" * 3000, target)

    sent_text = fake_channel.send.call_args.args[0]
    assert len(sent_text) <= 2000


async def test_discord_send_sans_client_est_un_noop() -> None:
    ch = DiscordChannel()
    target = MessageTarget(platform=Platform.DISCORD, user_id="1")
    await ch.send("test", target)  # ne doit lever aucune exception
