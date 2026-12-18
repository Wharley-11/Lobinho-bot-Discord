from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import pytest

from services.server_actions import (
    InviteConfig,
    MinecraftInviteError,
    MinecraftScreenTimeout,
    _open_invite_from_social_panel,
    _click_screen_pos,
    _select_target_user_in_modal,
    _wait_for_text,
)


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
        _wait_for_text(win, ["continuar jogo"], timeout=1.0, debug_tag="test")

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
