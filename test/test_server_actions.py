import asyncio
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock, call, patch

import discord
import numpy as np
import pytest

from services.server_actions import (
    InviteConfig,
    MinecraftInviteError,
    MinecraftScreenTimeout,
    MinecraftWorldFrozenError,
    _open_invite_from_social_panel,
    _click_screen_pos,
    _select_target_user_in_modal,
    _wait_for_text,
    _wait_until_in_world,
    invite_server,
    start_server,
)
from cogs.servidor import RetryInviteView, Servidor


def test_social_panel_accepts_ocr_without_space_in_continuar_jogo():
    win = object()
    pause_items = [(None, "continuanjogo", 0.9)]
    invite_items = [(None, "Convidar amigos", 0.9)]

    with (
        patch(
            "services.server_actions._wait_for_text",
            side_effect=[(pause_items, win), (invite_items, win)],
        ) as wait_for_text,
        patch("services.server_actions._find_text_center", return_value=None),
        patch("services.server_actions._rel_click", return_value=win) as rel_click,
    ):
        result = _open_invite_from_social_panel(win, timeout=45.0)

    assert result is win
    assert "continuanjogo" in wait_for_text.call_args_list[0].args[1]
    rel_click.assert_called_once_with(win, 0.93, 0.07)


def test_wait_for_text_returns_after_fast_validation():
    win = object()
    items = [(None, "Continuar jogo", 0.9)]

    with patch(
        "services.server_actions._capture_ocr",
        return_value=(items, win, "continuar jogo"),
    ) as capture_ocr:
        result_items, result_window = _wait_for_text(
            win,
            ["continuar jogo"],
            timeout=1.0,
        )

    assert result_items == items
    assert result_window is win
    capture_ocr.assert_called_once_with(win, scale=1.0)


def test_wait_for_text_retries_with_careful_capture_after_fast_miss():
    win = object()
    careful_items = [(None, "Continuar jogo", 0.9)]

    with patch(
        "services.server_actions._capture_ocr",
        side_effect=[
            ([], win, "continuanjogo"),
            (careful_items, win, "continuar jogo"),
        ],
    ) as capture_ocr:
        result_items, result_window = _wait_for_text(
            win,
            ["continuar jogo"],
            timeout=1.0,
        )

    assert result_items == careful_items
    assert result_window is win
    assert capture_ocr.call_args_list == [
        call(win, scale=1.0),
        call(win, scale=1.5),
    ]


def test_wait_for_text_presses_escape_and_returns_when_screen_appears():
    class FakeClock:
        current = 0.0

        def perf_counter(self):
            return self.current

        def sleep(self, seconds):
            self.current += seconds

    win = object()
    miss = ([], win, "outra tela")
    match = ([(None, "Continuar jogo", 0.9)], win, "continuar jogo")
    clock = FakeClock()

    with (
        patch(
            "services.server_actions.time",
            SimpleNamespace(
                perf_counter=clock.perf_counter,
                sleep=clock.sleep,
            ),
        ),
        patch(
            "services.server_actions._capture_ocr",
            side_effect=[miss, miss, miss, miss, match],
        ),
        patch("services.server_actions.pydirectinput.press") as press,
    ):
        items, result_window = _wait_for_text(
            win,
            ["continuar jogo"],
            timeout=0.2,
        )

    assert items == match[0]
    assert result_window is win
    press.assert_called_once_with("esc")


def test_wait_for_text_stops_after_five_escape_attempts():
    class FakeClock:
        current = 0.0

        def perf_counter(self):
            return self.current

        def sleep(self, seconds):
            self.current += seconds

    win = object()
    clock = FakeClock()

    with (
        patch(
            "services.server_actions.time",
            SimpleNamespace(
                perf_counter=clock.perf_counter,
                sleep=clock.sleep,
            ),
        ),
        patch(
            "services.server_actions._capture_ocr",
            return_value=([], win, "tela nao reconhecida"),
        ),
        patch("services.server_actions.pydirectinput.press") as press,
        pytest.raises(MinecraftScreenTimeout, match="apos 5 tentativas com Esc"),
    ):
        _wait_for_text(win, ["continuar jogo"], timeout=0.2)

    assert press.call_count == 5


