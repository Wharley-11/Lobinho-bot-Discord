import asyncio
import io
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from davey import MediaType
from discord.ext.voice_recv.opus import PacketDecoder

import cogs.voice_listen as voice_listen
from cogs.voice_listen import (
    LobinhoSink,
    SpeakerBuffer,
    VoiceListenCog,
    _install_opus_packet_guard,
)
from services.stt import _pcm_to_wav_bytes


def _opus_error(monkeypatch, code: int) -> discord.opus.OpusError:
    class FakeOpusLibrary:
        @staticmethod
        def opus_strerror(error_code: int) -> bytes:
            return b"corrupted stream" if error_code == -4 else b"invalid argument"

    monkeypatch.setattr(discord.opus, "_lib", FakeOpusLibrary())
    return discord.opus.OpusError(code)


@pytest.mark.parametrize("code", [-4, discord.opus.BAD_ARG])
def test_router_guard_drops_packet_decode_errors(monkeypatch, code):
    monkeypatch.setattr(
        PacketDecoder,
        "_process_packet",
        Mock(side_effect=_opus_error(monkeypatch, code)),
    )
    monkeypatch.setattr(
        PacketDecoder, "_lobinho_voice_packet_guard_installed", False, raising=False
    )
    _install_opus_packet_guard()

    result = PacketDecoder._process_packet(
        SimpleNamespace(ssrc=123), SimpleNamespace(sequence=456)
    )

    assert result is None


def test_router_guard_reraises_other_opus_errors(monkeypatch):
    monkeypatch.setattr(
        PacketDecoder,
        "_process_packet",
        Mock(side_effect=_opus_error(monkeypatch, -2)),
    )
    monkeypatch.setattr(
        PacketDecoder, "_lobinho_voice_packet_guard_installed", False, raising=False
    )
    _install_opus_packet_guard()

    with pytest.raises(discord.opus.OpusError):
        PacketDecoder._process_packet(
            SimpleNamespace(ssrc=123), SimpleNamespace(sequence=456)
        )


def test_router_guard_decrypts_dave_payload_before_opus(monkeypatch):
    seen_payloads = []
    session = Mock()
    session.decrypt.return_value = b"opus-payload"
    voice_client = SimpleNamespace(
        _connection=SimpleNamespace(dave_session=session),
        _get_id_from_ssrc=Mock(return_value=789),
    )
    decoder = SimpleNamespace(
        ssrc=123,
        sink=SimpleNamespace(voice_client=voice_client),
    )
    packet = SimpleNamespace(
        sequence=456,
        decrypted_data=b"dave-ciphertext",
        is_silence=Mock(return_value=False),
    )

    def decode_packet(decoder, decoded_packet):
        seen_payloads.append(decoded_packet.decrypted_data)
        return decoder.ssrc, decoded_packet.decrypted_data

    monkeypatch.setattr(PacketDecoder, "_process_packet", decode_packet)
    monkeypatch.setattr(
        PacketDecoder, "_lobinho_voice_packet_guard_installed", False, raising=False
    )
    _install_opus_packet_guard()

    result = PacketDecoder._process_packet(decoder, packet)

    assert result == (123, b"opus-payload")
    assert seen_payloads == [b"opus-payload"]
    session.decrypt.assert_called_once_with(789, MediaType.audio, b"dave-ciphertext")


def test_router_guard_drops_dave_payload_when_decryption_is_not_ready(monkeypatch):
    session = Mock()
    session.decrypt.return_value = None
    voice_client = SimpleNamespace(
        _connection=SimpleNamespace(dave_session=session),
        _get_id_from_ssrc=Mock(return_value=789),
    )
    decoder = SimpleNamespace(
        ssrc=123,
        sink=SimpleNamespace(voice_client=voice_client),
    )
    packet = SimpleNamespace(
        sequence=456,
        decrypted_data=b"dave-ciphertext",
        is_silence=Mock(return_value=False),
    )
    original_process_packet = Mock(return_value="should-not-decode")
    monkeypatch.setattr(PacketDecoder, "_process_packet", original_process_packet)
    monkeypatch.setattr(
        PacketDecoder, "_lobinho_voice_packet_guard_installed", False, raising=False
    )
    _install_opus_packet_guard()

    result = PacketDecoder._process_packet(decoder, packet)

    assert result is None
    original_process_packet.assert_not_called()


def test_sink_ignores_misaligned_pcm_and_forwards_complete_frames():
    received = []
    sink = LobinhoSink(lambda user, pcm: received.append((user, pcm)))

    sink.write(None, SimpleNamespace(pcm=b"\x00" * 3))
    sink.write(None, SimpleNamespace(pcm=b"\x00" * 4))

    assert received == [(None, b"\x00" * 4)]


