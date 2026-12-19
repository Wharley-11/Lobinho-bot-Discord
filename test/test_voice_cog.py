import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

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
        listen_cog = MagicMock()
        bot = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            get_cog=lambda name: listen_cog if name == "VoiceListenCog" else None,
        )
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
        listen_cog.begin_playback.assert_called_once_with(999)
        listen_cog.end_playback.assert_called_once_with(999)

    asyncio.run(run_test())
    assert not audio_path.exists()


def test_speak_stream_starts_playback_before_text_finishes_and_cleans_files(
    tmp_path: Path,
):
    audio_paths = {
        "Primeira frase.": tmp_path / "first.wav",
        "Segunda frase.": tmp_path / "second.wav",
    }
    for audio_path in audio_paths.values():
        audio_path.write_bytes(b"fake audio")

    async def run_test():
        first_playback_started = asyncio.Event()
        text_generation_finished = asyncio.Event()
        spoken_sources = []

        async def text_chunks():
            yield "Primeira frase."
            await first_playback_started.wait()
            yield "Segunda frase."
            text_generation_finished.set()

        listen_cog = MagicMock()
        bot = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            get_cog=lambda name: listen_cog if name == "VoiceListenCog" else None,
        )
        cog = VoiceCog(bot, geral_call_id=1583501033877807168)

        channel = _make_voice_channel(1583501033877807168)
        voice_client = MagicMock(spec=discord.VoiceClient)
        voice_client.channel = channel
        voice_client.is_connected.return_value = True

        def fake_play(source, after=None):
            spoken_sources.append(source)
            if len(spoken_sources) == 1:
                assert not text_generation_finished.is_set()
                first_playback_started.set()
            if after:
                after(None)

        voice_client.play.side_effect = fake_play
        guild = _make_guild(999, channel, voice_client=voice_client)

        with (
            patch(
                "cogs.voice.synthesize_to_temp",
                side_effect=lambda text, lang: audio_paths[text],
            ) as synthesize,
            patch("discord.FFmpegOpusAudio", return_value=MagicMock()),
            patch.object(cog, "_schedule_idle_disconnect"),
        ):
            result = await cog.speak_stream(guild, text_chunks())

        assert result is True
        assert len(spoken_sources) == 2
        assert text_generation_finished.is_set()
        assert [call.args[0] for call in synthesize.call_args_list] == [
            "Primeira frase.",
            "Segunda frase.",
        ]
        listen_cog.begin_playback.assert_called_once_with(999)
        listen_cog.end_playback.assert_called_once_with(999)

    asyncio.run(run_test())
    assert all(not audio_path.exists() for audio_path in audio_paths.values())


def test_speak_stream_cleans_audio_created_after_cancellation(tmp_path: Path):
    audio_path = tmp_path / "cancelled.wav"
    synthesis_started = threading.Event()
    finish_synthesis = threading.Event()

    def slow_synthesize(text, lang):
        synthesis_started.set()
        finish_synthesis.wait(timeout=5)
        audio_path.write_bytes(b"fake audio")
        return audio_path

    async def run_test():
        listen_cog = MagicMock()
        bot = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            get_cog=lambda name: listen_cog if name == "VoiceListenCog" else None,
        )
        cog = VoiceCog(bot, geral_call_id=1583501033877807168)
        channel = _make_voice_channel(1583501033877807168)
        voice_client = MagicMock(spec=discord.VoiceClient)
        voice_client.channel = channel
        voice_client.is_connected.return_value = True
        guild = _make_guild(999, channel, voice_client=voice_client)

        async def text_chunks():
            yield "Frase."

        with patch("cogs.voice.synthesize_to_temp", side_effect=slow_synthesize):
            task = asyncio.create_task(cog.speak_stream(guild, text_chunks()))
            assert await asyncio.to_thread(synthesis_started.wait, 2)
            task.cancel()
            await asyncio.sleep(0)
            finish_synthesis.set()
            with pytest.raises(asyncio.CancelledError):
                await task

    try:
        asyncio.run(run_test())
    finally:
        finish_synthesis.set()
    assert not audio_path.exists()


def test_speak_stream_rejects_non_string_chunks_with_clear_error():
    async def run_test():
        bot = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            get_cog=lambda name: None,
        )
        cog = VoiceCog(bot, geral_call_id=1583501033877807168)
        channel = _make_voice_channel(1583501033877807168)
        voice_client = MagicMock(spec=discord.VoiceClient)
        voice_client.channel = channel
        voice_client.is_connected.return_value = True
        guild = _make_guild(999, channel, voice_client=voice_client)

        async def invalid_chunks():
            yield ("texto", "metadados")

        with patch.object(cog, "_schedule_idle_disconnect"):
            with pytest.raises(TypeError, match="trecho de fala precisa ser uma string"):
                await cog.speak_stream(guild, invalid_chunks())

    asyncio.run(run_test())