def test_screen_timeout_does_not_write_debug_screenshot():
    win = object()

    with (
        patch(
            "services.server_actions.time",
            SimpleNamespace(
                perf_counter=Mock(side_effect=[100.0, 100.0, 101.0]),
                sleep=Mock(),
            ),
        ),
        patch(
            "services.server_actions._capture_ocr",
            side_effect=[([], win, ""), ([], win, "")],
        ),
        patch("services.server_actions.cv2.imwrite") as imwrite,
        pytest.raises(MinecraftScreenTimeout),
    ):
        _wait_for_text(
            win,
            ["continuar jogo"],
            timeout=1.0,
            debug_tag="test",
            escape_retries=0,
        )

    imwrite.assert_not_called()


def test_screen_selection_moves_cursor_then_presses_enter():
    with (
        patch("services.server_actions.pydirectinput.moveTo") as move_to,
        patch("services.server_actions.pydirectinput.press") as press,
        patch("services.server_actions.pydirectinput.click") as click,
        patch("services.server_actions.time.sleep"),
    ):
        _click_screen_pos(400, 250)

    move_to.assert_called_once_with(400, 250, _pause=False)
    press.assert_called_once_with("enter", interval=0, _pause=False)
    click.assert_not_called()


def test_missing_target_uses_only_arrow_navigation():
    win = object()
    cfg = InviteConfig(target_nick="target", max_scroll_attempts=2)

    with (
        patch(
            "services.server_actions._find_nick_checkbox",
            return_value=None,
        ),
        patch("services.server_actions._press_arrow_scroll") as press_arrows,
        patch("services.server_actions.time.sleep"),
        pytest.raises(MinecraftInviteError),
    ):
        _select_target_user_in_modal(win, cfg)

    assert press_arrows.call_args_list == [
        call("down", presses=4),
        call("down", presses=4),
    ]


def test_invite_timeout_offers_retry_with_original_username():
    async def run_test():
        interaction = cast(
            discord.Interaction,
            SimpleNamespace(user=SimpleNamespace(id=42)),
        )
        servidor = Servidor(SimpleNamespace())
        with (
            patch(
                "cogs.servidor.server_actions.invite_server",
                new_callable=AsyncMock,
                side_effect=MinecraftScreenTimeout("screen not found"),
            ),
            patch.object(
                servidor,
                "_notificar_solicitante",
                new_callable=AsyncMock,
            ) as notify,
        ):
            result = await servidor.convidar("TaubeG", interaction=interaction)

        assert result is None
        view = notify.await_args.kwargs["view"]
        assert isinstance(view, RetryInviteView)
        assert view.nome == "TaubeG"
        assert view.author_id == 42

    asyncio.run(run_test())


def test_notificar_solicitante_omits_none_view():
    async def run_test():
        interaction = SimpleNamespace(followup=SimpleNamespace(send=AsyncMock()))
        requester = SimpleNamespace(send=AsyncMock())
        servidor = Servidor(SimpleNamespace())

        await servidor._notificar_solicitante("Mensagem", interaction, requester)
        interaction.followup.send.assert_awaited_once_with(
            "Mensagem",
            ephemeral=True,
        )

        await servidor._notificar_solicitante("Mensagem", None, requester)
        requester.send.assert_awaited_once_with("Mensagem")

    asyncio.run(run_test())


def test_retry_button_reuses_username():
    async def run_test():
        servidor = SimpleNamespace(convidar=AsyncMock(return_value="Convite enviado."))
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=42),
            response=SimpleNamespace(edit_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        view = RetryInviteView(servidor, "TaubeG", author_id=42)
        retry_button = next(
            button for button in view.children
            if button.label == "Tentar novamente"
        )

        await retry_button.callback(interaction)

        servidor.convidar.assert_awaited_once_with(
            "TaubeG",
            interaction=interaction,
            already_confirmed=True,
        )
        interaction.followup.send.assert_awaited_once_with(
            "Convite enviado.",
            ephemeral=True,
        )

    asyncio.run(run_test())


def test_dm_retry_reuses_username_without_reasking_confirmation():
    async def run_test():
        requester = SimpleNamespace(send=AsyncMock())
        servidor = SimpleNamespace(convidar=AsyncMock(return_value="Convite enviado."))
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=42),
            response=SimpleNamespace(edit_message=AsyncMock()),
        )
        view = RetryInviteView(
            servidor,
            "TaubeG",
            author_id=42,
            requester=requester,
        )
        retry_button = next(
            button for button in view.children
            if button.label == "Tentar novamente"
        )

        await retry_button.callback(interaction)

        servidor.convidar.assert_awaited_once_with(
            "TaubeG",
            requester=requester,
            already_confirmed=True,
        )
        requester.send.assert_awaited_once_with("Convite enviado.")

    asyncio.run(run_test())


