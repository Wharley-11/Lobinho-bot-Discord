import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs.voice import VoiceCog


def _make_voice_channel(channel_id: int):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.connect = AsyncMock()
    return channel


def _make_guild(guild_id: int, channel, voice_client=None):
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    guild.voice_client = voice_client
    guild.get_channel.return_value = channel
    return guild


def test_speak_reuses_voice_client_and_cleans_temp_file(tmp_path: Path):
    audio_path = tmp_path / "speech.wav"
    audio_path.write_bytes(b"fake audio")

    async def run_test():
        bot = SimpleNamespace(loop=asyncio.get_running_loop())
        cog = VoiceCog(bot, geral_call_id=1583501033877807168)

        channel = _make_voice_channel(1583501033877807168)
        voice_client = MagicMock(spec=discord.VoiceClient)
        voice_client.channel = channel
        voice_client.is_connected.return_value = True

        def fake_play(source, after=None):
            if after:
                after(None)

        voice_client.play.side_effect = fake_play
        guild = _make_guild(999, channel, voice_client=voice_client)

        with (
            patch(
                "cogs.voice.synthesize_to_temp",
                return_value=audio_path,
            ) as synthesize,
            patch(
                "discord.FFmpegOpusAudio",
                return_value=MagicMock(),
            ) as ffmpeg_cls,
            patch.object(cog, "_schedule_idle_disconnect"),
        ):
            result = await cog.speak(guild, "Olá mundo")

        assert result is True
        synthesize.assert_called_once_with("Olá mundo", "pt")
        channel.connect.assert_not_awaited()
        voice_client.play.assert_called_once()
        ffmpeg_cls.assert_called_once_with(
            str(audio_path),
            executable="ffmpeg",
        )

    asyncio.run(run_test())
    assert not audio_path.exists()
