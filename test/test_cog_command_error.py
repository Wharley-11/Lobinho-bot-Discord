import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from discord.ext import commands

from cogs.voice import VoiceCog
from cogs.voice_chat import VoiceChatCog
from cogs.voice_listen import VoiceListenCog
from core.config import VOICE_CHANNEL_ID


@pytest.mark.parametrize(
    "cog_type",
    [VoiceCog, VoiceListenCog, VoiceChatCog],
)
def test_channel_check_failure_replies_with_allowed_channel(cog_type):
    async def run_test():
        cog = cog_type(SimpleNamespace())
        ctx = SimpleNamespace(reply=AsyncMock(), command="test-command")

        await cog.cog_command_error(ctx, commands.CheckFailure())

        ctx.reply.assert_awaited_once_with(
            f"Ops, este comando só pode ser usado no canal <#{VOICE_CHANNEL_ID}>."
        )

    asyncio.run(run_test())


def test_voice_chat_preserves_cooldown_response():
    async def run_test():
        cog = VoiceChatCog(SimpleNamespace())
        ctx = SimpleNamespace(reply=AsyncMock(), command="ia")
        error = commands.CommandOnCooldown(
            commands.Cooldown(1, 4.0),
            1.5,
            commands.BucketType.user,
        )

        await cog.cog_command_error(ctx, error)

        ctx.reply.assert_awaited_once_with(
            "Calma aí, espera 1.5s pra perguntar de novo."
        )

    asyncio.run(run_test())