def test_start_server_requests_approval_before_automation():
    async def run_test():
        with (
            patch(
                "services.server_actions._confirm_invite_request_sync",
                return_value=True,
            ) as confirm,
            patch(
                "services.server_actions.open_world_and_invite_sync",
                return_value="Servidor iniciado.",
            ) as start,
        ):
            result = await start_server("Alex")

        assert result == "Servidor iniciado."
        confirm.assert_called_once_with(15.0)
        assert start.call_args.args[0].target_nick == "Alex"

    asyncio.run(run_test())


def test_start_server_sends_progress_callback_to_worker_thread():
    async def run_test():
        on_progress = AsyncMock()

        def start(cfg, *, on_progress):
            on_progress("O carregamento está lento...")
            return "Servidor iniciado."

        with (
            patch(
                "services.server_actions._confirm_invite_request_sync",
                return_value=True,
            ),
            patch(
                "services.server_actions.open_world_and_invite_sync",
                side_effect=start,
            ),
        ):
            result = await start_server("Alex", on_progress=on_progress)

        assert result == "Servidor iniciado."
        on_progress.assert_awaited_once_with("O carregamento está lento...")

    asyncio.run(run_test())


def test_wait_until_in_world_reports_and_detects_stalled_loading():
    class FakeClock:
        current = 0.0

        def perf_counter(self):
            return self.current

        def sleep(self, seconds):
            self.current += seconds

    win = object()
    frame = np.zeros((180, 320, 3), dtype="uint8")
    clock = FakeClock()
    on_progress = Mock()

    with (
        patch(
            "services.server_actions.time",
            SimpleNamespace(
                perf_counter=clock.perf_counter,
                sleep=clock.sleep,
            ),
        ),
        patch(
            "services.server_actions._capture_window_bgr",
            return_value=(frame, win),
        ),
        patch("services.server_actions._is_in_world_hud", return_value=False),
        patch(
            "services.server_actions._ocr_items",
            return_value=[([], "Carregando", 0.9)],
        ),
        pytest.raises(MinecraftWorldFrozenError),
    ):
        _wait_until_in_world(
            win,
            timeout=30.0,
            on_progress=on_progress,
        )

    assert on_progress.call_count == 4
    assert clock.current == 15.3


def test_stalled_world_error_is_returned_without_wrapping():
    async def run_test():
        servidor = Servidor(Mock())

        async def stalled_world():
            raise MinecraftWorldFrozenError("O mundo travou.")

        result = await servidor._executar(stalled_world)

        assert result == "O mundo travou."

    asyncio.run(run_test())


def test_start_server_does_not_run_automation_when_approval_is_denied():
    async def run_test():
        with (
            patch(
                "services.server_actions._confirm_invite_request_sync",
                return_value=False,
            ) as confirm,
            patch("services.server_actions.open_world_and_invite_sync") as start,
        ):
            result = await start_server("Alex")

        assert result == "Pedido negado pelo dono(a) do servidor."
        confirm.assert_called_once_with(15.0)
        start.assert_not_called()

    asyncio.run(run_test())


def test_invite_server_uses_same_approval_timeout():
    async def run_test():
        with (
            patch(
                "services.server_actions._confirm_invite_request_sync",
                return_value=True,
            ) as confirm,
            patch(
                "services.server_actions.invite_from_social_panel_sync",
                return_value="Convite enviado.",
            ),
        ):
            result = await invite_server("Alex")

        assert result == "Convite enviado."
        confirm.assert_called_once_with(15.0)

    asyncio.run(run_test())