def test_stt_discards_incomplete_stereo_pcm_frame():
    wav_bytes = _pcm_to_wav_bytes(b"\x00" * 5)

    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getframerate() == 16000
        assert wav_file.getnframes() == 1
        assert wav_file.readframes(1) == b"\x00" * 2


def test_stt_wav_is_mono_16khz_and_six_times_smaller():
    pcm = b"\x00" * (48000 * 4)

    wav_bytes = _pcm_to_wav_bytes(pcm)

    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getframerate() == 16000
        assert wav_file.getnframes() == 16000
        assert len(wav_file.readframes(wav_file.getnframes())) == 32000


def test_router_callback_marshals_pcm_to_event_loop():
    async def run_test():
        bot = SimpleNamespace(loop=asyncio.get_running_loop())
        cog = VoiceListenCog(bot)
        vc = Mock()
        vc.is_listening.return_value = False
        guild = SimpleNamespace(id=123)
        user = SimpleNamespace(id=456, bot=False)

        cog._attach_listener(guild, vc)
        sink = vc.listen.call_args.args[0]
        sink.write(user, SimpleNamespace(pcm=b"\x00" * 4))

        assert not cog._buffers
        await asyncio.sleep(0)
        assert cog._buffers[(123, 456)].chunks == b"\x00" * 4
        cog._clear_guild_buffers(123)

    asyncio.run(run_test())


def test_each_voice_packet_reuses_the_existing_silence_timer():
    async def run_test():
        cog = VoiceListenCog(SimpleNamespace(loop=asyncio.get_running_loop()))
        user = SimpleNamespace(id=456, bot=False)

        cog._accept_pcm(123, user, b"\x00" * 4)
        buf = cog._buffers[(123, 456)]
        timer = buf.flush_task
        first_packet_at = buf.last_packet_at

        cog._accept_pcm(123, user, b"\x01" * 4)

        assert buf.flush_task is timer
        assert buf.last_packet_at >= first_packet_at
        assert buf.chunks == b"\x00" * 4 + b"\x01" * 4
        cog._clear_guild_buffers(123)

    asyncio.run(run_test())


def test_clearing_buffers_does_not_cancel_current_flush_task():
    async def run_test():
        cog = VoiceListenCog(SimpleNamespace(loop=asyncio.get_running_loop()))
        current_task = asyncio.current_task()
        cog._buffers[(123, 456)] = SpeakerBuffer(flush_task=current_task)

        cog._clear_guild_buffers(123)

        assert current_task is not None
        assert current_task.cancelling() == 0

    asyncio.run(run_test())


def test_voice_reply_uses_the_channel_where_listener_is_connected(monkeypatch):
    channel = SimpleNamespace(id=789)
    guild = SimpleNamespace(
        id=123,
        voice_client=SimpleNamespace(channel=channel),
    )

    async def consume_reply(guild, text_chunks, *, channel_id):
        async for part in text_chunks:
            spoken_parts.append(part)
        return True

    spoken_parts = []
    voice_cog = SimpleNamespace(
        speak_stream=AsyncMock(side_effect=consume_reply),
        cancel_idle_timer=Mock(),
        reset_idle_timer=Mock(),
    )
    bot = SimpleNamespace(
        loop=None,
        get_cog=Mock(return_value=voice_cog),
        get_guild=Mock(return_value=guild),
    )
    cog = VoiceListenCog(bot)

    monkeypatch.setattr(voice_listen, "SILENCE_FLUSH_SEC", 0)
    monkeypatch.setattr(voice_listen, "MIN_PCM_BYTES", 4)
    monkeypatch.setattr(voice_listen, "MIN_RMS_THRESHOLD", 1)
    monkeypatch.setattr(voice_listen, "pcm_rms", Mock(return_value=10))
    monkeypatch.setattr(
        voice_listen,
        "transcribe_pcm",
        AsyncMock(return_value="Lobinho, tudo bem com você?"),
    )
    async def reply_stream():
        yield "Tudo bem!"

    stream_reply = Mock(return_value=reply_stream())
    monkeypatch.setattr(voice_listen, "stream_voice_reply", stream_reply)

    asyncio.run(
        cog._flush_after_silence(
            guild.id,
            456,
            SpeakerBuffer(chunks=bytearray(b"\x00" * 4)),
        )
    )

    voice_cog.speak_stream.assert_awaited_once()
    assert voice_cog.speak_stream.await_args.args[0] is guild
    assert voice_cog.speak_stream.await_args.kwargs["channel_id"] == channel.id
    assert spoken_parts == ["Tudo bem!"]
    stream_reply.assert_called_once_with(
        "tudo bem com você?",
        history=[],
        max_tokens=256,
    )
